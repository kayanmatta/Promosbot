# Fontes de cupons do Mercado Livre

## Grupos de WhatsApp — fonte escolhida

O operador definiu a captura de mensagens de grupos explicitamente selecionados no admin, com parser inspirado nas validações do `pega-oferta`. O cadastro manual utiliza o mesmo parser. A ação Capturar abre uma janela de leitura de 45 segundos, usando a sessão Baileys existente de forma exclusiva. A lista do painel identifica os grupos por nome e token opaco, sem exibir JIDs. A prova de captura real depende de um grupo autorizado e de uma mensagem recebida durante a leitura. As fontes abaixo foram descartadas para este captador.

## WhatsApp — pausado

- Baileys 6.7.24, canal oficial Afiliados e Criadores Mercado Livre.
- `newsletterFollow` retornou 400 (`Failed to newsletter follow, unexpected response structure.`). O estado da inscrição ficou inconclusivo.
- `newsletterFetchMessages`, inclusive com cinco mensagens e sem paginação, retornou 408 (`Timed Out`). Nenhuma mensagem foi recuperada.
- A fonte permanece pausada por limitação observada da API de newsletters desta versão. Não executar novas tentativas automáticas.
- A [issue #2555 do Baileys](https://github.com/WhiskeySockets/Baileys/issues/2555) relata falha semelhante no histórico de newsletters. Não foi localizada uma versão ou fork com correção comprovada. A interface oficial do WhatsApp é uma alternativa de inspeção, pendente de aprovação.

## Telegram — em investigação

A pesquisa localizou um convite para o canal Afiliados e Criadores Mercado Livre Brasil, mas nenhum username público confirmado para leitura via `t.me/s/<username>`. Uma cópia de terceiros apresenta códigos históricos, sem comprovar acesso direto ao canal oficial. A leitura autenticada pelo Telegram Desktop ou por um cliente da API do Telegram permanece como alternativa a aprovar.

## Página `/cupons` — descartada

A primeira navegação foi interrompida pelo `guard` de `kw_ml_native.py` com `verificacao_de_seguranca_rota`. Após a verificação manual, a página abriu com HTTP 200 e passou pelo guard.

Os cartões `div.coupon-card` exibem descontos, compra mínima, teto e, em alguns casos, validade textual. Na inspeção, não foi encontrado código explícito nem link nos cartões. A fonte foi descartada por decisão do operador, pois apresenta benefícios da conta sem código compartilhável.
