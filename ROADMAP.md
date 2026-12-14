# Roadmap do PromosBot

Referência antes da documentação: commit `b2b4ffa`, com 151 de 151 testes aprovados no Windows.
Marque uma tarefa como concluída após validar o resultado.

## Fase 0 — Preparação

- [x] 0.1 — Registrar a baseline inicial de testes.
- [x] 0.2 — Inicializar o Git local e proteger arquivos sensíveis.
- [x] 0.3 — Corrigir a comunicação UTF-8 do worker simulado.
- [x] 0.4 — Documentar a [arquitetura](ARCHITECTURE.md), o roadmap e as [instruções de desenvolvimento](AGENTS.md).
- [x] 0.5 — Documentar os [mecanismos de afiliação e critérios de validação](AFFILIATES.md) e verificar os testes locais.
- [ ] Validação externa — Confirmar a atribuição de comissões por programa e mecanismo com evidência dos relatórios oficiais.

### Situação e pendências na tarefa 0.5

- Ruff indisponível no ambiente da baseline. A verificação de lint continua pendente.
- A suíte ainda não foi validada no Linux.
- O cadastro de afiliado do Mercado Livre foi aprovado. A aplicação PromosBot continua em revisão.
- A situação cadastral dos demais programas não foi confirmada.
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
- Pendências operacionais — validar Linux, Ruff, provedores e ACLs no ambiente de implantação. Agendar e ensaiar recuperação em ambiente controlado, proteger sessões separadamente e monitorar indisponibilidade do processo externamente. Sem garantia de entrega única.

## Fase 2 — Inteligência de promoções

- [ ] Usar categorias reais dos produtos.
- [ ] Controlar a paginação por fonte.
- [ ] Automatizar a descoberta de ofertas.
- [ ] Identificar produtos equivalentes entre anúncios e lojas.
- [ ] Consolidar o histórico de preços por produto.
- [ ] Calcular os menores preços históricos.
- [ ] Ampliar a detecção de descontos enganosos.
- [ ] Avaliar ofertas sem preço original.
- [ ] Equilibrar o ranking considerando a confiança nos dados.
- [ ] Calcular o preço efetivo com cupons aplicáveis.
- [ ] Comparar preços entre lojas.
- [ ] Revalidar a oferta antes da publicação.

## Fase 3 — Publicação e monetização

- [ ] Automatizar a validação de links de afiliados com base nos critérios da tarefa 0.5.
- [ ] Separar a coleta da publicação.
- [ ] Definir horários e limites por destino.
- [ ] Configurar prioridades e filtros por grupo.
- [ ] Criar templates profissionais por canal.
- [ ] Medir cliques, conversões e comissões quando os programas disponibilizarem esses dados.
- [ ] Gerenciar ofertas expiradas.

## Fase 4 — Escalabilidade

- [ ] Otimizar o SQLite a partir de medições.
- [ ] Agrupar consultas e escritas em lote.
- [ ] Atualizar a fila de forma incremental.
- [ ] Tornar as migrações atômicas e revisar índices.
- [ ] Introduzir concorrência controlada.
- [ ] Ampliar histórico e análise das métricas além dos 96 ciclos locais.
- [ ] Configurar healthcheck, Docker Compose e reinicialização automática.
- [ ] Criar um dashboard administrativo.
- [ ] Avaliar IA opcional.
- [ ] Executar benchmarks de coleta, processamento e persistência.
