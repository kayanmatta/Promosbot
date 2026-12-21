# Mercado Livre · M.2.4.1

Auditoria estática e testes simulados. Aplicativo liberado segundo o administrador. **Nenhum endpoint validado nesta aplicação.** A documentação de [criação de aplicações](https://developers.mercadolivre.com.br/crie-uma-aplicacao-no-mercado-livre) orienta o uso para gestão dos dados próprios de vendedores e informa indisponibilidade das APIs de compras e afiliados. Confirmar por escrito a finalidade permitida antes de coletar dados de terceiros, armazenar histórico ou redistribuir conteúdo. Resposta HTTP 200 não concede direitos de uso.

## Inventário

- `config.Settings`, `main.py`, `mercadolivre_auth.MercadoLivreAuth` e `storage.SeenStore` já oferecem token estático ou renovação no KV do motor, com margem de cinco minutos. A simulação não renova. O motor exige refresh inicial junto do par cliente/segredo. Não inserir nele a concessão do painel.
- `MercadoLivreCollector` usa uma página MLB por termo com condição new, limite, orçamento de coleta, tratamento parcial e uma renovação após 401 quando permitida. `_product_from_item` lê identificador, URL, imagem, preço, referência, categoria e ID. Zero disponível é veto. `parse_sold` descarta faixas. Validar granularidade antes de promover quantidade positiva a estoque confirmado. Faltam variantes, reputação e verificação de contexto comercial.
- `admin.discovery.Discovery.fetch` tem busca manual por token estático, até 20 resultados e uma requisição por execução. A reserva local de 20/h desse caminho não representa cota oficial. `ml_row` marca revisão. `Catalog.save` registra revisões, mas o tratamento de novas observações com revisão idêntica é específico da Shopee. `admin.api_health` e `adaptive` ainda têm filtros, chaves e limites específicos da Shopee. Ver [plano multicanal](../ARCHITECTURE.md#m24--mercado-livre).
- `affiliate.py` e `destinations.py` montam e restringem destinos. Templates e parâmetros matt não comprovam atribuição. Testes anteriores em `tests/test_mercadolivre_auth.py`, `test_collectors_config.py`, `test_pagination.py`, `test_isolation.py`, `test_models_formatter_affiliate.py` e `admin/test_discovery.py`. Novos testes em `admin/test_ml_oauth.py`.

## Matriz oficial

Todos os recursos documentados dependem do grant e das [permissões funcionais](https://developers.mercadolivre.com.br/pt_br/permissoes-funcionais) pertinentes. A ausência de validação local é diferente de indisponibilidade declarada.

| Recurso | Limite de interpretação e acesso |
|---|---|
| [OAuth](https://developers.mercadolivre.com.br/pt_br/registre-o-seu-aplicativo/autenticacao-e-autorizacao) e [escopos](https://developers.mercadolivre.com.br/pt_br/autenticacao-e-autorizacao/desenvolvimento-in-house) | Authorization Code, redirect exato, state e PKCE quando habilitado. Painel exige S256. Renovar somente com offline_access e refresh rotativo. Aceitação de loopback pendente. |
| [Busca de anúncios](https://developers.mercadolivre.com.br/itens-e-buscas) | Listagem por site documentada. Inventário de vendedor exige contexto autorizado. Verificar separadamente busca livre e filtro de categoria. Não prometer pesquisa geral. Estoque público é referencial. |
| [Catálogo](https://developers.mercadolivre.com.br/buscador-de-produtos) e [variação de preço](https://developers.mercadolivre.com.br/pt_br/produto-consulta-de-usuarios/preco-variacao) | Produto, publicação e opção são entidades diferentes. Ler marca, modelo e atributos somente se explícitos. Validar preço por configuração. |
| [Mais vendidos](https://developers.mercadolivre.com.br/pt_br/relatorios-de-faturamento/mais-vendidos-no-mercado-livre) e [tendências](https://developers.mercadolivre.com.br/pt_br/publicacao-de-produtos/tendencias) | Posição por categoria e interesse de busca. Distinguir tipos de ID. Unidades vendidas exatas e velocidade de terceiros não demonstradas. Nunca converter posição ou faixa em vendas. |
| [Avaliações](https://developers.mercadolivre.com.br/pt_br/produto-consulta-de-usuarios/opinioes-sobre-um-produto), [reputação](https://developers.mercadolivre.com.br/pt_br/produto-consulta-de-usuarios/reputacao-de-vendedores) e [lojas oficiais](https://developers.mercadolivre.com.br/pt_br/loja-oficial) | Registrar nota, quantidade com semântica confirmada e entidade avaliada. Comentários não equivalem ao total. Separar reputação pública de dados privados do titular. Gestão da loja exige vínculo. Nome e selo isolado não comprovam autenticidade. |
| [Preços](https://developers.mercadolivre.com.br/pt_br/servicos-gerenciamento-de-contatos/api-de-precos) e [envios](https://developers.mercadolivre.com.br/pt_br/registre-o-seu-aplicativo/custos-de-envio) | Conferir canal, comprador, moeda, localização, opção e condições. Preço original não forma histórico. Frete desconhecido não é gratuito. |
| [Campanhas](https://developers.mercadolivre.com.br/pt_br/gerenciar-ofertas) e [cupons](https://developers.mercadolivre.com.br/pt_br/descricao-de-produtos/cupons-do-vendedor) | Gestão do vendedor autorizado e dos respectivos itens. Sem evidência de catálogo universal de benefícios do consumidor. Exigir elegibilidade verificada. |
| [Afiliados](https://developers.mercadolivre.com.br/crie-uma-aplicacao-no-mercado-livre) | API indisponível segundo DevCenter. Geração, rastreamento e comissões via API não habilitados. Confirmar alternativas no programa oficial separadamente. |

## Dependência de M.3.1

O administrador informou aceitação do redirect local pelo DevCenter. M.2.4.2 permanece suspenso: conforme resposta do suporte apresentada pelo administrador, o chamado 503233232 negou o uso proposto das APIs oficiais de consulta para a finalidade de afiliados. A resposta não discriminou permissões por endpoint. Em 17/12/2026, novo atendimento informou não conseguir confirmar a orientação anterior nem indicar cláusulas, e avaliação com resposta em até dois dias úteis. Isso não constitui autorização. Preservar o código OAuth sem iniciar grant ou consultas para essa finalidade. O Radar poderá receber referências autorizadas localmente, sem resolver links, consultar APIs ou presumir direito de divulgação. A auditoria de M.3.1 usou somente documentação local. Não verificou a vigência das rotas nem concedeu permissões.

Antes de qualquer implementação, conferir no [índice oficial](https://developers.mercadolivre.com.br/pt_br/api-docs-pt-br) e em [itens e buscas](https://developers.mercadolivre.com.br/pt_br/escolha-tipo-de-servico/itens-e-buscas) se `/items/bulk` e `/users/bulk` existem e se aplicam ao caso autorizado. Ambas são referências a verificar, fora da rodada proposta. Registrar data, versão, método, formato dos IDs, permissões, restrições sobre terceiros, limites, erros por elemento, retenção e substitutos documentados. Não inferir equivalência com outros mecanismos de consulta múltipla.

Revisar [mais vendidos](https://developers.mercadolivre.com.br/pt_br/mais-vendidos-no-mercado-livre) por categoria e marca e [tendências](https://developers.mercadolivre.com.br/pt_br/tendencias) gerais e segmentadas. Preservar posição, entidade, período e recorte quando disponíveis. Verificar separadamente busca por categoria, catálogo, atributos, avaliações, reputação, preços e disponibilidade. Só incorporar ao [contrato de demanda](M3_INTELIGENCIA_COMERCIAL.md) as modalidades com uso comercial autorizado e evidência de funcionamento.

## Rodada proposta para M.2.4.2

Aguardar autorização. [Configuração e retorno OAuth](../admin/README.md#oauth-privado-do-mercado-livre). Mínimo técnico de duas chamadas de backend, uma troca em `POST /oauth/token` e uma leitura de [GET /users/me](https://developers.mercadolivre.com.br/pt_br/produto-consulta-de-usuarios/usuarios-e-aplicativos). Descartar dados pessoais. O navegador de consentimento não entra no orçamento das chamadas de backend.

Se houver permissão para prosseguir, teto total proposto de dez chamadas, incluindo troca, renovação e eventuais retries. Uma tentativa por modalidade na primeira rodada, sem retries automáticos. Usar somente IDs reais autorizados. Pular recursos sem permissão ou identificador. Host fixo `https://api.mercadolibre.com`.

1. `GET /sites/MLB/search` com termo e, separadamente, categoria apenas se o filtro estiver disponível.
2. `GET /items/{id}`, `GET /reviews/item/{id}` e `GET /users/{seller_id}` com o mínimo de campos autorizados.
3. `GET /products/search` conforme parâmetros do buscador, `GET /highlights/MLB/category/{category_id}` e `GET /trends/MLB`.

Registrar modalidade, latência, status, campos presentes e cobertura agregada. 401 interrompe a rodada para revisar concessão. 403 suspende o recurso para verificar permissão. 404 exige conferir recurso e ID. 429 encerra a rodada e exige respeito ao Retry-After. Em timeout ou 5xx, preservar dados prévios e adiar nova tentativa. Não inferir indisponibilidade permanente.

## Uso comercial posterior

Manter as 36 classes e os vetos vigentes. Separar qualidade aparente, confiança, utilidade cotidiana, desejo de compra espontânea, reputação, interesse de busca e vantagem financeira. Medir velocidade somente por observações comparáveis de um contador comprovado, com período conhecido. Ausência permanece desconhecida. Não alterar pesos nesta etapa.

Avaliar custo por par em kits com quantidade inequívoca, dentro de categoria permitida. Comparar monitores IPS de mesma resolução e frequência, considerando quedas reais após mudanças de geração. Geração anterior não implica obsolescência. Tênis requerem opção e preço correspondentes. Suplementos e perfumes exigem procedência. Em eletrodomésticos, conferir tensão, capacidade e custo entregue. Um produto desejável sem vantagem comprovada pode ir ao Radar, sem autorização de publicação.
