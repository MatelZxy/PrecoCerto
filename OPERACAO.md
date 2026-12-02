# PreçoCerto — operação da versão preparada em 02/12/2026

Esta versão exige a migração `supabase/migrations/20261202190829_production_security.sql` antes de receber tráfego. O schema original permanece em `schema.sql`; não execute esse bootstrap sobre dados existentes como substituto de uma migração. Flask/Jinja, PostgreSQL, pg8000 e identidade Aqua foram preservados. Não há cobrança ou assinatura implementada.

## Configuração e publicação

1. Faça backup privado e teste a restauração em um banco isolado. Registre contagens por tabela e tamanhos dos arquivos sem abrir dados pessoais em logs.
2. Em instalação vazia, execute `schema.sql` com um administrador; em instalação existente, pule esse passo. Aplique a migração versionada uma única vez, com administrador, em janela de manutenção. O SQL usa transação e falha antes de aceitar vínculos de receitas entre donos diferentes. Não corrige nem apaga inconsistências silenciosamente. Mantenha o registro da aplicação na tabela de migrações do Supabase.
3. O papel `precocerto_runtime` nasce sem LOGIN e sem BYPASSRLS/superuser/DDL. Configure sua credencial em canal administrativo seguro, sem colocá-la no SQL versionado. No pooler Supabase o usuário é `precocerto_runtime.<project-ref>`. O backend deve autenticar diretamente com esse papel, nunca com `postgres` ou `service_role`.
4. Configure somente no servidor: `APP_ENV=production`, `APP_BASE_URL=https://<dominio-exato>`, `SECRET_KEY` estável com pelo menos 32 caracteres, `PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD` (ou DATABASE_URL). `FLASK_DEBUG=0`. Hosts de preview específicos precisam de `APP_EXTRA_HOSTS`; não use curinga público. Instale `requirements.lock.txt` para reproduzir as versões auditadas.
5. Rode `python operations.py check` com a credencial de runtime e ambiente de produção. A conexão recusa superuser, BYPASSRLS ou propriedade das tabelas. Confirme também no provedor que o papel não tem associação a papéis privilegiados. Não exponha `precocerto` pela Data API.
6. Publique primeiro uma versão de produção sem promover o domínio. Valide login de conta sintética, formulários, imagem privada, custo e PDF. Promova somente depois. Este código invalida cookies legados: usuários precisarão entrar novamente, mantendo suas senhas bcrypt anteriores, convertidas para PBKDF2 no próximo login válido.

O build `python3 build_assets.py` copia apenas CSS/JS/imagens da marca. Fotos de clientes ficam na tabela privada `arquivos`, nunca na CDN. O modo Firebird antigo permanece no código como referência de compatibilidade, mas **não está migrado nem homologado para esta versão**. Não use o BANCO.FDB original com os novos fluxos.

## Backup, restauração e rollback

Use ferramentas oficiais PostgreSQL de versão compatível com a versão real do servidor. Conexão administrativa direta ou pooler de sessão, não pooler de transação, para ferramentas de backup. Forneça senhas por arquivo de serviço/pgpass com ACL privada; não em argumentos, repositório, chat ou logs. Exemplo com serviços previamente configurados:

```powershell
pg_dump --dbname="service=precocerto_backup" --format=custom --schema=precocerto --file="<diretorio-privado>\precocerto.dump"
pg_restore --list "<diretorio-privado>\precocerto.dump"
pg_restore --dbname="service=precocerto_restore_isolado" --single-transaction --no-owner --no-privileges "<diretorio-privado>\precocerto.dump"
```

O destino da restauração deve ser vazio e isolado. Recrie privilégios/políticas conforme as migrações; compare contagens, imagens e cálculos e teste dois donos usando o papel restrito. O dump inclui imagens bytea; não inclui configurações Vercel, credenciais ou outros schemas Supabase. Backup contém e-mails/hashes de senha: criptografe em armazenamento privado, limite acesso e defina retenção. Nunca distribua com o código.

Em falha anterior ao commit da migração, a transação reverte. Após aplicar e antes de permitir novas escritas, pode-se retornar o deployment anterior mantendo as colunas adicionais; confirme compatibilidade em isolamento. Depois de novas receitas fracionárias ou novas senhas PBKDF2, o código antigo **não é um rollback seguro**. Prefira corrigir adiante; restauração do backup exige manutenção e decisão explícita sobre escritas posteriores. Não há script `down` destrutivo automático.

Foi testado backup/restauração do diretório de dados do PostgreSQL/PGlite com dados sintéticos e imagens; esse formato é próprio do PGlite. Não representa ensaio de pg_dump/pg_restore contra o Supabase real. Antes de dados importantes, esse ensaio ainda é obrigatório.

## Acesso, recuperação e manutenção

Sessão: 30 minutos de inatividade e oito horas absolutas; logout e troca de e-mail/senha revogam no banco. Senhas novas aceitam 8–128 caracteres, sem corte de espaços: abaixo de 15, exigem maiúscula, minúscula, número e símbolo; frases longas continuam aceitas. A validação fica no Python e senhas fracas geram aviso modal, com mensagem inline se JavaScript estiver desativado. PBKDF2-SHA256 de Werkzeug com um milhão de iterações; bcrypt legado continua verificável. CSRF acompanha todo POST. Limites compartilhados no PostgreSQL: login 20/IP/5min e 8/e-mail/10min; cadastro 10/IP/h; recuperação 10/IP/15min e 3/e-mail/15min; redefinição 10/IP/15min. Redes compartilhadas podem atingir limites; ajuste só com evidência. Fora da Vercel usa IP do socket, não X-Forwarded-For arbitrário.

Recuperação está desativada por padrão. Requer provedor SMTP com STARTTLS, remetente autorizado, custo/limites definidos e `MAIL_DELIVERY_ENABLED=1`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, base HTTPS. A página apenas enfileira trabalho igual para conta conhecida/desconhecida. Um worker separado e explicitamente autorizado executa:

```powershell
python operations.py recovery-worker --deliver
```

Cada execução processa no máximo um item. Configure agendamento no provedor apenas quando autorizado; não dependa de thread em processo serverless. Token aleatório de 15 minutos, armazenado só como hash e consumido atomicamente; link usa fragmento removido pelo navegador para não registrar token na URL do servidor. Há lease de dois minutos e no máximo três tentativas. Uma falha depois da entrega pode repetir e-mail; tokens vencem e troca concluída revoga todas as sessões. Não existe provedor de e-mail contratado nesta entrega.

`python operations.py cleanup` remove apenas registros técnicos expirados com mais de um dia (ou expiração específica de sessões/tokens), usando administrador separado do servidor e APP_ENV de manutenção. Não apaga contas, insumos, produtos, fotos ou histórico comercial. Defina agendamento/retentiva antes de crescimento. Jobs pendentes não enviados também vencem em um dia. Logs da aplicação mostram evento, endpoint, classe da exceção e X-Request-ID, sem mensagem SQL/SMTP, senha, link ou e-mail. Não habilite logs de corpos de requisição no proxy. `/healthz` verifica processo, conexão com papel restrito e tabelas essenciais; `operations.py check` complementa a verificação de banco. Alertas de erro/latência/capacidade ainda precisam de um canal definido.

## Regras preservadas e privacidade

- Custo = insumos consumidos + mão de obra global por registro de produto/receita. Sugestão = custo × (1 + acréscimo/100). “Lucro sobre o custo” = (venda − custo)/custo × 100; com custo zero, retorna zero. Isso não é margem sobre faturamento. Não há rendimento de lote/unidades vendáveis: cadastrar um lote e comparar com venda por unidade continua exigindo decidir um modelo de rendimento; não foi inventada fórmula nova.
- Valores monetários usam Decimal e arredondamento HALF_UP para centavos. Entrada monetária tem até duas casas; acréscimo até quatro. Peso/volume de receita são normalizados em g/ml com até três casas; unidade exige inteiro. Estoque recebe até seis casas, evitando perda ao consumir 0,125 g de compra por kg. Mudança de unidade de insumo vinculado é recusada. Escritas são serializadas por lock do dono, na mesma transação de receita/estoque/recalculo/recibo; versões detectam edição antiga.
- Exportação autenticada `GET /minha_conta/exportar` contém apenas a própria conta/dados comerciais/imagens; não inclui hashes, sessões ou tokens. Link disponível no perfil. Exportação é privada, não é backup do sistema.
- Exclusão de conta, retenção de histórico, base legal, termos de uso, aviso de privacidade, atendimento e eventual responsabilidade contratual precisam de decisão do responsável e revisão jurídica adequada. Não há conformidade legal automática. Não apague registros para simular atendimento a um pedido sem definir o procedimento e seus backups.
- O histórico original do Git pode conter BANCO.FDB/PDF/uploads. Eles foram excluídos da nova embalagem de código, mas isso não remove versões antigas do Git. Verifique a visibilidade do repositório e o conteúdo histórico; trate como possível exposição, restrinja acesso e planeje expurgo/rotação se houver segredos, com autorização específica. Nenhum histórico foi reescrito e os arquivos originais locais foram preservados.

## Limites e custos consultados em 02/12/2026

Vercel Hobby é para uso pessoal/não comercial, portanto atende ao pedido posterior de uso pessoal. Piloto pago exige plano/contrato compatível ou outro provedor. Supabase Free tem recursos limitados e não substitui backup próprio; imagens bytea consomem o limite do banco. Não se estima número de clientes pela cota: meça tamanho, conexões, latência e tráfego. E-mail continua sem provedor/custo definido. Não houve contratação, upgrade ou gasto autorizado.

Fontes oficiais: [Vercel Hobby](https://vercel.com/docs/plans/hobby), [Vercel preços](https://vercel.com/pricing), [Supabase preços](https://supabase.com/pricing), [Supabase backups](https://supabase.com/docs/guides/platform/backups), [cabeçalhos Vercel](https://vercel.com/docs/headers/request-headers), [OWASP ASVS 5.0](https://owasp.org/www-project-application-security-verification-standard/), [armazenamento de senhas](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [recuperação](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html), [Werkzeug](https://werkzeug.palletsprojects.com/en/stable/utils/#werkzeug.security.generate_password_hash), [PGlite backup](https://pglite.dev/docs/api).

### Migração aplicada para uso pessoal — 2026-12-02

A migração foi aplicada após snapshot privado das sete tabelas no schema `precocerto_backup_20261202_security`, com comparação integral dos registros. O snapshot permanece no mesmo projeto e não substitui backup externo/pg_dump. A versão recebeu trigger invoker de compatibilidade para preencher o novo dono da receita em requisições da versão anterior; FKs compostas continuam impedindo mistura de contas. A pausa do site foi recusada pela revisão automática; não houve contorno nem pausa por outro mecanismo. Publicação e domínio devem ser conferidos separadamente.

### Compatibilidade da credencial e limites do Hobby

O handshake TLS do pooler deste projeto anunciou 4096 iterações SCRAM. Credencial técnica configurada com o padrão PostgreSQL correspondente, após autorização específica; a senha aleatória não foi salva em arquivos. Senhas dos usuários continuam PBKDF2-SHA256 com um milhão de iterações. A Vercel Hobby recusou rollback além do deployment de produção anterior (HTTP 402); não depender de restauração instantânea de versões mais antigas nesse plano. Sem upgrade contratado.

Publicação final pessoal confirmada: https://precocerto-rho.vercel.app — runtime `bfd9103f819f6c5524796ba703de9df600f3e8b1`, deployment `dpl_4Yk9Jyrau9G4P8WWEZnXVx1LNkEH`, READY; `/healthz` retornou `status: ok` e o formulário de login foi conferido no navegador. Contas, produtos e insumos do snapshot continuam presentes; nenhum registro sintético do ensaio SQL persistiu. Recuperação por e-mail continua desativada, sem provedor contratado.
