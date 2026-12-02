"""Flask signed cookies + revocable server sessions; no custom cryptography.

All counters, sessions and submission receipts live in PostgreSQL, not process RAM.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import time
import uuid
from datetime import timedelta
from urllib.parse import urlparse

from flask import abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

PASSWORD_METHOD = 'pbkdf2:sha256:1000000'
PASSWORD_HINT = 'Use de 8 a 128 caracteres. Combine letras maiúsculas e minúsculas, número e símbolo, ou use uma frase longa.'

class WeakPassword(ValueError):
    pass

def password_ok(value):
    if not isinstance(value,str) or not 8 <= len(value) <= 128 or len(value.encode('utf-8')) > 512:
        return False
    if len(set(value)) < 4:return False
    if len(value) >= 15:return True
    return (any(c.isupper() for c in value) and any(c.islower() for c in value)
            and any(c.isdigit() for c in value)
            and any(not c.isalnum() and not c.isspace() for c in value))

def email_address(value):
    value = str(value).strip().lower()
    if len(value) > 254 or not re.fullmatch(r'[^\s@\x00-\x1f]+@[^\s@\x00-\x1f]+\.[^\s@\x00-\x1f]+', value):
        raise ValueError('Informe um e-mail válido.')
    return value

def token_hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

class Security:
    PUBLIC = {'index', 'static', 'cadastro_usu', 'cadastrar', 'login_usu', 'forgot_password', 'reset_password', 'healthz'}
    MUTATIONS = {'cadastrar_insumo', 'cadastrar_produto', 'editar_insumo', 'editar_produto', 'editar_perfil', 'remover_foto_perfil',
                 'deletar_insumo', 'deletar_insumo_home', 'deletar_produto', 'deletar_produto_home',
                 'inserir_insumos_produto', 'editar_insumos_produto', 'deletar_insumos_produto'}

    def __init__(self, app, db, bcrypt):
        self.app, self.db, self.bcrypt = app, db, bcrypt
        self.now = lambda: int(time.time())
        production = bool(os.environ.get('VERCEL')) or os.environ.get('APP_ENV') == 'production'
        if production:
            if os.environ.get('FLASK_DEBUG')=='1':raise RuntimeError('Debug não é permitido em produção.')
            key = os.environ.get('SECRET_KEY', '')
            base = urlparse(os.environ.get('APP_BASE_URL', ''))
            if len(key) < 32 or base.scheme != 'https' or not base.hostname or base.username or base.query:
                raise RuntimeError('Produção exige SECRET_KEY estável (32+ caracteres) e APP_BASE_URL HTTPS.')
            if not (os.environ.get('PGHOST') or os.environ.get('DATABASE_URL')):
                raise RuntimeError('Produção exige PostgreSQL; Firebird é somente compatibilidade local.')
            platform_hosts=[os.environ.get(k,'') for k in ('VERCEL_URL','VERCEL_BRANCH_URL','VERCEL_PROJECT_PRODUCTION_URL')]
            app.config['TRUSTED_HOSTS'] = [base.hostname] + [h.strip() for h in os.environ.get('APP_EXTRA_HOSTS','').split(',') if h.strip()] + [h for h in platform_hosts if h]
        app.config.update(SESSION_COOKIE_SECURE=production, SESSION_COOKIE_HTTPONLY=True,
                          SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_PATH='/',
                          SESSION_COOKIE_NAME='__Host-precocerto' if production else 'precocerto_session',
                          PERMANENT_SESSION_LIFETIME=timedelta(hours=8), SESSION_REFRESH_EACH_REQUEST=False,
                          MAX_FORM_MEMORY_SIZE=65536, MAX_FORM_PARTS=32,
                          SESSION_IDLE_SECONDS=1800, SESSION_ABSOLUTE_SECONDS=28800)
        self.signer = URLSafeTimedSerializer(app.secret_key, salt='precocerto-submission-v1')
        self._dummy = None
        app.before_request(self._dispatch)
        app.after_request(self.headers)
        app.register_error_handler(Exception, self.unhandled)
        app.jinja_env.globals.update(operation_token=self.operation_token)
        app.add_url_rule('/healthz', 'healthz', self.health)
        app.add_url_rule('/recuperar_acesso', 'forgot_password', self.forgot, methods=['GET','POST'])
        app.add_url_rule('/redefinir_senha', 'reset_password', self.reset, methods=['GET','POST'])

    def _dispatch(self):
        g.request_id = uuid.uuid4().hex
        return self.authenticate_request()

    def health(self):
        cursor=None
        try:
            cursor=self.db().cursor()
            cursor.execute('SELECT token_hash FROM sessoes LIMIT 0')
            cursor.execute('SELECT version FROM insumos LIMIT 0')
            self.db().rollback()
            return jsonify(status='ok')
        except Exception as exc:
            self.log_error('readiness_failed',exc)
            return jsonify(status='unavailable'),503
        finally:
            if cursor:cursor.close()

    def log_error(self, event, exc):
        details=exc.args[0] if exc.args and isinstance(exc.args[0],dict) else {}
        state=str(details.get('C','none'))
        if not re.fullmatch(r'[A-Za-z0-9]{4,5}',state):state='none'
        message=str(details.get('M','')).lower()
        category=next((label for term,label in (
            ('password authentication','database_auth'),('tenant or user not found','database_identity'),
            ('permission denied','database_permissions'),('scram','database_scram'),
            ('certificate','database_certificate')) if term in message),'unspecified')
        self.app.logger.error('event=%s request_id=%s endpoint=%s exception=%s sqlstate=%s category=%s',
                              event, getattr(g,'request_id','offline'), request.endpoint, type(exc).__name__,state,category)

    def unhandled(self, exc):
        if isinstance(exc, HTTPException):
            code = exc.code
            text = {400:'O formulário está incompleto ou expirou. Recarregue a página.',
                    403:'Você não tem permissão para esta operação.',404:'Registro não encontrado.',
                    409:'Os dados foram alterados. Recarregue a página antes de tentar novamente.',
                    429:'Muitas tentativas. Aguarde alguns minutos antes de tentar novamente.',
                    503:'Serviço temporariamente indisponível. Tente novamente em instantes.'}.get(code,'Não foi possível concluir esta solicitação.')
        else:
            self.log_error('unhandled',exc); code=500; text='Não foi possível concluir a solicitação. Tente novamente.'
        return render_template('erro.html',mensagem=text), code

    def headers(self, response):
        response.headers['X-Request-ID'] = getattr(g,'request_id','offline')
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        # Existing chart bars use inline style attributes. Scripts remain self-hosted.
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        if self.app.config['SESSION_COOKIE_SECURE']:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        if request.endpoint != 'static' or request.path.startswith('/static/uploads/'):
            response.headers['Cache-Control'] = 'private, no-store'
        if response.status_code == 429: response.headers['Retry-After']='300'
        return response

    def scope(self, **values):
        connection=self.db()
        if hasattr(connection,'set_context'): connection.set_context(**values)
        return connection

    def authenticate_request(self):
        private_file = request.endpoint == 'static' and request.view_args.get('filename','').startswith('uploads/')
        if request.endpoint is None or (request.endpoint in self.PUBLIC and not private_file): return
        sid=session.get('sid','')
        if not isinstance(sid,str) or len(sid) != 43:
            session.clear()
            if private_file: abort(404)
            return redirect(url_for('login_usu'))
        connection=self.scope(session_hash=token_hash(sid))
        cursor=connection.cursor()
        try:
            cursor.execute('SELECT id_usuario, issued_at, expires_at, last_seen FROM sessoes WHERE token_hash = ?', (token_hash(sid),))
            row=cursor.fetchone(); now=self.now()
            if not row or now >= row[2] or now-row[3] >= self.app.config['SESSION_IDLE_SECONDS']:
                session.clear(); connection.rollback()
                if private_file: abort(404)
                return redirect(url_for('login_usu'))
            self.scope(account_id=int(row[0]))
            cursor.execute('SELECT id_usuario, nome FROM usuario WHERE id_usuario = ?', (row[0],))
            user=cursor.fetchone()
            if not user:
                session.clear(); connection.rollback(); return redirect(url_for('login_usu'))
            session['id_usuario'],session['usuario_nome']=int(user[0]),user[1]
            g.account_id=int(user[0])
            if now-row[3] >= 60:
                cursor.execute('UPDATE sessoes SET last_seen = ? WHERE token_hash = ?', (now,token_hash(sid)))
            connection.commit()
        finally: cursor.close()

    def hash_password(self, value):
        return generate_password_hash(value,method=PASSWORD_METHOD)

    def verify_password(self, stored, value):
        if not isinstance(value,str) or len(value)>128 or len(value.encode('utf-8'))>512:return False
        try:
            if stored.startswith(('$2a$','$2b$','$2y$')):
                return len(value.encode('utf-8')) <= 72 and self.bcrypt.check_password_hash(stored,value)
            return check_password_hash(stored,value)
        except (ValueError,TypeError): return False

    def client_ip(self):
        # Vercel overwrites this header. Never trust arbitrary X-Forwarded-For.
        value = request.headers.get('x-vercel-forwarded-for','') if os.environ.get('VERCEL') else request.remote_addr
        try:return str(ipaddress.ip_address((value or '').split(',')[0].strip()))
        except ValueError:return 'unknown'

    def limit(self, purpose, value, limit, window):
        bucket=hmac.new(self.app.secret_key.encode('utf-8'),(purpose+'\0'+value).encode('utf-8'),hashlib.sha256).hexdigest()
        now=self.now(); cursor=self.db().cursor()
        try:
            cursor.execute('''INSERT INTO security_limits (bucket_hash, window_start, attempts) VALUES (?, ?, 1)
                ON CONFLICT (bucket_hash) DO UPDATE SET
                  attempts = CASE WHEN security_limits.window_start <= ? THEN 1 ELSE security_limits.attempts + 1 END,
                  window_start = CASE WHEN security_limits.window_start <= ? THEN ? ELSE security_limits.window_start END
                RETURNING attempts''',(bucket,now,now-window,now-window,now))
            attempts=cursor.fetchone()[0]; self.db().commit()
            return attempts <= limit
        finally:cursor.close()

    def issue_session(self, cursor, user_id, name):
        sid=secrets.token_urlsafe(32); now=self.now()
        self.scope(account_id=user_id,session_hash=token_hash(sid))
        cursor.execute('INSERT INTO sessoes (token_hash,id_usuario,issued_at,expires_at,last_seen) VALUES (?,?,?,?,?)',
                       (token_hash(sid),user_id,now,now+self.app.config['SESSION_ABSOLUTE_SECONDS'],now))
        session.clear();session.permanent=True
        session.update(sid=sid,id_usuario=user_id,usuario_nome=name,_csrf=secrets.token_urlsafe(32))

    def login(self):
        if request.method=='GET':return render_template('login.html')
        email=request.form.get('email','').strip().lower(); password=request.form.get('senha','')
        if not self.limit('login-ip',self.client_ip(),20,300):abort(429)
        permitted=self.limit('login-account',email[:254],8,600)
        if not permitted:
            flash('E-mail ou senha inválidos. Se necessário, aguarde ou recupere o acesso.','erro')
            return redirect(url_for('login_usu'))
        self.scope(auth_email=email)
        cursor=self.db().cursor()
        try:
            sql='SELECT id_usuario,nome,senha FROM usuario WHERE LOWER(email) = ?'
            cursor.execute(sql,(email,));user=cursor.fetchone()
            if user:
                # Bootstrap ownership from the server's e-mail lookup before
                # SELECT FOR UPDATE: PostgreSQL also applies UPDATE RLS to locks.
                self.scope(account_id=int(user[0]))
                locked_sql=sql+(' FOR UPDATE' if getattr(self.db(),'dialect','postgres')=='postgres' else '')
                cursor.execute(locked_sql,(email,));user=cursor.fetchone()
            if self._dummy is None:self._dummy=self.hash_password(secrets.token_urlsafe(32))
            valid=self.verify_password(user[2] if user else self._dummy,password)
            if not user or not valid:
                self.db().rollback();flash('E-mail ou senha inválidos.','erro');return redirect(url_for('login_usu'))
            self.scope(account_id=int(user[0]))
            if not user[2].startswith(PASSWORD_METHOD+'$'):
                cursor.execute('UPDATE usuario SET senha = ?, tentativas = 0 WHERE id_usuario = ?', (self.hash_password(password),user[0]))
            self.issue_session(cursor,int(user[0]),user[1]);self.db().commit()
            flash('Conta logada');return redirect(url_for('home'))
        finally:cursor.close()

    def register(self):
        if not self.limit('register-ip',self.client_ip(),10,3600):abort(429)
        try:
            name=request.form.get('nome','').strip();email=email_address(request.form.get('email',''))
            if not name or len(name)>254:raise ValueError('Informe um nome de até 254 caracteres.')
            password=request.form.get('senha','')
            if not password_ok(password):raise WeakPassword(PASSWORD_HINT)
            from custos import decimal_value
            labor=decimal_value(request.form.get('mao-de-obra',''))
            if labor<0:raise ValueError('Mão de obra inválida.')
        except WeakPassword as exc:
            flash(str(exc),'senha_fraca');return redirect(url_for('cadastro_usu'))
        except ValueError as exc:
            flash(str(exc),'erro');return redirect(url_for('cadastro_usu'))
        self.scope(auth_email=email);cursor=self.db().cursor()
        try:
            hashed=self.hash_password(password)
            cursor.execute('SELECT 1 FROM usuario WHERE LOWER(email) = ?', (email,))
            if cursor.fetchone():
                self.db().rollback();flash('Cadastro recebido. Entre com seus dados ou recupere o acesso se já possui uma conta.');return redirect(url_for('login_usu'))
            cursor.execute('INSERT INTO usuario (nome,email,senha,mao_obra,tentativas) VALUES (?,?,?,?,0) RETURNING id_usuario',
                           (name,email,hashed,labor))
            user_id=cursor.fetchone()[0];self.scope(account_id=user_id)
            self.db().commit();flash('Cadastro recebido. Entre com seus dados ou recupere o acesso se já possui uma conta.');return redirect(url_for('login_usu'))
        finally:cursor.close()

    def logout(self):
        if request.method=='GET':return render_template('logout.html')
        sid=session.get('sid','');cursor=self.db().cursor()
        try:
            cursor.execute('DELETE FROM sessoes WHERE token_hash = ? AND id_usuario = ?', (token_hash(sid),session['id_usuario']))
            self.db().commit();session.clear();flash('Logout com sucesso')
            return redirect(url_for('login_usu'))
        finally:cursor.close()

    def operation_token(self):
        return self.signer.dumps({'user':session.get('id_usuario'), 'nonce':secrets.token_urlsafe(24)})

    def begin_mutation(self):
        if request.endpoint not in self.MUTATIONS or request.method!='POST':return
        try:
            key=request.form.get('_operation','')
            payload=self.signer.loads(key,max_age=3600)
            if payload.get('user')!=session.get('id_usuario'):abort(400)
        except (BadSignature,SignatureExpired):abort(400)
        connection=self.db();cursor=connection.cursor()
        try:
            # One lock order per account, shared by every instance of the server.
            sql='SELECT id_usuario FROM usuario WHERE id_usuario = ?'
            if getattr(connection,'dialect','postgres')=='postgres':sql+=' FOR UPDATE'
            cursor.execute(sql,(session['id_usuario'],))
            if not cursor.fetchone():abort(403)
            # A credential change may have revoked this session while we waited
            # for the account lock. Recheck inside the mutation transaction.
            cursor.execute('SELECT 1 FROM sessoes WHERE token_hash = ? AND id_usuario = ? AND expires_at > ?',
                           (token_hash(session.get('sid','')),session['id_usuario'],self.now()))
            if not cursor.fetchone():
                connection.rollback();session.clear();abort(403)
            fields=sorted((k,request.form.getlist(k)) for k in request.form if k not in ('_csrf','_operation'))
            files=[]
            for name,file in request.files.items():
                digest=hashlib.sha256(file.read()).hexdigest();file.seek(0);files.append((name,digest))
            fingerprint=token_hash(json.dumps([request.endpoint,dict(request.view_args or {}),fields,files],sort_keys=True))
            cursor.execute('SELECT fingerprint FROM operacoes WHERE key_hash = ? AND id_usuario = ?', (token_hash(key),session['id_usuario']))
            previous=cursor.fetchone()
            if previous:
                connection.rollback()
                if previous[0]!=fingerprint:abort(409)
                flash('Esta operação já foi processada. Confira os dados atualizados.')
                return redirect(url_for('home'))
            cursor.execute('INSERT INTO operacoes (key_hash,id_usuario,fingerprint,created_at) VALUES (?,?,?,?)',
                           (token_hash(key),session['id_usuario'],fingerprint,self.now()))
        finally:cursor.close()

    def forgot(self):
        from recovery import recovery_enabled
        enabled=recovery_enabled(self.app)
        if request.method=='GET':return render_template('recuperar_acesso.html',enabled=enabled)
        if not enabled:return render_template('recuperar_acesso.html',enabled=False),503
        try:email=email_address(request.form.get('email',''))
        except ValueError:email='invalid@example.invalid'
        if not self.limit('recovery-ip',self.client_ip(),10,900):abort(429)
        allowed=self.limit('recovery-account',email,3,900)
        if allowed:
            # Queue the same work for existing and unknown accounts. No account lookup here.
            cursor=self.db().cursor()
            try:
                cursor.execute('INSERT INTO recovery_jobs (email,created_at,attempts,locked_until) VALUES (?,?,0,0)',(email,self.now()))
                self.db().commit()
            finally:cursor.close()
        flash('Se houver uma conta com esse e-mail, as instruções de recuperação serão enviadas.')
        return redirect(url_for('login_usu'))

    def reset(self):
        if request.method=='GET':return render_template('redefinir_senha.html')
        if not self.limit('reset-ip',self.client_ip(),10,900):abort(429)
        password=request.form.get('senha','');token=request.form.get('token','')
        if not password_ok(password):
            flash(PASSWORD_HINT,'senha_fraca')
            return render_template('redefinir_senha.html',reset_token=token),422
        if len(token)!=43:
            flash('Confira o link de recuperação recebido.','erro');return redirect(url_for('reset_password'))
        hashed=token_hash(token);self.scope(reset_hash=hashed);cursor=self.db().cursor()
        try:
            cursor.execute('SELECT id_usuario FROM password_resets WHERE token_hash = ? AND expires_at > ?', (hashed,self.now()))
            row=cursor.fetchone()
            if not row:abort(400)
            user_id=int(row[0]);self.scope(account_id=user_id)
            sql='SELECT id_usuario FROM usuario WHERE id_usuario = ?'
            if getattr(self.db(),'dialect','postgres')=='postgres':sql+=' FOR UPDATE'
            cursor.execute(sql,(user_id,))
            cursor.execute('DELETE FROM password_resets WHERE token_hash = ? AND expires_at > ? RETURNING id_usuario',(hashed,self.now()))
            if not cursor.fetchone():abort(400)
            cursor.execute('UPDATE usuario SET senha = ?, tentativas = 0 WHERE id_usuario = ?', (self.hash_password(password),user_id))
            cursor.execute('DELETE FROM password_resets WHERE id_usuario = ?', (user_id,))
            cursor.execute('DELETE FROM sessoes WHERE id_usuario = ?', (user_id,))
            self.db().commit();session.clear();flash('Senha atualizada. Entre novamente.');return redirect(url_for('login_usu'))
        finally:cursor.close()
