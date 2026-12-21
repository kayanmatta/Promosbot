# KW Autopilot V21 — descoberta automática de candidatos do Mercado Livre

## Escopo e referências

- [BlueBot](https://github.com/SaulloGabryel/BlueBot), `bot.py`: monitoramento com Telethon. Adaptamos o fluxo para múltiplas fontes explícitas, idade, deduplicação persistente, sem repassar texto ou mídia. O módulo `Affiliates/MercadoLivre_affiliate.py` não foi acessível nesta execução.
- [Pega Oferta](https://github.com/matheusmongarde/pega-oferta): README documenta `GET /api/v1/ofertas` e token `po_live_...`. Implementamos cliente de leitura para instância local, usando somente URLs como sinais. A implementação interna em `src/lib` não foi acessível; o formato JSON precisa de homologação real.
- [Smart Affiliate Bot](https://github.com/acellesantos/smart-affiliate-bot), `rastreador_ofertas.py`: ideias de histórico/cache e curadoria. O código de rastreio aceita links mesmo quando não cumprem sua verificação; também usa fallback de URL comum. Não reproduzimos essas falhas, nem técnicas anti-detecção. A licença de reutilização de código não foi identificada.
- Implementação própria, sem copiar arquivos inteiros dos projetos e sem dependências deles no motor. Não foi possível clonar os repositórios nesta execução.

## Instalação e configuração (uma vez)

Pare o bot principal se estiver rodando. Instale V21 usando o pacote. A nova CLI não altera contas, não usa o token do bot Telegram como sessão de leitura, não envia mensagens e não ativa as fontes existentes.

**Escolha uma fonte autorizada**, não é necessário ter as duas. Para Telegram, use somente canal/grupo em que o acesso automatizado e uso dos dados para descoberta sejam permitidos. Crie um aplicativo da sua conta em https://my.telegram.org/apps (documentação: https://core.telegram.org/api/obtaining_api_id). Instale a dependência opcional Telethon para o Python utilizado pelo bot:

```powershell
python -m pip install "telethon>=1.40,<2"
```

No `.env` local, configure `KW_TELEGRAM_API_ID` e `KW_TELEGRAM_API_HASH` com os valores do seu app. Nunca envie credenciais ou sessão pelo chat. Execute:

```powershell
python -m kw_ml_discover --telegram-login
python -m kw_ml_discover --telegram-channels
```

O primeiro faz login interativo uma vez, com sessão exclusiva em LOCALAPPDATA/KW-PROMOS/telegram-reader no Windows. O segundo lista até 200 canais/grupos do tipo channel, para identificar IDs localmente. Inclua os canais autorizados em `KW_RADAR_SOURCES=telegram:-100...` (se já houver outras fontes, acrescente sem apagar). Não entra sozinho em grupos. Só lê os últimos 100 posts por canal, até oito canais, últimos 30 minutos; não promete captura integral em canal muito movimentado.

Alternativamente, se já houver instância local Pega Oferta com fonte autorizada, configure `KW_RADAR_SOURCES=pega:local`, `KW_PEGA_PORT=3000` e `KW_PEGA_TOKEN` com token criado no seu painel. O cliente só acessa localhost, GET, não segue redirecionamentos e limita o JSON. Catálogo não é prova de preço, propriedade do link ou atualidade. Não é necessário ativar o WhatsApp dessa ferramenta.

## Primeiro teste: nenhuma URL fornecida pelo operador

```powershell
python -m kw_ml_discover --once
```

Se `created` for maior que zero, candidatos foram recebidos automaticamente e inseridos no Radar existente. `returned` conta eventos do Telegram e/ou URLs do catálogo, não produtos homologados. Repetições não criam observações novas. `created=0` pode significar ausência de posts recentes, nenhuma URL reconhecida ou duplicatas. Não prova que não existem ofertas. Links curtos/social ficam não resolvidos, e páginas de catálogo não identificam vendedor. URLs com opção ambígua são descartadas.

Para continuar:

```powershell
python -m kw_ml_discover --watch
```

O intervalo segue POLL_MINUTES (mínimo 60 s nesta CLI). Ctrl+C encerra. Uma falha de autenticação/transporte interrompe a execução para inspeção, e o loop não renova sessão automaticamente. O processo usa a trava de instância existente para gravar. Se o bot principal detiver a trava durante sua execução, não grava; mantenha o publicador parado neste piloto.

## Validação opcional

Somente se houver concessão expressa para esse uso do endpoint oficial `GET /items/{id}` e token válido: `ML_API_ENABLED=true`, `KW_ML_ITEM_VALIDATION=1`, `ML_ACCESS_TOKEN` no ambiente local. Não habilitar para contornar 403. O módulo lê uma página de Radar por ciclo, faz até dez consultas de anúncios diretos, não renova OAuth, para em 401/403/429. Retoma nova página no ciclo seguinte (o excesso de um lote fica não avaliado). Exige item ativo, novo, BRL, preço válido, vendedor identificado e ausência de variações; quantidade positiva da API é referencial, não estoque garantido. Usa histórico, curadoria e planejamento já existentes, sem inserir no backlog de envio. Preço não é lido de propaganda. O arquivo de resultados registra revisão; não é confirmação de comissão.

## Conversão de afiliados e publicação

Não implementadas nesta versão. O mecanismo de tags do Pega Oferta não é, por si só, prova de geração oficial de link ou comissão. O conversor BlueBot precisa ser inspecionado separadamente; técnicas de evasão não serão usadas. A documentação de [termos do programa de desenvolvedores](https://developers.mercadolivre.com.br/pt_br/termos-e-condicoes) restringe coleta automatizada fora dos recursos autorizados. A V20 e o registro de links continuam intactos.

## Testes

```powershell
python -m unittest tests.test_kw_ml_sources -v
python -m unittest discover -s tests -t .
```

Testes de descoberta simulada, deduplicação, URLs, fonte autorizada, consulta de item e interrupção em 403. Sem sessão real, requisição real ou mensagem enviada. O teste real depende de uma fonte configurada e dos acessos do operador.
