# Bot de Promoções

Coleta ofertas de fontes oficiais (feed da Awin) e outras fontes, filtra por desconto, gera link de afiliado e publica no Telegram e no WhatsApp.
Usa só a biblioteca padrão do Python 3.10+. O WhatsApp usa Node (Baileys), veja a seção própria.

```
fontes → filtro (desconto, validade, idade) → link rastreado → canais
   ↑ fila (backlog)                            ├─ Telegram (HTML, foto)
   └─ SQLite: envio por canal, preço histórico └─ WhatsApp (worker Baileys, 1 conexão)
```

## Início rápido

```bash
cp .env.example .env              # preencha pelo menos TELEGRAM_* ou WHATSAPP_*
python main.py --demo             # exemplos, sem rede e sem publicar
python main.py --once --dry-run   # um ciclo real, só imprime (não grava no banco)
python main.py --collect-only     # lista o que as fontes devolvem
python main.py --once             # um ciclo publicando de verdade
python main.py                    # loop contínuo a cada POLL_MINUTES
```

Códigos de saída: `0` ok, `2` configuração inválida (o bot não inicia), `130` interrompido.

## Fontes

### Shopee (feed de produto do painel de afiliados)

1. No painel da Shopee, abra **Criativo > Feed de produto** e clique em **Ver Link** no feed **Shopee Brasil**.
2. Coloque a URL completa em `SHOPEE_FEED_URL` no `.env`.
3. Teste com `python main.py --collect-only`. As linhas com `shopee` mostram quantas ofertas passaram.

Como o feed é lido:
- Cada produto já vem com o link de afiliado (`product_short link`), então sai rastreado.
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

> **Atenção:** não consegui acessar um feed real da Awin daqui. A leitura foi testada com arquivos de exemplo no formato da documentação. Na primeira execução, rode `python main.py --collect-only` e confira se os produtos aparecem com `afiliado`.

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

- **Por canal:** cada oferta é registrada por canal. Se o Telegram falhar e o WhatsApp funcionar, o próximo ciclo reenvia só para o Telegram.
- **Repostagem:** oferta já enviada a um canal só volta depois de `REPOST_COOLDOWN_DAYS`, e só se o preço tiver caído `REPOST_PRICE_DROP_PCT`.
- **Mesmo ciclo:** a mesma oferta em buscas diferentes é publicada uma vez.
- **Descontos:** entre `MIN_DISCOUNT_PCT` e `MAX_DISCOUNT_PCT` (padrão 20% a 80%). Acima disso, quase sempre é preço original errado.
- **Fila:** o que não coube em `MAX_POSTS_PER_CYCLE` entra na fila. Ofertas da fila mais velhas que `BACKLOG_MAX_AGE_MINUTES` são descartadas.
- **Demonstração** (`--demo`) usa apenas exemplos locais, sem rede ou leitura da configuração de produção.
- **Diagnóstico** (`--dry-run` e `--collect-only`) consulta fontes externas, sem publicação, worker, gravação de logs em arquivo ou acesso ao banco de produção. A prévia usa SQLite em memória. A coleta isolada apenas lista os produtos. Sem `ML_ACCESS_TOKEN` válido, a busca do Mercado Livre pode ficar indisponível. Nenhum diagnóstico renova tokens. Veja [modos de execução](ARCHITECTURE.md#modos-de-execução).
- **Sem canal:** o bot não inicia fora do dry-run. Antes ele marcava ofertas como enviadas sem enviar.

## Telegram

1. @BotFather → `/newbot` → copie o token.
2. Adicione o bot como **administrador** do canal, com permissão de postar.
3. `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` (o ID começa com `-100`).

Mensagens usam HTML, com todo texto dinâmico escapado. Tenta foto primeiro. Se a legenda passar de 1024 caracteres ou a foto falhar, envia só texto, sem cortar o link.

## WhatsApp (leia antes de ativar)

O WhatsApp **não oficial** pode banir o número, principalmente com volume alto ou postagens em grupos de terceiros. Use número dedicado e comece com 1 grupo que você controla.

### Modo Baileys (recomendado): worker com uma conexão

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

Os testes **não** acessam a rede nem o WhatsApp. O que foi verificado de verdade: o `worker.mjs` roda no Node e recusa corretamente quando não há sessão. Ainda falta testar com uma sessão real pareada, com um feed real da Awin e com um canal de teste.

## Estrutura

| Arquivo | Responsabilidade |
|---|---|
| `main.py` | Ciclo, fila, regras de envio, CLI |
| `config.py` | Variáveis de ambiente, `.env`, validação e avisos |
| `collectors.py` | Awin (oficial), Mercado Livre, KaBuM (não oficial), JSON genérico |
| `affiliate.py` | Links rastreados e validação de templates |
| `notifiers.py` | Telegram, Evolution, worker Baileys |
| `formatter.py` | Textos das mensagens |
| `storage.py` | SQLite: envio por canal, histórico de preço, migração |
| `utils.py` | Preço em reais, HTTP com retry, redação de segredos |
| `models.py` | `Product` |
| `whatsapp-test/worker.mjs` | Worker persistente do WhatsApp |
| `whatsapp-test/test.mjs` | Pareamento e testes manuais do WhatsApp |

## Segurança

- Segredos apenas no `.env`. O `.gitignore` e o `.dockerignore` cobrem `.env`, banco e `auth-promo`.
- Mensagens de erro são redigidas antes de ir para o log (token do Telegram, chave da API).
- A pasta `whatsapp-test/auth-promo/` é a credencial do número. **Não compartilhe, não coloque em zip, não versione.**
- Se algum segredo vazar (token do bot, chave, sessão do WhatsApp), revogue: token no @BotFather, chave no painel, e em WhatsApp > Aparelhos conectados desconecte o aparelho e repareie.
- `.pre-commit-config.yaml` (opcional) impede commits com segredos.

## Solução de problemas

| Sintoma | O que fazer |
|---|---|
| `Configuração: nenhum canal configurado` | Preencha `TELEGRAM_*` ou `WHATSAPP_*`, ou use `--dry-run`. |
| `Mercado Livre: respondeu 403` | Ver a seção Mercado Livre. |
| `sessão não pareada` | Rode `node test.mjs list` em `whatsapp-test/` e escaneie o QR. |
| `sessão encerrada no celular` | Repareie com `node test.mjs list`. |
| `Falha em telegram ... Bad Request` | Confirme que o bot é admin do canal com permissão de postar. |
| Canal sem mensagens, mas sem erro | Rode `--collect-only`. Pode não haver ofertas que passem nos filtros. |
