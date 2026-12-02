import unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime
from html.parser import HTMLParser
from io import BytesIO
from decimal import Decimal
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
from flask import render_template


def contexto(page):
    dados = dict(usuario=(1, 'Pessoa de teste', 'teste@example.invalid', '', 20),
                 nome='Pessoa de teste', email='teste@example.invalid', mao_obra=20,
                 imagem='img/icone_perfil.png', total=40, total_insumo=2, total_produto=1,
                 insumo=(1, 'Farinha de trigo', 1, 10, 4),
                 produto=(1, 'Bolo de chocolate', 40, 24.8, 34.72, 40, 61.29),
                 insumos=[(1, 'Farinha de trigo', 'Quilograma', 10, 4, 1)],
                 produtos=[(1, 'Bolo de chocolate', 40, 24.8, 34.72, 40, 61.29)],
                 historico=[('Farinha de trigo', 9, 10, datetime(2026, 12, 1, 12))])
    if page == 'adicionar_insumo_produto':
        dados['produtos'] = ('Bolo de chocolate', 40, 40, 34.72, 61.29, 24.8)
    if page == 'lista_insumos_produto':
        dados['insumos'] = [(1, 'Farinha de trigo', 'Grama', 2.5, 4, 250, 1, 2)]
    if page == 'editar_insumos_produto':
        dados['insumo'] = (1, 'Farinha de trigo', 250, 2, 1, 4)
    return dados


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ('href', 'src'):
            value = attrs.get(key, '')
            if value.startswith('/static/'):
                self.paths.append(value.split('?', 1)[0])


class Cursor:
    def __init__(self, respostas):
        self.respostas = iter(respostas)
        self.closed = False
        self.sql = []
    def execute(self, sql, args=()):
        assert not self.closed, 'Cursor usado depois de fechado'
        self.sql.append(sql)
    def fetchone(self): return next(self.respostas)
    def fetchall(self): return next(self.respostas)
    def close(self): self.closed = True


class Connection:
    def __init__(self, respostas): self.cur = Cursor(respostas)
    def cursor(self): return self.cur
    def commit(self): pass
    def rollback(self): pass


class AppTests(unittest.TestCase):
    def setUp(self):
        main.app.config.update(TESTING=True, SECRET_KEY='apenas-testes')
        self.client = main.app.test_client()
        # Unit tests mock storage, not authentication hooks. End-to-end persistence
        # and authorization without this storage mock live in test_commercial.py.
        class AuthStorage:
            dialect='sqlite'
            def cursor(self):return self
            def execute(self,sql,args=()):self.sql=sql
            def fetchone(self):
                if 'issued_at' in self.sql:return (1,int(time.time()),int(time.time())+28800,int(time.time()))
                if 'id_usuario, nome' in self.sql:return (1,'Pessoa de teste')
                if 'fingerprint' in self.sql:return None
                return (1,)
            def commit(self):pass
            def rollback(self):pass
            def close(self):pass
        self.auth_patch=patch.object(main.security,'db',return_value=AuthStorage())
        self.auth_patch.start();self.addCleanup(self.auth_patch.stop)
    def entrar(self):
        with self.client.session_transaction() as session:
            session.update(id_usuario=1, usuario_nome='Pessoa de teste', id_produto=1, _csrf='teste',sid='x'*43)
        # Every unit form uses a genuinely signed submission token.
        self.operation=main.security.signer.dumps({'user':1,'nonce':'synthetic-unit'})
        original_post=self.client.post
        def post(*args,**kwargs):
            if isinstance(kwargs.get('data'),dict):kwargs['data'].setdefault('_operation',self.operation)
            return original_post(*args,**kwargs)
        self.client.post=post
    def test_paginas_publicas_sem_banco(self):
        with patch('main.fdb.connect', side_effect=AssertionError('Banco não deveria abrir')):
            for path in ('/', '/login_usu', '/cadastro_usu'):
                self.assertEqual(self.client.get(path).status_code, 200)
    def test_paginas_privadas_exigem_login(self):
        for rule in main.app.url_map.iter_rules():
            if rule.endpoint in main.security.PUBLIC:
                continue
            path = str(rule).replace('<int:id>', '1').replace('<int:id_produto>', '1').replace('<int:id_insumos>', '1')
            response = self.client.get(path) if 'GET' in rule.methods else self.client.post(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn('/login_usu', response.location)
    def test_templates_e_assets(self):
        for path in (Path(main.app.template_folder) if Path(main.app.template_folder).is_absolute() else Path(main.app.root_path) / main.app.template_folder).glob('*.html'):
            if path.stem in ('erro', 'base') or path.stem.startswith('_'): continue
            with self.subTest(page=path.stem), main.app.test_request_context('/'):
                main.session.update(id_usuario=1, usuario_nome='Pessoa de teste')
                html = render_template(path.name, **contexto(path.stem))
                self.assertIn('rel="icon"', html)
                self.assertIn('conteudo-principal', html)
                parser = Assets(); parser.feed(html)
                for asset in parser.paths:
                    self.assertTrue((Path(main.app.static_folder) / asset.removeprefix('/static/')).is_file(), (path.name, asset))
    def test_dashboard_nao_reutiliza_cursor_fechado(self):
        self.entrar()
        db = Connection([[], [], [], [], []])
        with patch('main.con', db):
            self.assertEqual(self.client.get('/home').status_code, 200)
        self.assertTrue(db.cur.closed)
    def test_receita_sem_custos_nao_divide_por_zero(self):
        self.entrar()
        db = Connection([('Bolo de teste', 0, 10, 0, 0, 0)])
        with patch('main.con', db):
            self.assertEqual(self.client.get('/adicionando_insumo_produto').status_code, 200)
    def test_csrf_ausente(self):
        self.assertEqual(self.client.post('/cadastrar', data={}).status_code, 400)
    def test_numeros_invalidos_antes_do_banco(self):
        self.entrar()
        for valor in ('abc', '-1', 'NaN', 'Infinity', ''):
            with patch('main.fdb.connect', side_effect=AssertionError('Número inválido não deve chegar ao banco')):
                r = self.client.post('/cadastrar_insumo', data=dict(_csrf='teste', nome='Farinha', unidade='1', custo_unitario=valor, estoque='1'))
                self.assertEqual(r.status_code, 302)
                self.assertIn('/adicionar_insumo', r.location)
    def test_senha_e_numero_brasileiro(self):
        self.assertFalse(main.senha_forte('12345678!'))
        self.assertFalse(main.senha_forte('Abcdefgh'))
        self.assertTrue(main.senha_forte('uma frase longa e segura'))
        self.assertEqual(main.numero('R$ 1.234,56'), Decimal('1234.56'))
    def test_perfil_de_outro_usuario(self):
        self.entrar()
        self.assertEqual(self.client.get('/editar_perfil/2').status_code, 404)
    def test_exclusao_de_outro_usuario(self):
        self.entrar()
        for path in ('/deletar_insumo_home/2', '/deletar_insumo/2'):
            db = Connection([None])
            with patch('main.con', db):
                self.assertEqual(self.client.post(path, data={'_csrf': 'teste'}).status_code, 404)
            self.assertFalse(any('DELETE' in sql for sql in db.cur.sql))
    def test_unidade_atual_preservada(self):
        with main.app.test_request_context('/'):
            html = render_template('editar_insumo.html', insumo=(1, 'Leite', 3, 5, 2))
            self.assertIn('value="3" selected', html)
    def test_adicionar_produto_tem_imagem_padrao(self):
        self.entrar()
        html = self.client.get('/adicionar_produto')
        self.assertEqual(html.status_code, 200)
        self.assertIn(b'imagem-produto-sem.jpg', html.data)
    def test_estoque_zero_eh_valido(self):
        self.entrar()
        db = Connection([None])
        with patch('main.con', db):
            r = self.client.post('/cadastrar_insumo', data=dict(_csrf='teste', nome='Farinha', unidade='1', custo_unitario='10,50', estoque='0'))
            self.assertIn('/pagina_insumos', r.location)
        self.assertTrue(any('INSERT INTO insumos' in sql for sql in db.cur.sql))
    def test_arquivo_que_nao_eh_imagem(self):
        self.entrar()
        with patch('main.fdb.connect', side_effect=AssertionError('Upload inválido não chega ao banco')):
            r = self.client.post('/cadastrar_produto', data=dict(_csrf='teste', nome='Bolo', lucro='40', preco='50', foto_produto=(BytesIO(b'nao e imagem'), 'foto.jpg')))
            self.assertIn('/adicionar_produto', r.location)
    def test_relatorios_pdf_em_memoria(self):
        self.entrar()
        for path in ('/relatorios/insumos', '/relatorios/valor', '/relatorios/margem-lucro'):
            with patch('main.con', Connection([[]])):
                r = self.client.get(path)
                self.assertEqual(r.status_code, 200, path)
                self.assertEqual(r.mimetype, 'application/pdf')
                self.assertTrue(r.data.startswith(b'%PDF-'))
    def test_edicao_seleciona_produto_correto(self):
        self.entrar()
        with patch('main.con', Connection([(8, 'Bolo', 40, 20, 28, 35, 75)])):
            self.assertEqual(self.client.get('/editar_produto/8').status_code, 200)
        with self.client.session_transaction() as session:
            self.assertEqual(session['id_produto'], 8)


if __name__ == '__main__': unittest.main()
