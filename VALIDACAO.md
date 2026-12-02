# Validação — 2026-12-01

## Testes de regressão

16 testes aprovados com Python 3.12, Flask 3.1.3, fdb 2.0.4 e fpdf2 2.9.0. Cobrem páginas públicas sem banco, autenticação das rotas privadas, renderização dos templates, existência dos recursos estáticos, cursor do painel, receita sem custo, CSRF, valores inválidos, estoque zero, senha, unidade selecionada, propriedade de registros, imagem padrão, upload inválido, seleção do produto e geração dos três PDFs.

As consultas e alterações de banco foram simuladas nos testes. Isso permite verificar as regressões do código, mas não comprova compatibilidade do esquema nem persistência real.

## Interface

As 17 páginas originais foram renderizadas com dados fictícios e verificadas no Chrome nas larguras 1440, 1024, 768, 390 e 320 pixels. Os recursos originais foram mantidos; foi acrescentada uma camada de refinamento compartilhada. O ícone da guia usa a logo original.

A validação procura imagens quebradas e conteúdo fora da largura da janela. Tabelas podem ter rolagem horizontal dentro da própria região. Foram inspecionadas capturas do painel, início, login e formulários. Não é uma auditoria completa de acessibilidade ou uma medição de Core Web Vitals.

O gate auxiliar da Skill retornou `GATE: OFF (no build active)`. Não foi usado como evidência de aprovação. A evidência é a suíte de regressão e a verificação direta no Chrome.

## Banco e limites

Uma tentativa de conexão a uma cópia do banco existente encontrou erro de carregamento do plugin ChaCha64: Python 32 bits e o cliente Firebird instalado apontaram para componentes de arquiteturas diferentes. Nenhum ajuste foi feito no serviço, nas permissões ou na instalação do Firebird. É necessário usar um cliente compatível e então testar cadastro, login, edição, exclusão, movimentação de estoque e relatórios contra o banco real.

O banco original e as imagens enviadas pelos usuários foram preservados. O pacote local contém uma cópia desses dados para continuidade; eles não foram acrescentados às alterações do GitHub. O banco e PDFs já existentes no histórico do repositório foram mantidos.

As fórmulas financeiras legadas foram preservadas; não houve redefinição da diferença entre margem sobre venda e acréscimo sobre custo. Ainda não se pode afirmar que todos os erros do sistema foram eliminados. O site não foi publicado e a branch principal não foi substituída.
