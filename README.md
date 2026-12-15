<div align="center">

# 🏷️ PromosBot

**Da descoberta de ofertas à publicação no Telegram e no WhatsApp**

`Python 3.10+` · `SQLite · esquema 8` · `Node.js para Baileys` · `335 testes locais aprovados`

[Início rápido](#início-rápido) · [Fontes](#fontes) · [Telegram](#telegram) · [WhatsApp](#whatsapp) · [Testes](#testes) · [Roadmap](ROADMAP.md)

</div>

O PromosBot reúne ofertas de lojas e marketplaces, compara preços com o histórico de cada anúncio e decide o que publicar em cada canal. A fila fica no SQLite para que o bot possa retomar entregas após uma interrupção.

> **Exemplo** · Um produto de R$ 100 apareceu por R$ 50, mas o envio falhou. A coleta seguinte trouxe R$ 95. Com desconto mínimo de 20%, o bot encerra a pendência e evita anunciar os R$ 50 antigos. Se a fonte ficar temporariamente indisponível, a oferta pode voltar à fila de envio dentro da validade original.

## Início rápido

Com Python 3.10 ou superior, execute na raiz do projeto. A demonstração usa apenas a biblioteca padrão e exemplos locais. Funciona sem credenciais, rede, Node.js ou banco de produção.

```bash
python main.py --demo
```

Para configurar fontes e canais, copie o modelo `.env.example` para um novo arquivo `.env` local **somente se ele ainda não existir**. Mantenha esse arquivo fora do Git.

| Objetivo | Comando | Acesso externo |
| --- | --- | --- |
| Conferir os produtos coletados | `python main.py --collect-only` | Consulta fontes |
| Pré-visualizar um ciclo | `python main.py --once --dry-run` | Consulta fontes, sem publicar |
| Publicar um ciclo | `python main.py --once` | **Envio real** |
| Operar continuamente | `python main.py` | **Envio real** a cada `POLL_MINUTES` |

## Como uma oferta chega ao canal

```mermaid
flowchart LR
    A[APIs e feeds] --> B[Observação mais recente]
    F[(Fila SQLite)] --> B
    B --> C[Filtros e ranking]
    C --> D[Link e aviso de afiliado]
    D --> F
    F --> T[Telegram]
    F --> W[WhatsApp]
```

| Etapa | O que já funciona |
| --- | --- |
| Descoberta | Mercado Livre, Shopee, Awin, KaBuM e endpoints JSON configuráveis |
| Curadoria | Desconto, vendas, nota, palavras excluídas, mediana histórica opcional e limites por categoria |
| Afiliação | Validação local de moeda e destino, montagem de links e aviso ao leitor |
| Entrega | Fila por destino, espera progressiva, proteção contra duplicatas e revisão manual de envios incertos |
| Operação | Monitoramento de ciclos, alertas, backup e restauração do SQLite |

> [!IMPORTANT]
> A validação local não confirma comissões, estoque em tempo real ou entrega pelo provedor. As integrações reais ainda precisam de validação. Baileys é uma integração não oficial com risco de bloqueio do número.

## Estado do projeto

A implementação planejada das fases 0 a 2 está tecnicamente concluída, incluindo comparação local, revalidação e ranking de achadinhos. Auditoria independente da Fase 2, validação comercial e operação em produção permanecem pendentes. Painel administrativo, site público, estúdio de carrosséis e análise de campanhas estão planejados.

| Quero entender… | Onde consultar |
| --- | --- |
| O produto e os grupos pretendidos | [Visão do produto](PRODUCT_VISION.md) · [Ideias](IDEAS.md) |
| O que já foi entregue e os próximos passos | [Roadmap](ROADMAP.md) |
| A fila, a recuperação e os cuidados de operação | [Arquitetura](ARCHITECTURE.md) · [Entregas incertas](ARCHITECTURE.md#entregas-incertas) |
| As regras e limitações comerciais | [Afiliados](AFFILIATES.md) |

---

Os [benchmarks SQLite](docs/BENCHMARKS.md) usam banco temporário e dados fictícios. Execute `python benchmark_sqlite.py 1000 batch` para reproduzir a menor carga.

## Condições comerciais

O JSON próprio autorizado aceita `seller` e `promotion` conforme [Coupon](commercial.py). Informe código, fonte, origem e um único desconto fixo ou percentual. Horários ISO 8601 exigem fuso. Só registre `verified_at` com evidência de verificação e `applies_to_advertised=true` quando o desconto ainda incidir sobre o preço anunciado. Texto promocional não comprova validade.

Em `terms`, o JSON próprio pode declarar `origin`, `verified_at`, `cash`, `pix`, `installment_total`, `shipping`, `shipping_region`, `cashback` e `included_coupon`. Use valores decimais com ponto. Só informe parcelamento pelo total. Consulte `pricing.calculate(produto, instante)` para o detalhamento. Frete ausente deixa o total indefinido.

A configuração `SOURCE_FRESHNESS_MINUTES={}` mantém os prazos atuais. Por exemplo, `{"mercadolivre":15}` limita essa fonte a 15 minutos. Aceita inteiros de 1 a 43.200 e nunca estende o prazo da fila. O JSON próprio admite `availability` conforme [Availability](commercial.py).

Para comparar anúncios já associados, use `comparison.compare(store, canonical_id, produtos, settings, agora)`. Confira as exclusões e os empates. A consulta separa preços anunciados, totais confirmados, alternativas condicionais e avaliação histórica. Não publica resultados.

Antes de reservar cada envio, o bot revê preço, destino, estoque, cupom e validade usando as leituras locais. Em caso de falha conhecida sem nova leitura confiável, adia a tentativa. Nenhum adaptador atual confirma a oferta remotamente por ID. O checkout e a atribuição de comissão continuam dependentes das lojas.

## Identidade local

O JSON próprio pode fornecer `identity` com campos de [identity.py](identity.py). Envie EAN ou GTIN como texto, preservando zeros iniciais. Atributos ausentes são permitidos. A coleta não pressupõe campos novos das lojas.

A equivalência exige evidência estruturada compatível. Confira o motivo no campo `listings.decision`. A associação é analítica e mantém as entregas independentes por anúncio.

Para analisar preços, use `store.history(before=instante, canonical_id=produto, days=30, current=preco)` ou passe `listing_id` no lugar de `canonical_id`. Use um instante com fuso. A consulta exclui esse instante. Janelas de 1 a 180 dias incluem 7, 30, 90 e 180. Confira `sufficient` antes de interpretar a referência.

Para revisar descontos, chame `discount_quality.assess(oferta, historico)` com a série da variante correta e corte em `oferta.fetched_at`. O resultado contém sinais explicados e confiança heurística. Não altera a fila nem atribui fraude a uma loja.

## Descoberta por ciclo

O Mercado Livre alterna `SEARCH_QUERIES` com grupos de termos definidos em `CATEGORY_QUERIES`. Os nomes internos estão em [categories.py](categories.py). Cada termo usa a busca existente. A categoria do anúncio vem dos dados recebidos ou de palavras do título. Uma classificação ambígua fica em Outros.

Exemplo fictício para a configuração local

```dotenv
CATEGORY_QUERIES={"hardware":["ssd","placa mãe"],"phones":["smartphone"]}
WATCHLIST=[{"source":"mercadolivre","id":"EXEMPLO1","target":180,"every":3,"priority":10,"enabled":true}]
```

A watchlist observa IDs nas respostas recebidas. O preço-alvo em reais alimenta uma contagem. Não gera alertas nem libera envio. O exemplo prioriza o item no primeiro ciclo e a cada três ciclos. Reiniciar o processo reinicia a sequência. Até 200 itens únicos por par de fonte e ID. Só esses dois campos são obrigatórios. Por padrão, o item fica ativo, sem alvo, com prioridade 0 (até 100, maior primeiro) e intervalo de um ciclo (até 10.000).

| Ajuste | Padrão | Intervalo |
| --- | ---: | --- |
| `COLLECT_PAGES` por consulta com paginação disponível | 2 | 1–20 |
| `COLLECT_PRODUCTS` identidades por fonte | 500 | 1–10.000 |
| `COLLECT_REQUESTS` tentativas por fonte | 20 | 1–100 |
| `COLLECT_INTERVAL` pausa mínima em segundos | 0,5 | 0–60 |
| `COLLECT_SECONDS` prazo por fonte | 90 | 1–600 |

As pausas maiores de cada adaptador prevalecem. Só a KaBuM opcional já tinha paginação confirmada no código. O Mercado Livre permanece na primeira página por termo. Busca direta por ID depende de interface autorizada. Consulte [arquitetura](ARCHITECTURE.md) para limites e métricas.

## Laboratório Shopee e Telegram

Use apenas um destino autorizado. **O teste publica mensagens reais**, visíveis aos participantes. Para testar em um grupo, adicione o bot ao grupo e confirme seu acesso. Na configuração local, defina `TELEGRAM_TEST_CHAT_ID` com o ID numérico completo, incluindo o sinal negativo e o prefixo original, sem acrescentar dígitos. Não use @nome, convite ou token como ID. Mantenha `TELEGRAM_CHAT_ID` inalterado para a operação normal.

Para uma execução na raiz do projeto em PowerShell, a variável de ambiente prevalece sobre o arquivo local. Este exemplo restaura a opção anterior da sessão.

```powershell
$destinoAnterior = $env:TELEGRAM_TEST_CHAT_ID
$idGrupo = Read-Host 'ID completo do grupo autorizado'
if ($idGrupo -notmatch '^-[1-9][0-9]*$') { throw 'Use o ID negativo do grupo' }
try {
    $env:TELEGRAM_TEST_CHAT_ID = $idGrupo
    python main.py --telegram-test --strategy hibrido --limit 1
} finally {
    $env:TELEGRAM_TEST_CHAT_ID = $destinoAnterior
}
```

Com o destino de teste vazio, o laboratório aceita somente o ID positivo de uma conversa privada já configurada em `TELEGRAM_CHAT_ID`. Um ID de teste inválido ou não autorizado suspende o envio, sem trocar de destino. Cada ID tem cooldown e fila próprios dentro do banco de laboratório. O histórico de preços é compartilhado entre esses testes.

Outras opções de execução

```powershell
python main.py --telegram-test --strategy hibrido --limit 1
python main.py --telegram-test --strategy promocoes --limit 10
python main.py --telegram-test --strategy achadinhos --categories home,electronics --limit 3
```

Cada comando faz uma nova leitura externa de SHOPEE_FEED_URL. Escolha um por vez e respeite os limites do provedor. O padrão é promocoes e MAX_POSTS_PER_CYCLE limitado a dez. A opção --limit substitui essa quantidade entre 1 e 10. Permanecem os limites de tentativas, categoria, coleta e coleção. O modo híbrido prioriza a coleção de achadinhos e complementa com promoções distintas. Os filtros por estratégia estão descritos em Descoberta independente no CSV Shopee. O mapeamento atual não informa vendas nem estoque confirmado. Exigir esses dados pode excluir todo o feed.

O filtro opcional --categories restringe as categorias normalizadas, após os filtros do CSV. Use IDs separados por vírgula conforme a prévia ou [categories.py](categories.py). Sem esse filtro, todos os nichos que passaram pela coleta podem concorrer.

1. Confira a prévia HTML, com URLs ocultas. A data é de leitura local em UTC. A idade na origem é desconhecida. O desconto anunciado compara os preços do CSV. A análise histórica considera até 30 dias anteriores do laboratório e exige cinco dias distintos para avaliar a economia. Score e confiança são heurísticos.
2. Após a prévia, o laboratório consulta o Telegram para conferir o ID e o tipo com getChat. Em destinos coletivos também usa getMe e getChatMember. Em grupos e supergrupos, aceita administradores ou membros com permissões explícitas de texto e, quando aplicável, foto. Em canais exige administrador com can_post_messages. Dados inconclusivos suspendem o lote. No privado inicie a conversa com o bot. A consulta não garante que ele possa enviar se estiver bloqueado.
3. Enter vazio cancela sem envio. Para prosseguir, digite exatamente o tipo solicitado (`PRIVADO`, `GRUPO`, `SUPERGRUPO` ou `CANAL`), espaço e o ID completo, inclusive o sinal. Faça isso em terminal privado. Não digite token. REQUIRE_AFFILIATE ativo exclui links sem rastreamento reconhecido. Quando desativado, links sem rastreamento ainda exigem a frase SEM COMISSAO. A comissão de qualquer link continua sem confirmação comercial.
4. Digite ENVIAR seguido de espaço e da quantidade exibida. Para uma oferta, digite `ENVIAR 1`. O canal pode usar a imagem HTTPS do feed em domínio permitido e recorrer ao texto conforme disponibilidade. A revalidação é local. O comando não consulta a Open API, não inicia WhatsApp nem renova OAuth.
5. Preserve .telegram-lab/shopee.db e proteja a pasta. A prévia guarda observações locais mesmo se cancelada. Uma confirmação incerta bloqueia nova entrega do item para aquele destino. Confira a conversa e o ID local da entrega antes de qualquer reconciliação manual. Não apague o banco para repetir um teste. A fila principal é independente.

### Diagnóstico de suspensão no Telegram

Para testar o canal KW PROMOS, confira localmente se `TELEGRAM_TEST_CHAT_ID` contém o ID numérico negativo completo do canal. A sessão do terminal tem precedência sobre o arquivo local. O laboratório indica qual variável escolheu. Com o destino confirmado na configuração, execute `python main.py --telegram-test --strategy hibrido --limit 1`. Após a prévia e a validação, digite `CANAL`, espaço e o ID completo com sinal, depois `ENVIAR 1` quando solicitado. Enter vazio cancela.

| Etapa indicada | O que conferir |
|---|---|
| getChat | ID, tipo e acesso do bot ao destino. Confira se a sessão atual sobrescreve a variável de teste. |
| getMe | Credencial do bot usado pelo laboratório. Confira se é o mesmo bot administrador. |
| getChatMember | A identidade precisa corresponder à de getMe. Em canal, exija status administrator e can_post_messages igual a true para texto e foto. Uma permissão ausente não confirma acesso. |
| can_send_messages ou can_send_photos | Somente grupos e supergrupos com bot membro comum. O texto exige a primeira, inclusive para envio alternativo se a foto falhar. A segunda só é exigida quando o lote prevê envio de foto. Nenhuma das duas é exigida para canais. |
| Código 429, timeout ou resposta inválida | Respeite a pausa ou verifique a conexão antes de repetir. Não desative as verificações. |

Uma falha de verificação suspende todo o lote antes de reservar entregas. Cinco suspensões podem vir de uma única consulta. Uma mensagem direta bem-sucedida não verifica essas consultas. Para diagnóstico, compartilhe apenas a etapa, o código e a orientação local. Não compartilhe token, ID, URL ou resposta bruta.

### Diagnóstico de falhas na coleta Shopee

O laboratório encerra uma falha de configuração com código 2 e uma falha de coleta com 1, sem solicitar envio. A mensagem usa categorias locais e, quando disponível, o código HTTP. Não compartilhe URLs, parâmetros, tokens, corpo da resposta ou o arquivo de configuração ao pedir suporte.

| Sinal | O que verificar |
|---|---|
| Configuração ausente ou inválida | Confira no ambiente local o campo indicado, permissões de leitura e UTF-8. Use a URL HTTPS completa do feed autorizado. |
| HTTP 401 ou 403 | Confira validade do link e permissões no painel. Se persistir, consulte o suporte. A resposta não comprova expiração. |
| HTTP 404 ou 410 | Verifique se o feed ainda existe e obtenha o link atual pelo painel. |
| HTTP 429 ou 5xx | Respeite o intervalo do provedor. Em indisponibilidade do servidor, tente mais tarde. |
| DNS, conexão, TLS ou tempo esgotado | Confira rede, relógio, certificados e prazo de download. O prazo de processamento CSV é separado do download. |
| Redirecionamento ou destino bloqueado | Solicite um link HTTPS direto e autorizado. Mantenha a validação de rede e certificados. |
| Tamanho ou conteúdo inválido | Confira os limites de bytes da transferência e da expansão, além da integridade do gzip. |
| Cabeçalho, UTF-8 ou CSV | Confira se recebeu CSV separado por vírgulas, com title, price e product_link, em vez de HTML de login. Verifique aspas, campos muito longos e existência de linhas de produtos. |

Uma coleta concluída com zero ofertas elegíveis tem diagnóstico próprio de filtros. A mensagem antiga CollectorError sozinha não identifica o motivo da falha de coleta.

## Fontes

### Shopee (feed de produto do painel de afiliados)

1. No painel da Shopee, abra **Criativo > Feed de produto** e clique em **Ver Link** no feed **Shopee Brasil**.
2. Coloque a URL completa em `SHOPEE_FEED_URL` no `.env`.
3. Para testar apenas a Shopee, use o laboratório acima. O modo `--collect-only` também consulta as demais fontes configuradas.

Como o feed é lido:
- O campo `product_short_link` pode fornecer um link curto da Shopee. Confira a atribuição nos relatórios do programa.
- Preço de venda e preço cheio vêm do próprio feed, e o desconto é calculado a partir deles.
- Só entram produtos com **nota igual ou acima de `SHOPEE_MIN_RATING`** (padrão 4,8).
- O feed **não traz quantidade de vendas**. A ordenação usa o desconto somado a um bônus pela nota. Isso não garante que o produto venda muito.

### Ordenação e variedade

- As ofertas são ordenadas pela pontuação: desconto real mais bônus pela nota. Nota abaixo de 4,5 reduz a pontuação.
- `MAX_PER_CATEGORY_PER_CYCLE` limita quantas ofertas da mesma categoria entram em cada ciclo. O excedente fica para o próximo ciclo.

### Awin (oficial): caminho recomendado para a KaBuM

A KaBuM tem programa de afiliados oficial pela **Awin** (aceita pessoa física maior de 18 anos).
1. Cadastre-se como afiliado na Awin e peça aprovação para o programa da KaBuM.
2. Quando aprovado, gere o feed de produtos na Awin e copie a URL.
3. Coloque no `.env`: `AWIN_FEED_KABUM=<url do feed>`. O nome depois de `AWIN_FEED_` vira a loja (`kabum`, `shopee`...).

Os campos lidos são os padrões do feed da Awin: `product_name`, `search_price`, `rrp_price`, `currency`, `in_stock`, `aw_deep_link`, `merchant_deep_link`, `aw_image_url` e `merchant_image_url`. Aceita CSV ou XML, com ou sem gzip.

> A leitura da Awin foi testada com exemplos locais. Valide o feed autorizado e a atribuição comercial antes de operar.

O feed é baixado no máximo a cada `AWIN_REFRESH_MINUTES`. Se o download falhar, o bot usa a última cópia.

### KaBuM (API interna): desligada por padrão

O código também tem um coletor da API interna que o site da KaBuM usa. Não é uma API pública: pode bloquear seu IP e viola os termos da loja. Só funciona com `KABUM_UNOFFICIAL_API=true`, e o bot avisa ao iniciar. Use o feed da Awin.

### Mercado Livre: token e renovação

A busca do Mercado Livre pode responder **403** sem autenticação. Com um aplicativo cadastrado, o bot renova o token sozinho.

1. Crie um aplicativo em **developers.mercadolivre.com.br**.
2. Gere a autorização da sua conta (siga a seção de autenticação da documentação). Ao final você tem `access_token` e `refresh_token`.
3. No `.env`, preencha:
   ```
   ML_CLIENT_ID=<App ID>
   ML_CLIENT_SECRET=<Client Secret>
   ML_REFRESH_TOKEN=<refresh_token>
   ```
4. `python main.py --collect-only` verifica a coleta pública ou com token estático. Esse diagnóstico não testa a renovação OAuth.

Como funciona:
- O access_token vale cerca de 6 horas. O bot renova 5 minutos antes de vencer, e também quando a API responde 401.
- O Mercado Livre troca o refresh_token a cada renovação. O novo é salvo na tabela `kv` do `promos.db`, e tem prioridade sobre o valor do `.env`. **Por isso, depois da primeira execução, o `.env` pode ficar com o refresh_token antigo sem problema.**
- **Não rode duas instâncias do bot ao mesmo tempo com o mesmo banco.** Elas podem trocar o refresh_token ao mesmo tempo e uma delas perder o acesso.
- Se a renovação falhar (credenciais erradas ou refresh_token revogado), o log mostra o motivo. Gere um novo refresh_token pelo painel e atualize `ML_REFRESH_TOKEN`.

Se a API continuar respondendo 403 mesmo com token válido, o token não libera a busca pública. Nesse caso não há caminho gratuito confiável para o Mercado Livre por enquanto.

O bot não contorna bloqueios. Ele registra o erro e segue com as outras fontes.

## Afiliados e o aviso ao público

- Por padrão (`REQUIRE_AFFILIATE=true`), oferta **sem** link rastreado é ignorada.
- O aviso "Links de afiliado…" (`DISCLOSURE_TEXT`) aparece **só** nas mensagens com link rastreado. Nunca fica em mensagem com link comum.
- Links rastreados vêm de: `aw_deep_link` (Awin), templates `AFFILIATE_TEMPLATE_<LOJA>` (precisam ter `{url}`), `AMAZON_TAG` e `MERCADOLIVRE_MATT_TOOL`.
- `REQUIRE_AFFILIATE=false` existe só para testes. O bot avisa ao iniciar.

## Regras de envio

- **Por canal** — Uma falha temporária confirmada permite nova tentativa apenas no destino pendente. Resultado incerto vira `UNKNOWN` e exige revisão manual.
- **Repostagem:** oferta já enviada a um canal só volta depois de `REPOST_COOLDOWN_DAYS`, e só se o preço tiver caído `REPOST_PRICE_DROP_PCT`.
- **Mesmo ciclo:** a mesma oferta em buscas diferentes é publicada uma vez.
- **Descontos:** entre `MIN_DISCOUNT_PCT` e `MAX_DISCOUNT_PCT` (padrão 20% a 80%). Acima disso, quase sempre é preço original errado.
- **Fila** — Ofertas além de `MAX_POSTS_PER_CYCLE` aguardam na fila. A validade usa `BACKLOG_MAX_AGE_MINUTES` ou `FEED_MAX_AGE_MINUTES`, conforme a fonte.
- **Demonstração** (`--demo`) usa apenas exemplos locais, sem rede ou leitura da configuração de produção.
- **Diagnóstico** (`--dry-run` e `--collect-only`) consulta fontes externas, sem publicação, worker, gravação de logs em arquivo ou acesso ao banco de produção. A prévia usa SQLite em memória. A coleta isolada apenas lista os produtos. Sem `ML_ACCESS_TOKEN` válido, a busca do Mercado Livre pode ficar indisponível. Nenhum diagnóstico renova tokens. Veja [modos de execução](ARCHITECTURE.md#modos-de-execução).
- **Sem canal:** o bot não inicia fora do dry-run. Antes ele marcava ofertas como enviadas sem enviar.

## Telegram

1. @BotFather → `/newbot` → copie o token.
2. Adicione o bot como **administrador** do canal, com permissão de postar.
3. `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` (o ID começa com `-100`).

O Telegram recebe HTML com texto escapado. Legendas longas seguem como texto. Após despacho de foto, o fallback para texto exige rejeição HTTP 400 sem espera solicitada.

## WhatsApp

O WhatsApp **não oficial** pode banir o número, principalmente com volume alto ou postagens em grupos de terceiros. Use número dedicado e comece com 1 grupo que você controla.

### Baileys com conexão persistente

`WHATSAPP_MODE=baileys` usa `whatsapp-test/worker.mjs`. Ele mantém **uma** conexão aberta e recebe os envios do bot. Não abre uma conexão nova por mensagem.

Passos:
```bash
cd whatsapp-test
npm ci                      # usa o package-lock.json
node test.mjs list          # pareia: escaneie o QR no WhatsApp > Aparelhos conectados
```
Depois, no `.env`: `WHATSAPP_ENABLED=true`, `WHATSAPP_MODE=baileys`, e `WHATSAPP_TARGETS` com o ID do grupo (`...@g.us`). O `node test.mjs list` mostra os IDs.

O worker precisa de Node 18+ no PATH. Se a sessão cair (ex.: você desconectou o aparelho), o bot registra o erro e tenta reconectar. Se não der, repareie com `node test.mjs list`.

**Não rode `test.mjs` enquanto o bot estiver ativo.** Os dois usam a mesma pasta de sessão e podem corrompê-la.

### Modo Evolution API

`WHATSAPP_MODE=evolution` envia por HTTP para uma Evolution API própria. Não é a configuração padrão.

## Rodar 24/7

**systemd** (Linux): `/etc/systemd/system/promos.service`
```ini
[Unit]
Description=Bot de promocoes
After=network-online.target

[Service]
WorkingDirectory=/opt/promos
EnvironmentFile=/opt/promos/.env
ExecStart=/usr/bin/python3 main.py
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

**Docker:** a sessão do WhatsApp precisa existir antes, então pareie no host e depois monte a pasta:
```bash
docker build -t promos .
docker run -d --env-file .env \
  -v promos-data:/data \
  -v "$(pwd)/whatsapp-test/auth-promo:/app/whatsapp-test/auth-promo" \
  promos
```
A imagem não contém `.env`, banco nem sessão (ver `.dockerignore`).

## Testes

```bash
python -m unittest discover -s tests -t .
```

Cobrem: parsing do feed da Awin (CSV, XML, gzip), filtros e cache do feed, links rastreados, aviso de afiliado só em link rastreado, cooldown e queda de preço, envio independente por canal, fila e limite, validação de configuração, o protocolo do worker do WhatsApp (com um imitador em Python), reinício após queda e timeout.

A suíte usa bancos temporários ou em memória e serviços simulados. A [validação registrada](ROADMAP.md) distingue a execução local atual da baseline testada no Linux.

## Estrutura

| Arquivo | Responsabilidade |
|---|---|
| `main.py` | Ciclo, fila, regras de envio, CLI |
| `config.py` | Variáveis de ambiente, `.env`, validação e avisos |
| `categories.py`, `discovery.py`, `collection_budget.py` | Taxonomia, planejamento e limites |
| `collectors.py` | Awin, Shopee, Mercado Livre, KaBuM e JSON genérico |
| `affiliate.py`, `destinations.py` | Montagem dos links e validação local por fonte |
| `notifiers.py` | Telegram, Evolution, worker Baileys |
| `formatter.py` | Textos das mensagens |
| `storage.py` | SQLite: envio por canal, histórico de preço, migração |
| `utils.py` | Preço em reais, HTTP com retry, redação de segredos |
| `models.py` | `Product` |
| `whatsapp-test/worker.mjs` | Worker persistente do WhatsApp |
| `whatsapp-test/test.mjs` | Pareamento e testes manuais do WhatsApp |

## Segurança

- Proteja a configuração, os tokens OAuth persistidos no SQLite, as sessões e os backups. Veja [credenciais e rotação](ARCHITECTURE.md#credenciais-e-rotação-19).
- Mensagens de erro são redigidas antes de ir para o log (token do Telegram, chave da API).
- A pasta `whatsapp-test/auth-promo/` é a credencial do número. **Não compartilhe, não coloque em zip, não versione.**
- Se algum segredo vazar (token do bot, chave, sessão do WhatsApp), revogue: token no @BotFather, chave no painel, e em WhatsApp > Aparelhos conectados desconecte o aparelho e repareie.
- O pre-commit opcional ajuda a detectar segredos. Revise os arquivos antes de cada commit.


## Solução de problemas

| Sintoma | O que fazer |
|---|---|
| `Configuração: nenhum canal configurado` | Preencha `TELEGRAM_*` ou `WHATSAPP_*`, ou use `--dry-run`. |
| `Mercado Livre: respondeu 403` | Ver a seção Mercado Livre. |
| `sessão não pareada` | Rode `node test.mjs list` em `whatsapp-test/` e escaneie o QR. |
| `sessão encerrada no celular` | Repareie com `node test.mjs list`. |
| `Falha em telegram ... Bad Request` | Confirme que o bot é admin do canal com permissão de postar. |
| Canal sem mensagens, mas sem erro | Rode `--collect-only`. Pode não haver ofertas que passem nos filtros. |

### Ranking de promoções

`RANKING_MODE=legacy` preserva SORT_BY e é a opção de retorno. Use `shadow` para comparar projeções sem mudar envios ou `intelligent` para priorizar por nota, confiança e diversidade após os filtros. Valores iniciais de RANKING_WEIGHTS em ordem de histórico, economia, condições comerciais, comparação, reputação e atualidade são 35,25,15,10,10,5. CONFIDENCE_LEVELS usa 45,75. Veja [fórmulas e limites](ARCHITECTURE.md#ranking-experimental). Calibrar com cliques, conversões, vendas e feedback reais antes de mudar o padrão.

[Benchmark e simulação local](docs/BENCHMARKS.md#bloco-i--seleção-e-ranking) com dados fictícios e sem envio.

### Achadinhos

Uma luminária de mesa pode interessar pelo tema e pelo preço atual mesmo sem preço original. A seleção de promoções mantém seus filtros de desconto. Os dois motores usam a mesma coleta e fila.

| FINDS_MODE | Efeito |
|---|---|
| `disabled` | Padrão. Somente promoções. |
| `shadow` | Calcula a coleção e métricas sem alterar a publicação. |
| `active` | Prioriza a coleção e depois as demais promoções conforme RANKING_MODE, que continua legacy por padrão. |

Exemplo de configuração local para uma coleção de acessórios

```dotenv
FINDS_MODE=shadow
FINDS_WEIGHTS=25,25,15,15,15,5
FINDS_COLLECTION={"theme":{"name":"Setup gamer","keywords":["mouse pad","hub USB"],"categories":["peripherals","electronics","other"],"minimum":10,"maximum":100},"quantity":4,"per_term":2,"min_score":40,"min_confidence":30,"min_content":25,"marketplace":""}
```

Com `{}`, a regra padrão usa termos de casa, organização, cozinha, presentes e acessórios de `finds.DEFAULT`, sem restrição de loja ou categoria, até R$ 100. Seleciona até 5 itens, no máximo 2 por termo. Mínimos de nota, confiança e conteúdo são 35, 25 e 25. Defina `theme.name` e `theme.keywords` para trocar o tema. Categorias usam IDs de categories.py. O orçamento é por item, com preço anunciado e frete à parte. A lista pode sair incompleta.

Os pesos representam preço, relevância, diferenciação, evidências, conteúdo e atualidade. Consulte [critérios e limites](ARCHITECTURE.md#achadinhos) e [simulação](docs/BENCHMARKS.md#bloco-j). Avalie primeiro em shadow. Para voltar ao fluxo de promoções, use disabled. Shadow continua permitindo os envios normais de promoções.

### Política de disponibilidade

`AVAILABILITY_POLICY=standard` aceita estoque desconhecido sem afirmá-lo. `strict` exige informação explícita de disponível ou limitado, respeitando variante, região e validade. Pode reduzir o volume drasticamente. A revisão é local. Mercado Livre, feeds Awin e KaBuM dependem dos campos presentes. O leitor Shopee não confirma estoque e não há API comercial Amazon validada. JSON autorizado depende de metadados estruturados. Nenhum adaptador atual faz verificação ao vivo antes de publicar.

### Próximas entregas

A [landing KW Promos](landing/README.md) está implementada localmente. Na raiz, execute `python -m http.server 8000 --bind 127.0.0.1 --directory landing` e abra http://127.0.0.1:8000/. Os convites aguardam autorização. O [roadmap](ROADMAP.md) prevê [integrações comerciais](AFFILIATES.md) em L. A fundação web privada começa em M. Confira os [controles atuais e propostos](SECURITY.md).
## Diagnóstico Shopee (K.10.2)

Execute `python main.py --shopee-diagnose` isoladamente com SHOPEE_FEED_URL configurada. O comando baixa apenas o feed, sem abrir banco ou canais. Analisa as primeiras COLLECT_PRODUCTS linhas não vazias (500 por padrão) antes dos filtros. Uma amostra ordenada pode não representar o catálogo. Linhas desalinhadas entram no denominador, sem contribuir para campos válidos.

O relatório mostra cabeçalhos normalizados reconhecidos, posição, tipos observados, preenchimento, validade sintática e ambiguidades. Colunas desconhecidas recebem campo_N. Texto genérico precisa ser imprimível, preços positivos e finitos, notas de 0 a 5, contagens inteiras não negativas, links conforme política local. Em global_item_attributes, JSON válido em objeto ou lista pode ter estrutura sem mapeamento. O relatório só mostra formas e nomes canônicos reconhecidos. Compartilhe apenas os agregados, sem o CSV ou URL. Nenhuma contagem confirma autenticidade ou atribuição.
## Famílias comerciais (K.10.3)

### Diagnóstico ampliado K.10.3.1

Para comparar as primeiras linhas com o relatório anterior, execute `python main.py --shopee-diagnose --examples 3`. Para distribuir a análise por todo o CSV já baixado, use:

```powershell
python main.py --shopee-diagnose --sample-size 10000 --examples 3
```

Escolha de 1 a 10.000 registros com --sample-size. O teto vale para linhas analisadas, incluindo duplicatas, sujeito ao prazo e aos limites de download e expansão. --examples aceita de 0 (padrão) a 5 exemplos por tipo. Estruturas mostram caminhos e tipos. Com exemplos habilitados, apenas termos de um vocabulário fechado podem aparecer como valores, sem interpretar IDs ou status. Títulos desconhecidos são abreviados e filtrados. Revise os exemplos e nomes de categorias antes de compartilhar. Nunca envie o CSV, URLs privadas ou segredos.

Compare preenchimento com validade sintática. Uma lista JSON válida pode também constar como sem interpretação. Sem coluna direta significa apenas ausência daquele cabeçalho. A descrição truncada aproveitável conta como válida. O relatório separa rejeições atuais dos motivos do antigo isprintable. A distribuição das categorias dos desconhecidos ajuda a localizar lacunas de vocabulário. Sugestões não atestam qualidade ou autenticidade. Descontos do feed são anunciados, sem verificação histórica neste comando.

O diagnóstico também conta famílias por linha alinhada, antes de qualquer seleção. Product.commercial_family fornece família, grupo de diversidade, papel, categoria ampla, termos e motivo. Por exemplo, fones e headphones compartilham personal_audio. Um SSD com várias capacidades continua SSD, com ambiguidade de preço indicada em enrichment. Nenhum rótulo garante autenticidade, confiabilidade ou economia.
## Qualidade documental K.10.4

QUALITY_WEIGHTS aceita seis pesos não negativos somando 100. Padrão experimental 20,20,15,25,10,10 para identificação, especificações, variante, conteúdo, avaliações e classificação. Nenhuma marca garante autenticidade. Nota sem volume não pontua. O diagnóstico dos 10.000 registros relatados revelou 9.023 listas opacas. attr_id, status e campos mascarados continuam sem uso comercial.
### Confiança no feed
A prévia distingue leitura direta, arquivo novo localmente, repetição válida, expiração e falha. Mostra evidências, observações, dias e fontes históricas. Uma repetição não renova a validade nem cria histórico. Cinco dias distintos são necessários para a referência de 30 dias. A economia anunciada pode continuar sem sustentação histórica.
## Admissão comercial experimental (K.10.6)

Para comparar as duas seleções no laboratório configurado, sem envio, use

```powershell
python main.py --telegram-test --admission-preview --strategy hibrido --limit 5
```

O comando consulta a Shopee e utiliza o histórico e os controles de fila do laboratório. Requer a configuração habitual do laboratório. A opção --admission-preview compara a mesma coleta com a política desligada e ativa, sem chamar o Telegram. Sem essa opção, --telegram-test mantém o fluxo com confirmação de envio.

ADMISSION_MODE aceita disabled (padrão), shadow (mede sem mudar a seleção) e active (apenas APPROVED segue para seleção). Shadow na operação normal permite os envios habituais. PROMO_ADMISSION=50,35,40,40 e FIND_ADMISSION=45,45,30,40 são hipóteses configuráveis de mínimos para qualidade documental, oportunidade na estratégia, confiança e relevância, nessa ordem, de 0 a 100. O limite de vagas é um teto. REVIEW não cria uma fila de aprovação humana.

Avalie em lotes de diferentes nichos e dias. Revise manualmente a correspondência entre preço e variante, conteúdo, necessidade do público e motivo da decisão. Meça aprovações indevidas e oportunidades perdidas antes de ativar. As 10.000 linhas relatadas concentram-se fora de tecnologia e não calibram os limiares.
## Descoberta independente no CSV Shopee

O laboratório permite testar uma estratégia por execução com uma única leitura do feed. Estes comandos usam o banco isolado e encerram antes de contatar o Telegram.

```powershell
python main.py --telegram-test --admission-preview --strategy promocoes --limit 5
python main.py --telegram-test --admission-preview --strategy achadinhos --limit 5
python main.py --telegram-test --admission-preview --strategy hibrido --limit 5
```

Na operação normal FINDS_MODE permanece disabled por padrão. Em active as rotas compartilham o orçamento. Em shadow as vagas de coleta para promoções têm precedência. SHOPEE_MIN_RATING, SHOPEE_EXCLUDE e EXCLUDE_WORDS são comuns. Para restringir só uma estratégia, use SHOPEE_PROMO_EXCLUDE ou SHOPEE_FIND_EXCLUDE. As listas adicionais são opcionais e separadas por vírgula.

- Promoções usam SEARCH_QUERIES, SHOPEE_CATEGORIES e SHOPEE_SUBCATEGORIES.
- Achadinhos usam o tema de FINDS_COLLECTION. SHOPEE_FIND_QUERIES é um refinamento opcional, independente das consultas tradicionais. SHOPEE_FIND_CATEGORIES e SHOPEE_FIND_SUBCATEGORIES começam sem restrição. Os filtros de cada nível aceitam nomes ou IDs do feed. As categorias internas do tema permanecem separadas.

Exemplo de perfil configurável para casa e utilidades, sem inventar IDs

```dotenv
FINDS_COLLECTION={"theme":{"name":"Organização doméstica","keywords":["organizador","caixa organizadora","porta temperos"],"maximum":100}}
```

Troque nome e termos para explorar decoração, iluminação, cozinha, escritório e setup, animais ou ferramentas. Nenhuma marca é exigida. O funil conta linhas por estratégia e anúncios únicos após o orçamento compartilhado. Uma linha pode atender às duas estratégias.
## Diversidade comercial e leitura da prévia

A seleção proposta em --admission-preview ativa a diversidade compartilhada entre achadinhos e promoções. Na operação normal ela acompanha ADMISSION_MODE=active. O padrão continua disabled. Os comandos de diagnóstico acima não exigem ativar a política.

Compare os funis do CSV com as decisões por estratégia após os filtros obrigatórios. Uma oferta pode aparecer nos dois funis. Cada motivo conta uma evidência e os totais de motivos podem superar os de produtos. A prévia mostra até três exemplos de REVIEW por estratégia. A projeção anterior à diversidade usa os limites de lote e categoria. O resultado posterior inclui a revalidação e a formatação. Confira fontes, categorias e famílias. Uma proposta vazia é válida.

Um código como T90, A6s ou ULT-667 é um identificador textual. Um único código precedido de modelo ou model é uma inferência. O campo estruturado model representa declaração explícita da fonte, sujeita a confirmação independente. Nenhuma pista do título aumenta a nota ou altera a identidade. A prévia distingue média sem volume de nota com contagem conhecida.
## K.10.8.1 — Leitura e avaliação

SHOPEE_SCAN_ROWS limita a leitura a 50.000 linhas por padrão (1 a 100.000). Acima do teto, o lote falha em vez de publicar a partir de um recorte arbitrário. Permanecem os limites de download, expansão e tempo. COLLECT_PRODUCTS limita candidatos retidos (500 por padrão). MAX_POSTS_PER_CYCLE ou --limit limita o lote final. Nenhum limite é meta.

Na proposta ativa, nota média isolada não pontua. Qualidade documental mede clareza das informações aplicáveis à família. A qualidade aparente resume apenas sinais de avaliações com contagem. Qualidade física comprovada continua desconhecida. Relevância e tema são aproximações de desejabilidade a revisar pelos sócios. A confiança descreve a evidência disponível e a oportunidade financeira depende da estratégia e do histórico. Ausência de evidência não comprova defeito.
## K.10.11 — Cobertura de arquivos locais da Shopee

Use arquivos autorizados UTF-8, separados por vírgula, com cabeçalhos title, price e product_link. Informe até oito caminhos locais .csv ou .csv.gz, em ordem. Os identificadores F1, F2 etc. seguem essa ordem. Troque os caminhos pelos arquivos fornecidos pelos sócios. A pasta dos feeds e os relatórios devem ficar fora do Git e da publicação estática.

```powershell
python main.py --shopee-coverage "C:\Feeds\casa.csv" "C:\Feeds\tecnologia.csv.gz" --examples 12
```

Para guardar um novo relatório JSON no PowerShell sem substituir um arquivo existente, use

```powershell
python -X utf8 main.py --shopee-coverage "C:\Feeds\casa.csv" "C:\Feeds\tecnologia.csv.gz" --examples 20 | Out-File -Encoding utf8 -NoClobber -FilePath "C:\Feeds\revisao.json"
```

O comando não carrega .env, não usa rede, banco, APIs de mensagens ou imagens. Os arquivos configuram apenas esta execução. SHOPEE_FEED_URL continua sendo a única URL de coleta normal. --examples aceita 0 a 40 (padrão 8). Código de saída 1 indica cobertura incompleta. Os resultados válidos continuam disponíveis.

Para Kayan e Wallace, revisem separadamente cada amostra, anotando utilidade para o nicho, clareza da variante, evidência que falta, atratividade e se recomendariam a compra. Comparem divergências antes de ajustar critérios. A amostragem busca variedade entre famílias, temas e faixas, sem estimar a proporção de produtos desejáveis. Confiram os títulos sanitizados antes de compartilhar. Referência de imagem não indica qualidade visual.

A simulação usa padrões locais e temas de exemplo, sem restringir a pesquisa a tecnologia. Considera o primeiro tema aplicável, ou promoção quando nenhum se aplica. Não confere validade atual, estoque remoto, histórico, cooldown ou comissão. O relatório não autoriza envio. Uma eventual aprovação sem atualidade verificada fica em REVIEW.
### K.10.11.1 — Arquivos grandes

Com os dois CSVs autorizados em `feeds` na raiz do projeto, execute no PowerShell. A seleção abaixo usa os tamanhos informados e ordena Brasil antes de Oficial BR. Se os arquivos forem substituídos, informe os novos caminhos diretamente.

```powershell
$arquivos = @(Get-ChildItem -LiteralPath .\feeds -File -Filter '*.csv' | Where-Object { $_.Length -in 22249357,198213822 } | Sort-Object Length | Select-Object -ExpandProperty FullName)
if ($arquivos.Count -ne 2) { throw "Confira os dois CSVs autorizados." }
python -X utf8 main.py --shopee-coverage @arquivos --examples 20
```

O progresso (início, a cada 5.000 registros e término) vai para stderr. O stdout é um único JSON em UTF-8. Não combine os dois fluxos. Para guardar uma nova cópia no Windows PowerShell, use o mesmo array de caminhos e o bloco abaixo. O ajuste de codificação é temporário.

```powershell
$anterior = [Console]::OutputEncoding
try {
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    python -X utf8 main.py --shopee-coverage @arquivos --examples 20 | Out-File -Encoding utf8 -NoClobber -FilePath .\feeds\cobertura.json
} finally {
    [Console]::OutputEncoding = $anterior
}
```

| Opção exclusiva do diagnóstico local | Padrão | Máximo |
| --- | ---: | ---: |
| --coverage-mib (entrada por arquivo) | 256 | 512 |
| --coverage-expanded-mib (após expansão por arquivo) | 384 | 768 |
| --coverage-rows (registros por arquivo) | 250000 | 500000 |
| --coverage-seconds (segundos por arquivo) | 600 | 1800 |
| --coverage-index-mib (estimativa global do índice) | 192 | 384 |

Valores inteiros positivos. Os orçamentos globais de entrada, expansão, registros e tempo são o dobro do limite individual de cada recurso. O índice é compartilhado. Os limites não alteram downloads ou o bot.

Leia `estado` no relatório e em cada arquivo. Uma execução completa retorna 0. Uma execução parcial ou malsucedida retorna 1. O código `erro` identifica o recurso ou problema de leitura. Para limites, confira `detalhe`, com valor observado, limite e unidade. Uma análise parcial pode incluir somente um prefixo, ou apenas os arquivos concluídos quando outro falhou. Compare a sobreposição definitiva somente quando ambos estiverem completos. O nome apresentado conserva apenas termos conhecidos. Use F1, F2 etc. para distinguir arquivos com nomes iguais.
## Catálogos Shopee por URL

Para continuar com um CSV no coletor anterior, mantenha `SHOPEE_FEEDS=[]` e `SHOPEE_FEED_URL`. Para automatizar as duas fontes, copie este exemplo de uma linha para a configuração privada e substitua os dois endereços reservados pelas URLs HTTPS de download autorizadas. Guarde parâmetros de assinatura somente na configuração privada. Não coloque links reais em relatórios, comandos ou commits.

```dotenv
SHOPEE_FEEDS=[{"id":"br","url":"https://example.invalid/br","enabled":true,"priority":10,"refresh_minutes":1440},{"id":"oficial","url":"https://example.invalid/oficial","enabled":true,"priority":10,"refresh_minutes":1440}]
COLLECT_SECONDS=300
DOWNLOAD_TIMEOUT_SECONDS=120
```

Uma lista não vazia substitui a configuração anterior inclusive com todos os catálogos desativados. Use aliases públicos estáveis de 1 a 24 caracteres (letra minúscula inicial, letras minúsculas ASCII, algarismos, hífen e sublinhado). Para um catálogo dividido, substitua `"url":"..."` por `"parts":["https://example.invalid/p1","https://example.invalid/p2"]` mantendo a ordem. Até 12 URLs distintas. Prioridade maior é consultada primeiro (0–100, padrão 0). A frequência de 5 a 10080 minutos (padrão 1440) é verificada a cada ciclo do processo ativo. Uma nova execução baixa novamente.

Os tetos de SHOPEE_MULTI_FILE_MIB e SHOPEE_MULTI_TOTAL_MIB são 256 e 512 MiB por padrão, aplicados separadamente ao corpo e ao conteúdo expandido. SHOPEE_MULTI_ROWS e SHOPEE_MULTI_TOTAL_ROWS limitam a 150000 e 250000 linhas. Reserve espaço temporário para cache, download e cópia em validação. COLLECT_SECONDS e DOWNLOAD_TIMEOUT_SECONDS são parâmetros compartilhados com outros coletores. Os valores acima são sugestões para arquivos grandes. Os limites de requisições, de candidatos e de validade permanecem ativos.

### Validação pelo operador

1. Habilite apenas `br`, depois apenas `oficial`, depois ambos. Em cada etapa execute `python -X utf8 main.py --shopee-sources`. O comando contata somente os feeds configurados, usa as duas rotas de descoberta e termina sem abrir banco ou canais. Também aceita a URL legada usando o transporte novo para diagnóstico.
2. Confira `state`, `rows`, `bytes`, `last_modified`, `stats` e `conflicts_by_field`. Código de saída 0 indica completo, 1 parcial por problema operacional, 2 falha. `selected` representa candidatos antes da admissão. Um anúncio compartilhado aparece nas contagens de cada origem e uma vez no total. Um relatório novo inicia com cache vazio e desconhece versões vistas em outros processos.
3. HTTP 401, 403 ou 410 indica possível expiração ou recusa. Verifique autorização e substitua a URL somente no ambiente privado. Não retire proteções de rede. Sem Last-Modified, a primeira leitura é o limite local de conhecimento. Confirme a periodicidade do arquivo no painel antes da operação.

O JSON é UTF-8. Em Windows PowerShell antigo, para evitar recodificação na captura, use `cmd.exe /d /c "python -X utf8 main.py --shopee-sources > feeds\estado.json"` com a pasta local já criada. Leia com `Get-Content -Raw -Encoding UTF8 feeds\estado.json | ConvertFrom-Json`. A causa da apresentação anterior permanece sem confirmação. Para testar offline use `python -m unittest tests.test_shopee_multi` e `python -m tests.benchmark_shopee_multi`.
### Interpretação de --shopee-sources

- `complete` indica obtenção e processamento completos das fontes. `partial` indica problema operacional com alguma fonte ou limite de comparação ou veto. Consulte `operational_issues` e os estados por parte. `failed` indica que nenhuma parte saudável ficou disponível ou houve falha impeditiva.
- `candidate_limit_reached` indica candidatos fora do corte. `stats.aceitos` e `selected` são contagens de pré-seleção. `admission_evaluated=false` significa que a quantidade comercialmente aprovada permanece desconhecida. O diagnóstico não envia ofertas.
- `differences_by_reason` separa colunas ausentes (missing_column), valores vazios (empty_value), representações equivalentes (representation) e metadados (metadata). `conflicts_by_field` identifica suspensões. Colunas fora da lista segura ficam em outros. Valores e URLs não são exibidos.
- No relatório anterior, dos 2.127 candidatos, 500 chegaram à pré-seleção e 1.627 (76,5%) ficaram fora. Uma análise semântica restrita a esse lote perderia acesso à maioria dos candidatos. Ainda não se sabe quantas boas ofertas seriam perdidas. O teto continua 500 por padrão.
