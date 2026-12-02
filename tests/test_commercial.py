import os
import re
import zlib
import tempfile
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from decimal import Decimal
from werkzeug.local import LocalProxy
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main
from security import token_hash
from recovery import deliver_one
from support import Connection,initialize,factory

PASSWORD='frase de teste segura 123'
class CommercialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite'
        initialize(self.path)
        self.patches=[patch.dict(os.environ,{'PGHOST':'isolated-test'}),patch('main.con',LocalProxy(factory(self.path)))]
        for p in self.patches:p.start()
        main.app.config.update(TESTING=True,RECOVERY_TRANSPORT=None,APP_BASE_URL='https://example.invalid')
        self.a=main.app.test_client();self.b=main.app.test_client()
        self.register(self.a,'a@example.invalid');self.register(self.b,'b@example.invalid')
        self.login(self.a,'a@example.invalid');self.login(self.b,'b@example.invalid')
    def tearDown(self):
        main.app.config['RECOVERY_TRANSPORT']=None
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def sql(self,sql,args=()):
        con=Connection(self.path)
        try:
            cur=con.cursor();cur.execute(sql,args);rows=cur.fetchall();con.commit();return rows
        finally:con.close()
    def csrf(self,client):
        with client.session_transaction() as s:return s.get('_csrf')
    def register(self,client,email):
        client.get('/cadastro_usu')
        return client.post('/cadastrar',data={'_csrf':self.csrf(client),'nome':'Conta sintética','email':email,'senha':PASSWORD,'mao-de-obra':'20'})
    def login(self,client,email,password=PASSWORD):
        client.get('/login_usu')
        return client.post('/login_usu',data={'_csrf':self.csrf(client),'email':email,'senha':password})
    def data(self,client,**fields):
        with client.session_transaction() as s:
            with main.app.test_request_context('/'):
                main.session.update(dict(s));operation=main.security.operation_token()
        return dict(_csrf=self.csrf(client),_operation=operation,**fields)
    def ingredient(self,client=None,**fields):
        client=client or self.a
        data=dict(nome='farinha sintética',unidade='1',custo_unitario='10',estoque='2');data.update(fields)
        response=client.post('/cadastrar_insumo',data=self.data(client,**data))
        self.assertEqual(response.status_code,302)
        return self.sql('SELECT max(id_insumos) FROM insumos')[0][0]
    def product(self,client=None,**fields):
        client=client or self.a
        data=dict(nome='bolo sintético',lucro='40',preco='40');data.update(fields)
        response=client.post('/cadastrar_produto',data=self.data(client,**data));self.assertEqual(response.status_code,302)
        return self.sql('SELECT max(id_produto) FROM produtos')[0][0]
    def recipe(self,i,p,client=None,quantity='500',unit='2',data=None):
        client=client or self.a
        return client.post(f'/inserir_insumos_produto/{i}',data=data or self.data(client,id_produto=str(p),quantidade=quantity,unidade_uso=unit))
    def test_complete_flow_decimal_and_pdfs(self):
        self.assertEqual(self.a.get('/healthz').status_code,200)
        self.assertEqual(self.a.get('/home').status_code,200)
        i=self.ingredient();p=self.product();self.recipe(i,p)
        cost,suggestion,profit=self.sql('SELECT custo_total,sugestao,lucro_unidade FROM produtos WHERE id_produto=?',(p,))[0]
        self.assertEqual((cost,suggestion,profit),(25,35,60))
        self.assertEqual(self.sql('SELECT estoque FROM insumos')[0][0],1.5)
        for route in ('/home','/lista_insumos',f'/lista_insumos_produto/{p}','/lista_produtos'):
            self.assertEqual(self.a.get(route).status_code,200,route)
        for route in ('/relatorios/insumos','/relatorios/valor','/relatorios/margem-lucro'):
            r=self.a.get(route);self.assertEqual(r.status_code,200);self.assertTrue(r.data.startswith(b'%PDF-'))
            self.assertEqual(r.headers['Cache-Control'],'private, no-store')
    def test_get_recipe_never_writes(self):
        p=self.product();before=self.sql('SELECT * FROM produtos')
        self.assertEqual(self.a.get('/adicionando_insumo_produto').status_code,200)
        self.assertEqual(before,self.sql('SELECT * FROM produtos'))
    def test_fractional_grams_and_deletion_return_stock(self):
        i=self.ingredient();p=self.product();self.recipe(i,p,quantity='0.125')
        self.assertEqual(self.sql('SELECT quantidade FROM insumos_utilizado')[0][0],.125)
        r=self.a.post(f'/editar_insumos_produto/{p}/{i}',data=self.data(self.a,quantidade='.375',unidade='2',_version='0'))
        self.assertEqual(r.status_code,302)
        self.assertEqual(self.sql('SELECT quantidade FROM insumos_utilizado')[0][0],.375)
        self.a.post(f'/deletar_produto/{p}',data=self.data(self.a))
        self.assertEqual(self.sql('SELECT estoque FROM insumos')[0][0],2)
    def test_insufficient_stock_rolls_back_entire_operation(self):
        i=self.ingredient();p=self.product();before=self.sql('SELECT * FROM insumos')
        self.recipe(i,p,quantity='999999999')
        self.assertEqual(before,self.sql('SELECT * FROM insumos'))
        self.assertEqual(self.sql('SELECT count(*) FROM insumos_utilizado')[0][0],0)
    def test_unit_items_are_integer(self):
        i=self.ingredient(unidade='5',estoque='10');p=self.product()
        self.recipe(i,p,quantity='1.5',unit='5')
        self.assertEqual(self.sql('SELECT count(*) FROM insumos_utilizado')[0][0],0)
        self.recipe(i,p,quantity='2',unit='5')
        self.assertEqual(self.sql('SELECT estoque FROM insumos')[0][0],8)
    def test_repeated_submission_once_and_conflicting_replay(self):
        i=self.ingredient();p=self.product();data=self.data(self.a,id_produto=str(p),quantidade='500',unidade_uso='2')
        self.recipe(i,p,data=data);self.recipe(i,p,data=data)
        self.assertEqual(self.sql('SELECT estoque FROM insumos')[0][0],1.5)
        data['quantidade']='600'
        self.assertEqual(self.recipe(i,p,data=data).status_code,409)
    def test_stale_stock_form_cannot_overwrite_recipe_deduction(self):
        i=self.ingredient();p=self.product();self.recipe(i,p)
        r=self.a.post(f'/editar_insumo/{i}',data=self.data(self.a,nome='farinha',unidade='1',custo_unitario='10',estoque='2',_version='0'))
        self.assertEqual(r.status_code,409)
        self.assertEqual(self.sql('SELECT estoque FROM insumos')[0][0],1.5)
    def test_account_isolation_every_surface(self):
        i=self.ingredient();p=self.product();self.recipe(i,p)
        for route in (f'/editar_insumo/{i}',f'/editar_produto/{p}',f'/editar_insumos_produto/{p}/{i}'):
            self.assertEqual(self.b.get(route).status_code,404,route)
        for route in (f'/lista_insumos_produto/{p}',f'/historico_insumo/{i}'):
            r=self.b.get(route);self.assertNotIn('farinha sintética',r.get_data(as_text=True))
        before=self.sql('SELECT * FROM insumos')
        for route,fields in ((f'/deletar_insumo/{i}',{}),(f'/deletar_produto/{p}',{}),(f'/deletar_insumos_produto/{i}/{p}',{}),(f'/editar_insumo/{i}',dict(nome='intruso',unidade='1',custo_unitario='2',estoque='100',_version='1'))):
            self.assertEqual(self.b.post(route,data=self.data(self.b,**fields)).status_code,404,route)
        p_b=self.product(self.b,nome='outra conta')
        self.assertEqual(self.recipe(i,p_b,self.b).status_code,404)
        self.assertEqual(before,self.sql('SELECT * FROM insumos'))
        for route in ('/home','/lista_insumos','/lista_produtos','/pesquisa_insumos','/minha_conta/exportar'):
            self.assertNotIn('farinha sintética',self.b.get(route).get_data(as_text=True))
        for route in ('/relatorios/insumos','/relatorios/valor','/relatorios/margem-lucro'):
            def content(raw):
                parts=[]
                for block in re.findall(rb'stream\r?\n(.*?)\r?\nendstream',raw,re.S):
                    try:parts.append(zlib.decompress(block))
                    except zlib.error:parts.append(block)
                return b'\n'.join(parts).lower()
            sentinel=b'farinha' if route.endswith('/insumos') else b'bolo'
            self.assertIn(sentinel,content(self.a.get(route).data))
            self.assertNotIn(sentinel,content(self.b.get(route).data))
    def test_private_upload_owner_only_and_delete(self):
        buf=BytesIO();Image.new('RGB',(8,8),'teal').save(buf,'PNG');buf.seek(0)
        p=self.product(foto_produto=(buf,'fake-safe.png'))
        route=f'/static/uploads/produto{p}.jpg'
        self.assertEqual(self.a.get(route).status_code,200)
        self.assertEqual(self.b.get(route).status_code,404)
        self.assertEqual(main.app.test_client().get(route).status_code,404)
        self.a.post(f'/deletar_produto/{p}',data=self.data(self.a))
        self.assertEqual(self.sql('SELECT count(*) FROM arquivos')[0][0],0)
    def test_failed_photo_rolls_back_profile_and_cost(self):
        old=self.sql('SELECT nome,mao_obra FROM usuario WHERE id_usuario=1')
        buf=BytesIO();Image.new('RGB',(8,8)).save(buf,'PNG');buf.seek(0)
        with patch('main.salvar_foto',side_effect=RuntimeError('synthetic private payload')):
            r=self.a.post('/editar_perfil/1',data=self.data(self.a,nome='mudou',email='a@example.invalid',senha='',mao_obra='80',foto_perfil=(buf,'x.png')))
        self.assertEqual(r.status_code,500);self.assertNotIn(b'synthetic private payload',r.data)
        self.assertEqual(old,self.sql('SELECT nome,mao_obra FROM usuario WHERE id_usuario=1'))

    def test_remove_profile_photo_restores_blue_avatar_and_preserves_other_account(self):
        buf=BytesIO();Image.new('RGB',(8,8),'teal').save(buf,'PNG');buf.seek(0)
        self.a.post('/editar_perfil/1',data=self.data(self.a,nome='Conta sintética',email='a@example.invalid',senha='',mao_obra='20',foto_perfil=(buf,'profile.png')))
        self.sql('INSERT INTO arquivos VALUES (?,?,?)',('uploads/perfil2.jpg',2,b'other-account-image'))
        account_before=self.sql('SELECT * FROM usuario WHERE id_usuario=1')
        self.assertIn(b'Remover foto',self.a.get('/perfil').data)
        self.assertIn(b'Remover foto',self.a.get('/editar_perfil/1').data)
        self.assertEqual(self.a.post('/remover_foto_perfil',data={}).status_code,400)
        self.assertEqual(self.sql('SELECT count(*) FROM arquivos')[0][0],2)
        submitted=self.data(self.a,id_usuario='2',caminho='uploads/perfil2.jpg')
        response=self.a.post('/remover_foto_perfil',data=submitted,follow_redirects=True)
        self.assertEqual(response.status_code,200)
        self.assertIn(b'img/icone_perfil_aqua.png',response.data)
        self.assertNotIn(b'Remover foto',response.data)
        self.assertEqual(self.sql('SELECT caminho,dados FROM arquivos'),[('uploads/perfil2.jpg',b'other-account-image')])
        self.assertEqual(account_before,self.sql('SELECT * FROM usuario WHERE id_usuario=1'))
        self.assertEqual(self.a.get('/static/uploads/perfil1.jpg').status_code,404)
        self.a.post('/remover_foto_perfil',data=submitted)
        self.assertEqual(self.sql('SELECT count(*) FROM arquivos')[0][0],1)
    def test_logout_revokes_copied_cookie(self):
        copied=self.a.get_cookie(main.app.config['SESSION_COOKIE_NAME']).value
        self.assertEqual(self.a.get('/logout').status_code,200)
        self.assertEqual(self.a.get('/home').status_code,200)
        self.a.post('/logout',data={'_csrf':self.csrf(self.a)})
        replay=main.app.test_client();replay.set_cookie(main.app.config['SESSION_COOKIE_NAME'],copied)
        self.assertEqual(replay.get('/home').status_code,302)
    def test_expired_session_and_tampered_identity(self):
        with self.a.session_transaction() as s:s['id_usuario']=2
        self.a.get('/home')
        with self.a.session_transaction() as s:self.assertEqual(s['id_usuario'],1)
        self.sql('UPDATE sessoes SET last_seen=last_seen-1801 WHERE id_usuario=1')
        self.assertEqual(self.a.get('/home').status_code,302)
        self.assertEqual(self.b.get('/home').status_code,200)
    def test_password_change_requires_reauthentication_and_revokes_all(self):
        second=main.app.test_client();self.login(second,'a@example.invalid')
        fields=dict(nome='Conta',email='a@example.invalid',senha='nova frase bem segura 456',mao_obra='20')
        self.a.post('/editar_perfil/1',data=self.data(self.a,**fields))
        self.assertTrue(main.security.verify_password(self.sql('SELECT senha FROM usuario WHERE id_usuario=1')[0][0],PASSWORD))
        self.a.post('/editar_perfil/1',data=self.data(self.a,current_password=PASSWORD,**fields))
        self.assertEqual(self.sql('SELECT count(*) FROM sessoes WHERE id_usuario=1')[0][0],0)
        self.assertEqual(second.get('/home').status_code,302)
    def test_csrf_bad_operation_numeric_and_upload_rejected(self):
        self.assertEqual(self.a.post('/cadastrar_insumo',data={}).status_code,400)
        fields=dict(nome='x',unidade='1',custo_unitario='10',estoque='2')
        self.assertEqual(self.a.post('/cadastrar_insumo',data=dict(_csrf=self.csrf(self.a),**fields)).status_code,400)
        for value in ('NaN','Infinity','-1','1e999','10.999'):
            self.a.post('/cadastrar_insumo',data=self.data(self.a,**dict(fields,custo_unitario=value)))
        self.assertEqual(self.sql('SELECT count(*) FROM insumos')[0][0],0)
        self.a.post('/cadastrar_produto',data=self.data(self.a,nome='x',lucro='40',preco='40',foto_produto=(BytesIO(b'<script>x</script>'),'safe.jpg')))
        self.assertEqual(self.sql('SELECT count(*) FROM produtos')[0][0],0)
    def test_temporary_distributed_rate_limit_not_permanent_lockout(self):
        c=main.app.test_client()
        self.sql('UPDATE usuario SET tentativas=99 WHERE id_usuario=1')
        self.login(c,'a@example.invalid');self.assertEqual(c.get('/home').status_code,200)
        self.sql('DELETE FROM security_limits')
        for n in range(9):self.login(c,'unknown@example.invalid','wrong')
        self.assertGreater(self.sql('SELECT max(attempts) FROM security_limits')[0][0],8)
        self.sql('UPDATE security_limits SET window_start=window_start-1000')
        self.login(c,'a@example.invalid');self.assertEqual(c.get('/home').status_code,200)
    def test_recovery_disabled_without_delivery_configuration(self):
        c=main.app.test_client();r=c.get('/recuperar_acesso')
        self.assertIn('ainda não está disponível',r.get_data(as_text=True))
        c.get('/login_usu') # Disabled recovery intentionally has no submit form/token.
        self.assertEqual(c.post('/recuperar_acesso',data={'_csrf':self.csrf(c),'email':'a@example.invalid'}).status_code,503)
    def test_async_recovery_single_use_expiry_and_session_revocation(self):
        links=[];main.app.config['RECOVERY_TRANSPORT']=lambda email,link:links.append(link)
        c=main.app.test_client();c.get('/recuperar_acesso')
        for email in ('a@example.invalid','unknown@example.invalid'):
            r=c.post('/recuperar_acesso',data={'_csrf':self.csrf(c),'email':email});self.assertEqual(r.status_code,302)
        with main.app.test_request_context('/'):
            self.assertTrue(deliver_one(main.security,main.app.config['RECOVERY_TRANSPORT']))
            self.assertTrue(deliver_one(main.security,main.app.config['RECOVERY_TRANSPORT']))
        self.assertEqual(len(links),1)
        token=links[0].split('#token=')[1]
        self.assertNotIn(token,str(self.sql('SELECT * FROM password_resets')))
        c.get('/redefinir_senha')
        data={'_csrf':self.csrf(c),'senha':'senha redefinida segura 789','token':token}
        self.assertEqual(c.post('/redefinir_senha',data=data).status_code,302)
        self.assertEqual(self.a.get('/home').status_code,302)
        c.get('/redefinir_senha');data['_csrf']=self.csrf(c)
        self.assertEqual(c.post('/redefinir_senha',data=data).status_code,400)
        self.sql('INSERT INTO password_resets VALUES (?,?,?)',(token_hash('z'*43),2,0))
        data['token']='z'*43
        self.assertEqual(c.post('/redefinir_senha',data=data).status_code,400)
    def test_security_headers_password_storage_export(self):
        r=self.a.get('/home')
        for header in ('X-Request-ID','Content-Security-Policy','X-Content-Type-Options','Referrer-Policy'):self.assertIn(header,r.headers)
        hashes=self.sql('SELECT senha FROM usuario')
        self.assertTrue(all(row[0].startswith('pbkdf2:sha256:1000000$') for row in hashes))
        self.assertNotEqual(hashes[0][0],hashes[1][0])
        r=self.a.get('/minha_conta/exportar');self.assertEqual(r.status_code,200)
        self.assertNotIn(b'pbkdf2',r.data);self.assertNotIn(b'b@example.invalid',r.data)

    def test_short_strong_password_accepted_and_weak_password_popup(self):
        self.assertTrue(main.senha_forte('Abcdefg1!'))
        for weak in ('','123456789','abcdefghi','a'*25):
            self.assertFalse(main.senha_forte(weak))
        c=main.app.test_client();c.get('/cadastro_usu')
        fields={'_csrf':self.csrf(c),'nome':'Conta sintética','email':'short@example.invalid','senha':'123456789','mao-de-obra':'0'}
        response=c.post('/cadastrar',data=fields,follow_redirects=True)
        self.assertIn(b'data-password-warning',response.data)
        self.assertIn(b'password-warning-title',response.data)
        self.assertEqual(self.sql('SELECT count(*) FROM usuario WHERE email=?',('short@example.invalid',))[0][0],0)
        fields['_csrf']=self.csrf(c);fields['senha']='Abcdefg1!'
        self.assertEqual(c.post('/cadastrar',data=fields).status_code,302)
        self.assertEqual(self.sql('SELECT count(*) FROM usuario WHERE email=?',('short@example.invalid',))[0][0],1)
        self.login(c,'short@example.invalid','Abcdefg1!')
        self.assertEqual(c.get('/home').status_code,200)

    def test_weak_password_profile_and_reset_popup_keep_credentials(self):
        before=self.sql('SELECT senha FROM usuario WHERE id_usuario=1')
        response=self.a.post('/editar_perfil/1',data=self.data(self.a,nome='Conta sintética',email='a@example.invalid',current_password=PASSWORD,senha='123456789',mao_obra='20'),follow_redirects=True)
        self.assertIn(b'data-password-warning',response.data)
        self.assertEqual(before,self.sql('SELECT senha FROM usuario WHERE id_usuario=1'))
        c=main.app.test_client();c.get('/redefinir_senha');token='z'*43
        self.sql('INSERT INTO password_resets VALUES (?,?,?)',(token_hash(token),1,main.security.now()+900))
        response=c.post('/redefinir_senha',data={'_csrf':self.csrf(c),'token':token,'senha':'123456789'})
        self.assertEqual(response.status_code,422)
        self.assertIn(b'data-password-warning',response.data)
        self.assertIn(('value="'+token+'"').encode(),response.data)
        self.assertEqual(self.sql('SELECT count(*) FROM password_resets')[0][0],1)

if __name__=='__main__':unittest.main()
