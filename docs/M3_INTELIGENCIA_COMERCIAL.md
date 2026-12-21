# M.3.1 · Inteligência comercial orientada por demanda

Auditoria estática do diretório de trabalho sobre `7a0c92b`, incluindo o Admin ainda não versionado. Esta etapa não executou coleta, OAuth, IA, banco, publicação ou suíte. Foram examinados código, casos de teste e relatórios anteriores. [Sequência e dependências](../ROADMAP.md).

## O que a evidência permite concluir

- **Operação observada anteriormente.** A rodada Shopee M.2.3.2 registrou 26 tentativas, 20 respostas bem-sucedidas e 6 erros GraphQL 10000. Houve 362 ocorrências, 266 IDs distintos, 41 novos registros e 13 categorias. Depois da rodada havia 100 internos e 71 visíveis, sem oportunidade comprovada. São recortes diferentes. Não inferir demanda do consumidor ou precisão comercial dessas contagens. Ver [laboratório](SHOPEE_API_LAB.md).
- **Validação funcional anterior.** O responsável confirmou M.4.0. A entrada manual grava revisões com autoria. A procedência da informação continua manual mesmo se a origem declarada for campanha. Não há aprovação ou publicação pelo Radar.
- **Validação offline anterior.** Baseline informada de 656 testes do motor, 95 do Admin e 19 JS. Conferidos, entre outros, `tests/test_admission.py`, `tests/test_shopee_curation.py`, `admin/test_discovery.py`, `admin/test_adaptive.py`, `admin/test_radar.py` e `admin/test_ml_oauth.py`. Esses testes avaliam comportamento técnico. Atribuição de comissão, conversão e precisão editorial não foram demonstradas por eles.
- **Dependência externa.** Mercado Livre M.2.4.2 segue bloqueado pelo chamado 503233232. A configuração de redirect aceita pelo DevCenter foi relatada pelo administrador. Não há grant real validado. Ver [matriz de permissões](MERCADO_LIVRE.md).

## Matriz dos 63 itens

**I** indica implementação funcional no recorte descrito, **P** indica implementação parcial ou só em laboratório e **A** indica ausência de mecanismo operacional identificado. A classificação mede implementação. As evidências de execução acima têm escopo próprio. O destino é a etapa responsável por evoluir ou reutilizar cada capacidade.

| ID | Capacidade | Estado | Evidência e limite | Destino |
|---|---|---|---|---|
| A01 | Mais vendidos por categoria | P | `admin.discovery.automatic_search` tenta categoria e ordenação. `Catalog.page` ordena vendas locais. Cobertura parcial e sem ranking de mercado garantido. | M.3.2 |
| A02 | Mais vendidos por marca | P | Termos com marca e filtro local sobre marca informada. Falta ranking autorizado por marca e validação do fabricante. | M.3.2 |
| A03 | Tendências de pesquisa | A | Sem série autorizada de interesse de busca. Frequência das nossas consultas mede esforço próprio. | M.3.2 |
| A04 | Tendências por categoria | A | Sem série de interesse segmentada. | M.3.2 |
| A05 | Descoberta por demanda | P | TOP, recomendações e termos por vendas em `admin/discovery.py`. Falta unificar sinais e medir cobertura incremental. | M.3.2 |
| A06 | Pesquisa adaptativa | I | Shopee, `next_search`, `adaptive.feedback`, rotação, pausas e continuidade. Instabilidade externa persiste. | M.3.2 |
| A07 | Campanhas oficiais | P | `operation`, `entry`, `Catalog.directory` consultam afiliados. Participação do item, preço e variante exigem prova. | M.3.2 / M.7 |
| A08 | Descoberta de cupons | P | Declaração manual em `radar.Draft`. Sem fonte automática de elegibilidade comprovada. | M.7 |
| A09 | Cobertura das 36 categorias | P | `tools.global_catalog.GROUPS` define 5/9/9/13 nas quatro prioridades. 108 termos rotativos, 14 IDs em `SAMPLE`. Cobertura por termo não garante retorno. | M.3.2 |
| A10 | Radar de fontes autorizadas | P | `admin.radar.save` registra origem declarada. Falta validar permissão e importar por fonte. | M.4 |
| A11 | Watchlists | P | `discovery.Watch`, `Planner.prioritize` priorizam na coleta do motor. `item_lookup` permite consulta dirigida. Falta agenda integrada de alvos do Radar. | M.4 |
| A12 | Emergentes | A | Sem comparação longitudinal de posição ou demanda ajustada pela cobertura. | M.3.2 |
| B01 | Marcas | P | `identity.normalized`, `shopee_evidence.enrich`, documento de procedência. Separar compatibilidade de fabricante. | M.3.3 |
| B02 | Modelos | P | `product_quality.identification` separa pistas textuais. Falta confirmação para títulos ambíguos. | M.3.3 |
| B03 | Especificações | P | `product_quality.SPEC`, `shopee_evidence.measures` e `matching.guards`. Campos e cobertura variam por família. | M.3.3 |
| B04 | Principal, acessório e peça | P | `families.classify_family`, `shopee_curation.policy` e `admin.catalog.replacement` têm regras sobrepostas. | M.3.3 |
| B05 | Obsolescência | P | `OLD` e `policy` vetam PlayStation pré-PS5 e outros casos na Shopee. Falta contrato comum por fonte. | M.3.3 |
| B06 | Gerações tecnológicas | P | Vetos e compatibilidade nominal. Falta comparar utilidade e custo entre gerações. | M.3.3 |
| B07 | Qualidade aparente | I | `product_quality.evaluate` distingue cobertura, sinais, conflitos, relevância e qualidade estimada. Sem certificação física. | M.3.3 |
| B08 | Volume de vendas | P | `api_row`, `evaluate`, `parse_sold` e ordenação local. Período e equivalência das métricas continuam incertos. | M.3.2 |
| B09 | Velocidade de vendas | A | Não há série com semântica de contador e intervalos confirmados. | M.3.2 |
| B10 | Avaliações e quantidade | P | `ranking.rating_volume`, `product_quality.reviews`. Nota isolada não supre contagem ausente na projeção Shopee. | M.3.3 |
| B11 | Reputação do vendedor | P | `seller_reputation_pct` é aceito pelo motor. Não há alimentação uniforme por vendedor no fluxo API. | M.3.3 |
| B12 | Lojas oficiais | P | `shop_types`, `shopee_provenance.assess` e registro documental. Selo ou nome isolado não comprova vínculo. | M.3.3 |
| B13 | Compra espontânea | P | `finds.score_find` aproxima acessibilidade, diferenciação e relevância. Sem indicador validado de propensão. | M.3.6 |
| B14 | Utilidade cotidiana | P | `finds.identify`, temas e papel comercial. Falta medir utilidade por público. | M.3.3 |
| B15 | Desejabilidade | P | `shopee_curation.evaluate` combina relevância e documentação. Falta validação contra preferência real. | M.3.6 |
| B16 | Groq semântica | A | Planejamento documental. Nenhum cliente, execução ou cache semântico localizado no código. | M.3.5 |
| C01 | Histórico autorizado por fonte | P | Motor e Admin gravam observações. Falta unificar critérios de leitura, permissões e retenção. | M.3.4 |
| C02 | Mínimos 30/90/180 dias | I | `price_analysis.history` suporta 1 a 180 dias no motor. Admin não consome todas as janelas. | M.3.4 |
| C03 | Descontos artificiais | I | `discount_quality.assess` sinaliza inconsistências e insuficiência de histórico. Não determina fraude. | M.3.4 |
| C04 | Comparação entre marketplaces | P | `comparison.compare` exige identidade alta e oferta válida. Faltam ofertas comparáveis autorizadas no painel. | M.3.4 |
| C05 | Comparação entre vendedores | P | Anúncios comparáveis no motor e sugestões no Admin. Falta custo entregue por vendedor em condições equivalentes. | M.3.4 |
| C06 | Equivalência | I | `identity.resolve`, `matching.choose` e guardas de variante no motor. Sugestões da ficha não confirmam identidade. | M.3.3 |
| C07 | Preço por unidade | A | Quantidade existe na entrada. Falta custo unitário comparável por embalagem. | M.3.4 |
| C08 | Preço por peso ou volume | A | Medidas textuais sem denominador financeiro validado. | M.3.4 |
| C09 | Custo por especificação | A | Sem comparação normalizada por capacidade e desempenho. | M.3.4 |
| C10 | Queda excepcional | P | Mediana, mínima, variação e filtros históricos. Falta calibrar excepcionalidade por categoria e cobertura. | M.3.4 |
| C11 | Validação de cupons | P | `commercial.eligibility` e `CouponPublication.matches` validam regras estruturadas. Texto manual não prova aplicação. | M.7 |
| C12 | Frete e pagamento | P | `pricing.calculate` separa condições, total e cashback. Frete e restrições nem sempre disponíveis. | M.3.4 |
| C13 | Revalidação prévia | P | `revalidation.review` e reserva no ciclo do motor. A consulta individual não equivale a revalidação final multicanal. | M.6 |
| D01 | Consultas em lote | P | `selection.histories` e associações em lote no SQLite. Leitura externa em lote depende de contrato próprio. | M.3.2 |
| D02 | Cache permitido por fonte | P | `Discovery._fetch` usa cache de rotas e exclui consulta individual. Verificar autorização e TTL por recurso. | M.3.2 |
| D03 | Orçamentos independentes | P | `collection_budget` e `reserve` por fonte. Integração adaptativa nova do ML ainda sem cota validada. | M.2.4.3 |
| D04 | Frequência adaptativa | I | `adaptive.recent/feedback` e `Discovery.automate` no backend Shopee. | M.3.2 |
| D05 | Rate limit | I | `api_health.page_request` e reservas por tentativa na Shopee. Sem extrapolar limites para outras fontes. | M.2.4.3 |
| D06 | Cooldown e recuperação | I | `api_health.gate` controla sondas. Cooldown de publicação separado em `storage`. | M.3.2 / M.6 |
| D07 | Deduplicação multicanal | P | Identidade canônica e `priority.prioritize` ajudam no lote. Entrega persistente por anúncio e destino requer política de equivalência. | M.3.6 |
| D08 | Procedência | P | Documentos Shopee e autoria no Radar. Consolidar fonte, autorização, tempo e confiança por atributo. | M.3.3 |
| D09 | Retenção por fonte | A | `prune_price_history` usa 181 dias por padrão no motor. Falta política configurável por fonte no catálogo. | M.3.4 |
| D10 | Saúde das integrações | P | `api_health.dashboard` cobre Shopee. `MercadoOAuth.status` cobre concessão local, sem saúde de API validada. | M.2.4.4 |
| D11 | Orçamento Groq | A | Sem contador de uso, tokens ou custos para inferência. | M.3.5 |
| D12 | Proteção de credenciais | I | MFA, sessão, CSRF, redação e cofre OAuth administrativo. KV legado legível e proteção do host continuam riscos. | R |
| E01 | Avaliação manual | P | `tools.calibrate_global.choose/archive` e fichas versionadas. Falta revisão individual estruturada no Admin. | M.3.7 |
| E02 | Calibração de ranking | P | Simulações e modos shadow. Sem calibração comercial demonstrada. | M.3.8 |
| E03 | Cliques | A | Sem mensuração própria atribuída a exposição e destino. | P / Q |
| E04 | Vendas atribuídas | P | `tools.shopee_api_lab.reports` investiga relatórios. Falta conciliação operacional de vendas válidas. | Q |
| E05 | Conversão | A | Falta associar vendas elegíveis a denominadores de exposição e clique. | Q |
| E06 | Comissões por categoria | A | Comissão informada no anúncio não é valor liquidado por categoria. | Q |
| E07 | Preferências de comunidades | P | `priority.prioritize(audience=...)` aceita afinidade. Sem perfis persistentes utilizados por destino. | M.5 / N |
| E08 | Aprendizado por resultados | A | Sem ciclo controlado de feedback de conversões. | Q |
| E09 | Baixo desempenho | A | Sem referência de exposição, janela madura e controle de incerteza. | Q |
| E10 | Ajuste de prioridades | P | Prioridades estáticas e rotação técnica. Ajustes comerciais por resultado ainda pendentes. | M.3.8 / Q |

## Diagnóstico prioritário na auditoria M.3.1

1. **Caminho de qualificação interrompido.** Em `admin.discovery.Discovery._fetch`, cada item passa por `shopee_curation.api_row(item,{})` e `admin.catalog.prepare`. A projeção não fornece `condition`, `model_ids` ou `model_names`. `tools.global_offline.evidence` só devolve `novo_declarado` com declaração explícita compatível. `variant` exige uma opção identificada, preço pontual e ausência de conflitos. `shopee_provenance.assess` também pede prova vigente do vínculo comercial. No caminho automático inspecionado, mesmo um ótimo produto fica sem condições de cumprir esses requisitos. Algumas fixtures em `tests/test_shopee_curation.py` e `admin/test_discovery.py` acrescentam condição e modelo. Elas exercitam caminhos válidos, mas não demonstram que a projeção oficial os fornece. É um bloqueio lógico suficiente para impedir qualificação nesse caminho. Sem reabrir dados reais não se atribui a cada anúncio uma causa individual.
2. **Histórico fragmentado.** `Discovery._fetch` consulta `tools.shopee_curate.previous_run` em exportações de monitoramento. `key_for` inclui título, opções e condição. `history_for` usa 30 dias, cinco dias mínimos e só recebe dados com preço vinculado. `Catalog.save` registra observações no SQLite v4 e `detail` exibe até dez registros por consulta. A gravação administrativa não abastece diretamente a série de avaliação. Um novo título pode quebrar continuidade. M.3.4 deve fornecer ao avaliador a série autorizada por anúncio, vendedor, identidade, variante, moeda e data anterior à decisão. Reutilizar `price_analysis.summarize` por dia e fonte, sem agregar revisões manuais, preço riscado, cache ou mínimo sem opção. Não limitar o cálculo aos dez registros da ficha.
3. **Caminhos sobrepostos.** O motor usa por padrão ranking legacy e admissão disabled em `config.Settings`. O Admin usa configuração própria com admissão ativa, seguida das regras Shopee. A decisão genérica, a qualificação, a projeção de revisão e o direito de envio têm significados distintos. `Catalog.prepare` impede envio mesmo após qualificação. Centralizar motivos e vetos comuns com regras específicas por fonte. Preservar duas estratégias, promoção e achadinho. As semelhanças da ficha não dispensam `matching.choose` e `comparison.compare`. Regras de reposição e os índices posicionais de `NAMES` exigem testes antes de reordenar classes.
4. **Risco de viés.** Categorias com mais consultas ou menos erros têm mais chances de aparecer. `hits` guarda a última ocorrência por modalidade e anúncio. Não reconstrói uma série ordenada de posições. Repetição de resultados, frequência de coleta e popularidade são sinais diferentes. Os documentos antigos de CSV e o corte de 500 descrevem outro fluxo. Não restaurá-los na descoberta API-only.
5. **Auditoria e saída.** `admin.radar` preserva autoria e revisões, sem integração automática à fila. `main.py` cria canais e usa seleção compartilhada com controles por destino. Ainda falta adaptar preferências, repetição recente e motivos de abstenção a cada comunidade. Os mecanismos de aprovação e de entrega devem permanecer separados.

## M.3.2 Evidências e demanda

A matriz registra o ponto de partida. O teste `admin.test_coverage` reproduz a diferença entre o retorno de `productOfferV2` projetado em `tools/shopee_api_lab.py` e as fixtures antigas enriquecidas. Faltam condição, IDs e nomes de opções e volume de avaliações. As consultas de lojas e campanhas estudadas não vinculam tais informações ao anúncio. Isso limita a projeção atual, sem concluir indisponibilidade em toda a API. Um catálogo oficial autorizado ou revisão documental pode complementar o registro após conferir anúncio, vendedor, título, vigência e opção. Sem importação CSV ou inferência pelo título. Usado e recondicionado têm veto. O Radar guarda declarações separadas.

Só se compara preço pontual ordinário com opção única documentada ou ausência explícita de variantes. Extremos iguais, sozinhos, não bastam. Uma faixa indica o mínimo do anúncio. Acessório, cupom e pagamento têm bases distintas e ficam fora da série comparável. O Admin lê apenas observações API anteriores nos últimos 30 dias, em UTC, com ao menos cinco dias distintos para suficiência. Exige anúncio, identidade de listagem, vendedor, título, condição nova, opção, base e moeda compatíveis, sem veto. Revisões no mesmo instante contam uma vez e preços divergentes invalidam o instante. Fichas anteriores sem metadados suficientes permanecem armazenadas. A janela analítica não altera retenção, nem autoriza novas fontes. Preço riscado e referência manual não entram.

`demand.counter` preserva exato, aproximação, limite inferior e desconhecido. Apenas inteiros exatos alimentam a popularidade. Shopee usa a escala logarítmica existente, sem período presumido. Outras fontes usam posição relativa no lote da mesma fonte e categoria conhecida com volumes distintos. Nenhum dos dois mede diretamente demanda comparável entre mercados. Vendas de produto e vendedor, seguidores, reputação, nota, volume de avaliações, posição por categoria, crescimento e interesse permanecem independentes. Não há nova ponderação.

`daily_velocity` só calcula variação média diária entre dois instantes com fuso e contador acumulado autorizado, exato e não decrescente para a mesma fonte, loja, anúncio, variante e série. Trocar a série após reinício mesmo se o contador recuperar o valor anterior. A semântica de sales segue pendente. Sem série persistida ou velocidade atribuída à Shopee. A Fit3 de `tests/test_demand.py` representa observação manual sintética. A referência de R$ 499 e o desconto informado de 69% não comprovam economia.

## Validação real de cobertura

Medição comunicada pelo administrador em 17/12/2026, Shopee, Melhor desempenho. Dos 20 anúncios coletados e identificados, 8 foram relevantes, 12 rejeitados e nenhum apresentou oportunidade comprovada. Onze ficaram em Outras e 16 tinham documentação insuficiente. Todos os 20 acumulavam os quatro bloqueios de condição sem prova, procedência pendente, ausência de referência comparável e variante sem vínculo. São indicadores sobre os mesmos IDs. Não somar bloqueios nem inferir que os 11 em Outras foram rejeitados pela classificação.

O diagnóstico funcionou nessa consulta. A viabilidade da admissão automática continua em aberto. Mesmo os oito relevantes precisam resolver os quatro bloqueios. Medir por modalidade e categoria quantos IDs distintos resolvem cada lacuna, quantos resolvem todas, quantos exigem intervenção e o custo por ficha completada. Separar completude, aprovação e venda.

### Auditorias aprofundadas pendentes

- **M.3.3 e M.3.4.** Mapear por fonte autorização, retenção, campos diretos e junções confiáveis entre vendedor, condição, anúncio, opção, preço e estoque. Verificar se a opção pode ser comprovada antes de iniciar a série de preço. Medir dias comparáveis e perdas por mudança de identidade. Revisar Outras por amostra para separar exclusões corretas de falhas taxonômicas.
- **M.4.1 e M.7.** Validar tipos de links, acesso a conteúdos de vitrines e listas, expansão segura, regulamentos versionados, restrições individuais, atribuição e possibilidade de revalidar benefícios antes do envio. Distinguir ausência de permissão de ausência de dados.
- **M.3.5–8 e operação.** Comparar regras e enriquecimento seletivo em amostra reservada, medindo erros, custo e privacidade. Auditar o percurso de uma entrega até a atribuição oficial e os riscos de repetição ou expiração antes de escalar.

## M.4.1 Evolução proposta do Radar

O M.4.0 já guarda marketplace, ID do anúncio, links, título, marca, modelo, categoria, observação com data, preço e referência, texto de pagamento, frete, variações, avaliações, vendas inteiras e evidência declarada da loja. A causa da mensagem genérica de validação segue desconhecida. Reproduzir com entradas sanitizadas e retornar erros específicos por campo, destacar, focar e rolar até o primeiro erro e preservar o preenchimento.

Planejar extração local de IDs e marketplace da URL, separação de catálogo e anúncio, data sugerida e sugestões revisáveis de marca, modelo e categoria. Importar mensagens promocionais autorizadas e compartilhar lotes com M.7. Resolver encurtadores somente com autorização e proteção de rede. Complementar por integrações oficiais permitidas.

Separar preço Pix e convencional, ranking por categoria, contagens aproximadas e limites inferiores, vendas do vendedor, seguidores e reputação da loja. Acrescentar garantia, estoque, expiração, modalidade de envio e frete condicionado à localização. Manter origem e revisão de cada dado.

## Desenho incremental proposto

**Entrada comum.** Registrar por rota autorizada a finalidade, marketplace, ID do anúncio, vendedor, opção, timestamp, origem, posição e contexto de cada evidência, distinguindo declaração, observação oficial, inferência e verificação. Conservar desconhecido quando faltarem dados. Uma descoberta por campanha não comprova elegibilidade ou preço. O Radar pode receber evidência humana complementar, sujeita a verificação independente e expiração. Não promover automaticamente uma declaração nem misturar sellers ou variantes.

**M.3.2.** Usar as consultas já permitidas e medir IDs distintos, novidades relevantes, concentração, custos e ausência de evidência por classe, marca e modalidade. Denominadores separados para tentativa, resposta válida, encontro, retenção e avaliação. Reservar exploração para achados financeiros fora das listas populares, com o mesmo rigor. Distinguir posição em uma lista local filtrada, ranking oficial e busca em alta. Emergência requer observações sucessivas em recortes comparáveis e correção por exposição. Velocidade só é calculável com contador cumulativo de definição conhecida, janela, opção e origem constantes, duas observações independentes, intervalo positivo e sem reinício ou truncamento. Quando a definição de sales for desconhecida, conservar o valor informado sem qualificá-lo como mensal ou taxa. Comparar dentro de categoria, fonte, período e, quando pertinente, faixa de preço. Sem mínimo universal de vendas.

**Critério de saída proposto.** Reproduzir offline todo o caminho com uma resposta sintética fiel aos campos da API, sem completar a entrada artificialmente. Demonstrar por classe onde se perde condição, variante, vendedor, reputação, histórico e elegibilidade. Comparar com um caso separado de evidência autorizada, testes negativos e revogação. Priorizar obtenção lícita das lacunas antes de ampliar tráfego. Registrar qual fonte pode provar cada campo. Uma evidência indisponível mantém revisão.

**M.3.3 e M.3.4.** Aplicar políticas pelas famílias e pelas prioridades de `tools.global_catalog.GROUPS`. As quatro faixas continuam prioritária, alta, baixa e somente com ótimo preço. Nenhuma classe nova aprovada. Casos fora do Global permanecem exemplos de avaliação futura. Acompanhar produtos desejáveis sem desconto sem tratar monitoramento como aprovação.

| Caso | Verificar antes de comparar |
|---|---|
| Meias e kits | Material, pares utilizáveis, tamanhos e custo entregue por par. |
| Monitores | Resolução, painel, frequência, conexões, garantia e geração. Medir queda real do IPS mesmo após adoção de OLED. |
| SSD | Capacidade vendida, interface, características e garantia. Preço por GB dentro da classe comparável. |
| Tênis | Marca, modelo, tamanho realmente ofertado e preço da opção. |
| Suplementos | Procedência, composição, peso líquido e custo por grama de conteúdo comparável. |
| Perfumes | Evidência de origem, concentração, volume e apresentação. Excluir imitações, não equiparar amostra e frasco. |
| Eletrodomésticos | Capacidade, voltagem, eficiência, garantia e custo entregue. |
| Supermercado | Peso ou volume líquido, quantidade mínima e custo por unidade, litro ou kg. |

Aplicar conversões só com denominador positivo e unidade explícita. Uma geração anterior pode ser competitiva. Preservar integralmente o veto de PlayStation anteriores ao PS5. Incluir testes de títulos com compatibilidade, acessórios, mouse feet, forma de air fryer, copo de reposição, Fidget, XT11 e SSD com múltiplas capacidades.

**M.3.5 condicional.** Priorizar regras e medir erros de identidade e família antes de considerar Groq. Somente casos ambíguos com valor incremental justificam inferência. Solicitar candidatos a marca, modelo, especificação, classe, papel, ambiguidade, contexto tecnológico, utilidade, desejo e impulso com trechos de apoio. Verificar esquema, valores permitidos e evidências no servidor. Texto externo é entrada não confiável. Sem acesso a ferramentas, URL, credenciais, notas privadas ou dados pessoais. Cache privado por conteúdo permitido, idioma, versão de taxonomia, prompt e modelo, com TTL por fonte e deduplicação em curso. Reservar requisições, tokens e custo antes da chamada, limitar entrada e saída, medir acertos e custo por erro corrigido. Sem permissão, saldo, ganho ou evidência, manter caminho determinístico e revisão. Nunca criar preço, vendas, avaliações, estoque, procedência, autenticidade ou autorização de envio por inferência.

## M.3.6 · Hipótese de potencial de compra

Avaliar apenas em simulação pareada contra as mesmas oportunidades e os mesmos vetos. Nenhum peso, piso ou modo novo foi ativado.

| Dimensão proposta | Peso | Sobreposição e teste |
|---|---:|---|
| Atratividade do preço | 25% | Comparar custo entregue por unidade/especificação com alternativas compatíveis. Reservar mediana temporal para desconto. |
| Qualidade | 20% | Usar evidência específica da família. Separar cobertura documental, qualidade aparente e procedência. |
| Demanda e popularidade | 20% | Uma família de sinais para vendas, posição e busca. Não somar derivados do mesmo contador. |
| Compra espontânea | 20% | Avaliar utilidade, ocasião e adequação ao público por julgamento independente. Remover componentes de preço, documentação e popularidade já contados. |
| Desconto comprovado | 10% | Comparar apenas com referência histórica anterior, suficientemente coberta. Sem crédito por desconto declarado. |
| Momento | 5% | Usar evento datado e incremental. Se só houver crescimento já usado em demanda, manter desconhecido. |

`ranking.score` já combina histórico, economia, condições, comparação, reputação e atualidade (35/25/15/10/10/5). `finds.score_find` cobre preço, relevância, diferenciação, evidências, conteúdo e atualidade (25/25/15/15/15/5). `evaluate` da Shopee usa log de vendas e média de relevância, conteúdo, classificação e especificações. `selection.evaluate` usa posição relativa de vendas no conjunto da fonte. Os valores não são intercambiáveis. A soma dos scores repetiria preço, reputação, documentação e procura. `ranking.score` conserva a ausência na dimensão, mas ela não contribui no total. Exibir cobertura separada e não redistribuir automaticamente seu peso. Testar a retirada de cada sinal em amostra de validação. Se a hipótese não melhorar precisão ou recuperação sem elevar riscos, manter os modelos atuais.

**Ranking por público.** Manter `ranking.confidence` independente, inclusive quando `priority.prioritize` combina confiança e score para ordenar. Aplicar vetos, admissibilidade, revalidação e limites antes de qualquer entrega. O Global exige excepcionalidade demonstrável. Nichos admitem relevância específica sob as mesmas garantias. Ordenar ofertas comparáveis independentemente do marketplace, sem cotas de loja. Reutilizar `commercial_diversity.order` com histórico de envios confirmados por destino, família, equivalente, faixa e vendedor. Testar conflitos com anúncios já enviados e UNKNOWN sem alterar a chave de entrega. Permitir zero resultados. M.2.4.5 só adapta evidências autorizadas do Mercado Livre ao contrato compartilhado.

## M.3.7 e M.3.8 · Validação humana e comercial

Proposta para aprovação futura, sem nova coleta. Reusar a seed, referências, seleção e arquivo de avaliações de [calibração](CALIBRACAO_GLOBAL.md), adaptando a entrada para snapshots autorizados do catálogo. Não depender dos CSVs. Congelar versão de regras, fonte, opção, preço, data e decisão. Manter amostra aleatória de todas as decisões, inclusive descartes, e painel de casos difíceis separado. Estratificar por prioridade, categoria, faixa de preço, família, vendedor e evidência. Remover duplicações por equivalente antes da divisão temporal entre calibração e teste.

Proposta inicial de até 200 anúncios distintos, até 20 por estrato principal. Incluir excelentes, aparentemente bons, ruins, descontos artificiais, populares caros, pouco conhecidos de ótimo custo-benefício, acessórios confundidos, tecnologias ultrapassadas, gerações anteriores competitivas e kits/consumo recorrente. Tratar os rótulos de seleção como hipóteses cegas e permitir estratos incompletos. Evitar viés de selecionar só os mais vendidos. Registrar probabilidades de inclusão ou reportar métricas por estrato sem extrapolar prevalência.

Kayan e Wallace avaliam independentemente, sem nota do algoritmo ou resposta do outro. Registrar classe, identidade, qualidade aparente, desejo, preço, adequação Global/nicho, evidência, incerteza e motivos. Medir concordância, preservar discordâncias e conciliar sem forçar consenso. Opinião não comprova autenticidade. Fixar regressões sintéticas após revisão.

| Métrica | Cálculo e interpretação |
|---|---|
| Precisão no topo | Para K de 5, 10 e 30, recomendações confirmadas entre avaliáveis do topo efetivamente retornado. Informar tamanho, inconclusivos e fração do topo coberta. Sem recomendação, precisão indefinida. |
| Oportunidades perdidas | Consenso favorável entre não recomendados dividido por todos os favoráveis avaliados. Separar falha de descoberta, corte, revisão, veto, ordenação e expiração. Medir somente no universo observado. |
| Qualidade e falsos positivos | Proporção de qualidade suficiente entre recomendados. Separar falsos positivos sobre negativos avaliados e recomendações incorretas sobre recomendados avaliados. Contar violações críticas individualmente. |
| Diversidade | Famílias, vendedores e categorias distintos, maior concentração e repetição de equivalentes por janela e destino. Comparar com o conjunto elegível. |
| Negócio | Após autorização, associar exposição, clique, venda válida, estorno e comissão liquidada por campanha e comunidade. Separar vendas do anúncio de vendas atribuídas. Comparar janelas maduras e custo incremental antes de mudar prioridades. |

Seguir o [caminho crítico para a primeira venda](../ROADMAP.md#caminho-crítico-para-a-primeira-venda). Ausência de prova significa abstenção e motivo registrado.
