# Arquitetura do PromosBot

## Administração local M.1

O [painel](admin/README.md) usa uma exportação estática do Next.js com TypeScript, Tailwind CSS e componentes locais de shadcn/ui. A opção substitui a hipótese inicial de templates Python do benchmark. O FastAPI entrega HTML e API na mesma origem HTTPS de loopback. Apenas login e assets necessários dispensam sessão. O build não incorpora dados comerciais.

`admin/reports.py` projeta campos autorizados de uma rodada gravada por `tools/shopee_curate.py`. Mantém em memória a última leitura por caminho e data de modificação, combina fichas pelo ID Shopee e aplica filtros e paginação no servidor. Os totais globais vêm do resumo. As fichas podem representar apenas uma amostra. O navegador não chama marketplaces nem replica decisões de admissão.

`admin/auth.py` inicializa em transação o banco administrativo local versão 1. Não há conexão com o banco do motor, alteração do schema 8, consumo da fila ou montagem da landing. A publicação de dados públicos permanece separada.

## Descoberta M.2

Em M.2.3, a descoberta Shopee opera pela API oficial via admin.discovery. O catálogo privado v4 mantém observações da API e separa a auditoria de versões das referências financeiras. A consulta histórica exige anúncio, identidade, vendedor, variante com preço vinculado, origem, data e ausência de vetos. Não usa preço riscado. O acervo local, a antiga coleta CSV e o laboratório Telegram descritos nas seções históricas não alimentam a descoberta. O CLI de publicação mantém o backlog legado Shopee suspenso e o schema principal em 8. [Migração e operação](admin/README.md#descoberta-por-marketplace).

A migração aditiva v4 inclui rotation, api_health e api_attempts no banco administrativo. O cursor avança em transação imediata. Em M.2.3.2, admin.adaptive combina pausas por modalidade, cache, assinaturas dos conjuntos de anúncios e continuidade de páginas. A trava do sistema operacional por catálogo serializa as consultas. A descoberta tem frequência própria e não aciona o fluxo de publicação. Horários de pausa e de recuperação sobrevivem a reinícios. Cada tentativa real reserva orçamento compartilhado e gera um diagnóstico com parâmetros limitados, sem texto de busca ou credenciais. A telemetria retém 5.000 tentativas. Respostas vazias válidas contam como sucesso técnico. A ficha separa faixas, valores do anúncio e valores vinculados à opção. Leituras diretas repetidas registram observações sem atribuir independência entre vendedores ou dias. O cache não registra nova coleta. item_lookup prepara a consulta por ID para uso posterior.

O backend filtra antes da ordenação e paginação. O cache usa a rota, seus argumentos e páginas. Erro mantém o catálogo anterior. A consulta por item ignora cache. IDs distintos não são consolidados por imagem ou título. Coincidências de loja e preço com imagem ou título e faixa compatíveis são alertas. Categoria e popularidade não autorizam publicação.

A migração transacional v1 → v2 de discovery.sqlite adiciona índice por origem, rotas observadas por ID, diretório de campanhas e lojas e resumos de descoberta. Não altera o schema 8. A ordem de preço usa o mínimo numérico, depois o máximo em intervalos da API e o ID para desempate. O catálogo complementar mantém o índice por preço e ID. Correspondências incertas abrem fichas independentes, sem fundir preços. Resultados populares registram a rota de melhor desempenho nas últimas 24 horas. O período de vendas permanece desconhecido.

Oportunidades qualificadas exigem parecer aprovado da curadoria, evidência histórica favorável, procedência verificável, condição nova declarada, vínculo de preço, período vigente e consulta recente (até 15 minutos). A publicação permanece indisponível. Campanhas e lojas são objetos distintos de produtos, sem relação automática por ID. A API pode devolver erro GraphQL mesmo com HTTP 200.

`admin/catalog.py` usa a consolidação de `tools/shopee_curate.resolved_rows` e a avaliação de `shopee_curation.evaluate` antes das listas editoriais. O banco de autenticação e o esquema 8 do motor não acomodam uma projeção pesquisável de candidatos sem misturar observações de arquivo com o histórico comercial. Por isso `admin/.catalog/discovery.sqlite` tem inicialização transacional própria v1. Reaproveita `identity.schema`, `matching.schema` e `identity.resolve`. A chave do anúncio é marketplace e ID. Vendedor, perfil de identidade e assinatura de opções têm funções distintas. Versões anteriores ficam em history. Uma versão repetida não gera uma nova amostra de preço.

O contrato de leitura para curadoria e Radar é `GET /api/discovery` e `GET /api/discovery/{market}/{key}`. A ficha separa sugestões de identidade forte e restringe o histórico à mesma versão de identidade e variante. Não soma vendas nem combina preços. A busca parcial normalizada pode percorrer o catálogo. Filtros e ordenações usam SQL parametrizado e colunas autorizadas. O cache armazena IDs de resultados por rota, não decisões de envio.

`admin/discovery.py` executa uma tarefa por vez em thread local, com progresso em memória. A gravação dos arquivos usa lotes de 250, retomáveis por reimportação idempotente. Uma interrupção preserva os lotes confirmados. As rotas M.2 compartilham reservas de orçamento SQLite inclusive nas retentativas Shopee. Ferramentas de laboratório independentes não usam esse orçamento. O M.2 não consome a fila, não chama canais, não renova OAuth e não autoriza publicação.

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
2. `pending_candidates()` e o ciclo compartilham a seleção. `latest_observations()` combina fila e coleta por fonte e identificador externo ou URL. Entre observações identificáveis vence a mais recente, mesmo se inconclusiva. `_eligible()` aplica validade e filtros comerciais. Verifica os destinos pendentes, aplica o filtro de mediana quando habilitado e ordena os candidatos.
3. `run_cycle()` registra os preços válidos após selecionar os candidatos. Assim, a mediana usada na seleção considera o histórico anterior ao ciclo.
4. O publicador exclusivo recupera tentativas interrompidas no início de cada ciclo. Após a seleção, grava todas as entregas elegíveis antes do primeiro envio. Limites por categoria e por ciclo adiam o processamento.
5. Cada destino é reservado por uma atualização condicional. A confirmação e a atualização do histórico de publicação compartilham a mesma transação. Um sucesso basta para contar a oferta como publicada.

### Estado e limitações

- `deliveries` guarda o último envio por oferta e canal. `price_history` registra preços por chave de deduplicação. `kv` guarda estado como os tokens OAuth.
- Desde o esquema v4, `delivery_queue` é a fonte de estado. Cada entrega possui ID, chave da oferta, destino, produto serializado, preço, validade, horários, tentativas e código de erro. Há no máximo uma linha ativa por chave e destino. Telegram usa o hash do chat e consulta também o histórico legado.
- A migração transacional preserva `backlog` como entrada legada. A conversão precisa dos canais configurados e remove a entrada na mesma transação em que cria as entregas. A lista devolvida pelo ciclo é uma projeção, sem regravação integral.
- `PENDING` e `RETRY` podem passar a `PROCESSING` ou `EXPIRED`. O resultado é `SENT`, `RETRY`, `FAILED` ou `UNKNOWN`. Uma interrupção em processamento gera `UNKNOWN` e bloqueia nova coleta para esse destino. Republicações elegíveis criam uma linha nova.
- O monitor registra ciclos completos e agrega alertas operacionais.

### Modos de execução

| Modo | Chamadas externas | Estado usado |
| --- | --- | --- |
| `--demo` | Nenhuma. Usa exemplos e configuração padrão, mesmo combinado com outros modos. | SQLite em memória para prévias. Com `--collect-only`, apenas lista exemplos. |
| `--dry-run` | Coleta nas fontes configuradas, sem publicação nem alertas. Use `--once` para um único ciclo. | Fila e histórico em memória, mantidos apenas durante a execução. |
| `--collect-only` | Coleta e lista produtos. Tem precedência sobre a prévia. | Sem SQLite ou canais. |
| Execução normal, inclusive `--once` sozinho | Coleta, renovação OAuth se configurada, publicação e alertas. | Banco configurado, trava de instância para banco em disco e worker quando aplicável. |

Os diagnósticos não adquirem a trava de produção, não inicializam o worker e não abrem o banco real nem o arquivo de log configurado. O cache dos coletores é local à execução. Fora da demonstração, os diagnósticos leem a configuração sem alterar permissões. A coleta do Mercado Livre usa apenas `ML_ACCESS_TOKEN` estático, se fornecido, ou busca pública. Sem acesso autorizado, pode faltar essa fonte no resultado. O diagnóstico não consulta tokens do SQLite nem renova credenciais, inclusive após HTTP 401.

### Isolamento de falhas

A normalização descarta apenas a linha malformada. Dados inválidos e erros de ranking ou montagem do link não interrompem as outras ofertas. A formatação é isolada por destino antes da reserva. Uma falha nessa etapa não consome tentativa de envio e tem orçamento próprio conforme a seção 1.12. Os diagnósticos usam etapa, posição ou identificador abreviado e classe do erro, sem reproduzir o conteúdo da exceção externa.

Depois do despacho, uma exceção do canal ou resposta inválida gera `UNKNOWN`. As gravações são feitas fora desse tratamento. Falhas do SQLite, payload persistido ilegível e violações de transição interrompem o ciclo e exigem investigação. Uma tentativa sem conclusão persistida passa a incerta na recuperação.

### Política de entrega

- `DELIVERY_MAX_ATTEMPTS` inclui a primeira tentativa (padrão 5, intervalo 1–100). `DELIVERY_ATTEMPTS_PER_CYCLE` limita reservas por ciclo (padrão 30, intervalo 1–10000). Os limites de publicação por oferta e categoria continuam valendo.
- A fila usa espera exponencial com teto inicial de 60 segundos, dobrando até 30 minutos, e sorteia entre metade e o total do teto. A execução ocorre no primeiro ciclo elegível. `Retry-After` ou a espera informada pelo Telegram estabelece um piso persistente para o destino, sem suspender os demais.
- HTTP 429 e falhas antes do despacho permitem nova tentativa. Outros 4xx, exceto 408, são rejeições permanentes. Timeout após despacho e 5xx ficam incertos. Os envios HTTP não repetem chamadas internamente. Falha permanente ou limite esgotado encerra a entrega até o fim da validade original.

### Entregas incertas

O publicador grava `UNKNOWN` quando perde a resposta após despacho ou não consegue determinar o resultado. Na recuperação, uma reserva interrompida também fica incerta, mesmo que o processo tenha parado antes de transmitir. A chave continua bloqueada após expiração, reinício e novas coletas, inclusive com novo preço.

- Telegram usa a confirmação explícita da API. O fallback de foto para texto só ocorre após rejeição HTTP 400 sem espera solicitada. O worker Node não repete uma imagem como texto.
- No WhatsApp, apenas ID com confirmação de servidor, entrega, leitura ou reprodução conta como sucesso. Resposta pendente ou sem confirmação imediata pode exigir revisão manual mesmo se a mensagem chegar depois. O ID disponível fica registrado. Não há consulta posterior confiável implementada nem garantia de entrega exatamente uma vez.
- A ferramenta local `delivery_admin.py` exige caminho absoluto de banco existente no esquema v5. Restrinja o acesso pelo sistema operacional. A consulta usa modo somente leitura e mostra IDs, horários, preço, tentativas e identificadores abreviados por hash, sem links ou conteúdo. Confira a mensagem no destino antes de decidir. Em caso de dúvida, mantenha a pendência.

Com o publicador parado para alterações, substitua o caminho e o ID de exemplo. Cada ação é uma alternativa independente.

| Operação | Exemplo |
| --- | --- |
| Consultar pendências | `python delivery_admin.py --db /dados/exemplo.db list` |
| Confirmar envio verificado e iniciar cooldown na resolução | `python delivery_admin.py --db /dados/exemplo.db sent --id 42 --confirm sent:42` |
| Autorizar nova entrega de oferta válida, com risco de duplicação | `python delivery_admin.py --db /dados/exemplo.db retry --id 42 --confirm retry:42` |
| Encerrar oferta já vencida, liberando futuras coletas sem marcar sucesso | `python delivery_admin.py --db /dados/exemplo.db expire --id 42 --confirm expire:42` |

A ferramenta não envia mensagens. Ela usa a trava da instância e registra a decisão, horário, motivo anterior e eventual ID substituto em `delivery_resolutions`, na mesma transação da mudança de estado. O reenvio explícito abre nova entrega com orçamento próprio e vencimento original, mantendo a tentativa anterior para auditoria.

### Revisão pós-Fase 1

A ausência de nova observação permite recuperar a fila dentro da validade. Quando uma observação válida mais recente substitui a anterior e a oferta sai da seleção final, `stage()` encerra pendências PENDING e RETRY como EXPIRED com motivo superseded e remove a entrada legada. A atualização elegível preserva prazo original, espera e tentativas. SENT e UNKNOWN ficam intactos.

Os coletores rejeitam moedas declaradas diferentes de BRL. Na ausência de indicação, mantêm a convenção BRL das fontes brasileiras. Não há câmbio. A validação do produto e do link final usa [política local de destinos](AFFILIATES.md), sem consultar redirecionamentos. Registros malformados descartados na coleta não confirmam expiração.

### Descoberta e fila no Bloco F

| Observação mais recente | Efeito na fila |
| --- | --- |
| BRL elegível | Atualiza o payload, respeitando validade, cooldown e tentativas. |
| Perda de desconto ou indisponibilidade explícita reconhecida | Encerra pendências superadas. |
| Moeda incompatível ou dados inconclusivos identificáveis | Suspende a seleção pelo campo opcional `recheck_after` no payload anterior. Só uma observação posterior permite reavaliar. |
| Falha de fonte ou ausência de sinal identificável | Preserva a recuperação normal de pendências válidas. Uma suspensão anterior continua valendo. |

Os sinais de rejeição não entram no histórico de preços. Payloads antigos usam os padrões do modelo. O esquema continua em 5. A taxonomia preserva nome e ID externos quando disponíveis e armazena a chave normalizada. Nomes conhecidos têm precedência. Sem mapeamento confiável, só uma categoria inequívoca pelo título é aceita. Para Outros, o limite editorial mantém a separação por fonte e categoria externa disponível.

`discovery.Planner` produz consultas sem rede. No Mercado Livre intercala termos gerais e grupos, gira o grupo inicial a cada ciclo e muda o primeiro termo após uma volta. Cada consulta recebe uma fração das vagas restantes conforme as requisições possíveis. Na KaBuM opcional usa a ordenação existente por mais buscados e percorre uma página por categoria antes da seguinte, até a página 20. Popularidade não comprova desconto. Os cursores, a frequência e as pausas de provedor vivem no processo.

A watchlist pode antecipar até metade das vagas na resposta por ID em buscas, JSON próprio e Awin com `aw_product_id`. Uma vaga isolada segue a ordem normal. Shopee em fluxo e caches permitem apenas observar os resultados disponíveis. Ausência de um ID não prova falta de estoque. Um novo adaptador deve declarar as operações disponíveis, devolver produtos identificáveis e passar pelo mesmo orçamento e seleção. Não há busca remota por ID, ingestão de canais ou cadastro manual.

O orçamento acompanha tentativas HTTP, OAuth, redirecionamentos e esperas. Prevalece o menor prazo entre fonte e download. O prazo é cooperativo na normalização, sem interrupção forçada do parser. Downloads continuam sujeitos aos limites de bytes. O limite de identidades inclui rejeições identificáveis. Respostas vazias ou repetidas interrompem a sequência. Falhas posteriores preservam resultados parciais. Um 429 final interrompe a busca e o prazo de Retry-After é considerado no processo.

Em `kv/monitor`, cada fonte registra requisições, contagens de produtos válidos por categoria e atividade por estratégia. Termos, links e IDs da watchlist não viram dimensões. `watch` conta correspondências nos ciclos ativos e `target` conta preços até o alvo, inclusive possíveis leituras de cache. As métricas não comprovam uma nova medição.

## Identidade e migração

Um produto canônico tem UUID local. Um anúncio identifica fonte, ID externo (ou URL) e versão dos atributos normalizados. A oferta comercial reúne preço, condições e destino no objeto `Product`. Uma observação registra os valores de um instante. O anúncio preserva os primeiros valores originais dessa versão e a origem. GTIN aceita 8, 12, 13 ou 14 dígitos com verificador módulo 10 e representação interna de 14 dígitos. A categoria não comprova identidade.

Com o publicador parado, faça backup usando a versão anterior e valide a restauração separadamente. A abertura pelo novo código migra em transação imediata. A versão 6 adiciona produtos e anúncios sem converter retrospectivamente preços ou entregas. Para voltar, use código e backup compatíveis, conciliando entregas posteriores antes de religar. O administrador de backup exige versão exata.

A versão 7 indexa a evidência mais forte em `match_keys`. GTIN ou marca com MPN têm confiança alta. Marca e modelo exigem categoria suportada, condição, quantidade, tipo e campos de `matching.ESSENTIAL`, com confiança moderada. Exige-se igualdade dos demais atributos normalizados, inclusive ausências. Marcadores do título vetam variantes incompatíveis. Código inválido, mais de 32 candidatos, empate ou divergência deixam o anúncio separado. O campo `decision` guarda regra, confiança e motivos para revisão futura. Não há fusão retroativa de IDs existentes.

### Histórico de preços

O schema 8 cria `observations` por versão de anúncio, moeda e instante UTC de coleta. A primeira leitura nesse instante prevalece, incluindo reuso do cache. Só entram preços BRL positivos. O preço de referência da loja é opcional. A origem vem do anúncio. O filtro editorial continua usando `price_history` por chave de publicação, com mudanças e amostra após 24 horas. A série antiga não foi convertida para a análise canônica. A limpeza periódica das duas séries mantém 181 dias por padrão.

A janela móvel inclui o início e exclui o instante avaliado. Agrupa preços pela mediana de cada fonte em cada data UTC, toma a mediana das fontes do dia e calcula média e mediana desses valores diários. Mínimo, máximo, último e contagem usam as leituras individuais. Idade mede dias desde a primeira leitura da janela. Cobertura divide datas observadas pela duração, limitada a 100%. A variação é 100 × (preço atual / mediana − 1). A suficiência exige cinco datas distintas por padrão, ajustável com `min_days`.

### Qualidade histórica para revisão

Passe `Thresholds` a `assess` para ajustar as hipóteses iniciais. São sinais de possível desconto artificial uma referência da loja 40% acima da mediana, anúncio de 30% ou mais com preço a até 5% da mediana, preço final acima da mediana mesmo com desconto anunciado ou alta de 25% na última leitura em três dias frente à mediana de dias anteriores seguida de redução. Dados inválidos e divergência mediana de pelo menos 35% entre extremos de fontes no mesmo dia pedem revisão. Sem amostra suficiente, a qualidade fica indeterminada. Na ausência de sinais, queda histórica de 10% é favorável e as demais são comuns. A confiança só chega a alta com sete dias e cobertura de 50%. Os limites não foram validados comercialmente.

### Gravação em lote

`record_prices` consome até 250 leituras por transação. Cada lote confirma identidade, associação e séries de preços juntos. Uma falha desfaz o lote em curso e preserva os anteriores. A chave temporal torna a repetição da mesma leitura idempotente. A reserva e a confirmação de entregas continuam independentes. Consulte as [medições](docs/BENCHMARKS.md).

## Condições comerciais

A fila armazena os campos opcionais no JSON do schema 8. A fonte autorizada informa o escopo de produto, categoria interna, vendedor, períodos, mínimos, teto, pagamento e restrições pessoais. O motor distingue ausência, informação sem verificação, elegibilidade desconhecida, inatividade, expiração, conflito, condição e confirmação. Confirmação descreve a evidência fornecida. Não consulta contas nem presume saldo de usos. Um contrato malformado suspende a leitura identificável. Cupons livres legados não entram no cálculo.

### Cálculo comercial

Valores em BRL usam Decimal a partir da representação textual. Preço unitário, frete e abatimento são arredondados para centavos com ROUND_HALF_UP. Multiplica-se o preço unitário pela quantidade e aplica-se no máximo um cupom, limitado ao subtotal e ao teto informado. O mínimo deve ser atendido. Uma modalidade alternativa exige evidência de combinação para acumular cupom. Cupom já incluído não incide novamente. O frete informado vale para uma unidade e a região indicada. Cashback é mostrado à parte. Sem frete conhecido há apenas subtotal. Modalidades específicas e benefícios restritos são condicionais. A memória não altera o histórico anunciado.

### Estoque e atualidade

Awin usa in_stock explícito, Mercado Livre usa available_quantity e KaBuM usa available. Shopee não confirma estoque no leitor atual. Cache mantém a hora de leitura e sinaliza falha de atualização separadamente. A idade decorre da coleta original e da última verificação, prevalecendo o limite mais curto. O JSON próprio aceita estado, origem, confiança, verificação, vencimento, região e variante por MPN. Ausência de sinal mantém o comportamento legado. Região sem confirmação, variante divergente, pré-venda e leitura vencida suspendem a seleção. Remoção ou indisponibilidade explícita encerra pendências. Os campos são opcionais no payload existente.

### Comparação entre fontes observadas

A consulta exige identidade canônica de confiança alta, associação exata da versão do anúncio e disponibilidade atual explícita. Lê vínculos em lotes de 200 e usa uma série canônica anterior à primeira leitura comparada. Duas fontes distintas são o mínimo. Registra o produto original, cálculo, alternativas, qualidade e exclusões. Divergência histórica não bloqueia o anúncio. Frete ausente ou subtotal restrito impede apontar o menor total do conjunto. As alternativas por forma de pagamento ficam separadas. Não há comparação global do mercado nem mudança no ranking ou na deduplicação.

### Revalidação no envio

O ciclo usa a hora após a coleta para selecionar a observação mais recente, reaplicar os filtros e atualizar pendências. Só os candidatos perto do envio passam pela revisão local por destino. A revisão verifica a validade antes da formatação e novamente se o relógio avançou antes da reserva. O SQLite confere também o prazo original da tarefa. Não há consulta direta autorizada nos coletores atuais. Essa capacidade fica com estado `unsupported`, independente do resultado local, sem requisições adicionais.

| Resultado local | Decisão |
| --- | --- |
| `valid`, `updated` | Permitir a reserva da versão selecionada com destino validado. Uma mudança de preço passa pelos mesmos filtros da coleta. |
| `invalid` | Não enviar com link incompatível, condição conflitante ou cupom vencido. As regras anteriores de invalidação e expiração da fila permanecem. |
| `inconclusive` | Aguardar evidência melhor quando há escopo incerto, verificação antiga, benefício já embutido sem base separada ou cupom estruturado não confirmado. |
| `temporary_failure` | Adiar diante de falha da fonte, resposta parcial sem leitura nova do item ou falha ao renovar o cache. |

A ausência de nova coleta sem erro conhecido ainda admite recuperação dentro da validade. Cache válido reutiliza a evidência original. O contador `reviews` registra decisões locais por ciclo. O adiamento antes da reserva não aumenta tentativas nem confirma entregas. Não há reenvio automático de UNKNOWN. O código e as condições de um benefício verificado acompanham o subtotal. Termos legados e selos da loja recebem aviso de ausência de verificação. Preços com cupom já incluído ficam fora das duas séries. Não se deduzem condições de PIX a partir de um preço com desconto.

## Arquitetura pretendida

A [visão](PRODUCT_VISION.md) propõe módulos lógicos. Engine e motor de achadinhos compartilham observações com rankings distintos. Admin controlaria regras de destino e a fila pela API autenticada. A Landing receberia somente um artefato estático aprovado. Studio usaria seleções revisadas e imagens autorizadas. Analytics associaria eventos à publicação e à campanha, preservando a origem de cada confirmação.

Hipótese técnica em avaliação — Next.js, TypeScript, Tailwind CSS, shadcn/ui e Lucide para a interface, Recharts para métricas privadas, FastAPI para serviços Python e Docker Compose para implantação. Preservar o worker Node.js e o SQLite inicialmente. Avaliar autenticação, isolamento entre áreas pública e administrativa, concorrência de escrita e custo de implantação antes da decisão. Nenhuma dependência web foi instalada.

O [roadmap](ROADMAP.md) mantém inicialmente Python, Node.js e SQLite. Os itens abaixo são metas de evolução.

1. **Confiabilidade** — isolar falhas e proteger as entradas externas.
2. **Inteligência** — associar anúncios equivalentes a um produto, comparar o preço efetivo com seu histórico e revalidar os dados antes do envio.
3. **Publicação** — separar coleta e envio. O publicador consumirá a fila conforme regras de cada destino e validará os links de afiliados.
4. **Escala e operação** — medir o desempenho, agrupar operações SQLite, controlar concorrência e expor métricas e estado de saúde.

## Limites de recursos

| Variável | Padrão | Motivo |
| --- | --- | --- |
| `DOWNLOAD_JSON_BYTES` | 4194304 | 4 MiB para páginas de API, OAuth e respostas dos canais. Corpos de erro ficam limitados a 16 KiB. |
| `DOWNLOAD_FEED_BYTES` | 16777216 | 16 MiB para um catálogo em trânsito, inclusive gzip. |
| `DOWNLOAD_EXPANDED_BYTES` | 67108864 | 64 MiB após descompressão, permitindo expansão moderada. |
| `DOWNLOAD_IMAGE_BYTES` | 5242880 | 5 MiB para fotos de produtos, sem passar URLs ao Baileys. |
| `DOWNLOAD_TIMEOUT_SECONDS` | 45 | Prazo total por download, incluindo tentativas e pausas. Vale o menor prazo entre configuração e operação. |

Todos os valores devem ser inteiros positivos. Os tetos respectivos são 32, 128, 256 e 16 MiB e 300 segundos. No worker, o teto de tempo por imagem é 45 segundos. O utilitário manual usa os padrões. O Node chama `image_download.py` via pipes e precisa do Python local. A imagem é opcional antes do envio. O Telegram recebe os bytes da imagem após validação local.

O leitor confere tamanho anunciado e efetivo, em blocos de até 64 KiB. O gzip tem orçamento separado. XML não aceita DTD, mais de 64 níveis ou mais de 250 mil elementos. Feeds inválidos mantêm o cache anterior com sua idade original. Esses limites não equivalem a um teto de memória do processo, pois objetos CSV, JSON, XML e imagens decodificadas podem ocupar mais espaço. O chamador deixa de esperar no prazo. Até quatro operações bloqueadas pelo sistema podem continuar até o retorno da chamada de rede.

## Rede de saída

`outbound.py` é o transporte dos coletores, OAuth, canais HTTP e imagens. Valida esquema e autoridade, resolve todos os endereços por salto e recusa o conjunto inteiro se encontrar um endereço não público. A conexão usa diretamente o número IP escolhido e verifica o par conectado. O nome original é preservado para Host, SNI e certificado TLS. Não usa proxies de ambiente nem cookies automáticos.

- Feeds Awin e Shopee configurados exigem HTTPS. Imagens e GET genérico aceitam HTTP público, sem proteção de integridade nesse caso. Prefira HTTPS. Redirecionamentos GET permitem até cinco saltos, sem downgrade para HTTP. Ao mudar origem, só seguem Accept e User-Agent. POST não segue redirecionamentos.
- Apenas o POST ao caminho de envio da Evolution configurada em `WHATSAPP_API_URL` admite IPv4 privado RFC 1918 literal, com porta e origem correspondentes. Para nomes públicos, exige HTTPS. Não use HTTP privado fora de rede confiável, pois expõe a chave no transporte. Hosts internos por DNS, loopback e metadados permanecem bloqueados.
- Telegram recebe fotos por upload. O worker e o utilitário manual recebem a imagem via helper Python local. Baileys recebe um buffer, sem URL para buscar ou gerar prévia automática no worker. Uma imagem recusada antes do envio permite prévia textual ou envio de texto.
- O transporte não controla conexões internas do SDK Baileys, roteamento, NAT ou serviços acessíveis por IPs publicamente roteáveis. Complemente com regras de saída na infraestrutura. Links publicados para o leitor não são downloads do bot. A validação comercial dos links é independente.

## Credenciais e rotação (1.9)

O log de console e o de arquivo filtram URLs, parâmetros sensíveis e segredos conhecidos, inclusive tokens OAuth carregados ou renovados no contexto da execução. As prévias ocultam URLs. Os canais descartam detalhes HTTP e a fila usa códigos fixos para falhas. O worker recebe apenas caminhos, diretórios temporários, localização, fuso e o executável Python. Não registre a tela de pareamento, QR, grupos ou identificadores administrativos. A filtragem não identifica todo segredo arbitrário ou ofuscado.

O SQLite guarda tokens na chave ml_oauth_state da tabela kv. O banco, seus auxiliares, payloads, backups, a configuração e a sessão local podem conter dados legíveis. Não há criptografia na aplicação. Use disco e backups criptografados com chaves geridas separadamente. O cache de feeds fica em memória. Guarde arquivos locais fora do repositório e do contexto Docker, sobretudo bancos com nomes sem extensão reconhecida. Verifique o índice Git antes de cada commit. Exclusões não removem dados já versionados.

- POSIX — execute com conta dedicada, umask 077, diretórios privados 0700 e arquivos 0600. O publicador restringe configuração na execução real, banco local, auxiliares existentes e logs. O Node restringe a pasta da sessão e seus arquivos. Proteja também cópias antigas e volumes. Use diretórios locais exclusivos sem links e sem escrita por terceiros.
- Windows — restrinja as ACLs NTFS da pasta e arquivos à conta do serviço e administradores autorizados. Revise herança, permissões de compartilhamento, volumes, logs, cópias e pasta de sessão. O código não configura ACLs.

### Troca ou suspeita de vazamento

1. Pare as instâncias e restrinja o acesso. Preserve uma cópia SQLite consistente e protegida. Investigue histórico Git, logs, artefatos e backups sem divulgar valores.
2. Revogue os acessos afetados no provedor. Regenere tokens do Telegram, URLs privadas de feed, chaves de API e concessões OAuth aplicáveis. Desvincule o dispositivo WhatsApp comprometido no celular e refaça o pareamento em pasta privada nova.
3. Atualize a configuração privada fora do Git. O refresh token salvo prevalece sobre a configuração. Na troca da concessão, faça manutenção offline transacional apenas da entrada ml_oauth_state com autorização e cópia verificada. Preserve a fila e o histórico. Restaurações antigas podem exigir nova autorização.
4. Reinicie em ambiente controlado, confira autenticação e logs filtrados, confirme a revogação anterior e restrinja ou descarte cópias obsoletas conforme a política de retenção.

## Monitoramento operacional (1.10)

monitor.py conserva em kv/monitor 96 ciclos completos e o estado de alerta. Duração exclui alertas. Descartes contam entradas sem seleção única, incluindo sinais de rejeição identificáveis e duplicatas remanescentes. Seleção inclui fila. Fonte usa SHA-256 abreviado de posição (desde zero), dois pontos e nome. Destino usa hash do nome interno. Cache vencido registra idade. Sem elegíveis nem pendências, publicação ociosa é normal.

ALERT_AFTER_EMPTY_CYCLES (3) vale para incidentes consecutivos, incluindo fila com 100 entregas ou idade de uma hora. UNKNOWN é imediato, sujeito ao limite global. Um resumo Telegram por vez, intervalo mínimo cinco minutos, lembrete horário, até três tentativas antes de pausa de uma hora. Recuperação no próximo resumo elegível. Sem Telegram, consulte logs. Não detecta processo parado.

## Backup e restauração SQLite (1.11)

Use caminhos absolutos canônicos e diretório exclusivo local com suporte a hard links, 0700 no POSIX e ACL privada no Windows. Agende externamente sem sobreposição. Exemplo com banco ativo em WAL

    python backup_admin.py --db /dados/promos.db --folder /dados/copias backup --keep 7

Retenção de 1 a 365 snapshots (7 por caminho por padrão). Somente arquivos com padrão gerado pela ferramenta entram na rotação. Não reutilize esses nomes. Guarde também cópias externas criptografadas. Contêm tokens e dados sensíveis. Sessões e .env exigem proteção e recuperação separadas.

Pare o serviço e demais acessos, desative reinício automático e use apenas cópia autônoma confiável do mesmo ambiente e versão. Banco atual deve existir e permitir cópia íntegra. Exemplo

    python backup_admin.py --db /dados/promos.db --folder /dados/copias restore /dados/copias/exemplo.sqlite --confirm RESTORE

A ferramenta obtém a trava do publicador, verifica integridade, versão e estrutura, preserva previous-* fora da rotação e restaura pela transação SQLite. Em erro, mantenha o serviço parado, confira integridade e, se necessário, restaure previous-* pelo mesmo procedimento. Danos físicos ou banco ilegível exigem recuperação especializada em separado. A validação não autentica a origem.

Antes de retomar, confira histórico, cooldown e fila contra previous-* e mensagens nos canais desde o snapshot. Entregas ausentes ou pendentes já enviadas podem duplicar. Reconcilie divergências offline com revisão administrativa, trate PROCESSING como incerto e use delivery_admin para UNKNOWN. Revise ml_oauth_state conforme a seção de rotação, reautorize tokens antigos e confira sessão separadamente. Não religue enquanto houver divergências sem avaliação.

## Formatação e encerramento (1.12)

O Telegram recebe HTML completo. A contagem conservadora em unidades UTF-16 considera o texto visível depois de interpretar tags geradas e entidades. Acima de 1024 unidades, use texto sem imagem. Para caber em 4096, o formatador remove loja e contexto histórico e reduz o título, mantendo preço, cupom, condições, link e divulgação. O provedor ainda pode recusar URLs extensas. Se o conteúdo obrigatório exceder o limite, a entrega passa a FAILED antes do envio. Outras falhas consecutivas de preparação permitem uma segunda avaliação. last_error=format identifica a etapa sem incrementar attempts.

Em publicação com --once, 0 indica conclusão inclusive sem ofertas elegíveis, 1 indica trava ocupada, falha parcial ou total de coleta ou publicação, pendência UNKNOWN ou erro SQLite. Configuração inválida retorna 2. Interrupção retorna 130. Diagnósticos mantêm seus códigos próprios. Se interrompido entre reserva e confirmação persistida, o publicador deixa PROCESSING para recuperação como UNKNOWN no próximo ciclo. A limpeza libera a trava por último mesmo com erro no fechamento de outro recurso.

## Ranking experimental

Na ordem de RANKING_WEIGHTS, cada componente vale até 100. Somam-se os valores ponderados e divide-se por 100. Dimensão ausente não soma pontos e não redistribui peso.
O histórico usa mínimo/preço limitado a 1 vezes cobertura saturada em 15 de 30 dias. A economia usa três vezes o percentual abaixo da mediana com cupom confirmado, sem frete ou cashback. Sem amostra, metade do desconto anunciado limitada a 20. Inconsistência ou suspeita zera ambos. A dimensão comercial soma 65 por disponibilidade (0 se desconhecida) e 35 por total confirmado, limitada a 35 quando condicional.
A comparação considera totais confirmados entre fontes. Reputação usa média dos sinais conhecidos, nota de cinco estrelas convertida a percentual com peso logarítmico até 99 avaliações (25% sem contagem), reputação percentual explícita e popularidade relativa na fonte. A atualidade usa a fração da validade restante.

Confiança heurística de 0 a 100 = percentual de sinais positivos menos percentual de negativos entre origem, recência (meia validade), coleta direta, amostra, cobertura, fontes, identidade forte, estoque, total confirmado e cupom quando presente. Desconhecidos reduzem cobertura e não contam como negativos. Contradição, falha de atualização ou dados vencidos limitam a nota a 20. CONFIDENCE_LEVELS define os mínimos de média e alta (45 e 75). Não representa probabilidade calibrada.

A prioridade combina 80% da nota e 20% da confiança. Watchlist ativa dentro do alvo soma 1 a 5, afinidade opcional de público soma 4 e cupom confirmado expirando em até uma hora soma 2. Cada destino recente desconta 3 (até 9). Na rodada, repetições de categoria, fonte e faixa de preço (cortes de R$ 50, 200 e 1.000) descontam 8, 6 e 2 por ocorrência. Desempate por confiança, observação mais nova e chave lexical. A identidade forte evita repetição local sem modificar cooldown.

Após validar links e persistir a fila, shadow e intelligent avaliam os candidatos com revisão local, histórico canônico BRL anterior à observação mais antiga do grupo (30 dias, mínimo 5 dias), vínculos e entregas dos últimos 7 dias em lotes. Só identidade alta participa de equivalência. Comparação exige disponibilidade e total confirmado de todos em pelo menos duas fontes, com 100 para mínimos e 25 para demais. Vendas usam fração de outros anúncios com menos vendas na própria fonte. Os campos opcionais rating_count e seller_reputation_pct dependem de entradas estruturadas confiáveis.
Shadow mede interseção e igualdade da ordem projetada sob limites de categoria e ciclo, supondo sucesso e sem simular pausas ou tentativas. O monitor guarda médias e motivos agregados. Em falha de cálculo do plano, shadow segue legado e intelligent adia. Revalidação final e reserva continuam obrigatórias. Falha confirmada permite tentar alternativa, sucesso ou envio incerto consome equivalência na rodada.

O filtro comum lê entregas por até 250 chaves e depois séries legadas somente para candidatos com destinos pendentes. Prioriza o canal exato, seguido do registro mais recente entre curinga e alias legado. A janela exclui a própria observação. Os lotes analíticos separados usam 150 vínculos e 200 grupos por consulta. Sem mudança de schema, transações de envio ou protocolo de recuperação.

## Achadinhos

Uma regra Theme cruza faixa inclusiva de preço anunciado em BRL, categorias internas opcionais e pelo menos uma expressão completa do título. Normaliza acentos e pontuação e recusa alguns contextos negativos e acessórios ambíguos. Os termos sugerem afinidade editorial. Não demonstram utilidade, tendência ou intenção de compra. A classificação mantém o anúncio intacto e independe de desconto ou histórico. A mesma observação pode interessar aos dois motores. A validação do destino e a revisão comercial pertencem à seleção e ao envio.

FINDS_WEIGHTS soma 100. Acessibilidade (25%) recebe 100 nos primeiros 40% da faixa da regra temática e cai linearmente a 52 no teto. Relevância (25%) começa em 50 por termo e soma 20 por filtro de categoria, 15 por expressão composta e 15 por múltiplas correspondências. Diferenciação (15%) soma 60 por marcador textual distinto até 100. Evidências (15%) somam até 30 por disponibilidade explícita, 50 por nota ponderada por log10(1 + avaliações)/2 limitado a 1 (0,25 sem contagem) e 20 por reputação percentual. Conteúdo pesa 15% e fração de validade restante 5%. Ausências não somam pontos nem redistribuem pesos. Confiança permanece separada.

content_readiness.assess_content avalia título com pelo menos duas palavras informativas (25), descrição com origem (15), referência HTTP(S) sintaticamente válida (15), dados comerciais básicos (15), dimensões informadas de pelo menos 600 por eixo (20) e formato informado JPEG, PNG ou WebP (10). Metadata é uma entrada opcional externa ao payload da fila. Dados técnicos exigem origem e URL idêntica. São declarações, sem verificação de bytes. A triagem local usa outbound.parse_url e rejeita IPs literais restritos. O transporte mantém as verificações de DNS, redirecionamentos e tamanho quando usado. Estética, marcas-d'água e direitos de uso permanecem desconhecidos.

find_collections.compose recebe observações pré-filtradas, vínculos persistidos e links. Refaz a revisão local e consulta associações e históricos em lotes. A ordem usa nota, confiança, recência e chave. Um limite por expressão, títulos normalizados idênticos e vínculos canônicos evitam repetições. Não há preenchimento abaixo dos mínimos. Cada posição inclui produto, origem, termos, memória de cálculo (inclusive condições), nota, confiança e conteúdo. A faixa considera preço anunciado, sem descontar benefícios condicionais. O chamador pode fornecer Metadata por chave do anúncio.

O ciclo aplica validação, disponibilidade, limite máximo de desconto, exclusões, requisitos de vendas, cooldown e destinos aos dois motores. A via temática dispensa o mínimo de desconto e a queda histórica. A exceção histórica do ranking inteligente exige evidência favorável. O motor usa as observações mais recentes, sem novas consultas aos marketplaces. Links passam pelo construtor e pela revisão local de afiliados. Falha de atualização em cache no modo ativo suspende pendências até nova evidência. Achadinhos exclusivos são formatados pelo preço atual sem alegar redução percentual. Cupons condicionais mantêm seus avisos.

Em active, o ciclo persiste a união por chave, prioriza a coleção e mantém a ordenação configurada para as promoções restantes. Sucesso ou resultado incerto impede outra publicação do mesmo produto canônico pela segunda estratégia na rodada. Os limites de publicação e de tentativas continuam globais. A supressão local não cria cooldown compartilhado entre anúncios. A fila mantém a revalidação imediatamente antes da reserva. Em shadow, apenas as promoções chegam à fila. O monitor agrega tamanho, interseção, rejeições, nota, confiança e cobertura da coleção antes das tentativas. Os campos não identificam usuários ou produtos.

### Elegibilidade histórica

Abaixo de MIN_DISCOUNT_PCT, intelligent admite uma via adicional com vínculo forte persistido, disponibilidade explícita, observação válida e avaliação histórica favorável (janela de 30 dias, mínimo de cinco datas, queda de pelo menos 10% e sem sinais de artificialidade). A mediana legada configurada continua aplicável. Não se exige referência da loja. Permanecem limite superior, exclusões, vendas exigidas, cooldown, links, revisão e reserva. Shadow avalia esses itens fora da fila real. Achadinhos seguem regra própria.

A análise comparativa aplica a mesma revisão comercial local da seleção, inclusive validade do cupom e modalidade exigida. A publicação exige ainda destino válido e política de afiliados. A comparação analítica pode exibir alternativas PIX e parcelado e o menor anunciado. A dimensão comparativa do ranking usa apenas o menor total confirmado com frete de anúncios equivalentes disponíveis em pelo menos duas fontes. Se faltar total no conjunto comparável, ninguém recebe bônus. A confiança usa a mesma memória de cálculo. Histórico e economia não incorporam preço condicional.

Backups usam bloqueio local por origem na pasta de saída (.lock persistente, sem dados comerciais). Uma segunda execução concorrente falha antes da cópia. A sequência de 20 dígitos é o maior entre time_ns e a última sequência da origem mais um. Sob relógio regressivo representa ordem lógica. UUID mantém unicidade. A retenção ocorre após cópia validada e preserva arquivos de outras origens. Vinte execuções naturais no Windows passaram. Timestamp fixo com UUIDs decrescentes reproduziu a sobra. O caminho POSIX usa flock e requer validação independente em Linux.

AVAILABILITY_POLICY=standard mantém estoque desconhecido elegível, sem confirmar disponibilidade. strict exige available ou limited explícito e válido na seleção, nos achadinhos e na revalidação local. Mantém a observação histórica separada dessa decisão. Uma entrega UNKNOWN depende de intervenção manual em ambas as políticas.

ranking.simulated_selected e finds.simulated_selected são projeções em shadow. selected no ciclo conta itens preparados para fila. effective_selected conta produtos com ao menos uma reserva, send_attempts conta tentativas por destino e confirmed_publications conta produtos com ao menos um retorno positivo fora de dry-run. Retorno do canal não comprova leitura. Prévia local é contabilizada em simulated_attempts. A projeção não prevê falhas ou pausas.

A validação de snapshots também rejeita gatilhos e views, verifica chaves estrangeiras e compara a definição do índice parcial queue_active com o schema local. Bancos customizados podem ser recusados. Esses controles não autenticam a origem de uma cópia. Restaurar somente arquivos confiáveis.

## Evolução proposta para processamento independente

Hoje o coletor multifeed retém até 500 candidatos por padrão antes da admissão. Coleta, seleção e entrega compartilham o ciclo. A mudança abaixo é planejamento.

1. A coleta consolida anúncios e persiste candidatos por origem, anúncio e versão. Substituir futuramente o corte por blocos retomáveis com progresso transacional. Adiar excedentes sem perder candidatos válidos. Invalidar versões superadas, expirar dados antigos e medir profundidade e idade da fila.
2. A inteligência comercial aplica filtros determinísticos antes de qualquer chamada opcional à Groq. Compartilhar evidências por identidade canônica e variante compatível, mantendo preço, vendedor e condição vinculados à observação. Usar cache persistente por conteúdo, versão das regras e modelo, com validade, deduplicação de chamadas simultâneas e orçamento de requisições, tokens e custo. Sem saldo ou evidência suficiente, adiar ou revisar. Não enviar dados privados nem delegar à IA a confirmação de fatos comerciais.
3. Uma fila persistente de oportunidades aprovadas permite recalcular prioridade por destino conforme qualidade, relevância, demanda verificável, diversidade, atualidade e expiração. Um agendador independente respeita pausas e limites. Revalidar preço, estoque, validade, condições e link imediatamente antes da reserva. A revisão atual é local. Confirmação externa depende de integração autorizada.
4. Reutilizar a fila de entregas e as reservas atômicas de SeenStore, cooldown, pausas e retries. Somente o publicador exclusivo recupera PROCESSING interrompido. Preservar UNKNOWN até conciliação explícita. Evitar duplicar entregas ao retomar blocos. Decidir pesos, limites, cadências e tamanho dos blocos após medições.

## Fluxo proposto de comunidades e publicação

A Engine compartilha catálogo e coleta. Communities liga uma comunidade a vários destinos. Admin configura critérios por comunidade e destino. A seleção aplica os limites globais e locais mais restritivos, confere elegibilidade por destino e exige aprovação quando configurada. Analytics mantém dados comerciais privados. Studio usa materiais revisados. Essas interfaces ainda não existem.

Em K.7, KW Promos usa HTML, CSS, JS nativo e communities.json revisado manualmente. tools/package-landing.cjs filtra por visibilidade e copia somente arquivos permitidos para uma pasta nova. O navegador lê o JSON local e não depende de Node. O procedimento está no [manual](landing/README.md). Em M, um exportador privado enviará em sentido único uma versão aprovada ao ambiente de publicação. Permitir apenas nome, descrição, ícone aprovado, ordem, identificador público de campanha quando necessário e convites visíveis. Recusar campos extras, IDs internos, sessões, segredos, regras de distribuição e informações administrativas. A Landing não tem acesso à API administrativa, rede privada ou SQLite.

Validar HTTPS, host exato e formato de caminho de convite autorizado por plataforma. Rejeitar credenciais, portas inesperadas, parâmetros de redirecionamento e destinos definidos pelo visitante. Escapar textos e usar links diretos. Convites publicados são intencionalmente públicos. Em caso de abuso, revogar no provedor, substituir no painel quando disponível, republicar e invalidar caches. Uma versão anterior só pode voltar após verificar os convites novamente.

Consulte [segurança](SECURITY.md), [ameaças](THREAT_MODEL.md), [implantação](DEPLOYMENT.md) e [resposta a incidentes](INCIDENT_RESPONSE.md).
## K.9 — Execução isolada

A opção exclusiva do CLI retorna antes da inicialização normal. telegram_lab.py recebe as funções do módulo em execução para reutilizar filtros e transições sem carregar main.py duas vezes. O CSV segue os orçamentos existentes. As observações e a fila ficam em .telegram-lab/shopee.db, com lock exclusivo, sem migração adicional. A prévia registra histórico mesmo quando cancelada. A impressão digital SHA-256 dos bytes recebidos identifica repetições idênticas e preserva a primeira leitura. Uma versão anterior reconhecida após outra fica suspensa. Recompressão ou mudanças no arquivo podem alterar a impressão digital. Não há timestamp oficial de geração no mapeamento atual.

A seleção usa os itens da leitura corrente, sem reproduzir o backlog. A agenda e as credenciais de outros serviços não são ativadas. Após autorização, cada item passa por nova revisão local, reserva e conclusão individual. A primeira falha ou incerteza interrompe o lote. Uma interrupção durante PROCESSING leva a UNKNOWN na recuperação. A pausa de destino e o cooldown persistem. A proteção é local a esse banco e ao destino. Não misturar a fila privada com a produção.
## Evidências Shopee

Diagnostic reutiliza transporte, orçamento e descompressão do coletor, com leitor CSV estrito próprio. Product.enrichment é opcional no JSON da fila (schema 8). global_catid1/2 e global_category1_id/2_id identificam níveis distintos. A subcategoria vem de global_category2. A descrição fica limitada a 2048 caracteres. Campos explícitos preservam valor e origem. normalize_fields reutiliza a normalização canônica. Inferências do título e descrição são pistas separadas. Conflitos de opções sinalizam preço sem variante assegurada. Ausência de conflito não garante preço por SKU.

O leitor experimental aceita rótulos explícitos em colunas, objeto JSON plano ou lista name/value (até 16 Ki caracteres e 64 entradas), incluindo marca, modelo, especificações, sold_count e rating_count. item_rating continua como nota do coletor. Esses novos dados auxiliares não alimentam automaticamente a identidade, reputação ou ranking. Chaves opacas, formatos proprietários e semântica de vendas aguardam evidências do feed real.
## Taxonomia comercial independente

families.classify_family aplica termos delimitados em português e inglês sobre os primeiros 1024 caracteres do título normalizado. Reutiliza categories.classify e marcadores de compatibilidade de matching. A categoria ampla é contexto. A família descreve o tipo de item e o grupo reúne famílias próximas. Marcadores de reposição e acessórios têm precedência sobre menções ao produto. Conflitos sem regra de especificidade, conjuntos detectados e referências insuficientes retornam unknown. As regras podem perder sinônimos ou interpretar mal títulos compostos. A leitura é sob demanda, sem persistência, alteração de identidade ou cota de publicação.
## K.10.3.1 — Amostragem e limites de evidência

A leitura padrão mantém o prefixo configurado. Uma amostra explícita percorre o mesmo conteúdo descompactado duas vezes, conta registros CSV não vazios e visita os centros dos intervalos uniformes. Não guarda a coleção de linhas. O teto analítico de 10.000 substitui COLLECT_PRODUCTS somente nessa operação. Permanecem os limites de bytes, prazo, rede e descompressão. A ordem do feed pode criar viés periódico.

O perfil visita no máximo 256 nós JSON por linha até profundidade 6. Conta cada caminho e tipo uma vez por linha. Chaves fora do vocabulário recebem apelidos locais (até 64) ou ?. Agregados de caminhos e categorias mantêm até 128 chaves e agrupam o excedente. As tabelas mostram apenas os itens mais frequentes dentro desse conjunto. Rótulos reconhecidos em estruturas desconhecidas são pistas. Somente o leitor já suportado de atributos explícitos fornece evidência estruturada para enriquecimento.

A descrição usa até 16.384 caracteres de entrada. HTMLParser extrai texto sem renderizar nem resolver recursos. A normalização remove controles e compacta espaços, com limite de 2.048 caracteres de saída. O estado acompanha o enriquecimento opcional. Preservar escape na apresentação futura. A subcategoria sugere famílias para revisão, sem reclassificar o produto ou alterar a seleção.
### K.10.4

product_quality.evaluate estima informação do anúncio sem consultar desconto. Especificações explícitas valem integralmente e pistas unitárias de medidas valem 40% do respectivo campo. Cobertura é a fração de sinais avaliados, inclusive negativos. Relevância aproxima utilidade por papel (principal 60, acessório 35, peça 20), contexto de categoria e subcategoria (20 cada). O contexto não força família. A avaliação pondera nota pelo volume até 20 avaliações. São hipóteses locais sujeitas a revisão humana, sem aferição de qualidade física.
### K.10.5
O hash SHA-256 do CSV Shopee descompactado identifica repetições consecutivas. A operação normal guarda o último hash e primeira leitura no KV. O laboratório mantém o registro por versão e bloqueia regressão conhecida. A compatibilidade com registros gzip antigos depende dos bytes originais. Uma alteração de arquivo não atesta atualização individual. O feed repetido dentro da validade não ganha ponto de leitura nova nem perde ponto por falha. Prazo, falha e dados insuficientes permanecem independentes. Fontes anteriores distintas não confirmam o preço atual. Nenhuma integração aqui comprova confirmação independente em tempo real.
### K.10.6 — Admissão por estratégia
Após filtros e validação comercial, promoções usam a avaliação em lote de selection e achadinhos reutilizam o cálculo anterior à composição da coleção. A admissão ocorre antes dos limites finais. Em active, conflitos de variante, capacidade indefinida de SSD, falhas de integridade ou contradições bloqueiam ambas as estratégias. Ofertas de qualidade insuficiente, cupons incertos e sinais de desconto artificial ficam em REVIEW. Promoções exigem evidência histórica favorável. Achadinhos exigem correspondência temática, título informativo e descrição ou especificação. Um achadinho pode ser aprovado sem desconto. A ausência de histórico não comprova economia.

A seleção mantém a chave de entrega e a revalidação local antes da reserva. As contagens de decisões são por estratégia, anteriores a limites e diversidade. Não representam publicações. A comparação no laboratório compartilha coleta, instante de corte e gravação de histórico, encerrando antes de deliver. Há custo adicional de avaliação em lote nos modos habilitados. As heurísticas não verificam autenticidade, estoque remoto nem qualidade física.
### K.10.7
Routes avalia um único CSV com critérios comuns e filtros separados por estratégia. O último registro aceito por anúncio guarda as rotas no enriquecimento da fila. A seleção verifica a rota antes de usar o tema ou admitir promoções, inclusive via histórico. Registros legados sem rotas continuam compatíveis. COLLECT_PRODUCTS e o prazo por fonte limitam a coleta. No híbrido a ordem do feed pode esgotar o orçamento. O modo shadow mantém uma reserva temporária limitada para candidatos exclusivamente temáticos. As demais fontes conservam suas interfaces.
### K.10.8
commercial_diversity.order recebe somente entradas admitidas em active. A ordem de base inclui o ranking escolhido, com prioridade de watchlist quando aplicável. Janelas de até 150 entradas reutilizam associations para identidade e envios dos últimos sete dias. Cada envio recente soma três posições de penalidade até nove. A ordem ajustada considera repetições de família, grupo, categoria, subcategoria, marca, modelo, faixa de preço, fonte, tema e papel comercial. A posição de entrada desempata. Essas preferências não excluem itens por falta de variedade.

A rodada impede a repetição da chave de anúncio, do canônico e de perfis com mesma prova forte, atributos e marcadores de variante mesmo quando a categoria diverge. A comparação transitória não altera vínculos persistidos. Valores desconhecidos não formam uma identidade. A prévia simula consumo na seleção. No ciclo, sucesso ou entrega incerta consome a posição. Continuam valendo revalidação, limites, cooldown e estado UNKNOWN.
### K.10.8.1
O coletor Shopee indexa a última posição de cada anúncio por hash e percorre novamente os bytes locais. Para duplicatas conflitantes a última linha continua prevalecendo por compatibilidade. Entre anúncios distintos a prioridade das rotas usa ausência de veto, qualidade documental, relevância e chave do anúncio. Em shadow promoções conservam precedência. Os vetos são separados dos candidatos e limitados a 10.000. O corte de candidatos sinaliza cobertura parcial. A admissão permanece posterior.

Em famílias simples como organização, cortinas e tapetes, categoria e subcategoria declaradas substituem marca e modelo na dimensão identificação. Material e tamanho continuam pertinentes. Eletrônicos com especificações essenciais ausentes exigem revisão e os vetos de variante prevalecem. O modo legado preserva a pontuação antiga para comparação.
### K.10.11 — Cobertura local
shopee_coverage isola falhas por arquivo e não faz downloads. coverage_stream lê até oito arquivos sequencialmente por blocos de até 64 KiB, valida UTF-8 e controla prazo cooperativamente. Padrões locais por arquivo de 256 MiB brutos, 384 MiB expandidos, 250.000 registros e 600 s. Tetos globais de duas vezes cada valor. Para gzip, o teto adicional de expansão é o maior entre 1 MiB e 100 vezes o tamanho físico. Mantidos 262.144 caracteres e 4.096 vírgulas por linha física, até 128 colunas e o limite de campo do parser CSV. Listas de identificadores e assinaturas crescem com os anúncios distintos. A reserva global de índice (192 MiB, estimativa de 640 bytes por par arquivo/anúncio) não mede a memória total do processo.

Uma interrupção controlada após registros completos conserva o prefixo como parcial. Erros de integridade gzip, razão de expansão, parsing, UTF-8 ou alocação descartam o arquivo. Um arquivo malsucedido não participa das interseções. Arquivos parciais tornam provisório o consolidado. A contagem de bytes lidos pode incluir a antecipação do buffer.

A chave é o hash de itemid ou, na ausência, do link exato. Links diferentes sem ID podem deixar duplicatas. A distribuição por arquivo considera a primeira ocorrência identificável, com métricas comerciais dos registros interpretáveis. Divergências de conteúdo no mesmo anúncio geram conflito e REJECTED no consolidado, inclusive divergências possivelmente cosméticas. Não se infere versão mais recente. A interseção usa chaves distintas. As ocorrências repetidas além da primeira por arquivo e entre arquivos são contabilizadas separadamente. Nenhuma repetição cria outra fonte ou observação histórica.

O perfil local usa Settings sem ambiente e histórico vazio. Recência e leitura direta são desconhecidas. Não há pontuação de atualidade. Os exemplos usam uma chave determinística por família, primeiro tema aplicável e faixa de preço, com preferência por dimensões ainda não representadas. Conflitos são retirados das amostras. Atributos opacos permanecem sem interpretação. Somente seller_reputation_pct explícito de 0 a 100 entra na estatística de reputação, sem alterar o ranking.
### K.10.11.2 — Consolidação operacional Shopee

`shopee_sources.Sources` valida a configuração. `shopee_cache.Cache` usa o transporte outbound com validação DNS/IP, HTTPS, redirecionamentos protegidos e orçamento de requisições. Cada parte recebe seu próprio arquivo temporário privado, índice SHA-256 e relógio de atualização. O transporte limita blocos a 64 KiB. A leitura valida CSV UTF-8, colunas, registros e limites antes de substituir a cópia anterior. Falhas de atualização são isoladas enquanto houver orçamento global. O teto de tempo inclui processamento. O índice cresce com os IDs até o limite de registros.

ETag e Last-Modified permanecem em memória para GET condicional. HTTP 304 e SHA-256 igual preservam a idade. O estado pode ser updated, unchanged, unavailable, expired (possível expiração de acesso) ou stale. Uma falha de transporte deixa a cópia anterior marcada com refresh_failed. Valem os prazos FEED_MAX_AGE_MINUTES e SOURCE_FRESHNESS_MINUTES, prevalecendo o mais curto. Uma versão conhecida que regressa na mesma parte fica suspensa. O KV existente armazena hashes e datas das versões, marcador por parte e resumo da última seleção completa. Cada nova versão distinta pode acrescentar uma chave. Arquivos, validadores HTTP e agendamento não sobrevivem à reinicialização. O resumo por anúncio cobre candidatos consecutivos e não comprova atualização individual.

`MultiFeed` agrupa por itemid ou URL integral na ausência de ID. Compara os campos não vazios após remover espaços nas extremidades, independente da ordem das colunas. As assinaturas diferentes seguem para a comparação da K.10.11.3. Dados opacos permanecem sem interpretação. Registros concordantes preservam partes e datas em enrichment.catalogs e usam a data mais conservadora. O conjunto segue uma única vez pelo corte comercial global, com os critérios anteriores e sem bônus de prioridade. Seleções sem mudança são reutilizadas em memória. As chaves de entrega, histórico e marketplace continuam sendo da Shopee. A política de admissão e o schema 8 permanecem inalterados.

O diagnóstico isolado expõe aliases, contagens e motivos fixos. Bytes representam corpos de respostas de download lidos, sem cabeçalhos, redirecionamentos ou corpos de erro. A duração por parte soma aquisição e varredura, com consolidação compartilhada no total. O marcador de cache também identifica conteúdo repetido após download completo.
### K.10.11.3 — Comparação de anúncios compartilhados

O índice de assinaturas brutas sinaliza linhas a comparar. `shopee_merge.Comparison` trata colunas ausentes e células vazias como lacunas e conserva valores complementares por ID. Toda comparação inclui as demais partes, mesmo se a primeira não possuía o campo. A ausência de título, preço, destino ou preço promocional presente na outra linha suspende a combinação por segurança. Diferenças efetivas de preço, identidade, condição, variante, estoque ou atributos não resolvidos continuam bloqueando o anúncio. Nenhum valor mínimo é escolhido. Metadados como curtidas e avaliação da loja podem divergir sem conceder benefício comercial.

A comparação aceita representações decimais equivalentes, espaços em unidades, diferenças de caixa em condição e reordenação das chaves JSON e dos objetos de uma lista de atributos. Mantém a ordem de listas internas e de variantes posicionais. Não interpreta códigos opacos. Limites de 4.096 anúncios em comparação, 64 campos iniciais por linha e orçamento estimado de 16 MiB para os dados comparados. Excesso suspende IDs não resolvidos e sinaliza cobertura parcial. Os valores temporários são descartados após a seleção.

Last-Modified é metadado HTTP do arquivo. Só datas com fuso e sem avanço sobre o relógio local servem como referência. Sem uma data válida, vale a primeira leitura conhecida. Para bytes repetidos, uma data anterior pode encurtar a validade e uma data posterior não reinicia o prazo. HTTP 304 preserva a idade. O campo last_modified não atesta o preço ou estoque do anúncio.

O diagnóstico usa integridade de leitura e consolidação para o status operacional. O coletor mantém o sinal interno de corte para preservar as proteções do backlog. Indicadores de conflitos por campo contam IDs por campo e podem se sobrepor.

## M.3.1 · Inteligência comercial orientada por demanda

Proposta para as próximas etapas, sem mudança de execução. Demanda e vantagem financeira são portas de entrada complementares. Descoberta adaptativa, ofertas pontuais, campanhas, watchlists e Radar convergem no catálogo privado. Distinguir a origem declarada do meio de entrada e da comprovação por atributo. Identificar produto, anúncio, vendedor e variante antes de derivar séries comparáveis. Preservar observações válidas anteriores à decisão e separar preço anunciado, referência da loja, custo entregue e preço condicional. Produtos desejáveis sem economia comprovada podem permanecer em monitoramento.

## Automação comercial planejada

O [plano mestre](ROADMAP.md#plano-mestre-da-kw-promos) prioriza o aproveitamento de cada candidato. Os caminhos legados KaBuM/Awin ficam fora do escopo ativo. As responsabilidades abaixo são propostas.

1. Descoberta oficial e Radar M.4.1 compartilham o catálogo. Extrair localmente de links, mensagens e lotes a origem, o tipo de destino e os IDs. Distinguir anúncio, campanha, vitrine, contêiner, loja e lista. Expandir coleções apenas com acesso permitido, paginação limitada e deduplicação por fonte e anúncio. Preservar a relação com a origem sem inferir participação, variante ou desconto. Tratar entradas como não confiáveis e aplicar proteções SSRF inclusive em redirecionamentos.
2. M.3.3 identifica lacunas por atributo após os vetos determinísticos. Reusar provas vigentes e consultar somente fontes autorizadas capazes de resolver a lacuna. Guardar origem, escopo, observação, validade e conflitos conforme retenção permitida. Usar lotes, orçamento e cooldown por fonte. Interromper tentativas sem nova evidência. M.3.5 só trata ambiguidade residual com dados mínimos sanitizados, cache por conteúdo e versão, teto de tokens e custo. Uma sugestão da Groq não comprova fatos.
3. M.7 associa regulamento e vigência a loja, item, opção, público, região e pagamento. Validar resgate, mínimo, teto e combinação explícita. M.3.4 reutiliza o cálculo monetário existente. Sem comprovação, excluir o benefício do preço anunciado. Uma campanha de afiliados não comprova benefício ao consumidor.
4. A admissão comum decide. Monitorar preço desfavorável, reprocessar somente mudanças relevantes e encaminhar a M.3.7 exceções solucionáveis. Registrar a decisão administrativa sem suspender vetos. A entrega continua separada e sujeita a autorização, revalidação e controle de UNKNOWN.

## M.3.2 · Evidências administrativas

Na descoberta Shopee, `api_row` pode receber atestados vigentes do registro privado. `Discovery._fetch` lê a ficha anterior e `financial_history` em lote na mesma transação de leitura do catálogo v4. O avaliador usa `history_for` e o resumo de preços já existente. A gravação continua em `Catalog.save`. O motor principal mantém seu histórico próprio no schema 8. Exportações do laboratório continuam independentes. O Admin não soma essas bases.

`demand.py` mantém o significado dos contadores em seleção e curadoria. `admin.coverage` resume cada consulta no log existente. Ver [limites de interpretação](docs/M3_INTELIGENCIA_COMERCIAL.md#m32-evidências-e-demanda). A seleção pode ficar vazia. Preservar revalidação, reservas atômicas, cooldown e UNKNOWN. O adaptador M.2.4.5 dependerá da autorização do Mercado Livre e reutilizará M.3.4 e M.3.6.

## M.4.0 · Entrada antecipada do Radar

O piloto supervisionado valida a revisão salva dentro de uma transação de escrita do catálogo. O backend aplica os vetos de produto, interpreta a URL original e usa a revalidação local e o formatter de texto. A prova da condição comercial e da atribuição é conferida pelo administrador. A fila simulada usa SeenStore em pilot.sqlite no diretório privado do catálogo, sem notificador. Aprovação, conferência e cópia têm eventos próprios. Reserva, falha confirmada e UNKNOWN usam os estados de entrega existentes.

`admin.radar` usa a mesma transação e gravação de revisões de `Catalog` em `offers` e `history` v4. A entrada manual tem chave interna estável com prefixo reservado e identificador externo opcional. O identificador é comparado com os das integrações no mesmo marketplace. Uma coincidência posterior fica sinalizada sem sobrescrever a entrada ou promover atributos a identidade canônica. O catálogo de descoberta exclui a origem manual. As fichas não têm associação financeira por variante ou anúncio verificado. A data de observação declarada é separada do instante de gravação.

O recebimento registra autor e horário. A entrada segue para complementação ou validação dentro de `revisao`. A origem declarada pode ser descoberta, campanha, watchlist, fonte autorizada ou cadastro direto. Nenhuma dessas declarações muda a origem técnica manual. A futura análise do M.3 deve registrar evidências independentes por campo antes de associar anúncio, vendedor e variante. Reutilizar qualidade, oportunidade, procedência e admissão vigentes para aprovação, rejeição e expiração. Nenhum desses estados é gravável pelo formulário. A aprovação futura continua separada da autorização de entrega. A prévia editorial não calcula economia nem aplica cupons.

## M.2.4 · Mercado Livre

Em M.2.4.1, `admin.ml_oauth` fornece concessão independente e diagnóstico privado, reutilizando o transporte limitado de `mercadolivre_auth.post_form`, o bloqueio de arquivo e a sessão do Admin. O novo fluxo não alimenta o coletor legado. O estado da autorização é separado da saúde das consultas e do direito de exploração comercial. [Auditoria e capacidades](docs/MERCADO_LIVRE.md).

O chamado 503233232 recebeu negativa para o uso proposto das APIs de consulta na finalidade de afiliados. Preservar a implementação sem ativar o fluxo para essa finalidade. M.4.1 pode avançar com interpretação local de entradas autorizadas, sem rede, sem atribuição presumida e sem publicação. Após eventual autorização explícita e validação de finalidade e permissões, estender o agendador existente. Separar chaves de rotação, cache, orçamento e circuitos por marketplace e modalidade, incluindo a versão da consulta. Reservar tentativas antes da rede, respeitar Retry-After e os limites observados por recurso. Reaproveitar janela de saúde, preferência por rotas saudáveis, sonda única de recuperação, cursor persistente por categoria, assinaturas de páginas inclusive não consecutivas e pausa por falta de novidade. Validar a paginação de cada recurso antes de avançar. Nenhuma cota Shopee é herdada. Telemetria sem termos livres, códigos ou tokens. A descoberta nunca aciona entregas.

No catálogo único, manter (marketplace, anúncio) e proveniência por campo, vendedor, condição, variante, preço, moeda e instante. Usar identidade canônica e matching conservador apenas com evidências compatíveis. Separar sugestão, equivalência e chave de entrega. Comparar custos por variante e unidade, mantendo histórico independente. O Radar e KW Admin poderão consultar o mesmo catálogo, com políticas por grupo e categoria. Eventual enriquecimento Groq exige aprovação posterior e não substitui evidências verificáveis.

### Rota Mercado Livre V23.1

Com V23 habilitada, a busca oficial retorna sinais; a reconsulta individual sob orçamento separado e cursor persistente é a única fonte nativa de observações comerciais novas. Alternativamente, um catálogo HTTPS autorizado, autenticado, entrega observações e revalida o ID em consulta individual. O operador configura a rota uma vez; não existe uma API de afiliados simulada. Resultados sem evidência explícita ou contraditórios no mesmo instante não entram no histórico. Preços normais verificados continuam formando a base histórica, independentemente do desconto. O conversor autorizado revalida o contexto comercial antes de validar o link social; todos os passos posteriores reutilizam a mesma admissão, fila, dedupe e transportes. O diagnóstico sem publicação não converte links nem renova OAuth. Consultas reais ao ML continuam condicionadas à autorização da finalidade comercial registrada no projeto.

### Pega-Oferta local V23.2
A instância do Pega-Oferta é uma fonte opt-in do Radar, não um segundo publicador controlado pelo KW. O motor consulta por GET o endpoint fixo de loopback ao lado dos adaptadores Telegram/RSS. O token dedicado não é levado a domínios externos. Consome no máximo 50 entradas e somente URLs recentes, com hash do identificador de evento. Os preços, cupons, fotos e mensagens do Pega permanecem fora da curadoria. Um ID de família ML não é equivalente ao anúncio. A mesma esteira V23.1 de observação comercial independente, geração autorizada de link e revisão continua obrigatória. O diagnóstico local é separado e somente conta registros, sem acessar banco real ou consultar sites externos.
