# KW Autopilot V20 — lotes do Mercado Livre no Edge

## O que esta entrega faz

Extensão local Manifest V3 + ponte Python/SQLite. Não precisa de Playwright, servidor HTTP, chaves de API, login separado ou nova dependência Python. O operador usa a própria sessão normal do Edge e o gerador oficial. A extensão copia originais para o clipboard por ação explícita, abre o gerador e prepara respostas locais. Não lê cookies, conteúdo de sites ou abas existentes; não intercepta tráfego, não simula cliques, não gera referências nem altera links oficiais.

A importação verifica o lote original, a identidade do anúncio, a etiqueta, o código matt_tool, links duplicados, validade temporal e confirmação individual. A correspondência sugerida pela ordem das linhas não é prova. Links curtos meli.la e formatos distintos do social completo observado são recusados; não se inferem destinos nem propriedade de links opacos. A confirmação do operador não prova atribuição de comissão.

- Originais manuais (inclusive páginas de catálogo) ficam em KV como `kw:ml-bridge:link:...` no estado `awaiting_catalog`. Não são produtos inventados, não aparecem automaticamente no Radar administrativo e não são publicados.
- Originais exportados de registros recentes e inequívocos do backlog, com a mesma observação no retorno, podem entrar no `LinkRegistry` existente via `kw_link_import.import_batch`. O planejamento `--kw-plan` já consulta esse registro. Ele ainda exige curadoria, evidências e revalidação, sem envio.
- Cada importação é atômica, parcial por confirmação explícita, idempotente para a mesma resposta e sem reservas de entrega. Uma associação divergente ou link repetido entre produtos bloqueia a transação.
- Limites locais adotados: 20 URLs por lote, lote de 24h, observação do catálogo de até 30 minutos, evidência registrada por até 7 dias. Não são limites oficiais ou garantia de validade do programa.
- Não muda `.env`, WhatsApp, SMTP/Telegram, coleta Shopee, OAuth, seleção ou publicação.

## Instalação no Edge (uma vez)

1. Instale a V20 no projeto usando o instalador do pacote.
2. Abra `edge://extensions` no perfil habitual do Edge.
3. Ative modo de desenvolvedor e selecione Carregar sem compactação.
4. Selecione a pasta `integrations\edge-ml` dentro da raiz do projeto (contém manifest.json).
5. Clique na extensão KW PROMOS — Lotes Mercado Livre. Ela abre uma aba própria; mantenha-a aberta durante o lote.

## Primeiro teste com URL real (sem publicação)

No PowerShell, na raiz do projeto:

```powershell
$lote = "$env:USERPROFILE\Downloads\kw-ml-lote.json"
python -m kw_ml_bridge prepare --account SUA_ETIQUETA --tool SEU_MATT_TOOL --interactive --out $lote
```

Cole uma URL original de anúncio ou catálogo do Mercado Livre, sem referência de afiliado, e dê Enter. Uma linha vazia encerra. Use 1 ou 2 produtos no primeiro teste, e um arquivo novo se já existir. O modo `--urls arquivo.txt` aceita UTF-8, um por linha e ignora linhas vazias. Sem essas opções, prepara até 20 produtos recentes do backlog que ainda não têm link registrado.

Na extensão, carregue o JSON, copie as URLs, abra o gerador, cole e gere usando sua conta. Copie os links completos de saída (social/etiqueta), volte à aba da extensão, cole os resultados, clique em Preencher como proposta. Confira cada correspondência, inclusive vendedor e variante, então marque as linhas que conferiu. Se a quantidade não coincidir ou houver erros, cole cada resultado na respectiva linha; não associe por aproximação. Baixe a resposta JSON.

Com o bot parado, execute:

```powershell
$resposta = Get-ChildItem "$env:USERPROFILE\Downloads" -Filter "kw-ml-resposta-*.json" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
python -m kw_ml_bridge import --batch $lote --response $resposta.FullName
python -m kw_ml_bridge status
```

A CLI usa o DB_PATH configurado; se necessário, passe `--db caminho-do-banco` **antes** do subcomando. Exige banco existente para importação; não sobrescreve arquivos de lote. A chave aleatória e os IDs validam a associação ao lote, não autenticam a origem do arquivo; trate JSONs como arquivos locais privados, não importe arquivos de terceiros e não compartilhe referências. Pause o bot para permitir o lock do SQLite.

Esperado para o modo manual, com 1 item confirmado: `{"received":1,"registered":0,"awaiting_catalog":1,"unmatched":0,"publication":false}`. Isso prova a troca entre navegador e Python, não preço, estoque, comissão ou publicação. Com backlog fresco correspondente, o item pode sair como `registered:1`. Se a observação mudar durante a conversão, fica pendente.

## Verificações

```powershell
python -m unittest tests.test_kw_ml_bridge -v
node --test integrations/edge-ml/protocol.test.mjs
```

Testes offline de protocolo, SQLite em memória, replay, alteração de observação, identidade de conta, erros de associação e expiração. A validação da interface no Edge real precisa da instalação local do operador. Não foi consultado endpoint privado nem sessão de afiliado.

## Próxima etapa

Completar fonte de descoberta do ML autorizada (consulta de anúncios e campanhas), provar vínculo entre preço, vendedor, variante e link, fazer piloto supervisionado no grupo já conectado. Este pacote não resolve descoberta automática do ML nem conversão desassistida; não inferir que instalação significa autorização da plataforma.
