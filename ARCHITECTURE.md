# Arquitetura do PromosBot

## Sistema atual

O processo principal usa Python 3.10+ e a biblioteca padrão. O SQLite guarda o estado entre ciclos. O WhatsApp via Baileys usa um subprocesso Node.js. A integração via Evolution API usa HTTP.

### Responsabilidades

| Módulo | Responsabilidade |
| --- | --- |
| `main.py` | Configura logs, controla a trava de instância, monta coletores e canais e executa os ciclos. |
| `config.py` | Carrega e valida opções de execução, fontes, filtros e canais. |
| `collectors.py`, `utils.py` | Consultam APIs e feeds, interpretam respostas e aplicam filtros por fonte. Os utilitários tratam HTTP, retentativas e normalização. |
| `models.py` | Define `Product`, validade, desconto, pontuação e chave de deduplicação. |
| `storage.py` | Gerencia o esquema e o estado SQLite por meio de `SeenStore`. |
| `mercadolivre_auth.py` | Fornece o token de acesso e gerencia a renovação OAuth quando configurada. |
| `affiliate.py`, `formatter.py` | Montam links e formatam mensagens em HTML ou texto simples com aviso de afiliado quando aplicável. |
| `notifiers.py`, `whatsapp-test/worker.mjs` | Enviam pelo Telegram ou WhatsApp. Python e Baileys trocam mensagens JSON em UTF-8, uma por linha, via stdin e stdout. |
| `fixtures.py`, `tests/` | Fornecem exemplos de demonstração e testes isolados com serviços simulados. |

### Fluxo de um ciclo

1. Na inicialização normal, `main()` adquire a trava associada ao banco. A cada ciclo, `collect_products()` consulta as fontes sequencialmente.
2. `pending_candidates()` combina a coleta com a fila, filtra ofertas e deduplica por fonte e identificador externo ou URL. Verifica os destinos pendentes, aplica o filtro de mediana quando habilitado e ordena os candidatos.
3. `run_cycle()` registra os preços válidos após selecionar os candidatos. Assim, a mediana usada na seleção considera o histórico anterior ao ciclo.
4. O publicador exclusivo recupera tentativas interrompidas no início de cada ciclo. Após a seleção, grava todas as entregas elegíveis antes do primeiro envio. Limites por categoria e por ciclo adiam o processamento.
5. Cada destino é reservado por uma atualização condicional. A confirmação e a atualização do histórico de publicação compartilham a mesma transação. Um sucesso basta para contar a oferta como publicada.

### Estado e limitações

- `deliveries` guarda o último envio por oferta e canal. `price_history` registra preços por chave de deduplicação. `kv` guarda estado como os tokens OAuth.
- No esquema v4, `delivery_queue` é a fonte de estado. Cada entrega possui ID, chave da oferta, destino, produto serializado, preço, validade, horários, tentativas e código de erro. Há no máximo uma linha ativa por chave e destino. Telegram usa o hash do chat e consulta também o histórico legado.
- A migração transacional preserva `backlog` como entrada legada. A conversão precisa dos canais configurados e remove a entrada na mesma transação em que cria as entregas. A lista devolvida pelo ciclo é uma projeção, sem regravação integral.
- `PENDING` e `RETRY` podem passar a `PROCESSING` ou `EXPIRED`. O resultado é `SENT`, `RETRY`, `FAILED` ou `UNKNOWN`. Uma interrupção em processamento gera `UNKNOWN` e bloqueia nova coleta para esse destino. Republicações elegíveis criam uma linha nova.
- O alerta de coleta vazia considera a quantidade coletada. Um ciclo com produtos e nenhuma publicação não aciona esse alerta.
- `--dry-run` e `--collect-only` podem usar o banco real para renovar tokens do Mercado Livre. Os testes automatizados usam recursos isolados.

## Arquitetura pretendida

O [roadmap](ROADMAP.md) mantém inicialmente Python, Node.js e SQLite. Os itens abaixo são metas de evolução.

1. **Confiabilidade** — isolar falhas e proteger as entradas externas.
2. **Inteligência** — associar anúncios equivalentes a um produto, comparar o preço efetivo com seu histórico e revalidar os dados antes do envio.
3. **Publicação** — separar coleta e envio. O publicador consumirá a fila conforme regras de cada destino e validará os links de afiliados.
4. **Escala e operação** — medir o desempenho, agrupar operações SQLite, controlar concorrência e expor métricas e estado de saúde.
