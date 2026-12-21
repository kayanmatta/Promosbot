# Roadmap do PromosBot

## Plano mestre da KW Promos

Revisão de 17/12/2026.

Esta seção rege a sequência de execução. As fases e os blocos abaixo preservam o histórico, inclusive as ideias do BuboFlow. A [arquitetura](ARCHITECTURE.md#automação-comercial-planejada) define responsabilidades. A [matriz de 63 itens](docs/M3_INTELIGENCIA_COMERCIAL.md) mantém o diagnóstico M.3.1 e registra os avanços posteriores separadamente.

**Escopo ativo.** Shopee API-only é o caminho disponível para validar a admissão. Mercado Livre permanece prioritário estrategicamente. O suporte negou o uso proposto das APIs de consulta para afiliados no chamado 503233232; M.2.4.2–6 permanecem suspensos até autorização explícita para essa finalidade. Amazon requer auditoria de acesso, dados e atribuição antes da automação. KaBuM/Awin sai do escopo ativo. Preservar código, dados e referências históricas. A decisão de planejamento não muda configurações em execução.

### Caminho crítico para a primeira venda

Piloto do Radar implementado para um destino simulado, com aprovação por revisão, reconferência manual, reserva persistente e registro de cópia. Validação comercial em ficha real e autorização de publicação em destino real continuam pendentes.

1. **M.3.3 → M.3.4.** Partir dos [bloqueios observados](docs/M3_INTELIGENCIA_COMERCIAL.md#validação-real-de-cobertura). Demonstrar em um anúncio relevante se uma fonte autorizada permite comprovar condição, procedência e opção com preço vinculado. Medir o que pode ser automatizado. Reaproveitar histórico comparável, verificar custo efetivo e disponibilidade. Se faltar prova, monitorar ou pedir somente a evidência pendente. Não ampliar tráfego para compensar lacunas.
2. **Piloto Shopee.** Preferir oportunidade que dispense cupom. Verificar vínculo de afiliado, divulgação permitida e prévia privada. Aplicar admissão existente e revisar exceções com registro. M.3.5, o ranking futuro, a expansão de fontes e a interface completa de curadoria podem esperar. Se o preço depender de cupom, exigir antes a validação M.7.
3. **M.5 → M.6 → M.8.** Validar um destino WhatsApp autorizado e testar a entrega simulada. Exigir autorização operacional, revalidação imediata e controles de duplicidade antes de qualquer piloto real. Conferir a primeira compra atribuída em relatório oficial, distinguindo envio, clique, pedido e comissão validada. Q automatizará a conciliação. Sem oportunidade comprovada, suspender a saída.

Antecipar M.4.1 como próxima entrega técnica: ampliar entradas locais autorizadas, sem resolução externa nem publicação. Retomar M.3.3 e M.3.4 na sequência; M.7 automatiza regulamentos conforme acesso. M.3.6 depende das evidências M.3.2–4. M.3.7 reúne exceções, M.3.8 calibra com amostra independente. Preservar as 36 categorias, segurança privada e qualidade acima de volume e velocidade.

Referência antes da documentação: commit `b2b4ffa`, com 151 de 151 testes aprovados no Windows.
Marque uma tarefa como concluída após validar o resultado.

A [visão do produto](PRODUCT_VISION.md) orienta as fases. [Ideias](IDEAS.md) são hipóteses. As fases 0 a 2 estão tecnicamente concluídas no escopo local planejado. As fases 3 a 5 são propostas.

## Fase 0 — Preparação

- [x] 0.1 — Registrar a baseline inicial de testes.
- [x] 0.2 — Inicializar o Git local e proteger arquivos sensíveis.
- [x] 0.3 — Corrigir a comunicação UTF-8 do worker simulado.
- [x] 0.4 — Documentar a [arquitetura](ARCHITECTURE.md), o roadmap e as [instruções de desenvolvimento](AGENTS.md).
- [x] 0.5 — Documentar os [mecanismos de afiliação e critérios de validação](AFFILIATES.md) e verificar os testes locais.
- [ ] Validação externa — Confirmar a atribuição de comissões por programa e mecanismo com evidência dos relatórios oficiais.

### Situação e pendências na tarefa 0.5

- Ruff indisponível no ambiente da baseline. A verificação de lint continua pendente.
- A validação Linux posterior está registrada na revisão da Fase 1.
- O administrador informou aprovação do cadastro de afiliado e liberação do aplicativo Mercado Livre. O uso comercial dos dados e as permissões efetivas seguem pendentes. Ver [M.2.4](docs/MERCADO_LIVRE.md).
- Acompanhar os demais programas em [Afiliados](AFFILIATES.md).
- A atribuição automática de comissões ainda não foi validada. A marcação interna de um link como rastreado não comprova a atribuição.

## Fase 1 — Confiabilidade e segurança

- [x] E.1 — Seleção pela observação mais recente e invalidação de pendências superadas. 235 testes aprovados.
- [x] E.2 — Moeda BRL e política local de destinos. 238 testes aprovados. Atribuição comercial pendente.

- [x] 1.1 — Preservar falhas confirmadas no backlog atual. O JSON guarda os destinos que falharam e mantém a data de coleta original. O ciclo seguinte reaplica filtros, limites e histórico de entregas mesmo sem nova coleta. Validação local com 156 testes aprovados.
- [x] 1.2 — Persistir a fila por oferta e destino com estado independente de cada entrega.
- [x] 1.3 — Definir retentativas com espera progressiva (backoff) e recuperação após interrupções.
- [x] 1.4 — Bloquear resultados incertos e exigir [resolução administrativa](ARCHITECTURE.md#entregas-incertas). Suíte local com 176 testes aprovados.
  - Pendente de evidência externa: confirmar respostas e identificadores dos provedores. Sem consulta confiável de confirmação, a reconciliação é manual. Não há garantia de entrega exatamente uma vez.
- [x] 1.5 — Isolar falhas por fonte, oferta e destino, propagando erros críticos de persistência.
- [x] 1.6 — Isolar simulações do banco, da renovação OAuth, da trava e dos canais reais. Ver [modos de execução](ARCHITECTURE.md#modos-de-execução).
- [x] 1.7 — Limitar downloads, imagens, XML e descompressão e preservar caches válidos.
- [x] 1.8 — Validar URLs, DNS e redirecionamentos e fixar o IP por conexão, inclusive para imagens.
- [x] 1.9 — Proteger credenciais, sessões e registros de diagnóstico. Ver rotação em ARCHITECTURE.md.
- [x] 1.10 — Monitoramento operacional
- [x] 1.11 — Backup e restauração SQLite
- [x] 1.12 — Formatação e encerramento

### Revisão das tarefas 1.1 a 1.12

Fase 1 tecnicamente concluída no escopo local Windows. Regressão com 233 testes e sintaxe Node.js. Schema 5 preservado.

- 1.1 a 1.4 — Fila por destino substitui a recuperação inicial por JSON. Testes de ciclo, fila e incerteza cobrem reinício, expiração, deduplicação, retentativas e resolução manual.
- 1.5 a 1.9 — Testes isolados cobrem falhas individuais, simulações, recursos, rede de saída e proteção de segredos.
- 1.10 a 1.12 — Monitoramento, backup WAL e ciclo de vida validados com simulações e bancos temporários.
- Pendências operacionais — validar implantação Linux, lint com Ruff, provedores e ACLs no ambiente de implantação. Agendar e ensaiar recuperação em ambiente controlado, proteger sessões separadamente e monitorar indisponibilidade do processo externamente. Sem garantia de entrega única.

### Revisão pós-Fase 1

Na baseline `f3b6a19`, a execução independente informada no Linux com Python 3.13.5 aprovou 233/233 testes em 6,652 segundos. Sintaxe Node.js aprovada na versão 22.16.0. Após E.2, 238/238 testes locais no Windows com Python 3.12.10. Esquema 5. Na baseline do Bloco E (`5be1212`), a validação independente informada no Linux com Python 3.13.5 aprovou 238/238 em 7,049 segundos e a sintaxe Node.js 22.16.0. Repetir a suíte do Bloco F no Linux e validar integrações reais em ambiente autorizado.

A integração na branch `main` preservou a página existente em `docs/index.html`. A suíte integrada passou em 238/238 testes. O [README](README.md) reúne a demonstração e os guias de operação.

## Fase 2 — Inteligência de promoções e achadinhos

- [x] F.0 — Suspender preços inconclusivos até revalidação. 241 testes aprovados.
- [x] F.1 — Taxonomia local e preservação de metadados. 247 testes aprovados.
- [x] F.2 — Orçamentos por fonte e paginação KaBuM. Mercado Livre limitado à primeira página por consulta. 256 testes aprovados.
- [x] F.3 — Rotação e watchlist nas respostas recebidas. Busca direta por ID depende de autorização. 265 testes aprovados.
- [x] F.4 — Documentar a operação e registrar hipóteses em [Ideias](IDEAS.md).
- [ ] Confirmar correspondências oficiais dos IDs do Mercado Livre e medir cobertura por página.
- [ ] Validar paginação adicional e leitura por ID com permissão de cada fonte.
- [x] G.1 — Identidades locais e migração transacional.
- [x] G.5 — [Benchmarks SQLite](docs/BENCHMARKS.md) e gravação em lotes de 250.
- [ ] Validar com dados reais a redução de viés por volume de vendas e dados ausentes. Avaliar achadinhos em ranking separado.

- [ ] Estender descoberta a canais autorizados com proveniência e revalidação.
- [x] G.2 — Associar anúncios por evidências estruturadas compatíveis. Ampliar cobertura depende de dados das fontes.
- [x] G.3 — Histórico analítico por anúncio e produto com retenção e controle de cache.
- [x] Consultar extremos observados por janela.
- [x] G.4 — Sinais explicáveis de desconto para revisão. Calibração comercial pendente.
- [x] Avaliar ofertas sem preço original pelo motor de achadinhos.
- [x] Incorporar confiança ao ranking inteligente opcional.
- [x] H.1 — Contrato de cupons e elegibilidade local.
- [x] H.2 — Preço efetivo e memória de cálculo com condições explícitas.
- [x] H.3 — Disponibilidade, cache e validade por fonte.
- [x] H.4 — Comparar ofertas equivalentes observadas com escopo e exclusões.
- [x] H.5 — Revisar localmente condições e validade por destino antes do envio.
- [ ] Validar comercialmente as condições, frete por região e eventuais consultas autorizadas por ID.
- [x] Bloco I — medir alternativas ao padrão N+1 de seleção. O Bloco G registrou 100.000 consultas para 50.000 produtos. Avaliar ranking e achadinhos separadamente.

## Fase 3 — Grupos, painel administrativo inicial, site público e monetização

- [ ] Pilotar os três grupos iniciais, avaliar alternativas autorizadas ao Baileys e validar custos.
- [ ] Implementar Admin autenticado com pausa, regras de grupo, ofertas manuais, filas e integrações.
- [ ] Integrar a Landing com Communities e avaliar espelhos e coleções por publicação. Associar campanhas UTM aos destinos.

- [ ] Automatizar a validação de links de afiliados com base nos critérios da tarefa 0.5.
- [ ] Separar a coleta da publicação.
- [ ] Definir horários e limites por destino.
- [ ] Configurar prioridades e filtros por grupo.
- [ ] Criar templates profissionais por canal.
- [ ] Medir cliques, conversões e comissões quando os programas disponibilizarem esses dados.
- [ ] Gerenciar ofertas expiradas.

## Fase 4 — Escalabilidade e administração avançada

- [ ] Otimizar o SQLite a partir de medições.
- [ ] Avaliar consultas em lote para seleção e histórico em cargas maiores.
- [ ] Atualizar a fila de forma incremental.
- [ ] Reavaliar índices de retenção e fila com cargas de longa duração.
- [ ] Introduzir concorrência controlada.
- [ ] Ampliar histórico e análise das métricas além dos 96 ciclos locais.
- [ ] Configurar healthcheck, Docker Compose e reinicialização automática.
- [ ] Ampliar o painel com auditoria, permissões e métricas operacionais.
- [ ] Avaliar IA opcional.
- [ ] Executar benchmarks de coleta, processamento e persistência.

## Fase 5 — Estúdio de conteúdo e marketing orgânico

- [ ] Criar Studio com filtros, templates, revisão de direitos das fotos e revalidação de preços.
- [ ] Exportar slides, legendas e hashtags para publicação manual no TikTok e Instagram.
- [ ] Comparar campanhas por criativo, entradas confirmadas, conversões, comissões e custos quando disponíveis.

## Bloco I — Ranking de promoções

- [x] I.1 Pontuação explicável em seis dimensões. Pesos experimentais.
- [x] I.2 Confiança independente e cobertura das evidências.
- [x] I.3 Prioridade, diversidade e equivalência por rodada.
- [x] I.4 Modos legacy, shadow e intelligent. Calibração comercial pendente. Motor de achadinhos separado no Bloco J.
- [x] I.5 Seleção em lotes e simulação reproduzível em docs/BENCHMARKS.md. Acompanhar memória e desempenho em disco.

## Bloco J — Achadinhos

- [x] J.1 Classificação local por tema, categoria e faixa de preço.
- [x] J.2 Ranking independente de achadinhos, com pesos validados.
- [x] J.3 Indicadores locais de conteúdo e metadados opcionais para curadoria.
- [x] J.4 Coleções temáticas ordenadas com limites, diversidade e procedência.
- [x] J.5 Integração opcional, simulação e validação local com 403 testes. Schema 8 mantido.

Implementação planejada dos blocos F a J concluída tecnicamente. Permanecem pendentes a auditoria independente da Fase 2, validação comercial das heurísticas e integrações, e operação em produção. Extensões dependentes de fontes autorizadas seguem no backlog.

## Bloco K — Auditoria corretiva

- [x] K.1 Via histórica conservadora em intelligent e projeção em shadow.
- [x] K.2 Revisão comercial e mínimos confirmados compartilhados.
- [x] K.3 Retenção determinística sob empate e retrocesso do relógio, com bloqueio entre escritores.
- [x] K.4 Disponibilidade estrita opcional e métricas de projeção, reserva e confirmação.
- [x] K.5 Revisão local direcionada e rejeição de snapshots incompatíveis antes da restauração.

- [x] K.6 Visão de múltiplas comunidades, arquitetura proposta e documentação de segurança.

## Sequência de entrega após a Fase 2

| Bloco | Escopo | Estado |
|---|---|---|
| K | Auditoria corretiva local, segurança e documentação | Concluído localmente |
| K.7 | Landing institucional estática com comunidades, convites, transparência, privacidade e contato | [KW Promos](landing/README.md) implementada e testada localmente. Contato, convites e publicação pendentes |
| K.8 | Refinamento móvel, CTA final e validação do pacote KW Promos | Concluído localmente. [Pendências institucionais](landing/README.md) |
| L | Integrações comerciais e afiliados por permissão comprovada | Frente complementar, sem bloquear M |
| M | Fundação web privada, painel de descoberta e curadoria, autenticação, comunidades, grupos e preparação da integração com a Landing | Próximo bloco funcional, com prioridade para grupos de WhatsApp |
| N | Distribuição inteligente, estratégias e agendamentos | Planejado |
| O | Central de operações, filas, aprovação manual e controles administrativos | Planejado |
| P | Evolução da Landing, convites, campanhas e aquisição de membros | Planejado |
| Q | Analytics, vendas, custos e comissões | Planejado |
| R | Implantação segura, auditoria e operação experimental | Planejado |
| S | Studio privado para carrosséis e conteúdo social | Planejado |

A partir de M, entregar cada funcionalidade com banco, API, interface, segurança e testes no mesmo incremento. Primeiro fluxo privado para os dois sócios em M: consultar candidatos e evidências por categoria, entender bloqueios, acompanhar preços e visualizar o destino e a prévia por grupo de WhatsApp. Preservar a curadoria automática como padrão e permitir revisão humana complementar auditável. A prévia não autoriza envio. Preservar limites, revalidação, cooldown e UNKNOWN. Depois, editar comunidades com autorização no servidor e exportar apenas campos públicos aprovados. O [estado comercial](AFFILIATES.md) do Mercado Livre depende de resposta do suporte. Avançar nas demais fontes conforme autorização individual.

## Escopo aprovado inspirado no BuboFlow

A aprovação define o planejamento. A entrega de cada função requer validação separada.

- Fase 2 — fontes autorizadas, favoritos e watchlist. Preservar o monitoramento já suportado.
- Bloco M — antecipar o painel privado para os dois sócios. Manter acesso individual por rede privada, MFA ou passkeys, autorização no servidor, auditoria e isolamento da Landing. Nenhuma API administrativa pública. Studio reservado para S.
- Fase 3 — central de curadoria, cadastro de ofertas em lote, templates por loja e grupo, comandos administrativos autenticados no WhatsApp e Telegram e importação CSV de comissões. Restringir comandos aos administradores, confirmar ações críticas e registrar auditoria.
- Fases futuras — métricas agregadas de membros, conversões por grupo, aprendizado com vendas verificadas e otimização comercial. Distinguir clique, entrada confirmada e venda.

## Prioridades comerciais e pendências abertas

- [x] Separar candidatos comerciais, monitoramento limitado e elegibilidade na [curadoria Shopee](docs/SHOPEE_API_LAB.md#correção-focada-da-admissão). Preparar projeção privada e consultas paginadas locais.
- [x] Implementar os três níveis de procedência na curadoria Shopee e separar o orçamento da rodada do total do Radar. Consultar [política e registro documental](docs/SHOPEE_API_LAB.md#política-de-procedência).
- [ ] Validar documentos reais, preço por opção, disponibilidade e histórico. Nenhuma autorização de envio decorre da revisão.

- [x] Investigar os [atributos dos CSVs Shopee](docs/SHOPEE_ATTRIBUTES.md) e implementar a [simulação Global offline](docs/GLOBAL_OFFLINE.md) com a consolidação da K.10.11.3.
- [ ] Validar mapeamentos por categoria com os sócios. A configuração do laboratório Telegram continua pendente de diagnóstico conclusivo.
- [ ] K.10.9 mantém os casos semânticos registrados abaixo. K.10.10 permanece com escopo pendente de definição.
- [ ] Validar a classificação nas 36 categorias e prioridades já definidas para o Global. Planejar marcas e modelos, regras de qualidade e ranking de demanda com evidências verificáveis. Consultar [visão](PRODUCT_VISION.md) e [experimentos](IDEAS.md).
- [ ] Separar coleta, inteligência e publicação conforme a [arquitetura proposta](ARCHITECTURE.md). Validar processamento progressivo. Corte de 500 e cache persistente de feeds pertencem ao legado e só condicionam eventual operação autorizada desses feeds.
- [ ] Evoluir a fundação web entregue em M.1 com entregas verticais. Preservar Admin e Studio privados para os dois sócios, rede privada, autenticação forte, autorização no servidor, auditoria e isolamento da Landing. Manter a sequência N a S, inclusive distribuição em N e evolução do Studio em S. Aplicam-se [segurança](SECURITY.md) e [modelo de ameaças](THREAT_MODEL.md).

## M — Incrementos privados

[Benchmark e critérios de aceite de M.1](docs/BENCHMARK_REPOSITORIES.md). Entregar uma fatia funcional por vez, com dados reais autorizados, estados vazios honestos e testes de acesso. O Studio inicial anteriormente previsto fica adiado. Preservar a evolução futura em S.

| Ordem | Entrega verificável |
|---|---|
| M.1 | [Concluído localmente](admin/README.md). Administrador validou login, MFA, pesquisa, filtros, paginação, atualização e logout. Implantação em rede privada segue pendente. |
| M.2 | Em validação comercial. M.2.1 prioriza a API Shopee, consulta de campanhas e lojas, filtros de relevância, preço por variante, fichas e equivalentes. CSV complementar. Mercado Livre segue condicional. |
| M.2.2 | Implementação local API-only, em validação comercial. Acervo separado, diagnóstico GraphQL e contrato de preço com cupom. [Investigação de campanhas](docs/SHOPEE_API_LAB.md#m222). |
| M.2.2.1 | Implementado localmente. Catálogo privado v3 exclusivo da API, popularidade e rotação pelas 36 classes, filtros, classificação e auditoria de duplicações. Em validação comercial. [Resultados e erros 10000](docs/SHOPEE_API_LAB.md#m2221). |
| M.2.3.2 | Descoberta adaptativa Shopee com orçamento horário compartilhado, rotação, paginação progressiva, espaçamento de consultas repetidas e telemetria. Na rodada de 16/12/2026, 26 tentativas em 390 s trouxeram 41 anúncios novos, 37 sem veto e 4 rejeitados. A detecção de páginas repetidas não consecutivas foi ampliada e testada offline após a rodada. [Operação](admin/README.md#descoberta-por-marketplace). |
| M.2.3.1 | [Saúde da API](admin/README.md#descoberta-por-marketplace), cobertura real das buscas automáticas, evolução do catálogo e Populares em todas as rotas de produtos. Validação comercial contínua. |
| M.2.3 | Descoberta por popularidade implementada localmente. Rotação persistente pelas 36 classes, isolamento de falhas e preços observados por anúncio. [Validação comercial e limites](docs/SHOPEE_API_LAB.md#m23). |
| M.2.4.1 | [Auditoria e autenticação privada Mercado Livre](docs/MERCADO_LIVRE.md) implementadas e testadas offline. Nenhuma autorização real. |
| M.2.4.2 | Suspenso. O suporte negou o uso proposto dos endpoints de consulta para marketing de afiliados no chamado 503233232. Preservar M.2.4.1. Somente retomar grant e consultas para essa finalidade após autorização explícita; novo atendimento não confirmou a restrição anterior e informou avaliação em até dois dias úteis; autorização ainda pendente. |
| M.2.4.3 | Descoberta adaptativa ML somente nas modalidades permitidas, com orçamento próprio. |
| M.2.4.4 | Catálogo central, procedência, variantes e diagnóstico no KW Admin. |
| M.2.4.5 | Integrar sinais autorizados do Mercado Livre à comparação M.3.4 e ao ranking comum M.3.6 após M.2.4.4. Validar sem criar outro ranking. |
| M.2.4.6 | Validação comercial e operacional, incluindo direitos de divulgação e atribuição. |
| M.3 | Curadoria automática, evidências, motivos e revisão complementar registrada. Separar revisão de permissão para enviar. |
| M.3.1 | [Auditoria documental concluída, matriz de 63 capacidades e plano de validação](docs/M3_INTELIGENCIA_COMERCIAL.md). Sem alteração operacional. |
| M.3.2 | Demanda, histórico e cobertura testados offline. [Primeira medição real](docs/M3_INTELIGENCIA_COMERCIAL.md#validação-real-de-cobertura) em Melhor desempenho. Outras modalidades e séries de vendas seguem pendentes. |
| M.3.3 | Qualidade, identidade e relevância tecnológica. Usar lacunas de M.3.2 para priorizar condição, vendedor, procedência e vínculo de variante. |
| M.3.4 | Preços e custo-benefício. Depende da identidade e da opção de M.3.3. Unificar leitura histórica autorizada, comparação e denominadores por família. |
| M.3.5 | Groq opcional, somente após medir ambiguidades de M.3.3, aprovar privacidade e orçamento e demonstrar ganho sobre regras. Reusar regressões K.10.9. |
| M.3.6 | Potencial de compra e ranking global por público. Comparar hipóteses em simulação após M.3.2–4. Independente de IA. |
| M.3.7 | Central privada sobre M.4.0 e decisões M.3.6. Complementar evidências, registrar revisão individual, motivos e prévia. Sem contornar admissão. |
| M.3.8 | Calibração comercial com Kayan e Wallace. Reservar amostra antes de ajustar, avaliar em conjunto separado e registrar regressões. Resultados financeiros após atribuição em Q. |
| M.4.0 | [Entrada manual privada](admin/README.md#radar-de-ofertas) antecipada do M.7. Fichas versionadas no catálogo central, procedência declarada e revisão obrigatória. Sem coleta ou envio. |
| M.4.1 | [Radar](docs/M3_INTELIGENCIA_COMERCIAL.md#m41-evolução-proposta-do-radar). Importação automática de links, mensagens autorizadas e lotes. Reconhecer destinos e deduplicar entradas. Diagnóstico por campo e correção assistida. M.4.1.1–2 validados localmente no cenário inicial; M.4.1.3 lote com separador explícito e seleção validado localmente (20 testes). M.4.1.4.1 origem manual na importação e arquivamento individual com histórico, pendente de validação local. |
| M.4 | Evoluir a entrada do Radar com pesquisa, alvos, histórico, última checagem e orçamento por rodada. Manter candidatos fora do corte operacional. |
| M.5 | Comunidades WhatsApp prioritárias. Vincular grupos autorizados, configurar regras e pausas, pré-visualizar por destino. |
| M.6 | Esteira por destino sobre a fila atual. Travas globais e locais, reservas, validade, revalidação, confirmação e tratamento de UNKNOWN. |
| M.7 | Reusar importação M.4.1 e contrato de cupons. Descobrir campanhas e cupons por fontes autorizadas, interpretar regulamentos, validar elegibilidade e cumulatividade e entregar condições a M.3.4 e à prévia. Cadastro privado complementar. |
| M.8 | Indicadores básicos de descoberta, bloqueios, tentativas e envios confirmados. Manter análise avançada em Q. |

M.3.2–8 podem avançar com Shopee e Radar, respeitando a autorização específica de cada etapa. As fontes do Mercado Livre continuam condicionadas ao chamado 503233232 e à sequência M.2.4.2–6. O banco de melhorias A–E está na matriz M.3.1. As referências anteriores ao corte de 500 e a feeds descrevem o caminho legado, fora da descoberta Shopee API-only. Não reativar importações como dependência do Radar.

M.1 inclui provisionamento interativo com senha de 10 a 128 caracteres, MFA obrigatório, novas tentativas, prevenção de sobrescrita e regressões de leitura oculta no Windows.

N e O ampliam a distribuição e os controles operacionais. Sem SaaS ou desenvolvimento paralelo de todas as telas.

## K.9 — Laboratório comercial Shopee e Telegram

- K.9.1 • Diagnóstico local. Coleta e dry-run percorrem fontes configuradas. O ciclo normal também abre a fila principal e pode iniciar WhatsApp. Nenhum dos três oferece prévia vinculada à confirmação de um destino privado. Reutilizar o coletor CSV, filtros, rankings, formatador HTML, fila e canal Telegram em comando isolado. O coletor registra a leitura local e não atesta atualização na origem nem comissão.
- K.9.2 • Prévia isolada de até dez itens do CSV, com estratégias, filtros de categoria, ranking local e HTML do Telegram.
- K.9.3 • Banco e lock exclusivos do laboratório. Confirmação manual da conversa e do lote, consentimento adicional sem rastreamento, revalidação local e bloqueio de UNKNOWN.
- K.9.4 • Diagnóstico local com descartes por etapa, ranking, confiança, evidência histórica anterior, rastreamento, tempos e resultado das tentativas.
- K.9.5 • 21 testes do laboratório com mocks e SQLite isolado. Validação local de 447 testes Python e 16 JavaScript. Coleta real, entrega privada e atribuição comercial permanecem pendentes com o proprietário.
- K.9.6 • Diagnóstico sanitizado da Shopee por categoria e código HTTP, com orientações no README. Falhas simuladas e proteções de rede verificadas localmente. A causa da falha real ainda depende da próxima execução do proprietário.
- K.9.7 • O proprietário confirmou a coleta real da Shopee, seleção e entrega no privado. O laboratório agora verifica o destino e as permissões antes de publicar em grupos, supergrupos e canais explicitamente configurados. Testes coletivos simulados. Envio coletivo real e atribuição de comissão continuam pendentes.
- K.9.8 • Cabeçalho de formulário explícito nas consultas Telegram e no envio de texto. Diagnóstico por método e permissão, sem dados brutos. Canal administrador com texto e foto validado em simulação. O proprietário confirmou sendMessage direto. A causa da suspensão anterior e a entrega pelo laboratório no canal ainda precisam de confirmação real.
### K.10.2 — Diagnóstico e enriquecimento Shopee

Diagnóstico agregado e evidências locais implementados com fixtures. Confirmar o formato real de global_item_attributes e a disponibilidade de contagens e variantes antes de ampliar mapeamentos ou usar esses sinais na seleção.
### K.10.3 — Famílias comerciais

Classificação local e distribuição no diagnóstico implementadas. Cobertura inicial de áudio pessoal, vestíveis, armazenamento, periféricos, games, iluminação, organização, decoração, cozinha, eletrodomésticos, ferramentas e pets. Medir cobertura e erros em amostra revisada antes de considerar grupos para diversidade. Ranking e política de publicação permanecem independentes.
### K.10.3.1 — Interpretação do feed

Na primeira amostra real de 500 linhas relatada pelo proprietário, 445 listas de objetos não geraram atributos reconhecidos, 420 títulos ficaram sem família e só 20 das 499 descrições preenchidas passaram no teste antigo. O diagnóstico ampliado mede esses casos. Aguardar caminhos, tipos, rótulos e distribuição reais antes de mapear estruturas proprietárias ou rever a taxonomia. Vendas e reputação seguem sem confirmação. K.10.4 permanece pendente.
### K.10.4
Estimativa documental independente implementada. Calibrar utilidade por público e verificar o esquema interno do feed antes de usar novos atributos.
### K.10.5
Confiança revisada para repetição válida e diagnósticos históricos na prévia. Confirmação independente atual continua pendente.
### K.10.6
Política de admissão experimental e comparação sem publicação implementadas. Calibração, validação humana e interpretação dos atributos opacos permanecem pendentes. Nenhuma ativação automática.
### K.10.7
Descoberta Shopee em dois funis implementada. Medir a cobertura por perfil no feed real após o ajuste de leitura.
### K.10.8
Diversidade comercial em lote e diagnóstico da prévia implementados. Validar manualmente as preferências de repetição, a cobertura dos temas e a precisão das pistas de modelo antes de alterar padrões operacionais.
### K.10.8.1
Separados leitura, corte documental e publicação. Corrigidos diagnósticos temáticos, reconhecimento de hífens e apresentação de avaliações. Confirmar a cobertura após novo teste do proprietário.
### K.10.11
Cobertura diagnóstica de múltiplos arquivos locais Shopee e amostragem para revisão humana implementadas. A validação com arquivos reais e a integração multifeed avançaram em K.10.11.2 e K.10.11.3. Calibração por nicho continua pendente.
### K.10.11.1 — Diagnóstico de feeds grandes

Leitura local em fluxo, limites próprios e resultados parciais implementados. O arquivo informado de 198.213.822 bytes excedia o teto de entrada de 64 MiB antes do parser. Validar os dois arquivos reais com o proprietário.

### Casos de regressão reservados para K.10.9

| Título ou referência observada | Erro reportado | Comportamento a verificar futuramente |
| --- | --- | --- |
| Mouse feet | Mouse | Distinguir os pés deslizantes do periférico |
| Forma de silicone para air fryer | Air fryer | Distinguir o acessório da fritadeira |
| Copo de reposição | Liquidificador | Reconhecer peça de reposição |
| Brinquedo Fidget | Teclado | Distinguir brinquedo de periférico e abster-se quando ambíguo |

Os quatro casos são pendências semânticas. A validação de leitura de arquivos não corrige essas classificações.
### K.10.11.2.1 — Configuração Shopee
O coletor anterior lê uma URL inteira em memória e compartilha um único marcador de versão. A lista opcional SHOPEE_FEEDS define catálogos, partes, prioridade e frequência. As URLs dependem de autorização e renovação pelo operador.
### K.10.11.2.2 — Atualização
Transporte HTTPS protegido por parte, arquivos temporários, validadores condicionais e idade conservadora. Falhas mantêm o último snapshot válido em quarentena.
### K.10.11.2.3 — Consolidação
Operação e laboratório compartilham a seleção multifeed. Divergências suspendem o anúncio antes do corte. A origem de cada parte acompanha o candidato, sempre sob o marketplace Shopee.
### K.10.11.2.4 — Diagnóstico
`--shopee-sources` gera JSON UTF-8 sem persistência nem envio. A cobertura local já escrevia bytes UTF-8. Conversão pelo shell ou leitor do relatório anterior permanece hipótese.
### K.10.11.2.5 — Validação simulada
Benchmark de 110.000 linhas e testes de compatibilidade, cache, limites, sigilo e conflitos. Primeira coleta das duas URLs realizada pelo proprietário. Renovação, metadados HTTP e orçamento em operação contínua permanecem pendentes. Sem aprovação automática adicional.
### K.10.11.3 — Validação local da consolidação

Os dois CSVs autorizados apresentaram 476 IDs compartilhados e nenhuma divergência nos campos comuns. A comparação passou a distinguir cobertura, representação e conflito. O diagnóstico separa o corte pré-admissão da integridade operacional.

**Obrigatório antes da hospedagem definitiva** — persistir por parte o último arquivo válido e os validadores HTTP entre reinicializações. Prever permissões privadas, troca atômica, verificação de integridade, vínculo com a fonte, limites de disco, expiração, recuperação e testes de reinício. Hoje o KV guarda marcadores e o processo perde os arquivos e validadores ao encerrar.

Avaliar a perda de diversidade do corte em 500 com amostras estratificadas dentro e fora do corte por tema, família e fonte. A avaliação humana deve medir oportunidades úteis excluídas antes de decidir sobre uma etapa semântica. Sem alteração de limite, admissão ou integração externa.

### KW Autopilot — integração local inicial (V13)
- `python main.py --kw-plan` executa exclusivamente planejamento local, com lock do banco e checkpoint. Não coleta nem publica.
- Configurar `KW_RADAR_SOURCES` (IDs autorizados separados por vírgula) e `KW_ACCOUNT_MERCADOLIVRE`, `KW_ACCOUNT_SHOPEE`, `KW_ACCOUNT_AMAZON` no ambiente do processo. Usa apenas o backlog como catálogo provisório; resultados agregados no terminal.
- Pendentes: catálogo administrativo, ingestão real autorizada, persistência de decisões, interface e integração supervisionada de publicação.


### KW Autopilot V19 - descoberta Shopee isolada
- Diagnostico API separado do subtotal comercial e agendador headless sobre o catalogo administrativo; sem liberar publicacao. Ver [KW_AUTOPILOT_V19.md](docs/KW_AUTOPILOT_V19.md).
- Validacao em rede real pelo operador pendente; envio automatico depende de evidencias e piloto autorizado.

### KW Autopilot V20 — ponte de lotes Mercado Livre
- Extensão local Edge + CLI de preparação/importação no SQLite. Usa o gerador oficial e confirmação individual; sem cookies, interceptação ou automação desassistida.
- Registro de links existente somente quando anúncio observado no backlog permanece inequívoco e recente; sinais manuais ficam pendentes de catálogo. Nenhuma alteração de publicação.
- Testes offline de correspondência, duplicidade, conta, expiração e reimportação; validar UI no Edge do operador e fonte comercial autorizada do ML. Ver [KW_AUTOPILOT_V20.md](docs/KW_AUTOPILOT_V20.md).

### V22 parcial � normalizacao ML
- Adicionado kw_ml_urls.py: URLs diretas validadas pela identidade V20; remocao de tracking de terceiros e conversao explicitamente experimental, sem evidencia oficial.
- Validacao: 3 testes direcionados e 762 testes de regressao passaram. Ruff indisponivel no ambiente.
- Pendente: descoberta continua, transportes autorizados, resolvedor de redirecionamentos, integracao automatica catalogo/fila e CLI kw_ml_autopilot. V22 e automacao comercial NAO concluidas. Nenhum envio real ou commit.


### KW Autopilot V23 — integração Pega Oferta
- Implementada integração adaptada ao pipeline existente: sinais autorizados Telegram/RSS, resolução e dedupe, consulta independente ML, conversões Amazon/Shopee com regras KW e contrato do conversor autorizado ML.
- Novo painel Automação V23 e telemetria agregada; ativação opt-in. KaBuM suspensa no modo V23. Mantidos todos os módulos legados.
- Testes offline de captação até entrega simulada e regressão. Produção, build admin e atribuição de comissão pendentes. O provedor oficial ML e fonte independente de disponibilidade/condição Shopee não são fornecidos no Pega Oferta. [Instalação e contratos](docs/KW_AUTOPILOT_V23.md).

### KW Autopilot V23.1 — Mercado Livre
- Busca ML tratada como sinal, com reconsulta individual antes de entrar na admissão e no histórico; rotação e orçamento da verificação.
- Conector de catálogo comercial autorizado com autenticação e consulta de anúncio, independente do OAuth próprio do ML; nenhuma API de afiliados presumida. Conversor oficial continua separado e valida preço, vendedor, identidade e destino.
- Diagnóstico seguro do ML na automação e CLI. Permissão oficial de uso para afiliados, provedor comercial real e atribuição continuam pendentes; não ativar a API com base apenas na aprovação do app.

### KW Autopilot V23.2 — Pega-Oferta local
- Conector GET autenticado, somente loopback e caminho fixo, para aproveitar o catálogo automatizado já instalado pelo operador. Integração sem nova dependência, sem importação manual de produtos.
- Integração com Radar, curadoria e monitoramento V23; famílias de catálogo ML permanecem somente como sinais. Diagnóstico local sem publicação. Conversão e verificação comercial real do ML continuam condicionadas ao acesso autorizado.

### KW PROMOS V23.3 — distribuição consolidada
- Fonte atual V23.2 preservada; limpeza de artefatos, feeds históricos e sessões privadas do ZIP.
- Entrada operacional única `kw_production`: diagnóstico sem rede, prévia ML em memória, coleta de histórico sem envio com lock e publicação explícita pelo motor existente.
- Links de catálogo ML de todas as fontes autorizadas permanecem no Radar como pistas, nunca como anúncios aprovados. Prévia privada na aba Automação.
- Configuração de exemplo consolidada e instalador com manifesto, backup e testes. Contexto Docker agora inclui módulos auxiliares da aplicação.
- Testes offline não comprovam acesso ML, geração de links comerciais, entrega real ou atribuição. Pendentes homologação, build e testes administrativos em ambiente com dependências.

## V23.4 — piloto nativo Mercado Livre
- Adaptação independente dos módulos busca_ml.py e ml_link.py fornecidos pelo proprietário, sem Pega-Oferta, usando Edge/Playwright existente e perfil isolado.
- Busca em ofertas e termos configurados, extração de preços estruturados do cartão, classificação Global, descarte de conflitos e prévias. Dados do cartão não comprovam condição, vendedor, estoque ou desconto histórico.
- Conversão experimental no gerador oficial, apenas com autorização, um candidato por execução; compara resultados antes/depois e confere sintaxe/etiqueta quando link social. Não registra links como comprovados nem envia mensagens. Sessão/login fica no navegador, sem stealth, sem exportação de cookies.
- Pendente: teste real em ambiente autorizado, revalidação de anúncio/variante, atribuição comercial e integração da coleta validada com fila e painel. A operação normal continua com os bloqueios anteriores.
