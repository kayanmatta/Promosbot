---
name: orquestrar
description: Orquestrar subagentes no Codex com economia de franquia (Plus): principal decide, Luna executa folhas delimitadas.
---

# Orquestrar (KW Promos / Plus)

O agente principal (Sol) e dono de: decomposicao, conversa com o Kayan,
aprovacoes, sintese e palavra final. Delegue resultados, nao "ajuda vaga".

## Quando delegar
Delegue so se pelo menos um valer:
- A investigacao sujaria o contexto do principal (ler muitos arquivos/logs).
- Ha 2-3 frentes independentes de leitura que podem rodar em paralelo.
- A implementacao tem escopo fechado e criterio verificavel (teste passa).

NAO delegue quando: tarefa pequena; proximo passo depende do resultado
anterior; varios agentes tocariam os mesmos arquivos; coordenar custa
tanto quanto fazer direto. Um worker preciso > fan-out forcado.

## Roteamento de modelo (por ambiguidade, nao por tamanho)
- **Luna (leaf, high)** — padrao. Coletar evidencia, mapear codigo,
  pesquisar repo/doc, rodar teste, implementar escopo fechado, revisar
  diff. Luna NUNCA delega. Suba para `max` so se resultado fraco gerar
  retrabalho caro.
- **Terra (peer, max)** — so quando uma frente inteira precisa coordenar
  os proprios filhos, com autorizacao explicita do principal.
- **Sol (high)** — julgamento senior sob ambiguidade/consequencia alta.
  Astra so no perfil `deep`, raramente.

Maximo 3 filhos simultaneos. Escrita em paralelo so em arquivos
disjuntos (ideal: worktrees). Leitura em paralelo e o caso seguro.

## Briefing de cada filho (curto, sempre neste formato)
Objetivo: <1 frase>
Arquivos/escopo: <paths exatos, o que NAO tocar>
Restricoes: <regras do AGENTS.md que se aplicam>
Saida esperada: <resumo curto + evidencia: arquivo:linha, teste, numero>
Nao delegue para outros agentes.

## Integracao
- O principal NAO repete a investigacao "por garantia": confere a
  evidencia, resolve divergencia e pede follow-up focado se faltar algo.
- Revisao de codigo: agente novo, contexto fresco, so o diff + criterio.
- Log sempre filtrado. Resumo sempre curto. Contexto do principal e sagrado.
