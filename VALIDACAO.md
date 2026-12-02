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

## Atualização da publicação — 2026-12-01

O registro anterior descreve a etapa inicial. As pastas `templates` e `static` foram adicionadas e verificadas na branch `main`, com o commit `d6e52e25c07de10b9c0d5a0dd1c37b7d9a2471b6`. A suíte passou a ter 19 testes aprovados, incluindo a tradução de consultas para PostgreSQL e a reaplicação do schema por transação.

Foi criada uma organização própria PreçoCerto no plano gratuito e, pelo usuário, o projeto Supabase PrecoCerto na região São Paulo. O editor SQL confirmou as sete tabelas no schema privado `precocerto`, com a opção de RLS ativada. O Radar de Preço não foi modificado.

A Vercel concluiu a implantação desse commit com estado `READY`. Ainda falta configurar o segredo `PGPASSWORD` e então verificar cadastro, login, persistência, estoque, fotos e relatórios com o banco real. A implantação pronta não comprova a conclusão desses fluxos. A autorização do conector Supabase continua limitada à organização antiga; a criação das tabelas foi realizada pelo painel autorizado do novo projeto.


## Verificação final em produção pelo navegador

Publicação verificada em https://precocerto-rho.vercel.app, com o código do commit d1c392d978b65b707dfa10f68f383e18c30d4b73 e implantação dpl_8AFmnZ3MX6beeSfC3QZtv4MMo7Jh. Este resultado atualiza as pendências das etapas anteriores preservadas acima.

Cadastro, login, saída e novo login foram concluídos no Chrome com uma conta sintética. Foram verificados persistência no Supabase, cadastro de insumo e produto, associação da receita, redução de estoque, edição do preço do insumo, histórico e download dos três relatórios PDF.

O erro HTTP 500 inicial foi corrigido adicionando a CA oficial do Supabase à cadeia de confiança TLS, mantendo validação obrigatória de certificado e hostname. Alterar o insumo para R$ 12,00 recalculou o custo do produto de teste para R$ 26,00, usando 0,5 kg e R$ 20,00 de mão de obra. Valores e histórico foram exibidos no formato brasileiro e horário de São Paulo. A suíte local final passou com 23 testes.

Limites: upload de fotos e exclusões destrutivas não foram testados em produção. Os dados e fotos do Firebird local não foram migrados. Os registros sintéticos de validação permanecem separados dos dados locais. Esta verificação não equivale a auditoria completa de segurança, acessibilidade ou desempenho.

## Repaginação Aqua — 2026-12-02

O pedido posterior substitui a preservação de creme/terracota por uma identidade clara baseada em Aqua Splash. As 18 páginas agora usam uma estrutura e um design system compartilhados. A logo e a imagem de produto sem foto foram regeneradas a pedido do usuário e aplicadas aos componentes e recursos padrão.

26 testes automatizados aprovados; 90 cenários finais no navegador (18 páginas em cinco larguras) sem overflow da janela, imagens quebradas, controles sem nome, título principal ausente/duplicado ou estilos antigos carregados. O fluxo de formulários foi exercitado com banco local isolado, sem substituir ou excluir dados do Supabase. Cálculos, rotas e módulos de persistência foram comparados com a versão anterior. Veja `REPAGINACAO.md` para os cenários, referências e limites específicos desta versão.
