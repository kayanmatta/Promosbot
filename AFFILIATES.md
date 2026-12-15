# Afiliados do PromosBot

## Resultado da análise local (tarefa 0.5)

**Atribuição de comissões pendente.** Situação informada pelo responsável, sem consulta externa nesta revisão.

- Amazon — geração oficial de links confirmada pelo usuário, com o parâmetro de rastreamento correto. Aprovação definitiva, acesso à API e atribuição das comissões ainda pendentes.
- Mercado Livre — cadastro de afiliado aprovado segundo o usuário. A aplicação PromosBot segue em revisão. Segundo os responsáveis, o suporte humano encaminhou o caso a outra equipe. Aguardamos e-mail sobre a aprovação e as APIs autorizadas para afiliados. No Bloco L, registrar separadamente permissões de busca, conteúdo, geração de links e relatórios. O acesso à API convencional não comprova autorização para essas finalidades.
- Shopee — situação comercial ainda sem validação.

A presença de parâmetros não comprova comissão. O desenvolvimento local continua independente da aprovação de uma plataforma específica.

## Como o bot escolhe o link

Em `affiliate.py`, `AffiliateLinkBuilder.build()` usa a primeira opção disponível, nesta ordem.

1. Aceita o campo dedicado da Awin ou o link curto da Shopee após validar os destinos.
2. Aplica o template da fonte, substituindo `{url}` pela URL completa do produto codificada para uso em uma URL.
3. Para Amazon ou Mercado Livre, usa a regra local da loja. `_add_query()` substitui os parâmetros que está definindo e preserva os demais.
4. Sem essas opções, devolve a URL original com `tracked=False`.

Nas três primeiras opções, `tracked=True` expressa uma suposição do código. A validação local exige HTTPS sem credenciais, porta padrão e domínio permitido por fonte em `destinations.py`. Para lojas personalizadas sem lista própria, a página passa por validação sintática e o link afiliado deve ser da Awin. A configuração do feed é uma relação de confiança. Verifique o anunciante antes de ativá-lo. O construtor não verifica redirecionamentos, titularidade do identificador, elegibilidade da oferta ou registro da conversão. `REQUIRE_AFFILIATE` controla o descarte de links sem essa marcação e `DISCLOSURE_TEXT` define o aviso usado nas ofertas marcadas. Nenhum dos dois comprova comissão.

## Plataformas e configuração

| Plataforma | Origem e mecanismo | Variáveis de configuração |
| --- | --- | --- |
| Awin, incluindo KaBuM e outros anunciantes configurados | Feed de afiliados CSV ou XML. `collectors._awin_product()` usa `aw_deep_link` para afiliação. `merchant_deep_link` sozinho fornece apenas a página da loja. O sufixo do nome da variável identifica a fonte. | `AWIN_FEED_<LOJA>`, por exemplo `AWIN_FEED_KABUM`. Atualização opcional por `AWIN_REFRESH_MINUTES`. |
| Shopee | Feed CSV do painel de afiliados. `collectors._shopee_product()` usa `product_short_link` como link de afiliado e `product_link` como página do produto. Sem o link curto, pode aplicar o template. | `SHOPEE_FEED_URL`, `AFFILIATE_TEMPLATE_SHOPEE` |
| KaBuM | Além da Awin, há um coletor interno não oficial. Ele fornece a página do produto. O template pode construir um link quando falta o link de afiliado. | `KABUM_UNOFFICIAL_API` para a coleta alternativa, `AFFILIATE_TEMPLATE_KABUM` para o template |
| Amazon | Construção local do parâmetro `tag` ou uso prioritário do template. Não foi identificada integração com API oficial de geração de links. | `AMAZON_TAG` ou `AFFILIATE_TEMPLATE_AMAZON` |
| Mercado Livre | Construção local de `matt_tool` e, opcionalmente, `matt_word`, ou uso prioritário do template. A etiqueta sozinha não ativa a regra. | `MERCADOLIVRE_MATT_TOOL`, `MERCADOLIVRE_MATT_WORD`, `AFFILIATE_TEMPLATE_MERCADOLIVRE` |

### Limites das integrações

- O `README.md` descreve a Awin como via oficial para KaBuM e a Shopee como fonte de feed do painel. O bot consome links fornecidos. A procedência dos feeds reais e a vinculação à conta continuam pendentes. O próprio README registra testes da Awin com exemplos.
- A API de busca do Mercado Livre e a autenticação OAuth servem à coleta. As opções de autenticação são `ML_ACCESS_TOKEN` ou `ML_CLIENT_ID`, `ML_CLIENT_SECRET` e `ML_REFRESH_TOKEN`. A aprovação da aplicação e o acesso à busca são questões distintas da atribuição de vendas.
- `GenericJsonCollector.collect()` importa URLs de produtos via `AMAZON_GENERIC_API_URL`, `SHOPEE_GENERIC_API_URL` ou `MERCADOLIVRE_GENERIC_API_URL`. Esse caminho não preenche o campo de afiliação.
- Em `config.py`, `Settings.from_env()` aceita templates só para as quatro lojas da tabela. `Settings.validate()` exige HTTPS nos feeds Awin e Shopee. `validate_templates()` exige o marcador `{url}`. Um template pode satisfazer essa condição sem identificar afiliado algum.

## Evidências locais

| Testes em `tests/` | O que verificam |
| --- | --- |
| `test_awin.py`, `test_shopee_and_ranking.py` | Extração dos campos de afiliado de feeds simulados. |
| `test_models_formatter_affiliate.py` | Inclusão de `tag` e `matt_tool`, preservação de parâmetro existente, codificação do destino, template inválido e ausência de configuração. |
| `test_collectors_config.py`, `test_disclosure_and_config.py`, `test_cycle.py` | Validação de configuração, reconhecimento do link Awin sem template, aviso e tratamento de ofertas sem rastreamento. |

Passaram 81 testes nos seis módulos e 151 na suíte completa, incluindo esses 81. Não foi identificada cobertura específica para a combinação de template e link do feed em conflito, nem para a atribuição externa de vendas.

## Validação externa pendente por programa

1. Confirmar cadastro, aprovação do anunciante, canais permitidos e elegibilidade da oferta. Acompanhar separadamente a revisão do PromosBot.
2. Verificar nas instruções vigentes e no gerador oficial quais formatos são aceitos. Para Mercado Livre, confirmar explicitamente se o programa aceita a montagem local com `matt_tool`. Para Amazon, conferir a tag e a loja. Para Awin e Shopee, confirmar que o feed pertence à conta e ao anunciante corretos.
3. Comparar o link produzido com uma referência oficial para o mesmo produto. Conferir redirecionamentos, destino e identificador de atribuição com ferramentas autorizadas pelo programa.
4. Quando disponível, verificar o clique no relatório da conta. Usar uma conversão de teste autorizada ou acompanhar uma venda elegível legítima. Respeitar as regras do programa e os prazos de processamento.
5. Conciliar a conversão com a comissão aprovada no relatório oficial. Registrar por programa, loja e mecanismo a data, o estado e a referência anonimizada da evidência. Não armazenar links privados, identificadores pessoais ou credenciais.

Até a conciliação, manter cada mecanismo como **atribuição não validada**, mesmo que o produto abra corretamente ou o painel registre cliques.

## Condições e conferência antes do envio

A revisão local verifica o domínio e a sintaxe do link final após a montagem, respeitando a exigência de link rastreado. O aviso continua restrito a links marcados como rastreados. Encurtadores não são expandidos. Os programas ainda precisam confirmar destino, elegibilidade e comissão em ambiente autorizado.

| Fonte | Evidência aproveitada e limites |
| --- | --- |
| Mercado Livre | Preço, preço original e quantidade disponível quando fornecidos na busca. Sem consulta individual por ID ou confirmação de cupom. |
| Awin | Preço, referência e sinal de estoque do feed quando informados. O cache não confirma mudanças posteriores. |
| Shopee | Preço e preço de venda do feed. Sem confirmação de estoque, frete ou elegibilidade pessoal. |
| KaBuM | Preço com desconto e disponibilidade explícita quando presentes. O selo é texto da fonte. Não comprova PIX ou cupom. O adaptador não oficial permanece opcional. |
| Amazon e JSON próprio | Não há consulta comercial oficial da Amazon no projeto. Uma integração própria autorizada pode fornecer os contratos opcionais descritos no README. A evidência depende da fonte. |
## Apresentação pública

A KW Promos explica a possível comissão sem custo adicional e encaminha a compra à loja responsável. A apresentação institucional pode apoiar a análise dos marketplaces. Não comprova aprovação, autorização de API ou atribuição. Revisar o contato e a transparência antes de divulgar.
## K.9 — Evidência no teste privado

O laboratório valida a página e o destino final configurado pelas regras locais da Shopee. O link curto reconhecido do feed ou o template aprovado pela política local permite identificar rastreamento potencial. Nenhum redirect é resolvido para comprovar a atribuição. Confirmar a comissão exclusivamente pelos relatórios do programa. Não há acesso à Open API. [Procedimento e limitações](README.md#laboratório-privado-shopee-e-telegram).
