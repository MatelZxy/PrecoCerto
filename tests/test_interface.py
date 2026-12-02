"""Contracts that must survive a shared-template redesign."""
import unittest
from html.parser import HTMLParser
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main
from test_app import contexto
from flask import render_template

class Markup(HTMLParser):
    def __init__(self):
        super().__init__(); self.forms=[];self.form=None;self.controls=[];self.labels=[];self.ids=[];self.headings=[];self.theads=0;self.ths=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if a.get('id'):self.ids.append(a['id'])
        if tag=='form':self.form={'action':a.get('action'),'method':a.get('method','get').lower(),'names':set(),'enctype':a.get('enctype')};self.forms.append(self.form)
        if tag in ('input','select','textarea'):
            self.controls.append(a)
            if self.form and a.get('name'):self.form['names'].add(a['name'])
        if tag=='label' and a.get('for'):self.labels.append(a['for'])
        if tag in ('h1','h2','h3'):self.headings.append(tag)
        if tag=='thead':self.theads+=1
        if tag=='th':self.ths+=1
    def handle_endtag(self,tag):
        if tag=='form':self.form=None

class InterfaceTests(unittest.TestCase):
    def test_password_strength_is_not_a_browser_constraint(self):
        for page in ('cadastro','login','editar_perfil','redefinir_senha'):
            _,parser=self.render(page)
            for control in parser.controls:
                if control.get('type')=='password':
                    self.assertNotIn('minlength',control)
                    self.assertNotIn('required',control)
    def render(self,page):
        with main.app.test_request_context('/'):
            main.session.update(id_usuario=1,usuario_nome='Pessoa de teste',id_produto=1)
            html=render_template(page+'.html',**contexto(page))
        parser=Markup();parser.feed(html);return html,parser
    def test_all_pages_have_named_controls_and_one_heading(self):
        pages=[p.stem for p in (Path(main.app.root_path)/'templates').glob('*.html') if p.stem!='base' and not p.stem.startswith('_')]
        for page in pages:
            with self.subTest(page=page):
                html,parser=self.render(page)
                self.assertEqual(parser.headings.count('h1'),1)
                self.assertEqual(len(parser.ids),len(set(parser.ids)))
                self.assertNotIn('<th scope="col"ead>',html)
                for control in parser.controls:
                    if control.get('type')=='hidden':continue
                    self.assertTrue(control.get('aria-label') or control.get('id') in parser.labels,(page,control.get('name')))
                for form in parser.forms:
                    if form['method']=='post':self.assertIn('_csrf',form['names'])
    def test_form_routes_and_payloads_preserved(self):
        contracts={
            'login':('/login_usu',{'email','senha'}),
            'cadastro':('/cadastrar',{'nome','email','senha','mao-de-obra'}),
            'adicionar_insumo':('/cadastrar_insumo',{'nome','unidade','custo_unitario','estoque'}),
            'editar_insumo':('/editar_insumo/1',{'nome','unidade','custo_unitario','estoque'}),
            'adicionar_produto':('/cadastrar_produto',{'nome','lucro','preco','foto_produto'}),
            'editar_produto':('/editar_produto/1',{'nome','lucro','preco','foto_produto'}),
            'editar_perfil':('/editar_perfil/1',{'nome','email','senha','mao_obra','foto_perfil'}),
            'editar_insumos_produto':('/editar_insumos_produto/1/1',{'quantidade','unidade'}),
            'pesquisa_insumo':('/inserir_insumos_produto/1',{'quantidade','unidade_uso'}),
        }
        for page,(route,names) in contracts.items():
            with self.subTest(page=page):
                _,parser=self.render(page)
                form=next(f for f in parser.forms if f['action']==route)
                self.assertEqual(form['method'],'post');self.assertTrue(names<=form['names'])
                if any(name.startswith('foto_') for name in names):self.assertEqual(form['enctype'],'multipart/form-data')
    def test_error_pages_keep_status_and_shared_design(self):
        main.app.config.update(TESTING=True,SECRET_KEY='apenas-teste')
        client=main.app.test_client()
        response=client.get('/pagina-que-nao-existe')
        self.assertEqual(response.status_code,404)
        self.assertIn(b'sistema.css',response.data)
        self.assertIn('Não encontramos esta página'.encode('utf-8'),response.data)
        response=client.post('/cadastrar',data={})
        self.assertEqual(response.status_code,400)
        self.assertIn(b'sistema.css',response.data)

if __name__=='__main__':unittest.main()
