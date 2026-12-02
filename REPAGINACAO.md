# Repaginação Aqua — 2026-12-02

Interface implementada diretamente na aplicação Flask existente. Público: pequenos negócios que organizam insumos, receitas e preços de venda. A ação principal continua cadastrar um produto, compor a receita e conferir sua precificação.

## Identidade e composição

Tema claro com a aproximação digital Aqua Splash `#85CED1`, superfícies brancas, fundos neutros e verde-petróleo `#14666C` nas ações. A cor clara ocupa destaques e áreas de contexto; textos e botões usam tons escuros para contraste. A pedido posterior do usuário, a logo foi regenerada em aqua preservando o chapéu branco e o símbolo de dinheiro, e aplicada à marca e ao favicon.

O painel coloca os três indicadores existentes no topo. O comparativo de barras usa exclusivamente os custos e preços dos produtos recentes fornecidos pela rota, com os valores também escritos. Não há faturamento, histórico de vendas ou indicadores inventados. A conta sem registros recebe estados vazios com ações úteis.

Formulários usam seções, campos em uma ou duas colunas conforme o espaço, instruções ligadas aos controles, rodapé de ações e campos de imagem identificados. Listagens recebem busca local por nome, valores alinhados, ações consistentes e registros com rótulos no celular. Não existia paginação a ser preservada.

O menu lateral, o cabeçalho e o menu de perfil são compartilhados. No celular, a navegação abre por botão, recebe foco, contém a navegação por Tab e devolve o foco ao fechar. A confirmação de exclusão usa um diálogo nativo com cancelamento como ação inicial. Os envios exibem estado de processamento sem substituir a resposta real do servidor por sucesso artificial.

Microinterações usam CSS para hover, entrada curta, barras e abertura de superfícies. `prefers-reduced-motion` remove as animações. Não foram instalados motores de animação, componentes React ou novas dependências.

## Arquivos e arquitetura

| Arquivos | Alteração |
| --- | --- |
| `templates/base.html`, `templates/_ui.html` | Shell, navegação, marca e macros de campos, unidades, fotos e ações |
| 18 templates de página | Dashboard, listagens, receita, histórico, cadastros, edições, perfil, login, cadastro de conta, apresentação e erro |
| `static/css/sistema.css` | Tokens de cor, tipografia, espaço, bordas, dimensões, movimento, componentes e breakpoints |
| `static/js/sistema.js` | Menu, busca, tabelas móveis, confirmação, validação e estado de envio |
| `main.py` | Cores dos três PDFs e páginas de erro com o mesmo design; rotas e cálculos mantidos |
| `tests/test_app.py`, `tests/test_interface.py` | Resolução de assets com query string e regressões dos contratos de formulário e HTML |
| `README.md`, `VALIDACAO.md`, este relatório | Uso, resultados, referências e limites |

Os estilos antigos permanecem nos arquivos para consulta, mas nenhuma página os carrega. `database.py`, `custos.py`, `formatacao.py`, `schema.sql`, `requirements.txt` e `vercel.json` foram comparados com a versão anterior e não foram alterados. Nenhuma migração foi executada; os dados existentes e as permissões permanecem no banco original do projeto.

O texto dos campos passou a distinguir acréscimo e lucro sobre o custo. As fórmulas financeiras anteriores foram preservadas. Isso não é uma redefinição de margem sobre faturamento.

## Validação

- 26 testes automatizados aprovados: regressões anteriores, controles nomeados, IDs únicos, um título principal por página, tokens CSRF, rotas e campos dos formulários, uploads multipart e páginas de erro com status preservado.
- 18 páginas em 1440, 1024, 768, 390 e 320 pixels: 90 cenários finais sem overflow da janela, imagens quebradas, controles sem nome, estilos antigos carregados ou título principal ausente/duplicado.
- Revisão visual do painel, formulário, apresentação, listagem móvel e busca em tablet. Ajustados a largura da busca e o agrupamento de quantidade/unidade para evitar sobreposição.
- Navegador com banco SQLite local isolado: cadastro, login, criação de insumo com vírgula decimal, produto, receita de 0,5 kg, conversão para gramas, alteração para 600 g, edição de custo, histórico, perfil sem troca de senha, mão de obra, edição de produto, filtros, cancelamento de exclusão, menu móvel, saída e três downloads PDF.
- Exemplo sintético observado: 600 g a R$ 12,00/kg e R$ 21,00 de mão de obra resultaram em custo R$ 28,20; venda R$ 45,00 resultou em lucro sobre custo 59,57%. Não foram usados dados sintéticos em substituição aos dados de produção.
- Nenhum erro de console capturado nos fluxos locais revisados. `node --check` aprovou o JavaScript e `build_assets.py` concluiu a preparação dos assets.

O banco isolado verifica os formulários reais, sem comprovar equivalência integral entre SQLite e PostgreSQL. Os testes de exclusão efetiva e autorização continuam na suíte com conexão simulada; não foram executadas exclusões de dados de produção. Upload de fotos, alteração de senha, tecnologias assistivas e todos os navegadores possíveis não foram testados manualmente nesta rodada. Não se declara conformidade integral WCAG ou auditoria completa de segurança/performance.

O checker auxiliar da taste-skill depende de uma automação de navegador diferente da ferramenta autorizada nesta sessão; não foi tratado como aprovação. A evidência visual acima vem da navegação direta e das verificações no navegador disponível.

## Referências consultadas e aplicação

As notas pertinentes do Obsidian orientaram a seleção de composição, movimento e qualidade. Nenhum conteúdo privado do cofre foi incorporado ao produto ou enviado às referências externas.

| Fonte pública | Uso e limite |
| --- | --- |
| [Pantone — Aqua Splash e paletas](https://www.pantone.com/na/en-us/articles/color-of-the-year/pantone-color-of-the-year-2027-aqua-splash-color-palettes) | Identidade solicitada; artigo oficial localizado na busca. A abertura direta retornou 403. O valor digital adotado é uma aproximação para a interface, não certificação colorimétrica. |
| [Lapa Ninja — SaaS](https://www.lapa.ninja/category/saas/) | Catálogo e composição observados no navegador: hierarquia entre apresentação, ação e conteúdo de produto. Estrutura original escrita para o PreçoCerto. |
| [Awwwards — SaaS](https://www.awwwards.com/websites/saas/) | Triagem das categorias de UI, tipografia e microinterações; não foi copiado layout ou ativo de um participante. |
| [GOV.UK — campos de texto](https://design-system.service.gov.uk/components/text-input/) e [validação](https://design-system.service.gov.uk/patterns/validation/) | Labels acima dos campos, instruções associadas e explicação de erros. As regras específicas do GOV.UK não substituem as validações existentes do aplicativo. |
| [WAI — tabelas](https://www.w3.org/WAI/tutorials/tables/) | Cabeçalhos, escopos e captions; semântica mantida nos registros móveis. |
| [Anime.js](https://animejs.com/) e referências locais transitions-dev | Análise de organização e responsabilidade do movimento. Os efeitos necessários foram implementados em CSS, sem instalar a biblioteca. |
| Godly, Land-book, header.design, hmotion.dev | Acesso tentado; redirecionamento ou bloqueio impediram análise confiável. Não são apresentados como fontes de técnicas efetivamente estudadas nesta rodada. |

Nenhuma tela, código proprietário, imagem de galeria ou recurso pago foi copiado. A interface usa recursos locais, ícones SVG próprios e fontes do sistema.

## Logo solicitada — 2026-12-02

Gerada pela ferramenta integrada imagegen a partir do ícone enviado pelo usuário. O arquivo em alta resolução foi preservado; os arquivos web `static/img/icone_logo_aqua.png` (256 px, cerca de 50 kB) e `static/img/favicon-aqua.png` (64 px, cerca de 5 kB) mantêm transparência. O endereço legado `icone_logo.png` também recebe a versão aqua. A marca compartilhada e o favicon usam os novos nomes, evitando depender do ícone antigo em cache.

Prompt final usado: “Precise-object-edit / brand logo recolor. Edit target: the attached PreçoCerto app icon. Preserve its exact visual identity: one rounded square tile, centered white chef-hat silhouette with the dollar sign shape in the middle, proportions and clean flat edges. Change ONLY the orange/terracotta tile and orange inner dollar mark to Aqua Splash, a light aqua blue-green, digital target #85CED1. Keep the chef-hat shape pure white, keep the dollar glyph clearly visible using the same aqua as the tile. Do not add any lettering, border, shadow, gradient, texture, extra symbols or mockup. Square 1:1 high resolution production icon, tightly fitted rounded-square tile occupying about 90% of the canvas, matching the reference's corner radius. Preserve genuine transparency outside the rounded-square tile, not a white rectangle or checkerboard painted into the image. Single icon, clean antialiasing, suitable for site logo and favicon.”

## Imagem de produto sem foto — 2026-12-02

Também a pedido do usuário, a ilustração padrão foi editada com imagegen para usar aqua, verde-petróleo e um fundo neutro claro. Foram preservados a sacola, o chapéu, o aviso de câmera e os textos. `static/img/imagem-produto-sem.jpg` foi substituído pelo arquivo web otimizado, mantendo todos os caminhos de fallback das rotas. Os templates usam versão de asset para atualizar o cache. As fotos cadastradas dos usuários não foram substituídas.

Prompt final usado: “Precise edit of the attached PreçoCerto empty-product-image placeholder. Preserve the same composition and message: a paper shopping bag with a chef hat mark, small no-camera badge at the upper right of the bag, simple decorative strokes, and two centered Portuguese text lines below. Recolor it to the site's new Aqua Splash identity: aqua #85CED1 for the circular no-camera badge and subtle bag accents, deep teal #14666C for the chef hat and handles, pale cool aqua-gray bag body, dark teal-gray headline, muted readable teal-gray subtitle. Replace the warm beige background with a very light cool neutral near #F5F8F8. Keep the camera symbol white. Exact text, spelling and accents: headline 'Imagem não disponível'; subtitle 'Produto sem foto cadastrada'. Clean flat illustration with smooth edges, very subtle grounding shadow only, no orange or terracotta anywhere, no gradient, no extra text or objects. Preserve the reference's nearly square aspect and balanced margins. Production website placeholder, with legible type and calm light SaaS aesthetic.”


## Publicação confirmada

Versão Aqua publicada em https://precocerto-rho.vercel.app, commit `4b55c6048ecc47a15f57dd6cde6c101ab1595927`, implantação Vercel `dpl_9ump6Lt5u37s817WjTsRLqs3Q5sN` com estado READY. No navegador público foram confirmados login com a conta sintética já existente, carregamento dos dados anteriores do Supabase, nova logo, novo favicon e nova imagem padrão no cadastro de produto. Nenhum erro de console foi capturado nesse teste. A sessão de teste foi encerrada ao final.

## Alinhamento das listas e avatar — 2026-12-02

Corrigida a diferença de alinhamento entre cabeçalhos à esquerda e valores numéricos à direita. Agora cada cabeçalho usa o alinhamento dos respectivos valores; nomes e ações continuam à esquerda. Os grupos de ações mantêm altura uniforme e não quebram entre linhas no desktop. As listas móveis preservam os registros com rótulos. A correção também alcança insumos, receita, pesquisa, histórico e tabelas do painel.

No navegador foram conferidos 30 cenários (seis telas em 1440, 1024, 768, 390 e 320 px), sem overflow da janela, diferenças de alinhamento entre título/valor no desktop ou alturas divergentes entre ações. Os 26 testes automatizados continuaram aprovados.

O avatar padrão foi editado com imagegen e exportado para `static/img/icone_perfil_aqua.png`, com 256 px. A cópia legada `icone_perfil.png` também recebe a nova arte. Perfil, edição de perfil e fallback de imagem usam a versão aqua; fotos pessoais cadastradas permanecem intactas. Prompt final: “Edit only the orange color of this profile icon to solid pale aqua #85CED1. The white head and white shoulders must remain exactly the same simple flat silhouette. The circular badge must be a completely opaque, uniform, solid aqua disk without any holes, cutouts, texture, dark areas, shading or gradient. Outside the circle use pure white background, matching the original image. Square centered clean flat app avatar. No transparency. No glow. No shadow. No text. Just the reference icon recolored from orange to aqua.”

### Correção da quebra das ações — 2026-12-02

A captura enviada pelo usuário mostrou que as ações da lista de insumos ainda se empilhavam. A verificação anterior de alturas iguais dos botões não detectava essa quebra. A regra antiga `.acoes > div` tinha maior especificidade que `.grupo-botoes` e mantinha `flex-wrap: wrap`; com a coluna estreita, produzia três linhas de botões.

Corrigida a especificidade e reservado o espaço intrínseco do grupo inteiro. Os botões permanecem lado a lado no desktop, com linhas de 65 px medidas em uma prévia de sete insumos. Verificados também os topos das três ações, não apenas suas alturas. Dez cenários de lista de insumos e receita em cinco larguras passaram sem overflow da janela ou ações empilhadas no desktop. Os dados sintéticos ficaram somente na prévia local; dados e operações do usuário não foram alterados.
