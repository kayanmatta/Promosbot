# Roadmap do PromosBot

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
- O cadastro de afiliado do Mercado Livre foi aprovado. A aplicação PromosBot continua em revisão.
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
| L | Integrações comerciais e afiliados por permissão comprovada | Planejado |
| M | Fundação web privada, autenticação, comunidades, grupos e integração com a Landing | Planejado |
| N | Distribuição inteligente, estratégias e agendamentos | Planejado |
| O | Central de operações, filas, aprovação manual e controles administrativos | Planejado |
| P | Evolução da Landing, convites, campanhas e aquisição de membros | Planejado |
| Q | Analytics, vendas, custos e comissões | Planejado |
| R | Implantação segura, auditoria e operação experimental | Planejado |
| S | Studio MVP para carrosséis e conteúdo social | Planejado |

A partir de M, entregar cada funcionalidade com banco, API, interface, segurança e testes no mesmo incremento. Como primeira entrega, propõe-se editar uma comunidade, autorizar a ação no servidor e publicar apenas os campos aprovados. O [estado comercial](AFFILIATES.md) do Mercado Livre depende de resposta do suporte. Avançar nas demais fontes conforme autorização individual.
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
Cobertura diagnóstica de múltiplos arquivos locais Shopee e amostragem para revisão humana implementadas. Permanecem pendentes validação com arquivos autorizados reais, calibração por nicho e eventual integração operacional de múltiplos feeds. A coleta normal mantém uma URL Shopee.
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
