from flask import Flask, render_template, request, flash, redirect, url_for, session, send_file
import fdb
from database import connect as connect_postgres
from custos import recalcular_produtos, decimal_value, dinheiro, custo_insumo
from decimal import Decimal
from security import Security, password_ok, email_address
import business
from werkzeug.exceptions import HTTPException
from formatacao import numero_br, quantidade_br, data_hora_br
from zoneinfo import ZoneInfo
from flask_bcrypt import Bcrypt
from fpdf import FPDF


from pathlib import Path
from io import BytesIO
import os
import secrets
import math
from flask import g, abort
from werkzeug.local import LocalProxy
from PIL import Image, UnidentifiedImageError

# Correspondem aos papéis de cor de static/css/sistema.css.
PDF_TEMA = {
    'acao': (20, 102, 108),
    'superficie': (255, 255, 255),
    'fundo': (237, 248, 248),
    'texto': (32, 52, 56),
    'secundario': (83, 104, 109),
    'legenda': (96, 117, 121),
}

BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__)
bcrypt = Bcrypt(app)
app.config.update(
    SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,
    SESSION_COOKIE_SECURE=bool(os.environ.get('VERCEL')),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
)


def get_db():
    # Uma conexão por requisição; o banco só é aberto quando necessário.
    if 'db' not in g and (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        g.db = connect_postgres(os.environ.get('DATABASE_URL'))
    if 'db' not in g:
        client = os.environ.get('FIREBIRD_CLIENT')
        if client:
            fdb.load_api(client)
        g.db = fdb.connect(
            host=os.environ.get('DB_HOST', 'localhost'),
            database=os.environ.get('DB_PATH', str(BASE_DIR / 'BANCO.FDB')),
            user=os.environ.get('DB_USER', 'SYSDBA'),
            password=os.environ.get('DB_PASSWORD', ''),
            charset='UTF8',
        )
    return g.db


con = LocalProxy(get_db)
security = Security(app, lambda: con, bcrypt)


@app.teardown_appcontext
def close_db(error=None):
    connection = g.pop('db', None)
    if connection is not None:
        try:
            connection.rollback()
        finally:
            connection.close()


def csrf_token():
    if '_csrf' not in session:
        session['_csrf'] = secrets.token_urlsafe(32)
    return session['_csrf']


app.jinja_env.globals['csrf_token'] = csrf_token
app.jinja_env.filters.update(numero_br=numero_br, quantidade_br=quantidade_br, data_hora_br=data_hora_br)


def numero(valor):
    return decimal_value(valor)


def salvar_foto(arquivo, nome):
    arquivo.seek(0)
    with Image.open(arquivo) as imagem:
        imagem.thumbnail((1600, 1600))
        data = BytesIO()
        imagem.convert('RGB').save(data, 'JPEG', quality=88)
    if (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        cursor = con.cursor()
        try:
            cursor.execute("""INSERT INTO arquivos (caminho, id_usuario, dados) VALUES (?, ?, ?)
                ON CONFLICT (caminho) DO UPDATE SET dados = EXCLUDED.dados
                WHERE arquivos.id_usuario = EXCLUDED.id_usuario""",
                ('uploads/' + nome, session['id_usuario'], data.getvalue()))
        finally:
            cursor.close()
    else:
        destino = Path(app.static_folder) / 'uploads'
        destino.mkdir(parents=True, exist_ok=True)
        (destino / nome).write_bytes(data.getvalue())


def imagem_disponivel(caminho, padrao):
    if (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        cursor = con.cursor()
        try:
            cursor.execute('SELECT 1 FROM arquivos WHERE caminho = ? AND id_usuario = ?',
                           (caminho, session['id_usuario']))
            return caminho if cursor.fetchone() else padrao
        finally:
            cursor.close()
    return caminho if (Path(app.static_folder) / caminho).is_file() else padrao


@app.before_request
def validar_requisicao():
    publicos = security.PUBLIC
    if request.endpoint == 'static' and request.view_args.get('filename', '').startswith('uploads/') and not (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        # Legacy files are private too. Never trust an arbitrary disk path.
        import re
        name=request.view_args['filename']
        match=re.fullmatch(r'uploads/(perfil|produto)([1-9][0-9]*)\.jpg',name)
        if not match:abort(404)
        kind,identifier=match[1],int(match[2])
        if kind=='perfil' and identifier!=session.get('id_usuario'):abort(404)
        if kind=='produto':
            cursor=con.cursor()
            try:business.product(cursor,session['id_usuario'],identifier)
            except business.NotFound:abort(404)
            finally:cursor.close()
    if request.endpoint == 'static' and request.view_args.get('filename', '').startswith('uploads/') and (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        if 'id_usuario' not in session:
            abort(404)
        cursor = con.cursor()
        try:
            if 'nome' in request.form and (not request.form['nome'].strip() or len(request.form['nome'])>254):
                raise ValueError('Nome inválido.')
            cursor.execute('SELECT dados FROM arquivos WHERE caminho = ? AND id_usuario = ?',
                           (request.view_args['filename'], session['id_usuario']))
            arquivo = cursor.fetchone()
            if not arquivo:
                abort(404)
            resposta = send_file(BytesIO(bytes(arquivo[0])), mimetype='image/jpeg', max_age=0)
            resposta.headers['Cache-Control'] = 'private, no-store'
            return resposta
        finally:
            cursor.close()

    if request.endpoint and request.endpoint not in publicos and 'id_usuario' not in session:
        return redirect(url_for('login_usu'))
    if request.method == 'POST':
        token = session.get('_csrf', '')
        recebido = request.form.get('_csrf', '')
        if not token or not secrets.compare_digest(token, recebido):
            abort(400, description='O formulário expirou. Recarregue a página e tente novamente.')
        try:
            campos = ('mao-de-obra', 'mao_obra', 'custo_unitario', 'estoque', 'lucro', 'preco', 'quantidade')
            for campo in campos:
                if campo in request.form:
                    valor = numero(request.form[campo])
                    if valor < 0 or (campo in ('custo_unitario', 'preco', 'quantidade') and valor <= 0):
                        raise ValueError('Informe um valor válido e não negativo.')
                    if campo in ('mao-de-obra','mao_obra','custo_unitario','preco') and valor!=dinheiro(valor):
                        raise ValueError('Use até duas casas decimais nos valores monetários.')
                    if campo=='lucro' and valor!=valor.quantize(Decimal('.0001')):
                        raise ValueError('Use até quatro casas decimais no acréscimo.')
            for campo in ('unidade', 'unidade_uso'):
                if campo in request.form and request.form[campo] not in ('1', '2', '3', '4', '5'):
                    raise ValueError('Selecione uma unidade válida.')
            for campo in ('foto_perfil', 'foto_produto'):
                arquivo = request.files.get(campo)
                if arquivo and arquivo.filename:
                    with Image.open(arquivo) as imagem:
                        if imagem.width*imagem.height > 16000000:
                            raise ValueError('Imagem acima do limite de 16 megapixels.')
                        if imagem.format not in ('JPEG', 'PNG', 'WEBP'):
                            raise ValueError('Envie uma imagem JPG, PNG ou WebP.')
                        imagem.verify()
                    arquivo.seek(0)
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
            flash('Confira os números, a unidade e a imagem enviada. Use valores válidos e imagens JPG, PNG ou WebP.', 'erro')
            destinos = {'cadastrar': 'cadastro_usu', 'cadastrar_insumo': 'adicionar_insumo',
                        'cadastrar_produto': 'adicionar_produto', 'editar_perfil': 'editar_perfil',
                        'editar_insumo': 'editar_insumo', 'editar_produto': 'editar_produto',
                        'editar_insumos_produto': 'editar_insumos_produto',
                        'inserir_insumos_produto': 'pesquisa_insumos'}
            destino = destinos.get(request.endpoint, 'home')
            args = request.view_args if destino == request.endpoint else {}
            return redirect(url_for(destino, **(args or {})))
        if request.endpoint=='cadastrar_insumo':
            stock=numero(request.form.get('estoque',''))
            if stock!=stock.quantize(Decimal('.000001')) or (request.form.get('unidade')=='5' and stock!=stock.to_integral_value()):abort(400)
        return security.begin_mutation()


@app.errorhandler(400)
@app.errorhandler(413)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(500)
def formulario_invalido(error):
    mensagens = {
        400: 'O formulário expirou ou está incompleto. Volte à página e tente novamente.',
        403: 'Você não tem permissão para acessar este conteúdo.',
        404: 'Não encontramos esta página ou este registro. Confira o endereço ou volte ao início.',
        413: 'O arquivo é muito grande. Envie uma imagem de até 4 MB.',
        500: 'Não foi possível concluir a solicitação agora. Tente novamente em instantes.',
    }
    mensagem = mensagens.get(error.code, mensagens[500])
    return render_template('erro.html', mensagem=mensagem), error.code


@app.route('/')  # ROTA INCIAL - LANDING PAGE
def index():
    return render_template('index.html')


# ROTA QUE DIRECIONA PARA A PÁGINA CADASTRO DE USUÁRIO
@app.route('/cadastro_usu')
def cadastro_usu():
    return render_template('cadastro.html')


# VERIFICAR SENHA FORTE
def senha_forte(senha):
    return password_ok(senha)


@app.route('/cadastrar', methods=['POST'])  # ROTA QUE REALIZA O CADASTRO
def cadastrar():
    return security.register()


# ROTA QUE REALIZA O LOGIN DE USUÁRIO
@app.route('/login_usu', methods=['GET', 'POST'])
def login_usu():
    return security.login()


@app.route('/perfil')  # ROTA DA PAGINA DE PERFIL DO USUARIO
def perfil():
    if 'id_usuario' not in session:  # SENÃO TIVER O ID DE USUÁRIO NA SESSÃO - NÃO ESTIVER LOGADO
        return redirect(url_for('login_usu'))

    cursor = con.cursor()  # ABRINDO O CURSOR
    try:
        # SELECONA OS DADOS QUE PERTENCE AO USUÁRIO LOGADO
        cursor.execute("""SELECT id_usuario, nome, email, senha, mao_obra
                          FROM usuario u
                          WHERE id_usuario = ? """, (session['id_usuario'],))

        # CONFERFE SE JÁ TEM ESTES DADOS DE USUÁRIO CADASTRADO E PEGA SOMENTE ELE
        usuario = cursor.fetchone()

        # SE ESTE USUÁRIO NÃO EXISTIR
        if not usuario:
            flash('Usuário não encontrado')
            return redirect(url_for('home'))

        # ARMAZENAMENTO DOS CAMPOS - DADOS NA VARIAVEL
        id_usuario, nome, email, senha, mao_obra = usuario

        # Procura a foto do perfil do usuário.
        imagem = f'uploads/perfil{id_usuario}.jpg'
        imagem = imagem_disponivel(imagem, 'img/icone_perfil_aqua.png')

        return render_template('perfil.html', usuario=usuario,
                               nome=nome,
                               email=email,
                               senha=senha,
                               mao_obra=mao_obra,
                               imagem=imagem,

                               )



    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)  # SE ACONTECER ALGUM ERRO
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('home'))

    finally:
        cursor.close()  # FECHA A CONVERSA COM O BANCO


# ROTA QUE DIRECIONA PARA A PÁGINA EDITAR PERFIL
@app.route('/editar_perfil/<int:id>', methods=['GET', 'POST'])
def editar_perfil(id):
    if id != session['id_usuario']:abort(404)
    cursor=con.cursor()
    try:
        cursor.execute('SELECT id_usuario,nome,email,senha,mao_obra FROM usuario WHERE id_usuario = ?', (id,))
        usuario=cursor.fetchone()
        if not usuario:abort(404)
        if request.method=='POST':
            name=request.form.get('nome','').strip()
            email=email_address(request.form.get('email',''))
            password=request.form.get('senha','')
            changed=email!=usuario[2].lower() or bool(password)
            if changed and not security.verify_password(usuario[3],request.form.get('current_password','')):
                raise ValueError('Confirme sua senha atual para mudar o e-mail ou a senha.')
            if password and not password_ok(password):raise ValueError('Use uma senha de 15 a 128 caracteres.')
            hashed=security.hash_password(password) if password else usuario[3]
            labor=numero(request.form['mao_obra'])
            # RLS also allows looking up the proposed e-mail for duplicate detection.
            security.scope(auth_email=email)
            cursor.execute('SELECT id_usuario FROM usuario WHERE LOWER(email) = ?', (email,))
            duplicate=cursor.fetchone()
            if duplicate and duplicate[0]!=id:raise ValueError('Não foi possível usar esse e-mail.')
            cursor.execute('UPDATE usuario SET nome = ?, email = ?, senha = ?, mao_obra = ? WHERE id_usuario = ?', (name,email,hashed,labor,id))
            recalcular_produtos(cursor,id)
            photo=request.files.get('foto_perfil')
            if photo and photo.filename:salvar_foto(photo,f'perfil{id}.jpg')
            if changed:
                cursor.execute('DELETE FROM sessoes WHERE id_usuario = ?', (id,))
                cursor.execute('DELETE FROM password_resets WHERE id_usuario = ?', (id,))
            con.commit()
            if changed:
                session.clear();flash('Dados de acesso atualizados. Entre novamente.');return redirect(url_for('login_usu'))
            session['usuario_nome']=name
            flash('Perfil atualizado.');return redirect(url_for('perfil'))
        image=imagem_disponivel(f'uploads/perfil{id}.jpg','img/icone_perfil_aqua.png')
        return render_template('editar_perfil.html',usuario=usuario,imagem=image)
    except ValueError as exc:
        con.rollback();flash(str(exc),'erro');return redirect(url_for('editar_perfil',id=id))
    finally:cursor.close()





@app.route('/home')
def home():

    if 'usuario_nome' not in session or 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']

    cursor = con.cursor()

    # BUSCAR OS 5 INSUMOS MAIS RECENTES
    cursor.execute("""
        SELECT FIRST 5 id_insumos,
               nome,
               CASE unidade
                   WHEN 1 THEN 'Quilograma'
                   WHEN 2 THEN 'Grama'
                   WHEN 3 THEN 'Litros'
                   WHEN 4 THEN 'Mililitro'
                   WHEN 5 THEN 'Unidade'
                   ELSE ''
               END AS unidade,
               custo_unitario,
               estoque
        FROM insumos
        WHERE id_usuario = ?
        ORDER BY id_insumos DESC
    """, (id_usuario,))

    insumos = cursor.fetchall()

    # BUSCAR OS 5 PRODUTOS MAIS RECENTES
    cursor.execute("""
        SELECT FIRST 5 id_produto,
               nome,
               margem_lucro,
               custo_total,
               sugestao,
               preco,
               lucro_unidade
        FROM produtos
        WHERE id_usuario = ?
        ORDER BY id_produto DESC
    """, (id_usuario,))

    produtos = cursor.fetchall()


    # Busca o custo de cada insumo cadastrado.
    cursor.execute("""
        SELECT custo_unitario FROM insumos
        WHERE id_usuario = ?
    """, (id_usuario,))

    valores = cursor.fetchall()

    # Soma os custos dos insumos.
    total = 0

    # Calcula o valor total gasto com insumos.
    for valor in valores:
        total += decimal_value(valor[0])

    cursor.execute("""
        SELECT id_insumos FROM insumos
        WHERE id_usuario = ?
    """, (id_usuario,))

    quantidades = cursor.fetchall()

    # Conta quantos insumos existem.
    total_insumo = 0

    # Soma um para cada insumo encontrado.
    for quantidade in quantidades:
        total_insumo += 1

    cursor.execute("""
        SELECT id_produto FROM produtos
        WHERE id_usuario = ?
    """, (id_usuario,))

    quantidades_produtos = cursor.fetchall()

    # Conta quantos produtos existem.
    total_produto = 0

    # Soma um para cada produto encontrado.
    for p in quantidades_produtos:
        total_produto += 1

    cursor.close()

    return render_template(
        'home.html',
        id_usuario=id_usuario,
        usuario_nome=session['usuario_nome'],
        insumos=insumos,
        produtos=produtos,
        total=total,
        total_insumo=total_insumo,
        total_produto=total_produto,
    )



# ROTA QUE PERMITE SAIR DA CONTA
@app.route('/logout', methods=['GET','POST'])
def logout():
    return security.logout()




@app.route('/adicionar_insumo')
def adicionar_insumo():
    return render_template("adicionar_insumo.html")



@app.route('/cadastrar_insumo', methods=['POST'])
def cadastrar_insumo():


    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']

    nome = request.form['nome'].strip().lower()
    unidade = int(request.form['unidade'])
    custo_unitario = numero(request.form['custo_unitario'])
    estoque = numero(request.form['estoque'])


#CADASTRO DE INSUMO

    if not nome:
        flash("O campo nome não pode estar vazio")
        return redirect(url_for('adicionar_insumo'))

    if estoque < 0:
        flash("Estoque não informado!")
        return redirect(url_for('adicionar_insumo'))

    if custo_unitario <= 0:
        flash("Custo unitário não pode ter um valor negativo!")
        return redirect(url_for('adicionar_insumo'))

    if estoque < 0:
        flash("Estoque não pode ter um valor negativo!")
        return redirect(url_for('adicionar_insumo'))

    cursor = con.cursor()

    try:

        cursor.execute("""SELECT 1
                          FROM insumos
                          WHERE nome = ? AND id_usuario = ?""",
                       (nome, id_usuario))

        insumos = cursor.fetchone()

        if insumos:
            flash("Erro: Insumo já cadastrado")
            return redirect(url_for('adicionar_insumo'))

        cursor.execute("""INSERT INTO insumos
                          (nome, unidade, custo_unitario, estoque, id_usuario)
                          VALUES (?, ?, ?, ?, ?)""",
                       (nome, unidade, custo_unitario, estoque, id_usuario))

        con.commit()

        flash("Insumo cadastrado com sucesso")
        return redirect(url_for('pagina_insumos'))

    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        con.rollback()
        return redirect(url_for('adicionar_insumo'))

    finally:
        cursor.close()



@app.route('/adicionar_produto')
def adicionar_produto():
    return render_template("adicionar_produto.html", imagem="img/imagem-produto-sem.jpg")


@app.route('/cadastrar_produto', methods=['POST'])
def cadastrar_produto():

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']

    nome = request.form['nome'].strip().lower()
    margem_lucro = numero(request.form['lucro'])
    preco = numero(request.form['preco'])

    if margem_lucro < 0:
        flash("Margem de lucro não pode ter um valor negativo!")
        return redirect(url_for('adicionar_produto'))

    if preco <= 0:
        flash("Preço deve ser maior que zero!")
        return redirect(url_for('adicionar_produto'))

    if not nome:
        flash("O campo nome não pode estar vazio!")
        return redirect(url_for('adicionar_produto'))

    cursor = con.cursor()

    try:
        cursor.execute("""
            SELECT 1
            FROM produtos
            WHERE nome = ? AND id_usuario = ?
        """, (nome, id_usuario))

        if cursor.fetchone():
            flash("Erro: Produto já cadastrado!")
            return redirect(url_for('adicionar_produto'))

        cursor.execute("""
            INSERT INTO produtos
            (nome, margem_lucro, preco, id_usuario)
            VALUES (?, ?, ?, ?)
            RETURNING id_produto
        """, (nome, margem_lucro, preco, id_usuario))

        id_produto = cursor.fetchone()[0]

        # Pega a foto enviada para o produto.
        foto_produto = request.files.get('foto_produto')

        if foto_produto and foto_produto.filename:
            salvar_foto(foto_produto, f'produto{id_produto}.jpg')

        recalcular_produtos(cursor, id_usuario)
        con.commit()

        session['id_produto'] = id_produto

        flash("Produto cadastrado com sucesso!")
        return redirect(url_for('adicionar_insumo_produto'))

    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('adicionar_produto'))

    finally:
        cursor.close()
@app.route('/pagina_insumos')
def pagina_insumos():
    return redirect(url_for("lista_insumos"))

@app.route('/lista_insumos')
def lista_insumos():

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']

    cursor = con.cursor()

    cursor.execute("""SELECT id_insumos
                    , nome
                    , case unidade
                    WHEN 1 THEN 'Quilograma'
                    WHEN 2 THEN 'Grama'
                    WHEN 3 THEN 'Litros'
                    WHEN 4 THEN 'Mililitro'
                    WHEN 5 THEN 'Unidade'
                    ELSE ''
                    END AS unidade
                    , custo_unitario, estoque
                                          FROM insumos
                                          WHERE id_usuario = ?
                                            ORDER BY id_insumos DESC""", (id_usuario,))



    insumos = cursor.fetchall()

    cursor.close()

    return render_template('lista_insumos.html', insumos=insumos)





@app.route('/editar_insumo/<int:id>', methods=['GET', 'POST'])
def editar_insumo(id):
    user=session['id_usuario'];cursor=con.cursor()
    try:
        cursor.execute('SELECT id_insumos,nome,unidade,custo_unitario,estoque,version FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (id,user))
        row=cursor.fetchone()
        if not row:abort(404)
        if request.method=='POST':
            business.version_check(row[5],request.form.get('_version'))
            name=request.form['nome'].strip().lower();unit=int(request.form['unidade'])
            cost=dinheiro(request.form['custo_unitario']);stock=numero(request.form['estoque'])
            if stock!=stock.quantize(Decimal('.000001')):raise ValueError('Use até seis casas decimais no estoque.')
            if unit==5 and stock!=stock.to_integral_value():raise ValueError('Estoque por unidade exige quantidade inteira.')
            if unit!=row[2]:
                cursor.execute('SELECT 1 FROM insumos_utilizado WHERE id_insumos = ? AND id_usuario = ?', (id,user))
                if cursor.fetchone():raise ValueError('Remova o insumo das receitas antes de mudar sua unidade de compra.')
            cursor.execute('SELECT 1 FROM insumos WHERE nome = ? AND id_usuario = ? AND id_insumos <> ?', (name,user,id))
            if cursor.fetchone():raise ValueError('Insumo já cadastrado.')
            if dinheiro(row[3])!=cost:
                cursor.execute('INSERT INTO historico_custo_insumos (id_insumos,id_usuario,nome_insumo,custo_anterior,custo_novo) VALUES (?,?,?,?,?)',(id,user,name,row[3],cost))
            cursor.execute('UPDATE insumos SET nome = ?,unidade = ?,custo_unitario = ?,estoque = ?,version = version + 1 WHERE id_insumos = ? AND id_usuario = ?', (name,unit,cost,stock,id,user))
            recalcular_produtos(cursor,user);con.commit();flash('Insumo atualizado.');return redirect(url_for('lista_insumos'))
        return render_template('editar_insumo.html',insumo=row)
    except business.StaleRecord:con.rollback();abort(409)
    except ValueError as exc:
        con.rollback();flash(str(exc),'erro');return redirect(url_for('editar_insumo',id=id))
    finally:cursor.close()


@app.route('/historico_insumo/<int:id>')
def historico_insumo(id):

    # Confere se o usuário está conectado.
    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    cursor = con.cursor()

    try:
        # Busca o nome do insumo.
        cursor.execute("""
            SELECT nome FROM insumos
            WHERE id_insumos = ? AND id_usuario = ?
        """, (id, session['id_usuario']))

        insumo = cursor.fetchone()

        # Busca as alterações de custo mais recentes.
        cursor.execute("""
            SELECT nome_insumo, custo_anterior, custo_novo, data_alteracao
            FROM historico_custo_insumos
            WHERE id_insumos = ? AND id_usuario = ?
            ORDER BY data_alteracao DESC, id_historico DESC
        """, (id, session['id_usuario']))

        # Guarda os registros encontrados.
        historico = cursor.fetchall()

        if not insumo and not historico:
            flash("Histórico não encontrado!")
            return redirect(url_for('pagina_insumos'))

        # Usa o nome atual ou o nome salvo no histórico.
        nome = insumo[0] if insumo else historico[0][0]

        # Abre a página com o histórico do insumo.
        return render_template(
            'historico_insumo.html',
            nome=nome,
            historico=historico
        )

    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('pagina_insumos'))

    finally:
        cursor.close()


@app.route('/deletar_insumo_home/<int:id>', methods=['POST'])
def deletar_insumo_home(id):
    return delete_owned(id,'ingredient')


@app.route('/deletar_insumo/<int:id>', methods=['POST'])
def deletar_insumo(id):
    return delete_owned(id,'ingredient')



@app.route('/pesquisa_insumos', methods=['GET','POST'])
def pesquisa_insumos():

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()
    nome = request.values.get('nome', '').strip().lower()

    try:

        cursor.execute("""
            SELECT id_insumos, nome,
                   CASE unidade
                       WHEN 1 THEN 'Quilograma'
                       WHEN 2 THEN 'Grama'
                       WHEN 3 THEN 'Litros'
                       WHEN 4 THEN 'Mililitro'
                       WHEN 5 THEN 'Unidade'
                       ELSE ''  
                   END,
                   custo_unitario, estoque, unidade
            FROM insumos
            WHERE id_usuario = ? AND LOWER(nome) LIKE ?
            ORDER BY id_insumos DESC
        """, (id_usuario, f'%{nome}%'))


        insumos = cursor.fetchall()

        if not insumos:
            flash('Nenhum insumo encontrado.')
        return render_template('pesquisa_insumo.html', insumos=insumos)

    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('home'))

    finally:
        cursor.close()


@app.route('/pagina_produtos')
def pagina_produtos():
    return redirect(url_for("lista_produtos"))


@app.route('/lista_produtos')
def lista_produtos():

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']

    cursor = con.cursor()
    cursor.execute("""
        SELECT id_produto, nome, margem_lucro, custo_total,
               sugestao, preco, lucro_unidade
        FROM produtos
        WHERE id_usuario = ?
        ORDER BY id_produto DESC
    """, (id_usuario,))

    produtos = cursor.fetchall()

    cursor.close()

    return render_template('lista_produtos.html', produtos=produtos)





from datetime import datetime

@app.route('/relatorios/margem-lucro')
def relatorio_margem_lucro():
    # Confere se o usuário está conectado.
    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))

    # Busca os produtos do usuário, ordenados pela margem.
    id_usuario = session['id_usuario']
    cursor = con.cursor()

    cursor.execute("""
        SELECT nome, margem_lucro, preco
        FROM PRODUTOS
        WHERE id_usuario = ?
        ORDER BY margem_lucro DESC
    """, (id_usuario,))

    produtos = cursor.fetchall()  # Guarda os resultados da consulta.
    cursor.close()

    # Cria o PDF e configura a página.
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(10, 15, 10)
    pdf.add_page()

    # Desenha o cabeçalho do relatório.
    pdf.set_fill_color(*PDF_TEMA['acao'])
    pdf.rect(0, 0, 210, 35, 'F')

    pdf.set_text_color(*PDF_TEMA['superficie'])
    pdf.set_font("Helvetica", 'B', 22)
    pdf.cell(190, 12, "PreçoCerto", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.set_font("Helvetica", '', 10)
    pdf.cell(190, 7, "PRECIFICAÇÃO AFETIVA", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(18)

    # Mostra o título do relatório.
    pdf.set_text_color(*PDF_TEMA['texto'])
    pdf.set_font("Helvetica", 'B', 16)
    pdf.cell(190, 10, "Relatório de Produtos", new_x='LMARGIN', new_y='NEXT', align='C')

    # Adiciona a data de emissão.
    data_atual = datetime.now(ZoneInfo(os.environ.get('APP_TIMEZONE', 'America/Sao_Paulo'))).strftime('%d/%m/%Y')

    pdf.set_font("Helvetica", '', 10)
    pdf.set_text_color(*PDF_TEMA['secundario'])
    pdf.cell(190, 8, f"Data de emissão: {data_atual}", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(10)

    # Monta os nomes das colunas.
    def cabecalho_tabela():
        pdf.set_x(20)

        pdf.set_fill_color(*PDF_TEMA['acao'])
        pdf.set_text_color(*PDF_TEMA['superficie'])
        pdf.set_font("Helvetica", 'B', 10)

        pdf.cell(80, 12, "Produto", border=1, align='C', fill=True)
        pdf.cell(45, 12, "Margem (%)", border=1, align='C', fill=True)
        pdf.cell(45, 12, "Preco (R$)", border=1, align='C', fill=True)
        pdf.ln()

    cabecalho_tabela()

    # Escreve os produtos e suas margens no PDF.
    pdf.set_font("Helvetica", '', 10)

    for i, produto in enumerate(produtos):

        # Cria outra página se não houver espaço.
        if pdf.get_y() + 10 > pdf.h - 15:
            pdf.add_page()
            cabecalho_tabela()
            pdf.set_font("Helvetica", '', 10)

        if i % 2 == 0:
            pdf.set_fill_color(*PDF_TEMA['fundo'])
        else:
            pdf.set_fill_color(*PDF_TEMA['superficie'])

        pdf.set_text_color(*PDF_TEMA['texto'])
        pdf.set_x(20)

        # Ajusta o texto e formata os valores.
        nome = str(produto[0]).encode('latin-1', 'replace').decode('latin-1')
        margem = f"{produto[1]}%"
        preco = f"{produto[2]:.2f}".replace('.', ',')

        pdf.cell(80, 10, nome[:35], border=1, fill=True)
        pdf.cell(45, 10, margem, border=1, align='C', fill=True)
        pdf.cell(45, 10, preco, border=1, align='C', fill=True)
        pdf.ln()

    # Mostra a quantidade de produtos cadastrados.
    if pdf.get_y() + 25 > pdf.h - 15:
        pdf.add_page()

    pdf.ln(8)

    pdf.set_x(20)
    pdf.set_fill_color(*PDF_TEMA['fundo'])
    pdf.set_text_color(*PDF_TEMA['acao'])
    pdf.set_font("Helvetica", 'B', 12)

    pdf.cell(
        170, 12,
        f"Total de produtos cadastrados: {len(produtos)}",
        border=1,
        align='C',
        fill=True
    )

    # Adiciona uma mensagem no final do relatório.
    pdf.ln(10)
    pdf.set_text_color(*PDF_TEMA['legenda'])
    pdf.set_font("Helvetica", 'I', 9)
    pdf.cell(
        190, 10,
        "PreçoCerto - Relatorio gerado automaticamente",
        align='C'
    )

    # Salva o PDF e inicia o download.
    pdf_data = BytesIO(bytes(pdf.output()))
    return send_file(
        pdf_data,
        download_name="relatorio_produtos.pdf",
        as_attachment=True,
        mimetype='application/pdf'
    )




@app.route('/relatorios/valor')
def relatorio_valor():
    # Confere se o usuário está conectado.
    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))

    # Busca os produtos do usuário, ordenados pelo preço.
    id_usuario = session['id_usuario']
    cursor = con.cursor()

    cursor.execute("""
        SELECT nome, preco
        FROM PRODUTOS
        WHERE id_usuario = ?
        ORDER BY preco DESC
    """, (id_usuario,))

    produtos = cursor.fetchall()  # Guarda os resultados da consulta.
    cursor.close()

    # Cria o PDF e configura a página.
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(10, 15, 10)
    pdf.add_page()

    # Desenha o cabeçalho do relatório.
    pdf.set_fill_color(*PDF_TEMA['acao'])
    pdf.rect(0, 0, 210, 35, 'F')

    pdf.set_text_color(*PDF_TEMA['superficie'])
    pdf.set_font("Helvetica", 'B', 22)
    pdf.cell(190, 12, "PreçoCerto", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.set_font("Helvetica", '', 10)
    pdf.cell(190, 7, "PRECIFICAÇÃO AFETIVA", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(18)

    # Mostra o título do relatório.
    pdf.set_text_color(*PDF_TEMA['texto'])
    pdf.set_font("Helvetica", 'B', 16)
    pdf.cell(190, 10, "Relatório de Valores", new_x='LMARGIN', new_y='NEXT', align='C')

    # Adiciona a data de emissão.
    data_atual = datetime.now(ZoneInfo(os.environ.get('APP_TIMEZONE', 'America/Sao_Paulo'))).strftime('%d/%m/%Y')

    pdf.set_font("Helvetica", '', 10)
    pdf.set_text_color(*PDF_TEMA['secundario'])
    pdf.cell(190, 8, f"Data de emissão: {data_atual}", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(10)

    # Monta os nomes das colunas.
    def cabecalho_tabela():
        pdf.set_x(20)

        pdf.set_fill_color(*PDF_TEMA['acao'])
        pdf.set_text_color(*PDF_TEMA['superficie'])
        pdf.set_font("Helvetica", 'B', 10)

        pdf.cell(100, 12, "Produto", border=1, align='C', fill=True)
        pdf.cell(70, 12, "Preço (R$)", border=1, align='C', fill=True)
        pdf.ln()

    cabecalho_tabela()

    # Escreve os produtos e seus preços no PDF.
    pdf.set_font("Helvetica", '', 10)

    for i, produto in enumerate(produtos):

        # Cria outra página se não houver espaço.
        if pdf.get_y() + 10 > pdf.h - 15:
            pdf.add_page()
            cabecalho_tabela()
            pdf.set_font("Helvetica", '', 10)

        if i % 2 == 0:
            pdf.set_fill_color(*PDF_TEMA['fundo'])
        else:
            pdf.set_fill_color(*PDF_TEMA['superficie'])

        pdf.set_text_color(*PDF_TEMA['texto'])
        pdf.set_x(20)

        # Ajusta o texto e formata o preço.
        nome = str(produto[0]).encode('latin-1', 'replace').decode('latin-1')
        preco = f"{produto[1]:.2f}".replace('.', ',')

        pdf.cell(100, 10, nome[:45], border=1, fill=True)
        pdf.cell(70, 10, f"R$ {preco}", border=1, align='C', fill=True)
        pdf.ln()

    # Mostra a quantidade de produtos cadastrados.
    if pdf.get_y() + 25 > pdf.h - 15:
        pdf.add_page()

    pdf.ln(8)

    pdf.set_x(20)
    pdf.set_fill_color(*PDF_TEMA['fundo'])
    pdf.set_text_color(*PDF_TEMA['acao'])
    pdf.set_font("Helvetica", 'B', 12)

    pdf.cell(
        170, 12,
        f"Total de produtos cadastrados: {len(produtos)}",
        border=1,
        align='C',
        fill=True
    )

    # Adiciona uma mensagem no final do relatório.
    pdf.ln(10)
    pdf.set_text_color(*PDF_TEMA['legenda'])
    pdf.set_font("Helvetica", 'I', 9)
    pdf.cell(
        190, 10,
        "PrecoCerto - Relatorio gerado automaticamente",
        align='C'
    )

    # Salva o PDF e inicia o download.
    pdf_data = BytesIO(bytes(pdf.output()))
    return send_file(
        pdf_data,
        download_name="relatorio_valores.pdf",
        as_attachment=True,
        mimetype='application/pdf'
    )




from datetime import datetime

@app.route('/relatorios/insumos')
def relatorio_insumos():
    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    cursor.execute("""
        SELECT nome, unidade, custo_unitario, estoque
        FROM INSUMOS
        WHERE id_usuario = ?
        ORDER BY estoque DESC
    """, (id_usuario,))

    insumos = cursor.fetchall()
    cursor.close()

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(10, 15, 10)
    pdf.add_page()

    # CABEÇALHO
    pdf.set_fill_color(*PDF_TEMA['acao'])
    pdf.rect(0, 0, 210, 35, 'F')

    pdf.set_text_color(*PDF_TEMA['superficie'])
    pdf.set_font("Helvetica", 'B', 22)
    pdf.cell(190, 12, "PreçoCerto", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.set_font("Helvetica", '', 10)
    pdf.cell(190, 7, "PRECIFICAÇÃO AFETIVA", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(18)

    # TÍTULO
    pdf.set_text_color(*PDF_TEMA['texto'])
    pdf.set_font("Helvetica", 'B', 16)
    pdf.cell(190, 10, "Relatório de Insumos", new_x='LMARGIN', new_y='NEXT', align='C')

    # DATA
    data_atual = datetime.now(ZoneInfo(os.environ.get('APP_TIMEZONE', 'America/Sao_Paulo'))).strftime('%d/%m/%Y')

    pdf.set_font("Helvetica", '', 10)
    pdf.set_text_color(*PDF_TEMA['secundario'])
    pdf.cell(190, 8, f"Data de emissão: {data_atual}", new_x='LMARGIN', new_y='NEXT', align='C')

    pdf.ln(10)

    # CABEÇALHO DA TABELA
    def cabecalho_tabela():
        pdf.set_x(20)
        pdf.set_fill_color(*PDF_TEMA['acao'])
        pdf.set_text_color(*PDF_TEMA['superficie'])
        pdf.set_font("Helvetica", 'B', 10)

        pdf.cell(65, 12, "Insumo", border=1, align='C', fill=True)
        pdf.cell(40, 12, "Unidade", border=1, align='C', fill=True)
        pdf.cell(40, 12, "Custo (R$)", border=1, align='C', fill=True)
        pdf.cell(25, 12, "Estoque", border=1, align='C', fill=True)
        pdf.ln()

    cabecalho_tabela()

    # LISTAGEM DOS INSUMOS
    pdf.set_font("Helvetica", '', 10)

    for i, insumo in enumerate(insumos):

        if pdf.get_y() + 10 > pdf.h - 15:
            pdf.add_page()
            cabecalho_tabela()
            pdf.set_font("Helvetica", '', 10)

        if i % 2 == 0:
            pdf.set_fill_color(*PDF_TEMA['fundo'])
        else:
            pdf.set_fill_color(*PDF_TEMA['superficie'])

        pdf.set_text_color(*PDF_TEMA['texto'])
        pdf.set_x(20)

        nome = str(insumo[0])

        if insumo[1] == 1:
            unidade = "Quilograma"
        elif insumo[1] == 2:
            unidade = "Grama"
        elif insumo[1] == 3:
            unidade = "Litros"
        elif insumo[1] == 4:
            unidade = "Mililitros"
        elif insumo[1] == 5:
            unidade = "Unidade"
        else:
            unidade = str(insumo[1])

        custo = f"{insumo[2]:.2f}".replace('.', ',')
        estoque = str(insumo[3])

        pdf.cell(65, 10, nome[:30], border=1, fill=True)
        pdf.cell(40, 10, unidade, border=1, align='C', fill=True)
        pdf.cell(40, 10, f"R$ {custo}", border=1, align='C', fill=True)
        pdf.cell(25, 10, estoque, border=1, align='C', fill=True)
        pdf.ln()

    # TOTAL DE INSUMOS
    if pdf.get_y() + 25 > pdf.h - 15:
        pdf.add_page()

    pdf.ln(8)
    pdf.set_x(20)
    pdf.set_fill_color(*PDF_TEMA['fundo'])
    pdf.set_text_color(*PDF_TEMA['acao'])
    pdf.set_font("Helvetica", 'B', 12)

    pdf.cell(
        170, 12,
        f"Total de insumos cadastrados: {len(insumos)}",
        border=1,
        align='C',
        fill=True
    )

    # RODAPÉ
    pdf.ln(10)
    pdf.set_text_color(*PDF_TEMA['legenda'])
    pdf.set_font("Helvetica", 'I', 9)
    pdf.cell(
        190, 10,
        "PreçoCerto - Relatório gerado automaticamente",
        align='C'
    )

    # GERAR PDF
    pdf_data = BytesIO(bytes(pdf.output()))
    return send_file(
        pdf_data,
        download_name="relatorio_insumos.pdf",
        as_attachment=True,
        mimetype='application/pdf'
    )





@app.route('/editar_produto/<int:id_produto>', methods=['GET', 'POST'])
def editar_produto(id_produto):
    user=session['id_usuario'];cursor=con.cursor()
    try:
        cursor.execute('SELECT id_produto,nome,margem_lucro,custo_total,sugestao,preco,lucro_unidade,version FROM produtos WHERE id_produto = ? AND id_usuario = ?', (id_produto,user))
        row=cursor.fetchone()
        if not row:abort(404)
        session['id_produto']=id_produto
        if request.method=='POST':
            business.version_check(row[7],request.form.get('_version'))
            name=request.form['nome'].strip().lower()
            cursor.execute('SELECT 1 FROM produtos WHERE nome = ? AND id_usuario = ? AND id_produto <> ?', (name,user,id_produto))
            if cursor.fetchone():raise ValueError('Produto já cadastrado.')
            cursor.execute('UPDATE produtos SET nome = ?, margem_lucro = ?, preco = ? WHERE id_produto = ? AND id_usuario = ?', (name,numero(request.form['lucro']),dinheiro(request.form['preco']),id_produto,user))
            recalcular_produtos(cursor,user)
            photo=request.files.get('foto_produto')
            if photo and photo.filename:salvar_foto(photo,f'produto{id_produto}.jpg')
            con.commit();flash('Produto atualizado.');return redirect(url_for('lista_produtos'))
        image=imagem_disponivel(f'uploads/produto{id_produto}.jpg','img/imagem-produto-sem.jpg')
        return render_template('editar_produto.html',produto=row,imagem=image)
    except business.StaleRecord:con.rollback();abort(409)
    except ValueError as exc:
        con.rollback();flash(str(exc),'erro');return redirect(url_for('editar_produto',id_produto=id_produto))
    finally:cursor.close()

@app.route('/deletar_produto/<int:id>', methods=['POST'])
def deletar_produto(id):
    return delete_owned(id,'product')


@app.route('/deletar_produto_home/<int:id>', methods=['POST'])
def deletar_produto_home(id):
    return delete_owned(id,'product')


@app.route('/adicionar_insumo_produto')
def adicionar_insumo_produto(): #PAGINA DO +

    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))
    if 'id_produto' not in session:
        flash('Produto não encontrado')
        return redirect(url_for('adicionar_produto'))

    id_produto = session['id_produto']
    id_usuario = session['id_usuario']
    cursor = con.cursor()
    try:
        cursor.execute("""
            SELECT nome, margem_lucro, preco, sugestao, lucro_unidade, custo_total
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id_produto, id_usuario))   #INFORMAÇÕES JÁ DIGITADAS
        produtos = cursor.fetchone()

        if not produtos:
            flash('Produto não encontrado')
            return redirect(url_for('adicionar_produto'))

        return redirect(url_for('adicionando_insumo_produto'))
    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('adicionar_produto'))
    finally:
        cursor.close()




@app.route('/adicionando_insumo_produto')
def adicionando_insumo_produto():
    product_id=session.get('id_produto')
    if not product_id:return redirect(url_for('adicionar_produto'))
    cursor=con.cursor()
    try:
        cursor.execute('SELECT nome,margem_lucro,preco,sugestao,lucro_unidade,custo_total FROM produtos WHERE id_produto = ? AND id_usuario = ?', (product_id,session['id_usuario']))
        row=cursor.fetchone()
        if not row:abort(404)
        return render_template('adicionar_insumo_produto.html',produtos=row)
    finally:cursor.close()





@app.route('/inserir_insumos_produto/<int:id>', methods=['POST'])
def inserir_insumos_produto(id):
    product_id=request.form.get('id_produto',type=int)
    if not product_id:abort(400)
    return recipe_change(product_id,id,'insert')



@app.route('/lista_insumos_produto/<int:id_produto>')
def lista_insumos_produto(id_produto):

    # Confere se o usuário está conectado.
    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    # Pega o usuário atual e abre o banco.
    id_usuario = session['id_usuario']

    cursor = con.cursor()

    try:
        # Busca o produto desse usuário.
        cursor.execute("""
            SELECT id_produto, nome
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id_produto, id_usuario))

        produto = cursor.fetchone()

        if not produto:
            flash('Produto não encontrado!')
            return redirect(url_for('home'))
        session['id_produto'] = id_produto

        # Busca os insumos que fazem parte do produto.
        cursor.execute("""
            SELECT iu.id_insumos,
                   i.nome,
                   CASE iu.unidade
                       WHEN 1 THEN 'Quilograma'
                       WHEN 2 THEN 'Grama'
                       WHEN 3 THEN 'Litros'
                       WHEN 4 THEN 'Mililitro'
                       WHEN 5 THEN 'Unidade'
                       ELSE ''
                   END AS unidade,
                   i.custo_unitario,
                   i.estoque,
                   iu.quantidade,
                   i.unidade,
                   iu.unidade
            FROM INSUMOS_UTILIZADO iu
            LEFT JOIN INSUMOS i ON i.ID_INSUMOS = iu.ID_INSUMOS
            WHERE i.id_usuario = ?
              AND iu.id_produto = ?
            ORDER BY iu.id_insumos DESC
        """, (id_usuario, id_produto))

        # Guarda todos os insumos encontrados.
        insumos = cursor.fetchall()

        lista_insumos = []

        # Calcula o custo usado de cada insumo.
        for insumo in insumos:

            custo=custo_insumo(insumo[3],insumo[5],insumo[6],insumo[7])
            insumo=list(insumo)
            insumo[3]=dinheiro(custo)

            lista_insumos.append(insumo)

        # Procura a imagem do produto.
        imagem = f'uploads/produto{id_produto}.jpg'

        imagem = imagem_disponivel(imagem, 'img/imagem-produto-sem.jpg')

        # Abre a página com produto, insumos e imagem.
        return render_template(
            'lista_insumos_produto.html',
            produto=produto,
            insumos=lista_insumos,
            imagem=imagem
        )

    # Desfaz alterações e mostra erro se algo falhar.
    except HTTPException:
        raise
    except Exception as e:
        security.log_error('operation_failed',e)
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('home'))

    # Fecha o acesso ao banco.
    finally:
        cursor.close()
@app.route('/editar_insumos_produto/<int:id_produto>/<int:id_insumos>', methods=['GET', 'POST'])
def editar_insumos_produto(id_produto,id_insumos):
    if request.method=='POST':return recipe_change(id_produto,id_insumos,'update')
    cursor=con.cursor()
    try:
        product=business.product(cursor,session['id_usuario'],id_produto)
        cursor.execute('''SELECT iu.id_insumos,i.nome,iu.quantidade,iu.unidade,i.unidade,i.estoque,iu.version
            FROM insumos_utilizado iu JOIN insumos i ON i.id_insumos=iu.id_insumos
            WHERE iu.id_produto = ? AND iu.id_insumos = ? AND iu.id_usuario = ? AND i.id_usuario = ?''', (id_produto,id_insumos,session['id_usuario'],session['id_usuario']))
        row=cursor.fetchone()
        if not row:abort(404)
        return render_template('editar_insumos_produto.html',produto=product,insumo=row)
    except business.NotFound:abort(404)
    finally:cursor.close()
@app.route('/deletar_insumos_produto/<int:id>/<int:id_produto>', methods=['POST'])
def deletar_insumos_produto(id,id_produto):
    return recipe_change(id_produto,id,'delete')




def recipe_change(product_id,ingredient_id,mode):
    cursor=con.cursor()
    try:
        business.change_recipe(cursor,session['id_usuario'],product_id,ingredient_id,mode,
            request.form.get('quantidade'),request.form.get('unidade_uso',request.form.get('unidade')),request.form.get('_version'))
        con.commit();session['id_produto']=product_id;flash('Receita e estoque atualizados.')
        return redirect(url_for('lista_insumos_produto',id_produto=product_id))
    except business.NotFound:con.rollback();abort(404)
    except business.StaleRecord:con.rollback();abort(409)
    except ValueError as exc:
        con.rollback();flash(str(exc),'erro');return redirect(url_for('lista_insumos_produto',id_produto=product_id))
    finally:cursor.close()

def delete_owned(record_id,kind):
    cursor=con.cursor()
    try:
        if kind=='product':business.delete_product(cursor,session['id_usuario'],record_id)
        else:business.delete_ingredient(cursor,session['id_usuario'],record_id)
        con.commit();flash('Registro excluído.')
    except business.NotFound:con.rollback();abort(404)
    except ValueError as exc:con.rollback();flash(str(exc),'erro')
    finally:cursor.close()
    return redirect(url_for('lista_produtos' if kind=='product' else 'lista_insumos'))

@app.route('/minha_conta/exportar')
def export_account():
    from flask import jsonify
    from base64 import b64encode
    cursor=con.cursor();user=session['id_usuario']
    try:
        # Explicit allowlist; password hashes, sessions and recovery tokens are never exported.
        selections={
            'conta':'SELECT id_usuario,nome,email,mao_obra FROM usuario WHERE id_usuario = ?',
            'insumos':'SELECT id_insumos,nome,unidade,custo_unitario,estoque FROM insumos WHERE id_usuario = ?',
            'produtos':'SELECT id_produto,nome,margem_lucro,custo_total,sugestao,preco,lucro_unidade FROM produtos WHERE id_usuario = ?',
            'receitas':'SELECT id_produto,id_insumos,quantidade,unidade FROM insumos_utilizado WHERE id_usuario = ?',
            'historico':'SELECT id_insumos,nome_insumo,custo_anterior,custo_novo,data_alteracao FROM historico_custo_insumos WHERE id_usuario = ?'}
        data={'versao':1,'colunas':{'conta':['id','nome','email','mao_obra'],
            'insumos':['id','nome','unidade','custo_unitario','estoque'],
            'produtos':['id','nome','acrescimo_percentual','custo_total','sugestao','preco','lucro_sobre_custo_percentual'],
            'receitas':['id_produto','id_insumos','quantidade','unidade'],
            'historico':['id_insumos','nome_insumo','custo_anterior','custo_novo','data_alteracao']}}
        for key,sql in selections.items():
            cursor.execute(sql,(user,));data[key]=[list(row) for row in cursor.fetchall()]
        cursor.execute('SELECT caminho,dados FROM arquivos WHERE id_usuario = ?', (user,))
        data['imagens']=[{'caminho':name,'jpeg_base64':b64encode(bytes(raw)).decode('ascii')} for name,raw in cursor.fetchall()]
        response=jsonify(data)
        response.headers['Content-Disposition']='attachment; filename="precocerto-meus-dados.json"'
        return response
    finally:cursor.close()

if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', threaded=False)
