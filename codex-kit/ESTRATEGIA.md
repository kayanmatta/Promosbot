# Estrategia Codex — KW Promos (ChatGPT Plus)

## Papeis
- Voce: decide produto e aprova plano/postagem.
- Principal (Sol low/medium): maestro. Quebra, delega, integra, revisa.
  Nao varre repo, nao le log gigante, nao implementa o mecanico.
- Filhos (Luna leaf high, max 3): investigam e executam escopo fechado.
- Terra peer / Astra deep: excecao, nao rotina.

## Rotina por tipo de tarefa
- Bug: Luna investiga causa (evidencia arquivo:linha) -> Sol decide a
  correcao -> Luna implementa escopo fechado -> Luna nova revisa o diff.
- Feature: Sol planeja (plan mode medium) -> voce aprova -> Luna(s)
  implementam partes disjuntas -> revisao fresca -> teste.
- Varredura/pesquisa: 2-3 Luna em paralelo, perguntas que nao se
  sobrepoem, cada um devolve mapa de evidencia.
- Mecanico repetivel: vira script, sai do agente para sempre.

## Economia de franquia
- Fast desligado. Reasoning low na rotina; medium no plano; high/max so
  com justificativa.
- Sessao por frente de trabalho; terminou, fecha. Briefing curto em vez
  de arrastar historico.
- AGENTS.md enxuto no repo; skills sob demanda; poucos MCPs ligados.
- Log filtrado, arquivo apontado (nao colado), saida de ferramenta
  limitada na config.
- Olhar a status line (5h/semanal) antes de disparar fan-out.

## Instalacao (uma vez)
1. `config.toml`, `quick.config.toml`, `deep.config.toml` -> `~/.codex/`
2. `AGENTS.md` -> raiz do `promos`
3. `skills/orquestrar/` -> pasta de skills do Codex do projeto/usuario
4. Conferir no rodape: fast-mode DESLIGADO.
