# Alterações e evidências — 2026-12-02

## Corrigido no código

| Gravidade | Evidência anterior | Correção nesta versão |
| --- | --- | --- |
| Alta | Cookie assinado continuava válido depois do logout; não havia revogação no servidor | Identificador aleatório com hash no banco, validação a cada página privada, prazo absoluto/inatividade, revogação no logout e troca de credenciais |
| Alta | Leitura e gravação de estoque em etapas, sem serialização; GET recalculava e persistia custo | Lock por dono antes das mutações, receita/estoque/custo/recibo numa transação; GET sem escrita de negócio |
| Alta | Formulário antigo podia sobrescrever estoque já consumido; reenvio repetia escrita | Revisão de insumo/produto/receita e recibo de idempotência assinado por operação, conta e conteúdo |
| Alta em modo local | Arquivos em static/uploads não tinham validação do dono | Autorização para imagens privadas também no modo legado, upload convertido em JPEG com nome gerado; em PostgreSQL armazena bytea privado |
| Média | Três falhas bloqueavam login permanentemente; mensagens revelavam existência da conta | Contadores atômicos com janela no banco, respostas genéricas, recuperação preparada |
| Média | Quantidade fracionária era convertida em int na edição; dinheiro usava float | Decimal, unidades compatíveis, até 0,001 g/ml, estoque com seis casas, inteiro para unidade |
| Média | Troca de credenciais sem senha atual e perfil salvo antes da imagem | Reautenticação e invalidação de sessões; imagem/perfil/recalculo na mesma transação |
| Média | Inicialização de produção podia gerar uma chave aleatória nova; configurações frágeis | Chave estável/HTTPS/host permitido obrigatórios, debug rejeitado, cookies e headers seguros |

Risco alto ainda dependente de aplicação/validação remota: configuração anterior usa usuário `postgres` no pooler; RLS habilitada não prova que esse usuário a respeita. O conector não autorizou inspeção do projeto correto nesta sessão. A migração prepara papel sem privilégios administrativos, FORCE RLS e FKs que impedem receita com donos diferentes; a conexão nova rejeita papel privilegiado. Não se afirma que esses controles estejam ativos no site atual antes da migração/publicação verificadas.

## Testes

44 testes Python aprovados na primeira execução completa: os 26 testes existentes atualizados e 18 regressões de fluxos com SQLite isolado. Cadastro/login reais, contas A/B, custo conhecido (R$ 25; sugestão R$ 35; lucro sobre custo 60%), receitas fracionárias, falta de estoque, reenvio, edição desatualizada, troca de senha, sessão copiada/revogada/expirada, recuperação com transporte falso, upload privado, exportação e três PDFs. Não foram desativados hooks de segurança na integração. Os testes unitários antigos simulam armazenamento explicitamente, e não comprovam persistência.

22 verificações no PostgreSQL embarcado PGlite: migração com dados preexistentes sintéticos, preservação de dono/quantidade, RLS de duas contas e arquivos, acesso anon recusado, constraints, papel sem BYPASSRLS, contexto transacional limpo após commit, restauração de dados/imagem e rollback integral ao detectar receita inconsistente. Resultado em `verification/postgres-results.json`. Não é teste contra Supabase, pooler, múltiplos workers ou concorrência real: PGlite usa uma conexão. O banco real e o ensaio de restauração pg_dump/pg_restore continuam necessários.

Reprodução Python, a partir desta pasta, com dependências instaladas: `python -m unittest discover -s tests -q`. SQL isolado: `cd scripts`, `npm ci` (ou `npm install` na primeira instalação sem lock), `npm test`. O teste SQL grava somente `verification/local/`, ignorado na publicação/Git. PGlite é ferramenta de desenvolvimento, não parte da aplicação.

Consulta de avisos às 18 versões diretas/transitivas instaladas: zero avisos ativos na API de releases do PyPI, em 02/12/2026. Evidência em `verification/dependency-audit.json`; não cobre falhas inéditas, Python/SO ou pacotes resolvidos diferentes no deploy. O executável pip-audit e o CLI Supabase encontraram bloqueios de Controle de Aplicativos do Windows; os controles do sistema foram preservados.

HTML de todas as páginas foi renderizado e conferido por testes: nomes acessíveis, labels, IDs únicos, um h1, CSRF e rotas/formulários. CSS responsivo, foco e movimento reduzido existentes foram preservados. O navegador integrado não alcançou o servidor 127.0.0.1 (timeout em duas tentativas); responsividade visual, teclado interativo e latência real **não foram revalidados nesta versão**. A interface do perfil ganhou apenas senha atual e exportação; recuperação e confirmação de logout usam o mesmo shell Aqua. O custo adicional PBKDF2 é intencional; não houve benchmark de capacidade Vercel.

## Ordem de liberação

1. Uso pessoal: liberar acesso ao projeto correto do Supabase, backup privado, migração, credencial restrita no Vercel, configurar URL/chave, publicar sem promover e validar o fluxo remoto antes da promoção. Usuário autorizou publicação pessoal e posteriormente migração; execução permanece dependente do acesso efetivo.
2. Antes de dados importantes: restauração remota isolada, teste simultâneo em PostgreSQL/pooler e inspeção do histórico Git que inclui arquivos antigos de banco/relatórios.
3. Antes de clientes pagantes: hospedagem com uso comercial permitido, rotina de backups/monitoramento/suporte e decisões de privacidade/retentiva/exclusão. Confirmar direitos de ativos legados e obrigações de redistribuição. Recuperação deve ter SMTP/worker real homologados. Nenhum serviço foi contratado.
4. Futuro: rendimento de lote, política de autenticação mais avançada/MFA, alertas, limites parametrizáveis e testes de carga com metas definidas. Não foram inventados equipe, assinatura, preços ou capacidade.

Controles foram selecionados nas áreas aplicáveis do [OWASP ASVS 5.0](https://owasp.org/www-project-application-security-verification-standard/) — autenticação, sessões, autorização, validação, arquivos e configuração. Este relatório não é certificação ASVS/WCAG/LGPD nem auditoria independente. O estado da produção deve ser consultado no registro de publicação; testes locais não provam liberação.

### Verificação remota da migração — 2026-12-02

Após reconectar a organização correta, a inspeção confirmou que o papel anterior `postgres` tinha BYPASSRLS. Foram criados snapshot privado conferido e migração com 12 tabelas sob ENABLE/FORCE RLS, dono de receita com FK composta e papel `precocerto_runtime` sem superuser/BYPASSRLS. A nova credencial foi gerada com scramp e enviada ao Vercel como variável sensível; a senha não foi salva em código/arquivos. O administrador do conector não recebeu SET ROLE para o novo papel; validação da conexão efetiva depende do deployment com a credencial nova.

### Verificação final do runtime — 2026-12-02

A conexão publicada respondeu status ok com o papel restrito após o ajuste SCRAM autorizado e atualização do cache do pooler. Foram executadas validações no Supabase dentro de uma transação revertida: cadastro sintético, lock de login com dono, isolamento entre duas contas e rejeição de receita com donos diferentes. Nenhuma conta sintética desse ensaio ficou persistida. Foi corrigido o bootstrap do login: localizar o dono pelo e-mail no servidor antes de SELECT FOR UPDATE, pois PostgreSQL também aplica a política UPDATE ao lock. PGlite passou 24 verificações após essa regressão. Página de login confirmada no navegador; não equivale a novo teste manual completo autenticado do usuário.

Publicação final pessoal confirmada: https://precocerto-rho.vercel.app — runtime `bfd9103f819f6c5524796ba703de9df600f3e8b1`, deployment `dpl_4Yk9Jyrau9G4P8WWEZnXVx1LNkEH`, READY; `/healthz` retornou `status: ok` e o formulário de login foi conferido no navegador. Contas, produtos e insumos do snapshot continuam presentes; nenhum registro sintético do ensaio SQL persistiu. Recuperação por e-mail continua desativada, sem provedor contratado.

### Aviso de senha fraca — 2026-12-02

Pedido do usuário: remover minlength/required HTML das senhas e validar no Python com pop-up. Senhas fortes de 8–14 caracteres são aceitas com maiúscula, minúscula, número e símbolo; frases longas continuam aceitas; repetições triviais são recusadas. Login preserva verificação de credenciais existentes. Cadastro, edição e redefinição apresentam aviso modal do servidor, sem inserir a senha em sessão, flash ou HTML. Redefinição fraca preserva o token sem consumi-lo. Sete testes afetados e sintaxe JavaScript passaram; a suíte completa anterior teve 44 testes.
