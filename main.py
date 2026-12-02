from flask import Flask, render_template, request, flash, redirect, url_for, session, send_file
import fdb
from database import connect as connect_postgres
from custos import recalcular_produtos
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
    # Aceita o formato brasileiro e rejeita NaN/infinito antes de chegar ao SQL.
    texto = str(valor).strip().replace('R$', '').replace(' ', '')
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    resultado = float(texto)
    if not math.isfinite(resultado):
        raise ValueError('Número inválido')
    return resultado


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
    publicos = {'index', 'cadastro_usu', 'cadastrar', 'login_usu', 'static'}
    if request.endpoint == 'static' and request.view_args.get('filename', '').startswith('uploads/') and (os.environ.get('DATABASE_URL') or os.environ.get('PGHOST')):
        if 'id_usuario' not in session:
            abort(404)
        cursor = con.cursor()
        try:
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
            for campo in ('unidade', 'unidade_uso'):
                if campo in request.form and request.form[campo] not in ('1', '2', '3', '4', '5'):
                    raise ValueError('Selecione uma unidade válida.')
            for campo in ('foto_perfil', 'foto_produto'):
                arquivo = request.files.get(campo)
                if arquivo and arquivo.filename:
                    with Image.open(arquivo) as imagem:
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
    return (8 <= len(senha.encode('utf-8')) <= 72
            and any(c.isupper() for c in senha)
            and any(c.islower() for c in senha)
            and any(c.isdigit() for c in senha)
            and any(not c.isalnum() and not c.isspace() for c in senha))


@app.route('/cadastrar', methods=['POST'])  # ROTA QUE REALIZA O CADASTRO
def cadastrar():
    nome = request.form['nome'].strip().lower()
    email = request.form['email'].strip().lower()
    senha = request.form['senha']
    mao_obra = request.form['mao-de-obra']

    if not nome:
        flash("O campo nome não pode estar vazio")
        return redirect(url_for('cadastro_usu'))

    if not mao_obra:  # SE A MÃO DE OBRA NÃO TIVER SIDO INFORMADA
        flash("Mão de obra não informada!")
        return redirect(url_for('cadastro_usu'))

    mao_obra = numero(mao_obra)  # CONVERSÃO DE STRING PARA NÚMERO

    # SE A SENHA INSERIDA NÃO ATINGIR TODOS OS REQUISITOS PARA SENHA FORTE
    if not senha_forte(senha):
        flash(
            "Senha fraca! Precisa conter 8 ou mais caracteres, pelo menos uma letra maiúscula, um número e um caracter especial")
        return redirect(url_for('cadastro_usu'))

    cursor = con.cursor()  # ABRINDO O CURSOR

    try:  # TRATAMENTO DE ERRO

        # SELECIONA O USUARIO QUE POSSUI ESTE EMAIL DIGITADO
        cursor.execute("""SELECT 1
                          FROM usuario u
                          WHERE LOWER(email) = ?""", (email,))

        # CONFERFE SE JÁ TEM ESTE EMAIL CADASTRADO E PEGA SOMENTE ELE
        confere_email = cursor.fetchone()

        if confere_email:  # SE JA TIVER ESTE EMAIL CADASTRADO
            flash('Erro: Email já cadastrado')
            return redirect(url_for('cadastro_usu'))

        if mao_obra < 0:  # SE A MÃO DE OBRA NÃO TIVER SIDO INFORMADA
            flash("Mão de obra não pode ser negativa!")
            return redirect(url_for('cadastro_usu'))

        # GERA CRIPITOGRAFIA DE SENHA
        senha_hash = bcrypt.generate_password_hash(senha).decode('utf-8')

        # EXECUÇÃO DO INSERT - CADASTRO DO USUÁRIO
        cursor.execute(""" INSERT INTO usuario (nome, email, senha, mao_obra, tentativas)
                           VALUES (?, ?, ?, ?, ?) returning id_usuario""", (nome, email, senha_hash, mao_obra, 0))

        id_usuario = cursor.fetchone()[0]
        # Soma o custo de cada insumo. Divide por 1000 quando a receita
        # usa g/ml e o insumo foi comprado em kg/l.
        cursor.execute("""
                       INSERT INTO senhas_utilizadas (id_usuario, senha)
                       VALUES (?, ?)
                       """, (id_usuario, senha_hash))



        con.commit()  # SALVA AS INFORMAÇÕES
        flash("Usuário cadastrado com sucesso")
        return redirect(url_for('login_usu'))


    except Exception as e:  # SE ACONTECER ALGUM ERRO
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        con.rollback()  # CANCELA AS MODIFICAÇÕES QUE CAUSARIAM ERRO
        return redirect(url_for('cadastro_usu'))

    finally:
        cursor.close()  # FECHA A CONVERSA COM O BANCO


# ROTA QUE REALIZA O LOGIN DE USUÁRIO
@app.route('/login_usu', methods=['GET', 'POST'])
def login_usu():
    if request.method == 'GET':  # SE A PÁGINA DE LOGIN FOI ACESSADA
        return render_template('login.html')

    email = request.form['email'].strip().lower()
    senha = request.form['senha']

    cursor = con.cursor()  # ABRINDO O CURSOR
    try:
        # SELECIONA OS DADOS QUE PERTENCEM AO EMAIL INSERIDO
        cursor.execute("""SELECT id_usuario, nome, senha, tentativas
                          FROM usuario u
                          WHERE LOWER(u.email) = ? """, (email,))

        # CONFERFE SE JÁ TEM ESTES DADOS DE USUÁRIO CADASTRADO E PEGA SOMENTE ELE
        usuario = cursor.fetchone()

        if not usuario:  # SE NÃO TIVER ESTE USUÁRIO CADASTRADO
            flash("Usuário não encontrado")
            return redirect(url_for('login_usu'))

        # ARMAZENAMENTO DOS CAMPOS DE LOGIN NA VARIAVEL
        id_usuario, nome, senha_hash, tentativas = usuario

        # SE A QUANTIDADE TENTATIVAS DE LOGIN FOR MAIOR
        if tentativas >= 3:
            flash("Usuário Inativo")
            return redirect(url_for('login_usu'))

        if usuario:  # SE ESTE USUÁRIO ESTIVER CADASTRADO
            if bcrypt.check_password_hash(senha_hash,
                                          senha):  # VERIFICA SE A SENHA INSERIDA É IGUAL A QUE FOI CADASTRADA

                # ATUALIZA O NUMERO DE TENTATIVAS PARA ZERO, APOS ACERTAR A SENHA DE USUÁRIO
                cursor.execute("""UPDATE usuario
                                  set tentativas = 0
                                  where id_usuario = ?""", (id_usuario,))

                con.commit()  # SALVA AS INFORMAÇÕES

                session.clear()
                session['id_usuario'] = id_usuario  # GUARDA O ID DOS USUÁRIOS LOGADOS
                session['usuario_nome'] = nome  # GUARDA O NOME DOS USUÁRIOS LOGADOS

                flash('Conta logada')
                return redirect(url_for('home'))

            else:

                # ATUALIZA O NÚMERO DE TENTATIVAS (de um em um) A CADA VEZ QUE ERRAR A SENHA DE CADASTRO
                cursor.execute("""UPDATE usuario
                                  set tentativas = tentativas + 1
                                  where id_usuario = ?""", (id_usuario,))

                con.commit()  # SALVA AS INFORMAÇÕES

                # SE O NÚMERO DE TENTATIVAS FOI MAIOR OU IGUAL A 3
                if tentativas + 1 >= 3:
                    flash('Você passou de 3 tentativas! Sua conta foi bloqueada.')
                else:  # SE AS TENTATIVAS MÁXIMAS AINDA NÃO FOREM ATINGIDAS
                    flash('Email ou senha inválida')
                return redirect(url_for('login_usu'))
        return render_template('login.html')

    except Exception as e:  # SE ACONTECER ALGUM ERRO
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        con.rollback()  # CANCELA AS MODIFICAÇÕES QUE CAUSARIAM ERRO
        return redirect(url_for('login_usu'))
    finally:
        cursor.close()  # FECHA A CONVERSA COM O BANCO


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



    except Exception as e:  # SE ACONTECER ALGUM ERRO
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('home'))

    finally:
        cursor.close()  # FECHA A CONVERSA COM O BANCO


# ROTA QUE DIRECIONA PARA A PÁGINA EDITAR PERFIL
@app.route('/editar_perfil/<int:id>', methods=['GET', 'POST'])
def editar_perfil(id):
    if id != session['id_usuario']:
        abort(403)

    cursor = con.cursor()
    try:
        # SELECIONA OS DADOS QUE PERTENCEM AQUELE ID DE USUÁRIO
        cursor.execute("""SELECT id_usuario, nome, email, senha, mao_obra
                          from usuario
                          WHERE ID_usuario = ?""", (id,))

        # CONFERFE SE JÁ TEM ESTE USUÁRIO CADASTRADO E PEGA SOMENTE ELE
        usuario = cursor.fetchone()

        if not usuario:  # SE ESTE USUÁRIO NÃO EXISTIR
            flash('Usuário não encontrado')
            return redirect(url_for('index'))

        # ARMAZENAMENTO DOS CAMPOS NA VARIAVEL
        id_usuario, nome, email, senha_atual, mao_obra = usuario

        # ENVIO DOS DADOS INSERIDOS
        if request.method == 'POST':
            nome = request.form['nome'].strip().lower()
            email = request.form['email'].strip().lower()
            nova_senha = request.form['senha'].strip()
            mao_obra = request.form['mao_obra']

            if not nome:
                flash("O campo nome não pode estar vazio")

                return redirect(url_for('editar_perfil', id=id_usuario))

            # SELECIONA AS SENHAS ANTIGAS DO USUÁRIO (da mais recente pra mais antiga)
            cursor.execute("""SELECT first 3 senha
                              FROM senhas_utilizadas
                              WHERE id_usuario = ?
                                order by id_senhas_utilizadas desc
                           """, (id_usuario,))

            # CONFERE E PEGA TODAS AS SENHAS QUE PERTENCEM AO USUÁRIO
            senhas_antigas = cursor.fetchall()


            # VERIFICAÇÃO DAS 3 ÚLTIMAS SENHAS
            #contador = 0  # CONTROLE DE QUANTAS SENHAS FORAM VERIFICADAS

            # SELECIONA O USUARIO QUE POSSUI ESTE NOVO EMAIL DIGITADO
            cursor.execute("""SELECT id_usuario
                              FROM usuario
                              WHERE LOWER(email) = ? """, (email,))

            # CONFERFE SE JÁ TEM ESTE EMAIL CADASTRADO E PEGA SOMENTE ELE
            email_ja_cadastrado = cursor.fetchone()

            if email_ja_cadastrado:  # SE JA TIVER ESTE EMAIL CADASTRADO EM ALGUM USUÁRIO
                if email_ja_cadastrado[0] != id_usuario:  # SE ESSE EMAIL PERTENCE A UM ID DIFERENTE DESTE USUÁRIO
                    flash('Erro: Email já utilizado por outro usuário')

                    return redirect(url_for('editar_perfil', id=id_usuario))

            # ANALISA UMA SENHA ANTIGA POR VEZ, ENTRE TODAS AS VERIFICADAS
            for senha_antiga in senhas_antigas:

                    # VERIFICA SE A NOVA SENHA É IGUAL A UMA DAS QUE FORAM CADASTRADAS
                if bcrypt.check_password_hash(senha_antiga[0], nova_senha):
                    flash('Você não pode usar uma das últimas 3 senhas.')

                    return redirect(url_for('editar_perfil', id=id_usuario))



            # GUARDA A SENHA ATUAL NA TABELA
            if nova_senha:
                cursor.execute("""
                               INSERT INTO senhas_utilizadas (id_usuario, senha)
                               VALUES (?, ?)""", (id_usuario, senha_atual))

            if nova_senha == "":
                senha_hash = senha_atual
            else:
                if not senha_forte(nova_senha):
                    flash("Senha fraca")
                    return redirect(url_for('perfil'))

                # GERA CRIPITOGRAFIA DA NOVA SENHA
                senha_hash = bcrypt.generate_password_hash(nova_senha).decode('utf-8')

            # ALTERAÇÃO/ EDIÇÃO DOS DADOS DO USUÁRIO
            cursor.execute(""" UPDATE usuario
                               SET nome     = ?,
                                   email    = ?,
                                   senha    = ?,
                                   mao_obra = ?
                               where id_usuario = ?""", (nome, email, senha_hash, mao_obra, id))

            session['usuario_nome'] = nome
            recalcular_produtos(cursor, id_usuario)

            con.commit()  # SALVA AS INFORMAÇÕES



            # Pega e salva a nova foto enviada no formulário.
            foto_perfil = request.files.get('foto_perfil')
            if foto_perfil and foto_perfil.filename:
                salvar_foto(foto_perfil, f'perfil{id_usuario}.jpg')

            con.commit()
            flash("Usuário editado com sucesso")
            return redirect(url_for('perfil'))

        # Procura a foto atual para mostrar na tela.
        imagem = f'uploads/perfil{id_usuario}.jpg'
        imagem = imagem_disponivel(imagem, 'img/icone_perfil_aqua.png')



        # REDIRECIONAMENTO PARA A PÁGINA 'EDITAR PERFIL'
        return render_template('editar_perfil.html', usuario=usuario, imagem=imagem)



    except Exception as e:  # SE ACONTECER ALGUM ERRO
        con.rollback()  # CANCELA AS INFORMAÇÕES
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('perfil'))


    finally:
        cursor.close()  # FECHA A CONVERSA COM O BANCO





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
        total += float(valor[0])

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
@app.route('/logout')
def logout():
    if 'id_usuario' in session:  # SE O USUÁRIO ESTIVER NA SESSÃO - LOGADO
        session.pop('id_usuario', None)  # REMOVER O USUARIO/ID DA LISTA
        session.pop('usuario_nome', None)
        flash('Logout com sucesso')

    else:
        flash('Nenhuma conta está logada')

    return redirect(url_for('login_usu'))  # REDIRECIONA PARA PAGINA DE LOGIN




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

    except Exception as e:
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

        con.commit()

        session['id_produto'] = id_produto

        flash("Produto cadastrado com sucesso!")
        return redirect(url_for('adicionar_insumo_produto'))

    except Exception as e:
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

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    try:
        cursor.execute("""
            SELECT id_insumos, nome, unidade, custo_unitario, estoque
            FROM insumos
            WHERE id_insumos = ? AND id_usuario = ?
        """, (id, id_usuario))

        insumos = cursor.fetchone()

        if not insumos:
            flash("Insumo não encontrado!")
            return redirect(url_for('pagina_insumos'))

        if request.method == 'POST':

            nome = request.form['nome'].strip().lower()
            unidade = int(request.form['unidade'])
            custo_unitario = numero(request.form['custo_unitario'])
            estoque = numero(request.form['estoque'])

            if not nome:
                flash("O nome não pode estar vazio!")
                return redirect(url_for('editar_insumo', id=id))

            if unidade not in (1, 2, 3, 4, 5):
                flash("Unidade inválida!")
                return redirect(url_for('editar_insumo', id=id))

            if custo_unitario <= 0 or estoque < 0:
                flash("Custo ou estoque inválido!")
                return redirect(url_for('editar_insumo', id=id))

            cursor.execute("""
                SELECT 1 FROM insumos
                WHERE nome = ? AND id_usuario = ? AND id_insumos <> ?
            """, (nome, id_usuario, id))

            if cursor.fetchone():
                flash("Insumo já cadastrado!")
                return redirect(url_for('editar_insumo', id=id))

            # Guarda o custo atual antes de atualizar o insumo.
            custo_anterior = float(insumos[3])

            # Registra no histórico somente quando o custo muda.
            if round(custo_anterior, 2) != round(custo_unitario, 2):

                cursor.execute("""
                    INSERT INTO historico_custo_insumos
                    (id_insumos, id_usuario, nome_insumo,
                     custo_anterior, custo_novo)
                    VALUES (?, ?, ?, ?, ?)
                """, (id, id_usuario, nome,
                      custo_anterior, custo_unitario))

            # ATUALIZA O INSUMO
            cursor.execute("""
                UPDATE insumos
                SET nome = ?, unidade = ?, custo_unitario = ?, estoque = ?
                WHERE id_insumos = ? AND id_usuario = ?
            """, (nome, unidade, custo_unitario, estoque, id, id_usuario))

            recalcular_produtos(cursor, id_usuario)
            con.commit()

            flash("Insumo editado com sucesso!")
            return redirect(url_for('pagina_insumos'))

        return render_template('editar_insumo.html', insumo=insumos)

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('pagina_insumos'))

    finally:
        cursor.close()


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

    except Exception as e:
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('pagina_insumos'))

    finally:
        cursor.close()


@app.route('/deletar_insumo_home/<int:id>', methods=['POST'])
def deletar_insumo_home(id):
    cursor = con.cursor()

    try:
        cursor.execute('SELECT 1 FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (id, session['id_usuario']))
        if not cursor.fetchone():
            return render_template('erro.html', mensagem='Registro não encontrado.'), 404

        cursor.execute("""SELECT 1 FROM insumos_utilizado
                          WHERE id_insumos = ?""", (id,))

        insumo_utilizado = cursor.fetchone()

        if insumo_utilizado:
            flash("Erro: Este insumo está vinculado a um produto!")
            return redirect(url_for("home"))

        cursor.execute("""DELETE FROM insumos WHERE id_insumos = ?""", (id,))
        con.commit()

        flash("Insumo deletado com sucesso!")
        return redirect(url_for("home"))

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for("home"))

    finally:
        cursor.close()


@app.route('/deletar_insumo/<int:id>', methods=['POST'])
def deletar_insumo(id):
    cursor = con.cursor()

    try:
        cursor.execute('SELECT 1 FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (id, session['id_usuario']))
        if not cursor.fetchone():
            return render_template('erro.html', mensagem='Registro não encontrado.'), 404

        cursor.execute("""SELECT 1 FROM insumos_utilizado
                          WHERE id_insumos = ?""", (id,))

        insumo_utilizado = cursor.fetchone()

        if insumo_utilizado:
            flash("Erro: Este insumo está vinculado a um produto!")
            return redirect(url_for("pagina_insumos"))

        cursor.execute("""DELETE FROM insumos WHERE id_insumos = ?""", (id,))
        con.commit()

        flash("Insumo deletado com sucesso!")
        return redirect(url_for("pagina_insumos"))

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for("pagina_insumos"))

    finally:
        cursor.close()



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

    except Exception as e:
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

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    try:
        cursor.execute("""
            SELECT id_produto, nome, margem_lucro, custo_total,
                   sugestao, preco, lucro_unidade
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id_produto, id_usuario))

        produtos = cursor.fetchone()

        if not produtos:
            flash("Produto não encontrado!")
            return redirect(url_for('pagina_produtos'))

        # Define o caminho da foto atual do produto.
        session['id_produto'] = id_produto
        imagem = f'uploads/produto{id_produto}.jpg'

        if request.method == 'POST':

            nome = request.form['nome'].strip().lower()
            margem_lucro = numero(request.form['lucro'])
            preco = numero(request.form['preco'])

            if margem_lucro < 0:
                flash("Margem de lucro não pode ter um valor negativo!")
                return redirect(url_for('editar_produto', id_produto=id_produto))

            if preco <= 0:
                flash("Preço deve ser maior que zero!")
                return redirect(url_for('editar_produto', id_produto=id_produto))

            cursor.execute("""
                SELECT 1
                FROM produtos
                WHERE nome = ? AND id_usuario = ? AND id_produto != ?
            """, (nome, id_usuario, id_produto))

            if cursor.fetchone():
                flash("Erro: Produto já cadastrado!")
                return redirect(url_for('editar_produto', id_produto=id_produto))

            custo_total = float(produtos[3] or 0)
            sugestao = round(custo_total * (1 + margem_lucro / 100), 2)

            if custo_total > 0:
                lucro_unidade = round(((preco - custo_total) / custo_total) * 100, 2) if custo_total > 0 else 0
            else:
                lucro_unidade = 0

            cursor.execute("""
                UPDATE produtos
                SET nome = ?,
                    margem_lucro = ?,
                    preco = ?,
                    sugestao = ?,
                    lucro_unidade = ?
                WHERE id_produto = ? AND id_usuario = ?
            """, (nome, margem_lucro, preco, sugestao,
                  lucro_unidade, id_produto, id_usuario))

            # Pega e salva uma nova foto, se foi enviada.
            foto_produto = request.files.get('foto_produto')

            if foto_produto and foto_produto.filename:
                salvar_foto(foto_produto, f'produto{id_produto}.jpg')

            con.commit()

            if lucro_unidade < 0:
                flash("Atenção! Este produto está dando prejuízo!")

            flash("Produto editado com sucesso!")
            return redirect(url_for('pagina_produtos'))

        imagem = imagem_disponivel(imagem, 'img/imagem-produto-sem.jpg')

        return render_template(
            'editar_produto.html',
            produto=produtos,
            imagem=imagem
        )

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('pagina_produtos'))

    finally:
        cursor.close()

@app.route('/deletar_produto/<int:id>', methods=['POST'])
def deletar_produto(id):
    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    try:
        cursor.execute("""
            SELECT id_produto
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id, id_usuario))

        if not cursor.fetchone():
            flash("Produto não encontrado!")
            return redirect(url_for('pagina_produtos'))

        # Busca os insumos utilizados pelo produto.
        cursor.execute("""
            SELECT i.id_insumos, i.estoque, i.unidade, iu.quantidade
            FROM insumos_utilizado iu
            INNER JOIN insumos i ON i.id_insumos = iu.id_insumos
            WHERE iu.id_produto = ?
            AND i.id_usuario = ?
        """, (id, id_usuario))

        insumos = cursor.fetchall()

        # Devolve as quantidades ao estoque.
        for insumo in insumos:
            id_insumo = insumo[0]
            estoque = float(insumo[1] or 0)
            unidade = insumo[2]
            quantidade = float(insumo[3] or 0)

            if unidade == 1 or unidade == 3:
                quantidade_estoque = quantidade / 1000
            else:
                quantidade_estoque = quantidade

            novo_estoque = estoque + quantidade_estoque

            cursor.execute("""
                UPDATE insumos
                SET estoque = ?
                WHERE id_insumos = ?
                AND id_usuario = ?
            """, (novo_estoque, id_insumo, id_usuario))

        # Exclui os insumos utilizados na receita.
        cursor.execute("""
            DELETE FROM insumos_utilizado
            WHERE id_produto = ?
        """, (id,))

        # Exclui o produto.
        cursor.execute("""
            DELETE FROM produtos
            WHERE id_produto = ?
            AND id_usuario = ?
        """, (id, id_usuario))

        con.commit()
        flash("Produto deletado e quantidades devolvidas ao estoque!")

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')

    finally:
        cursor.close()

    return redirect(url_for('pagina_produtos'))


@app.route('/deletar_produto_home/<int:id>', methods=['POST'])
def deletar_produto_home(id):
    resposta = deletar_produto(id)
    if resposta.status_code == 302:
        return redirect(url_for('home'))
    return resposta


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
    except Exception as e:
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('adicionar_produto'))
    finally:
        cursor.close()




@app.route('/adicionando_insumo_produto')
def adicionando_insumo_produto():

    # Confere se o usuário e o produto estão na sessão.
    if 'id_usuario' not in session:
        return redirect(url_for('login_usu'))

    if 'id_produto' not in session:
        return redirect(url_for('adicionar_produto'))

    # Pega os identificadores e abre o banco.
    id_usuario = session['id_usuario']
    id_produto = session['id_produto']

    cursor = con.cursor()

    try:
        # Busca o valor da mão de obra.
        cursor.execute("""
            SELECT mao_obra FROM usuario
            WHERE id_usuario = ?
        """, (id_usuario,))
        usuario = cursor.fetchone()

        # Busca os dados do produto atual.
        cursor.execute("""
            SELECT nome, margem_lucro, preco
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id_produto, id_usuario))

        produto = cursor.fetchone()

        if not usuario or not produto:
            flash('Usuário ou produto não encontrado!')
            return redirect(url_for('home'))

        # Busca custos, quantidades e unidades dos insumos.
        cursor.execute("""
            SELECT i.custo_unitario, iu.quantidade,
                   i.unidade, iu.unidade
            FROM insumos_utilizado iu
            INNER JOIN insumos i ON i.id_insumos = iu.id_insumos
            WHERE iu.id_produto = ?
        """, (id_produto,))

        insumos = cursor.fetchall()

        # Soma o custo dos insumos usados no produto.
        total_insumos = 0

        for insumo in insumos:
            custo = float(insumo[0])
            quantidade = float(insumo[1])
            unidade_insumo = insumo[2]
            unidade_usada = insumo[3]

            # Ajusta o custo conforme as unidades usadas.
            if unidade_insumo == 1 and unidade_usada == 2:
                total_insumos += custo * quantidade / 1000

            elif unidade_insumo == 3 and unidade_usada == 4:
                total_insumos += custo * quantidade / 1000

            elif unidade_insumo == unidade_usada:
                total_insumos += custo * quantidade

            else:
                flash('Unidade incompatível com o insumo!')
                return redirect(url_for('adicionar_insumo_produto'))

        # Usa zero se a mão de obra não estiver preenchida.
        mao_obra = float(usuario[0] or 0)

        # Calcula custo total, preço sugerido e lucro.
        custo_total = round(total_insumos + mao_obra, 2)

        margem = float(produto[1])
        preco = float(produto[2])

        sugestao = round(custo_total + (custo_total * margem / 100), 2)

        lucro_unidade = round(((preco - custo_total) / custo_total) * 100, 2) if custo_total > 0 else 0
        #Lucro vai ser negativo se o preço de venda é menor que custo total
        #Lucro vai ser positivo se o preço de venda é maior que custo total

        if lucro_unidade < 0:
            flash('Cuidado! Este produto está dando prejuizo!', 'erro')

        # Atualiza os valores calculados no produto.
        cursor.execute("""
            UPDATE produtos
            SET custo_total = ?,
                sugestao = ?,
                lucro_unidade = ?
            WHERE id_produto = ? AND id_usuario = ?
        """, (custo_total, sugestao, lucro_unidade,
              id_produto, id_usuario))

        # Salva as alterações no banco.
        con.commit()

        produtos = (produto[0], margem, preco,
                    sugestao, lucro_unidade, custo_total)

        # Mostra os dados atualizados na página.
        return render_template(
            'adicionar_insumo_produto.html',
            produtos=produtos
        )

    # Desfaz alterações se ocorrer algum erro.
    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('adicionar_insumo_produto'))

    # Fecha o acesso ao banco.
    finally:
        cursor.close()





@app.route('/inserir_insumos_produto/<int:id>', methods=['POST'])
def inserir_insumos_produto(id):

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    if 'id_produto' not in session:
        flash("Produto não selecionado!")
        return redirect(url_for('pagina_produtos'))

    # Pega os identificadores e abre o banco.
    id_usuario = session['id_usuario']
    id_produto = session['id_produto']

    cursor = con.cursor()

    try:
        cursor.execute('SELECT 1 FROM produtos WHERE id_produto = ? AND id_usuario = ?', (session['id_produto'], session['id_usuario']))
        if not cursor.fetchone():
            return render_template('erro.html', mensagem='Registro não encontrado.'), 404

        # Verifica se o insumo já está no produto.
        cursor.execute("""
            SELECT 1
            FROM insumos_utilizado
            WHERE id_produto = ? AND id_insumos = ?
        """, (id_produto, id))

        insumo_utilizado = cursor.fetchone()

        if insumo_utilizado:
            flash("Erro: Insumo já inserido!")
            return redirect(url_for('adicionando_insumo_produto'))

        # Busca o estoque e a unidade cadastrados.
        cursor.execute("""
            SELECT estoque, unidade
            FROM insumos
            WHERE id_insumos = ? AND id_usuario = ?
        """, (id, id_usuario))

        insumo = cursor.fetchone()

        if not insumo:
            flash("Insumo não encontrado!")
            return redirect(url_for('pesquisa_insumos'))

        # Separa o estoque e a unidade.
        estoque = float(insumo[0])
        unidade_estoque = int(insumo[1])

        # Pega a quantidade e unidade informadas.
        quantidade_digitada = numero(request.form['quantidade'])
        unidade_receita = int(request.form['unidade_uso'])

        if quantidade_digitada <= 0:
            flash("A quantidade deve ser maior que zero!")
            return redirect(url_for('pesquisa_insumos'))

        # Confere se as unidades podem ser usadas juntas.
        if unidade_estoque in (1, 2) and unidade_receita not in (1, 2):
            flash("Use kg ou g para este insumo!")
            return redirect(url_for('pesquisa_insumos'))

        if unidade_estoque in (3, 4) and unidade_receita not in (3, 4):
            flash("Use litros ou ml para este insumo!")
            return redirect(url_for('pesquisa_insumos'))

        if unidade_estoque == 5 and unidade_receita != 5:
            flash("Use unidade para este insumo!")
            return redirect(url_for('pesquisa_insumos'))

        # Converte kg para g e litros para ml.
        if unidade_receita == 1 or unidade_receita == 3:
            quantidade_base = quantidade_digitada * 1000
            unidade_base = unidade_receita + 1
        else:
            quantidade_base = quantidade_digitada
            unidade_base = unidade_receita

        # Confere se a quantidade convertida é inteira.
        if not quantidade_base.is_integer():
            flash("A quantidade convertida precisa ser um número inteiro!")
            return redirect(url_for('pesquisa_insumos'))

        quantidade = int(quantidade_base)

        # Ajusta a quantidade para a unidade do estoque.
        if unidade_estoque == 1 or unidade_estoque == 3:
            quantidade_estoque = quantidade / 1000
        else:
            quantidade_estoque = quantidade

        # Confere se há estoque suficiente.
        if quantidade_estoque > estoque:
            flash("Quantidade insuficiente no estoque!")
            return redirect(url_for('pesquisa_insumos'))

        # Adiciona o insumo à receita do produto.
        cursor.execute("""
            INSERT INTO insumos_utilizado
            (quantidade, unidade, id_insumos, id_produto)
            VALUES (?, ?, ?, ?)
        """, (quantidade, unidade_base, id, id_produto))

        # Desconta do estoque a quantidade usada.
        cursor.execute("""
            UPDATE insumos
            SET estoque = estoque - ?
            WHERE id_insumos = ? AND id_usuario = ?
        """, (quantidade_estoque, id, id_usuario))

        # Confirma as alterações no banco.
        con.commit()

        flash("Insumo inserido com sucesso!")
        return redirect(url_for('adicionando_insumo_produto'))

    # Desfaz alterações se ocorrer um erro.
    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('pesquisa_insumos'))

    # Fecha o acesso ao banco.
    finally:
        cursor.close()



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

            custo = float(insumo[3])
            quantidade = float(insumo[5])

            unidade_cadastro = insumo[6]
            unidade_utilizada = insumo[7]

            # Ajusta o custo quando as unidades são diferentes.
            if unidade_cadastro == 1 and unidade_utilizada == 2:
                custo = custo * quantidade / 1000

            elif unidade_cadastro == 3 and unidade_utilizada == 4:
                custo = custo * quantidade / 1000

            elif unidade_cadastro == unidade_utilizada:
                custo = custo * quantidade

            insumo = list(insumo)
            insumo[3] = round(custo, 2)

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
    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('home'))

    # Fecha o acesso ao banco.
    finally:
        cursor.close()
@app.route('/editar_insumos_produto/<int:id_produto>/<int:id_insumos>', methods=['GET', 'POST'])
def editar_insumos_produto(id_produto, id_insumos):

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    try:

        # BUSCA O PRODUTO
        cursor.execute("""
            SELECT id_produto, nome
            FROM produtos
            WHERE id_produto = ? AND id_usuario = ?
        """, (id_produto, id_usuario))

        produto = cursor.fetchone()

        if not produto:
            flash("Produto não encontrado!")
            return redirect(url_for('home'))

        # BUSCA O INSUMO DO PRODUTO
        cursor.execute("""
            SELECT iu.id_insumos, i.nome, iu.quantidade,
                   iu.unidade, i.unidade, i.estoque
            FROM insumos_utilizado iu
            INNER JOIN insumos i ON i.id_insumos = iu.id_insumos
            WHERE iu.id_produto = ?
            AND iu.id_insumos = ?
            AND i.id_usuario = ?
        """, (id_produto, id_insumos, id_usuario))

        insumo = cursor.fetchone()

        if not insumo:
            flash("Insumo não encontrado!")
            return redirect(url_for(
                'lista_insumos_produto',
                id_produto=id_produto
            ))

        if request.method == 'POST':

            quantidade = numero(request.form['quantidade'])
            unidade = int(request.form['unidade'])

            if quantidade <= 0:
                flash("A quantidade deve ser maior que zero!")
                return redirect(url_for(
                    'editar_insumos_produto',
                    id_produto=id_produto,
                    id_insumos=id_insumos
                ))

            quantidade_antiga = float(insumo[2])
            unidade_antiga = int(insumo[3])

            unidade_estoque = int(insumo[4])
            estoque_atual = float(insumo[5])

            # QUANTIDADE ANTIGA
            if unidade_antiga in (1, 3):
                quantidade_antiga_base = quantidade_antiga * 1000
            else:
                quantidade_antiga_base = quantidade_antiga

            # NOVA QUANTIDADE
            if unidade in (1, 3):
                quantidade_nova_base = quantidade * 1000
                unidade_base = unidade + 1
            else:
                quantidade_nova_base = quantidade
                unidade_base = unidade

            # TIPO DO INSUMO
            if unidade_estoque in (1, 2):
                tipo_estoque = 'peso'

            elif unidade_estoque in (3, 4):
                tipo_estoque = 'volume'

            else:
                tipo_estoque = 'unidade'

            # TIPO ESCOLHIDO
            if unidade_base in (1, 2):
                tipo_receita = 'peso'

            elif unidade_base in (3, 4):
                tipo_receita = 'volume'

            else:
                tipo_receita = 'unidade'

            if tipo_estoque != tipo_receita:
                flash("A unidade escolhida não é compatível com o insumo!")
                return redirect(url_for(
                    'editar_insumos_produto',
                    id_produto=id_produto,
                    id_insumos=id_insumos
                ))

            # CONVERTE PARA UNIDADE DO ESTOQUE
            if unidade_estoque in (1, 3):
                quantidade_antiga_estoque = quantidade_antiga_base / 1000
                quantidade_nova_estoque = quantidade_nova_base / 1000
            else:
                quantidade_antiga_estoque = quantidade_antiga_base
                quantidade_nova_estoque = quantidade_nova_base

            # ATUALIZA ESTOQUE
            estoque_final = (
                estoque_atual
                + quantidade_antiga_estoque
                - quantidade_nova_estoque
            )

            if estoque_final < 0:
                flash("Estoque insuficiente para essa quantidade!")
                return redirect(url_for(
                    'editar_insumos_produto',
                    id_produto=id_produto,
                    id_insumos=id_insumos
                ))

            cursor.execute("""
                UPDATE insumos
                SET estoque = ?
                WHERE id_insumos = ? AND id_usuario = ?
            """, (estoque_final, id_insumos, id_usuario))

            # ATUALIZA QUANTIDADE DO INSUMO
            cursor.execute("""
                UPDATE insumos_utilizado
                SET quantidade = ?, unidade = ?
                WHERE id_produto = ? AND id_insumos = ?
            """, (
                int(quantidade_nova_base),
                unidade_base,
                id_produto,
                id_insumos
            ))

            # ==========================================
            # RECALCULA O PRODUTO
            # ==========================================

            cursor.execute("""
                SELECT i.custo_unitario,
                       iu.quantidade,
                       i.unidade,
                       iu.unidade
                FROM insumos_utilizado iu
                INNER JOIN insumos i
                ON i.id_insumos = iu.id_insumos
                WHERE iu.id_produto = ?
                AND i.id_usuario = ?
            """, (id_produto, id_usuario))

            insumos = cursor.fetchall()

            total_insumos = 0

            for item in insumos:

                custo = float(item[0])
                quantidade_usada = float(item[1])

                unidade_insumo = item[2]
                unidade_usada = item[3]

                # KG -> GRAMAS
                if unidade_insumo == 1 and unidade_usada == 2:
                    total_insumos += custo * quantidade_usada / 1000

                # LITROS -> ML
                elif unidade_insumo == 3 and unidade_usada == 4:
                    total_insumos += custo * quantidade_usada / 1000

                # MESMA UNIDADE
                elif unidade_insumo == unidade_usada:
                    total_insumos += custo * quantidade_usada

            # BUSCA MÃO DE OBRA
            cursor.execute("""
                SELECT mao_obra
                FROM usuario
                WHERE id_usuario = ?
            """, (id_usuario,))

            usuario = cursor.fetchone()

            mao_obra = float(usuario[0] or 0)

            # BUSCA MARGEM E PREÇO DO PRODUTO
            cursor.execute("""
                SELECT margem_lucro, preco
                FROM produtos
                WHERE id_produto = ?
                AND id_usuario = ?
            """, (id_produto, id_usuario))

            dados_produto = cursor.fetchone()

            margem = float(dados_produto[0])
            preco = float(dados_produto[1])

            # NOVO CUSTO TOTAL
            custo_total = round(total_insumos + mao_obra, 2)

            # NOVA SUGESTÃO
            sugestao = round(
                custo_total + (custo_total * margem / 100),
                2
            )

            # NOVO LUCRO
            if custo_total > 0:
                lucro_unidade = round(
                    ((preco - custo_total) / custo_total) * 100,
                    2
                )
            else:
                lucro_unidade = 0

            # ATUALIZA O PRODUTO
            cursor.execute("""
                UPDATE produtos
                SET custo_total = ?,
                    sugestao = ?,
                    lucro_unidade = ?
                WHERE id_produto = ?
                AND id_usuario = ?
            """, (
                custo_total,
                sugestao,
                lucro_unidade,
                id_produto,
                id_usuario
            ))

            con.commit()

            flash("Insumo editado e valores recalculados com sucesso!")

            return redirect(url_for(
                'lista_insumos_produto',
                id_produto=id_produto
            ))

        return render_template(
            'editar_insumos_produto.html',
            produto=produto,
            insumo=insumo
        )

    except Exception as e:
        con.rollback()

        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')

        return redirect(url_for(
            'lista_insumos_produto',
            id_produto=id_produto
        ))

    finally:
        cursor.close()
@app.route('/deletar_insumos_produto/<int:id>/<int:id_produto>', methods=['POST'])
def deletar_insumos_produto(id, id_produto):

    if 'id_usuario' not in session:
        flash("Você precisa estar logado!")
        return redirect(url_for('login_usu'))

    id_usuario = session['id_usuario']
    cursor = con.cursor()

    try:
        # Busca o insumo que será excluído.
        cursor.execute("""
            SELECT i.estoque, i.unidade, iu.quantidade
            FROM insumos_utilizado iu
            INNER JOIN insumos i ON i.id_insumos = iu.id_insumos
            INNER JOIN produtos p ON p.id_produto = iu.id_produto
            WHERE iu.id_insumos = ?
            AND iu.id_produto = ? AND i.id_usuario = ? AND p.id_usuario = ?
        """, (id, id_produto, id_usuario, id_usuario))

        dados = cursor.fetchone()

        if not dados:
            flash("Insumo não encontrado!")
            return redirect(url_for('lista_insumos_produto', id_produto=id_produto))

        estoque = float(dados[0])
        unidade = int(dados[1])
        quantidade = float(dados[2])

        # Devolve a quantidade ao estoque.
        if unidade == 1 or unidade == 3:
            quantidade = quantidade / 1000

        novo_estoque = estoque + quantidade

        cursor.execute("""
            UPDATE insumos
            SET estoque = ?
            WHERE id_insumos = ? AND id_usuario = ?
        """, (novo_estoque, id, id_usuario))

        # Exclui o vínculo do insumo com o produto.
        cursor.execute("""
            DELETE FROM insumos_utilizado
            WHERE id_insumos = ? AND id_produto = ?
        """, (id, id_produto))

        # Busca os insumos restantes.
        cursor.execute("""
            SELECT i.custo_unitario, iu.quantidade,
                   i.unidade, iu.unidade
            FROM insumos_utilizado iu
            INNER JOIN insumos i ON i.id_insumos = iu.id_insumos
            WHERE iu.id_produto = ?
            AND i.id_usuario = ?
        """, (id_produto, id_usuario))

        insumos = cursor.fetchall()

        total_insumos = 0

        for insumo in insumos:
            custo = float(insumo[0])
            quantidade = float(insumo[1])
            unidade_insumo = insumo[2]
            unidade_usada = insumo[3]

            if unidade_insumo == 1 and unidade_usada == 2:
                total_insumos += custo * quantidade / 1000

            elif unidade_insumo == 3 and unidade_usada == 4:
                total_insumos += custo * quantidade / 1000

            elif unidade_insumo == unidade_usada:
                total_insumos += custo * quantidade

            else:
                raise ValueError("Unidade incompatível!")

        # Busca mão de obra, margem e preço.
        cursor.execute("""
            SELECT u.mao_obra, p.margem_lucro, p.preco
            FROM produtos p
            INNER JOIN usuario u ON u.id_usuario = p.id_usuario
            WHERE p.id_produto = ? AND p.id_usuario = ?
        """, (id_produto, id_usuario))

        produto = cursor.fetchone()

        mao_obra = float(produto[0] or 0)
        margem = float(produto[1])
        preco = float(produto[2])

        # Recalcula os três valores.
        custo_total = round(total_insumos + mao_obra, 2)

        sugestao = round(custo_total * (1 + margem / 100), 2)

        if custo_total > 0:
            lucro_unidade = round(((preco - custo_total) / custo_total) * 100, 2) if custo_total > 0 else 0
        else:
            lucro_unidade = 0

        # Atualiza o produto.
        cursor.execute("""
            UPDATE produtos
            SET custo_total = ?,
                sugestao = ?,
                lucro_unidade = ?
            WHERE id_produto = ? AND id_usuario = ?
        """, (custo_total, sugestao, lucro_unidade,
              id_produto, id_usuario))

        con.commit()

        flash("Insumo excluído e valores atualizados!")
        return redirect(url_for('lista_insumos_produto', id_produto=id_produto))

    except Exception as e:
        con.rollback()
        flash('Não foi possível concluir a operação. Confira os dados e tente novamente.', 'erro')
        return redirect(url_for('lista_insumos_produto', id_produto=id_produto))

    finally:
        cursor.close()


if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', threaded=False)
