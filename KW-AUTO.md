# KW PROMOS automático — captar, converter e postar

Implementado em 20/12/2026 a partir do pacote `kw-promos-para-o-kayan.zip`
(que já roda captando ofertas, gerando link de afiliado e postando no
WhatsApp), reaproveitando as peças que o `promos` já tinha e que são melhores:
perfil Edge dedicado sem modo furtivo, curadoria de categorias, worker
Baileys persistente com sessão já pareada e destinos do `.env`.

## O que o ciclo faz

1. **Capta**: página de ofertas do Mercado Livre + buscas de `SEARCH_QUERIES`
   (rodízio de até 6 por busca), lendo título, preço, preço anterior, foto,
   nota, vendidos e parcelamento do cartão.
2. **Filtra**: desconto mínimo 15%, nota mínima 4,3, vendidos mínimos 20 —
   sem nota ou sem vendidos comprovados no cartão, não entra.
3. **Enfileira** em `kw_auto.db` (fila própria, não mexe no `promos.db`):
   produto repetido só volta após 3 dias ou queda de preço de 10%+.
   Oferta parada na fila por mais de 12h expira.
4. **Revalida o preço** reabrindo a página do produto antes de postar.
   Preço subiu ou não deu para confirmar: não posta (regra anti-fake-news).
5. **Converte** no gerador oficial de afiliados, na sua sessão logada.
   Link curto `meli.la` gerado ali é aceito; link completo precisa conferir
   com a etiqueta do `.env`.
6. **Posta** foto + legenda no grupo de WhatsApp pelo worker Baileys
   existente (`whatsapp-test/`, sessão `auth-promo`). Envio sem confirmação
   é marcado como incerto e nunca reenviado sozinho, para não duplicar.

Ritmo padrão do modo contínuo: 1 oferta a cada 15 min, das 8h às 22h,
buscando mais quando restarem menos de 5 na fila.

## Antes de ligar (uma vez)

Na pasta `C:\Users\Kayan\Documents\promo-sistema\promos`:

```powershell
python -m kw_auto status
```

Confira: `whatsapp_configurado: true` (se vier `false` com destino e modo
baileys certos, falta `WHATSAPP_ENABLED=true` no `.env`), `etiqueta_ml_configurada: true`,
`matt_tool_configurado: true`. Se faltar etiqueta, preencha no `.env`
`MERCADOLIVRE_MATT_WORD` e `MERCADOLIVRE_MATT_TOOL` com os valores do seu
painel de afiliados (a etiqueta que existe hoje na conta). Não use a
etiqueta nem a tag de Amazon do pacote do Wallaci.

Login do Mercado Livre no perfil dedicado (se ainda não fez no piloto):

```powershell
python -m kw_auto login
```

Faça login manualmente na janela do Edge que abrir e pressione ENTER no
terminal. A sessão fica só nesse perfil, no seu PC.

Se o Playwright não estiver instalado: `python -m pip install playwright`
(não rode `playwright install`; ele usa o Edge já instalado).

## Teste em etapas (recomendado na primeira vez)

```powershell
python -m kw_auto buscar --authorized
python -m kw_auto fila
python -m kw_auto ciclo --authorized --dry-run
```

- `buscar` só capta e enfileira. O log mostra quantas entraram e por que
  as outras foram recusadas (ex.: `recusada_sem_nota_comprovada`).
- `ciclo --dry-run` revalida o preço, gera o link de verdade no gerador
  oficial e mostra a mensagem que sairia, **sem enviar** ao WhatsApp.

Se a fila vier vazia por falta de nota/vendidos nos cartões da página de
ofertas, configure `SEARCH_QUERIES` no `.env` com termos de busca
(ex.: `fone bluetooth,teclado mecanico,monitor gamer`) — os cartões de
busca costumam mostrar nota e vendidos — ou relaxe com
`--aceitar-sem-nota-vendidos`.

## Postar de verdade

Uma oferta só, para conferir no grupo:

```powershell
python -m kw_auto ciclo --authorized --enviar
```

Contínuo, sozinho:

```powershell
python -m kw_auto loop --authorized --enviar
```

Opções: `--intervalo-minutos 30`, `--hora-inicio 8`, `--hora-fim 22`,
`--limite-dia 20`, `--desconto-min 20`, `--nota-min 4.5`,
`--vendidos-min 50`. Ctrl+C para parar. O registro fica em `kw_auto.log`.

## Se parar ou recusar

- `login_manual_necessario` / `verificacao_de_seguranca_*` / `acesso_http_429`:
  o ciclo para de propósito e não insiste. Rode
  `python -m kw_auto diagnostico --authorized --pausar`: ele salva um print
  (`kw_auto_diagnostico.png`), mostra se a verificação está visível de
  verdade e pausa para você resolver manualmente na janela do Edge.
  Elemento de captcha oculto na página normal não trava mais a busca.
  Nada aqui contorna captcha ou bloqueio do Mercado Livre.
- `preco_nao_confirmado` / `preco_subiu`: a oferta foi pulada para não
  postar preço errado. Se acontecer com todas, me avise com o log que eu
  ajusto a leitura da página do produto.
- `WhatsApp nao configurado`: confira `WHATSAPP_ENABLED`,
  `WHATSAPP_MODE=baileys` e `WHATSAPP_TARGETS` no `.env`, e se a sessão
  `whatsapp-test/auth-promo` continua pareada.
- Envio `incerta`: confira o grupo antes de qualquer reenvio manual.

## Riscos que continuam existindo

- WhatsApp via Baileys não é oficial: existe risco de bloqueio do número.
  Use número dedicado ao projeto e volume baixo.
- A automação do gerador usa a sua sessão de afiliado no navegador.
  Se o Mercado Livre pedir verificação, pare e resolva manualmente.
- Comissão só se confirma no painel de afiliados; o link gerado no
  gerador oficial é o mesmo que você geraria na mão, mas confira os
  primeiros cliques/vendas por lá.

## O que não entrou (de propósito)

- **Amazon**: o pacote usa a tag do Wallaci (`wzpromos-20`) e o exemplo
  traz `kwpromos-20`. Só ligo a busca da Amazon quando você confirmar a
  **sua** tag de associado (`AMAZON_TAG` no `.env`).
- **Shopee**: conversão oficial depende da API de afiliados liberada.
- **Painel web do pacote**: o `promos` já tem painel próprio; o ciclo
  automático roda pelo terminal com log. Se quiser botões depois, a
  gente liga no painel existente.
- **Ponte whatsapp-web.js do pacote**: exigiria parear outro aparelho e
  abrir outro navegador. O worker Baileys que você já tem faz o mesmo
  com a sessão atual.

## Arquivos

- `kw_auto.py` — ciclo automático, fila, filtro, mensagem e comandos.
- `kw_ml_native.py` — busca de cartões (agora com nota/vendidos/
  parcelamento), gerador oficial e revalidação de preço na página.
- `tests/test_kw_auto.py` — testes do filtro, fila, mensagem e revalidação.
- `kw_auto.db` / `kw_auto.log` — criados na primeira execução. Não compartilhe.

## Qualidade, link curto e cupom (20/12)
- Link postado é o **curto** (`meli.la`) do gerador oficial; o completo só é usado para conferir a etiqueta quando aparece junto.
- Filtro de qualidade ligado por padrão: só entra marca reconhecida (lista em `MARCAS_QUALIDADE` no `kw_auto.py`), ou genérico excepcional (nota ≥ 4,8 e ≥ 5.000 vendidos). "Compatível com Samsung" não conta como Samsung. Para relaxar: `--aceitar-genericos`.
- A fila é ordenada por score (marca + nota + vendidos + desconto com teto), não só por % OFF, e título muito parecido com um já na fila não entra de novo.
- Cupom: o sistema procura código explícito no cartão e na página do produto ("use o cupom X") e posta `🎟️ Use o cupom: *X*`. Cupom sem código escrito (ex.: "15% OFF com cupom" aplicado no carrinho) não é inventado nem anunciado.


## Operacao visual no admin existente (sem terminal)
O motor esta integrado a pagina **Automacao** do admin que ja existia
(`admin/web/app/automacao`, servido em https://127.0.0.1:8443/automacao):
status WhatsApp/fila, botoes buscar/testar/postar 1/ligar-parar automatico/
reativar incertas/login ML/diagnostico, ajustes, fila com foto e log ao vivo.
Backend: `admin/kw_auto_admin.py` + rotas `/api/kw-auto` em `admin/server.py`.
Ajustes salvos em `kw_auto_admin.json`. Para abrir sem shell: dois cliques em
`KW Admin.pyw` (Area de Trabalho), que sobe `admin serve` se preciso e abre a
aba Automacao. Build novo da interface: `kw-admin-build.zip` +
`aplicar_build_admin.pyw` (dois cliques extrai em `admin/web/out`).

## Esteira ML + Amazon + Shopee (20/12/2026)
Fila unica com enfase no Mercado Livre (bonus de score ML > Amazon > Shopee,
diversidade por categoria e fonte). Amazon: pagina de ofertas + busca em
rodizio, preco revalidado na pagina do produto, link com `AMAZON_TAG`.
Shopee: feed CSV do painel de afiliados (`SHOPEE_FEED_URL`/`SHOPEE_FEEDS`),
link curto do proprio feed; sem feed configurado, a Shopee e pulada com aviso
no log. Pagina Automacao simplificada: so o Motor KW (secoes antigas da V23
removidas da tela). Fora da operacao: Telegram/RSS/Pega-Oferta/Awin/KaBuM e o
motor estrito de evidencias nao participam mais do fluxo de postagem.
