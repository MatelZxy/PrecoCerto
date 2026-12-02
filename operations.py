"""Explicit operator commands. Never imported by the HTTP server."""
import argparse
import os
import time

def main():
    parser=argparse.ArgumentParser(description='Operação explícita do PreçoCerto')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('check',help='Valida conexão, versão do schema e privilégios efetivos')
    mail=sub.add_parser('recovery-worker',help='Entrega no máximo um pedido; exige SMTP autorizado')
    mail.add_argument('--deliver',action='store_true',help='Autoriza explicitamente o envio real desta execução')
    sub.add_parser('cleanup',help='Remove somente sessões/tokens/recibos expirados; exige papel administrativo')
    args=parser.parse_args()
    if args.command=='recovery-worker':
        from main import app,security
        from recovery import recovery_enabled,deliver_one
        if not args.deliver or not recovery_enabled(app):parser.error('Configure SMTP e use --deliver somente após autorizar envio.')
        with app.app_context():
            done=deliver_one(security)
            print('job_processed' if done else 'no_job_or_delivery_failed')
        return
    from database import connect
    con=connect(os.environ.get('DATABASE_URL'));cursor=con.cursor()
    try:
        if args.command=='check':
            cursor.execute('SELECT version FROM insumos LIMIT 0')
            cursor.execute('SELECT token_hash FROM sessoes LIMIT 0')
            cursor.execute('SELECT current_user')
            print('database_schema_ok role='+cursor.fetchone()[0])
        else:
            cursor.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user')
            flags=cursor.fetchone()
            if not flags or not any(flags):parser.error('A limpeza global exige conexão administrativa separada, fora do backend.')
            now=int(time.time())
            for sql,cutoff in (
                ('DELETE FROM sessoes WHERE expires_at < ?',now),
                ('DELETE FROM password_resets WHERE expires_at < ?',now),
                ('DELETE FROM operacoes WHERE created_at < ?',now-86400),
                ('DELETE FROM security_limits WHERE window_start < ?',now-86400),
                ('DELETE FROM recovery_jobs WHERE created_at < ?',now-86400)):
                cursor.execute(sql,(cutoff,))
            con.commit();print('expired_security_records_removed')
    finally:cursor.close();con.rollback();con.close()

if __name__=='__main__':main()
