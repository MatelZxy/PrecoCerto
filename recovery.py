"""Recovery queue: tokens generated only by the explicitly invoked mail worker."""
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlparse
from security import token_hash

def recovery_enabled(app):
    if app.config.get('RECOVERY_TRANSPORT'):return True
    return (os.environ.get('MAIL_DELIVERY_ENABLED')=='1' and bool(os.environ.get('SMTP_HOST'))
            and bool(os.environ.get('SMTP_USER')) and bool(os.environ.get('SMTP_PASSWORD'))
            and bool(os.environ.get('MAIL_FROM')) and urlparse(os.environ.get('APP_BASE_URL','')).scheme=='https')

def smtp_send(address,link):
    message=EmailMessage()
    message['Subject']='Recupere seu acesso ao PreçoCerto'
    message['From']=os.environ['MAIL_FROM'];message['To']=address
    message.set_content('Você solicitou a recuperação da sua conta. O link expira em 15 minutos e só pode ser usado uma vez.\n\n'+link+'\n\nSe não foi você, ignore esta mensagem.')
    with smtplib.SMTP(os.environ['SMTP_HOST'],int(os.environ.get('SMTP_PORT','587')),timeout=10) as client:
        client.starttls(context=ssl.create_default_context())
        client.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD'])
        client.send_message(message)

def deliver_one(security,transport=None):
    """At-least-once delivery with a short DB lease; never called by a web request."""
    connection=security.db();cursor=connection.cursor();now=security.now()
    try:
        claim='SELECT id FROM recovery_jobs WHERE processed_at IS NULL AND attempts < 3 AND locked_until <= ? ORDER BY id LIMIT 1'
        if getattr(connection,'dialect','postgres')=='postgres':claim+=' FOR UPDATE SKIP LOCKED'
        cursor.execute(claim,(now,));row=cursor.fetchone()
        if not row:connection.rollback();return False
        job=row[0]
        cursor.execute('UPDATE recovery_jobs SET locked_until = ?, attempts = attempts + 1 WHERE id = ?', (now+120,job))
        cursor.execute('SELECT email FROM recovery_jobs WHERE id = ?', (job,));email=cursor.fetchone()[0]
        connection.commit()
        security.scope(auth_email=email)
        cursor.execute('SELECT id_usuario FROM usuario WHERE LOWER(email) = ?', (email,));user=cursor.fetchone()
        if user:
            security.scope(account_id=int(user[0]))
            token=secrets.token_urlsafe(32)
            cursor.execute('INSERT INTO password_resets (token_hash,id_usuario,expires_at) VALUES (?,?,?)', (token_hash(token),user[0],now+900))
            connection.commit()
            base=os.environ.get('APP_BASE_URL','https://example.invalid').rstrip('/')
            link=base+'/redefinir_senha#token='+token
            (transport or smtp_send)(email,link)
        cursor.execute('UPDATE recovery_jobs SET processed_at = ?, email = ? WHERE id = ?', (now,'',job))
        connection.commit();return True
    except Exception:
        connection.rollback()
        # No token, e-mail, SMTP exception string or link in logs.
        security.app.logger.error('event=recovery_delivery_failed')
        return False
    finally:cursor.close()
