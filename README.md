# PreçoCerto

Aplicação Flask para organizar insumos, receitas, custos e preços de venda de pequenos negócios. Esta revisão preserva as cores creme e terracota e as ilustrações existentes.

## Executar no Windows

## Publicação com Supabase e Vercel

O mesmo aplicativo suporta PostgreSQL via `DATABASE_URL` ou pelas variáveis privadas `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` e `PGPASSWORD`. Use a conexão Transaction Pooler do seu projeto Supabase. Configure os valores como variáveis de ambiente na Vercel; a senha e `SECRET_KEY` devem ser segredos, sem exposição no navegador ou no GitHub.

Execute `schema.sql` somente no banco exclusivo do PreçoCerto. As tabelas ficam no schema privado `precocerto`, com RLS habilitada e sem acesso pelas chaves anônimas. As rotas Flask continuam responsáveis pela autorização dos usuários. O backend usa a conexão privada do servidor. Não adicione esse schema aos schemas expostos da Data API.

`build_assets.py` prepara CSS, imagens da interface e JavaScript para a CDN da Vercel. Fotos enviadas pelos usuários ficam no PostgreSQL quando a conexão remota estiver configurada; o banco Firebird e os uploads locais não são incluídos na implantação. Os dados locais antigos não foram migrados para o Supabase.

## Uso local com Firebird

Requer Python 3.12 ou posterior e Firebird compatível com o banco existente. A arquitetura da DLL do cliente Firebird deve coincidir com a do Python.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DB_PATH = (Resolve-Path .\BANCO.FDB).Path
$env:DB_USER = 'SYSDBA'
$env:DB_PASSWORD = Read-Host 'Senha do banco Firebird'
$env:SECRET_KEY = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
# Se o cliente Firebird não for encontrado, configure FIREBIRD_CLIENT com o caminho da DLL correta.
.\.venv\Scripts\python.exe main.py
```

Acesse `http://127.0.0.1:5000`. As variáveis devem estar definidas na mesma janela em que o aplicativo for iniciado. `.env.example` documenta os nomes; não há carregamento automático de `.env`.

Os nomes `templates` e `static` devem permanecer em minúsculas, inclusive ao hospedar em Linux. O banco e as imagens enviadas pelos usuários pertencem à instalação local e não devem ser publicados no GitHub. O pacote ZIP entregue localmente conserva esses dados; as alterações enviadas ao GitHub contêm código e recursos da interface.

## O que mudou

- Ícone da guia com a logo original nas páginas.
- Camada visual compartilhada: foco visível, campos legíveis, espaçamento, cartões, formulários e navegação móvel.
- Correção do cursor fechado no painel e da divisão por zero em receitas sem custo.
- Correção das referências a imagens inexistentes e da imagem padrão no cadastro de produto.
- Preservação da unidade ao editar insumos e do produto selecionado ao adicionar ingredientes.
- Exclusão pelo painel usa a mesma rotina da lista e devolve os insumos ao estoque.
- Validação de números, inclusive vírgula decimal, estoque zero, valores negativos e valores não finitos.
- Autenticação nas páginas privadas, conferência de propriedade em ações identificadas, CSRF e validação de imagens de até 5 MB.
- Banco configurável por ambiente, conexão por requisição, remoção de impressões de dados pessoais e PDFs gerados em memória.

As fórmulas existentes de acréscimo sobre o custo foram preservadas. A expressão “margem de lucro” usada pela interface ainda representa o cálculo legado sobre o custo; esta revisão não redefine as regras financeiras do produto.

## Verificação

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Os testes de regressão usam uma conexão simulada: verificam o comportamento do código e não comprovam persistência no Firebird. As páginas foram conferidas com dados fictícios. Consulte `VALIDACAO.md` para resultados e limitações. Não foi realizada publicação do site.

Referências técnicas: [arquivos enviados no Flask](https://flask.palletsprojects.com/en/stable/patterns/fileuploads/) e [configuração do Flask](https://flask.palletsprojects.com/en/stable/config/).
