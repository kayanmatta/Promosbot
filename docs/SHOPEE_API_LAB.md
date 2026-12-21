# Laboratório Shopee Affiliate Open API BR

Experimento isolado. Produção continua com `SHOPEE_API_ENABLED=false`. O laboratório
não depende da flag, não importa o motor, não abre o banco e não publica.
O comando abaixo faz chamadas reais e pode criar até dois links com os cinco
subIds de teste. Não executar em paralelo ou em rotina automática.

```powershell
python -B -X utf8 -m unittest tests.test_shopee_api_lab
python -B -X utf8 -m tools.shopee_api_lab --real --limit 40
```

Configuração local somente leitura com prefixo `SHOPEE_API_`. APP_ID e SECRET
são obrigatórios. URL aceita exclusivamente o endpoint HTTPS brasileiro
`https://open-api.affiliate.shopee.com.br/graphql`. RATE_LIMIT é tratado como
requisições por hora, até 8.000, com espaçamento mínimo de 0,5 s. Se a espera
superar 60 s o ensaio para. HOURLY_BUDGET reduz o teto por execução, limitado a
100 tentativas. TIMEOUT em segundos por operação de socket, até 60. MAX_RETRIES
até dois para transporte e HTTP 502/503/504 em consultas idempotentes.
O orçamento é em memória. Somar manualmente outras execuções e usuários da conta.
Manter o relógio sincronizado. O cliente assina os mesmos bytes UTF-8 que envia
por POST, sem seguir redirecionamentos. Respostas limitadas a 2 MB.

HTTP 401/403/429, indicação de limite ou autenticação inválida interrompem a rodada.
Erros GraphQL descartam resultados parciais. Conferir `eventos` antes de interpretar
zeros. Em páginas, o par é quantidade e existência de próxima página. Em perfis de
campos, o par é presença e preenchimento, incluindo zeros. As contagens são por
linha, com possíveis repetições. Não publicar respostas brutas. IDs de catálogos
são resumidos por hash, nomes por classe e descrição por cobertura.

## Observações da primeira investigação

60 tentativas contabilizadas, incluindo duas falhas locais de transporte e
consultas auxiliares de validação de schema. A rodada principal usou 28.
Resultados de uma amostra da conta, sujeitos a mudanças.

- productOfferV2 aceitou listType 0 (duas páginas de 10), 2 (20), keyword,
  productCatId (5/5 coerentes) e os quatro itemId. Não buscamos o limite máximo.
  Nos 54 registros iniciais todos os 20 campos de PRODUCT estavam presentes.
  shopType preenchido em 32. Demais campos preenchidos em 54, sem intervalo
  de preço invertido. sortType 2 isolado retornou dez registros fora de ordem
  decrescente de sales. A combinação com keyword deu erro GraphQL. Período de
  vendas desconhecido. Não há confirmação de estoque ou preço por variante.
- shopOfferV2 aceitou shopType [1], sortType 3, keyword e shopId. JBL 3,
  Logitech 1, Tramontina 1, demais termos testados sem resultados. shopType
  preenchido em 7/15 linhas. Consultas de produtos por loja com projeção
  completa tiveram resultados mistos. Com itemId, shopId e sales houve cinco
  correspondências de cinco em loja encontrada por JBL. Causa dos erros incerta.
- shopeeOfferV2 com sortType 1 retornou 30 linhas em duas páginas, incluindo
  Audio, Beauty e Pets. Nenhum collectionId preenchido. Nenhuma campanha alvo
  confirmada. Não há vínculo demonstrado com promotionId ou itens individuais.
- listItemFeeds usa feeds. getItemFeedData recebe datafeedId String e devolve
  rows com columns JSON e updateType. Brasil e Oficial BR devolveram respectivamente
  10.000 e 100.000 em FULL, 19.791 e 172.816 em DELTA. Descrições vazias.
  Três linhas por catálogo e modo, mais cinco tipos no meio de cada DELTA.
  DELTA teve 11 NEW e 5 DELETE no total. UPDATE não observado. Não aplicar
  exclusões antes de validar sequência, chaves e reconciliação.
- Campos comuns observados em columns incluem itemid, title, description,
  price, sale_price, discount_percentage, item_rating, global_category1/2,
  global_catid1/2, product_link, image_link e image_link_3. Brasil trouxe
  global_item_attributes. Oficial acrescentou cb_option, condition, terceiro
  nível e ID, like, model_ids, model_names, shop_name e shop_rating. DELTA
  acrescentou update_type. Sem colunas diretas observadas de marca, modelo
  confirmado, vendas, volume de avaliações, estoque ou cupons. Curtidas e
  opções não sustentam essas inferências.
- generateShortLink retornou dois links de formato e domínio aceitos.
  Sem navegação, prova de comissão ou confirmação de atribuição dos subIds.
  conversionReport aceitou a projeção de conversões, pedidos e itens,
  com zero linhas. Consulta única de 24 h com limite 5, sem cursor ou retry.
  Aguardar mais de 30 s entre execuções. Em eventual expansão, restringir
  histórico a três meses, páginas a 500 e cursor a uso único em até 30 s.
  validatedReport pendente de validationId legítimo.

## Conferência dos CSVs

Leitura local dos dois arquivos de tamanhos conhecidos em feeds, sem download.
O preço mínimo e máximo coincidiu com sale_price e o desconto coincidiu nos
quatro casos. Título, vendedor e URL original iguais. Links afiliados diferentes
com domínio aceito. Sem validação de checkout, autenticidade ou frete.

| Item | Loja | BRL | Desconto | Nota API | sales |
|---|---|---:|---:|---:|---:|
| 22998822624 | Kingston Oficial | 959,99 | 48% | 5 | 2 |
| 50456237761 | EasyTech | 1.029,00 | 49% | 5 | 0 |
| 22998544792 | 2ELETROINFO | 1.500,00 | 0% | 4,9 | 468 |
| 41134996251 | TNTinfoLoja | 904,90 | 15% | 5 | 0 |

A nota CSV da Electrolux era 4,95. Não há evidência para distinguir
arredondamento de atualização. Próximo ensaio proposto após aprovação
é comparar snapshots por anúncio e verificar estabilidade de sales e DELTA.

## Segunda investigação — 16/12/2026

Somente consultas na API oficial, sem links novos, pedidos, mensagens ou banco.
O módulo `tools.shopee_api_study` reutiliza o cliente acima. Foram 75 tentativas
na rodada principal (53 sucessos e 22 erros GraphQL) e 16 na complementar
(7 sucessos e 9 erros GraphQL de sistema, código 10000). Total de 91, incluindo
eventuais retries. Não atribuir o mesmo código aos 22 erros iniciais.
Projeções menores, limite e momento mudaram juntos. A causa permanece incerta.

Para repetir em outra investigação autorizada, os dois tetos somados devem
respeitar o saldo disponível. A contagem é por processo. Se houver bloqueio
ou rate limit, não iniciar a etapa complementar.

```powershell
python -B -X utf8 -m unittest tests.test_shopee_api_lab tests.test_shopee_api_study
python -B -X utf8 -m tools.shopee_api_study --real --limit 80
python -B -X utf8 -m tools.shopee_api_study --real --follow-up --limit 18
```

### Ordenação

Cada aumento de sales entre vizinhos com valores numéricos viola uma ordem
decrescente. Empates são aceitáveis. Resultado de sortType=2 com limite 20.

| Filtro adicional | Linhas por página | Aumentos internos / pares | Aumento entre páginas |
|---|---|---|---|
| nenhum | 20 + 20 | 18/38 | sim |
| listType 0 | 20 + 20 | 18/38 | sim |
| listType 2 | 20 + 3 | 11/21 | sim |
| keyword fone bluetooth | 20 + erro | 8/19 | inconclusivo |
| productCatId 100578 | 20 + erro | 8/19 | inconclusivo |
| keyword e categoria acima | 20 + 20 | 19/38 | não |
| itemId 22998822624 | 1 | sem pares | sem segunda página |
| shopId da Kingston | erro | inconclusivo | inconclusivo |

Sem IDs repetidos entre páginas completas de um mesmo filtro. Com projeção
reduzida e limite 10, a categoria retornou 10 + 10, sete aumentos em 18 pares
internos e outro na transição. Loja e keyword falharam nessa rodada. Sucesso
indica aceitação observada, sem garantia de que todos os argumentos surtiram
efeito. Não assumir intervalo de sales, demanda mensal ou posição por vendas.

### Cobertura Global

Rotas sem sortType. Duas páginas para cada lista geral. Uma página de até
20 por consulta para 14 IDs de categoria observados nos CSVs e 14 termos,
na ordem das cinco prioridades máximas e nove altas de tools/global_catalog.py.
O classificador usa título e nomes recuperados pelos IDs de categoria, sem
confirmar papel, autenticidade ou elegibilidade. Falha não conta como vazio.

| Rota | Consultas OK/total | Linhas | IDs únicos | Fora dos CSVs | Nas 14 classes por heurística | Exclusivos da rota |
|---|---:|---:|---:|---:|---:|---:|
| Recomendados | 2/2 | 40 | 40 | 38 | 11 | 33 |
| Top performing | 2/2 | 23 | 23 | 21 | 7 | 13 |
| Categoria | 5/14 | 100 | 100 | 100 | 80 | 85 |
| Palavra-chave | 6/14 | 120 | 120 | 120 | 76 | 102 |

283 linhas, 258 IDs únicos, 25 repetições. Interseções de 7 entre listas
gerais, 3 entre top e palavras, 15 entre categorias e palavras, demais zero.
Dos 258, 255 ausentes nos 109.524 IDs locais, incluindo 11886373506,
11986373399 e 12375862282. Isso mede cobertura incremental da amostra, sem
provar novidade temporal. As rotas tiveram orçamentos e falhas diferentes.

Correspondência com a classe específica pretendida, em 20 por consulta bem
sucedida. Categorias de academia 19, notebook convencional 16, carregadores
20, cafeteiras/air fryers 8 e panelas 17. Termos de fones 18, perfumes 9,
controles 14, power banks 11, air fryers 12 e panelas 11. As demais tentativas
dessas rotas falharam. No complemento, tênis e serum facial renderam dez IDs
cada, fora das métricas principais. Não inferir fabricante por compatibilidade.

Os três IDs compartilhados tinham títulos coincidentes, condição, opções e
nota de loja nos CSVs. A API forneceu sales, shopId, ratingStar e commissionRate
nos três. Um preço tinha faixa variável e apenas dois preços CSV estavam dentro
dos respectivos intervalos. Investigar data e variante antes de usar discrepâncias.
Não houve confirmação de estoque, autenticidade, venda por variante ou checkout.

### DELTA

Em 15/12/2026 (data declarada), FULL e DELTA coincidiram em nome e referenceId
para cada catálogo. Os datafeedId diferiram. O referenceId do DELTA não era o
datafeedId FULL. Cinco amostras de dez registros por catálogo, sem download integral.

| Fonte | FULL | DELTA | Offsets | NEW / UPDATE / DELETE |
|---|---:|---:|---|---|
| Brasil | 10.000 | 19.827 | 0, 4954, 9908, 14862, 19817 | 31 / 0 / 19 |
| Oficial | 100.000 | 173.215 | 0, 43301, 86602, 129903, 173205 | 22 / 2 / 26 |

50 IDs distintos por amostra de catálogo. Nenhum apareceu como NEW e DELETE
no mesmo recorte. DELETE demonstra que DELTA inclui saídas. Uma troca ampla
de sortimento pode produzir mais eventos que anúncios ativos. A janela de
referência, sequência, repetição global e motivo exato do excedente continuam
desconhecidos. Validar com duas versões FULL consecutivas antes de aplicar eventos.

### Preço e identidade

As quatro consultas individuais repetiram os intervalos e sales da tabela
anterior. Nos CSVs, os dois Kingston declaram KF432C16BB2A/8, DDR4 RGB 8GB
3200 MHz CL16, New, uma opção cada. Código na descrição dos dois. Comparação
documental entre as opções declaradas, com faixa pontual em ambos os anúncios,
mostra R$ 55,09 de diferença entre Kingston Oficial e TNTinfoLoja. Não confirma
economia histórica, autenticidade, checkout ou frete.

Busca complementar pelo código encontrou cinco IDs de cinco lojas fora dos CSVs,
incluindo 22895102177 e 23497600986. Condição e variante pendentes, sem comparar
preços. JBL Quantum 910 teve um resultado sem a sequência textual esperada.
Buscas EAF40 falharam. Não há par comparável adicional confirmado. Manter vetos
para acessórios, 910X/P, tensão diferente de 127 V e kits incompatíveis.

### Campanhas e próximos passos

Entre 30 ofertas recentes, nenhum collectionId preenchido ou nome correspondente.
As seis buscas por ofertas relâmpago, flash sale, super ofertas, cupom, cupons
e especial responderam vazias. O schema oficial consultado expôs keyword e
sortType em shopeeOfferV2 e, entre outros, productCatId e matchId em productOfferV2,
sem descrição desses argumentos. A categoria 100001 de uma oferta retornou 20/20
produtos com esse ID na hierarquia. O vínculo demonstrado é de categoria.
Participação em campanha, equivalência entre matchId, collectionId e promotionId
e acesso a cupons específicos permanecem sem confirmação.

Priorizar nova amostra balanceada com captura de códigos sanitizados, repetição
temporal das consultas e reconciliação DELTA isolada. Não usar sales como ordenação
garantida ou atribuir aprovação comercial aos novos IDs.

## Curadoria automatizada Global — 16/12/2026

O processo independente `tools.shopee_curate` usa a consolidação de MultiFeed,
os classificadores de família e Global, identidade, preço, qualidade, ranking,
confiança, admissão e revisão local. Não chama o publicador. Mantém a alternativa
humana para investigações pontuais. Não modifica o SQLite, não baixa imagens,
não gera links, não aplica DELTA e não usa IA.

Comandos para outra rodada autorizada, com orçamento próprio:

```powershell
python -B -X utf8 -m unittest tests.test_shopee_curation tests.test_shopee_api_lab tests.test_shopee_api_study
python -B -X utf8 -m tools.shopee_curate --simulate --real --limit 80
```

O segundo comando consome API real e grava somente em feeds/curadoria_DATA_HORA.
Identifica os dois CSVs originais pelos tamanhos. Para arquivos atualizados,
usar `--catalogos "Brasil.csv" "Oficial.csv"` com os nomes locais dentro de feeds/.
Os limites por arquivo são 256 MiB e 150 mil registros. Confirmar a procedência.
O modo alternativo `--collect` exige a flag da API habilitada, usa feeds/operacional
e também não envia. Não habilitado nem executado neste ensaio.
Ambos usam os padrões comerciais do projeto com admissão ativa e afiliado obrigatório
somente no processo. A busca Global usa as 36 classes, sem limitar aos termos
de tecnologia. Não carregar o CSV local como observação atual.

A API recebe até metade do orçamento planejado para descoberta (listas, categorias
e palavras-chave). O saldo prioriza reconsulta por ID, candidatos anteriores e
diversidade. Cada chamada conta, inclusive retries. O estado privado
monitoramento.json guarda IDs, datas de tentativa e preços pontuais de reconsultas
compatíveis. Lê a última execução íntegra no mesmo diretório. Avaliação histórica
por anúncio e opção em 30 dias com cinco dias distintos, sem usar a leitura atual
como referência. Não executar concorrente. Arquivar ou remover manualmente
relatórios antigos após conferir o último estado. Não há agendador nem trava
entre processos. Uma reconsulta não confirma estoque, autenticidade ou checkout.

### Leitura das listas

- Elegíveis requerem aprovação, revisão atual, preço sustentado, condições
  compatíveis e procedência verificável. Nas simulações anteriores o requisito
  de autenticidade independente bloqueava todas as aprovações.
  Não tratar zero elegíveis como medição da precisão ou da demanda.
- Monitorar identifica potencial por relevância, conteúdo, contexto, nota mínima
  e requisitos da categoria sem exigir desconto. Revisão mantém as dúvidas.
  Somente os prioritários entram na fila de reconsulta. Falha na consulta
  direta suspende a candidatura. Rejeições têm vetos separados dos demais motivos.
- Filtros locais específicos da Shopee incluem gerações antigas de PlayStation,
  Xbox 360, gerações de RAM legadas, reposições e menções de compatibilidade.
  O filtro conservador pode também bloquear itens compatíveis com várias gerações.
  Não extrapolar essas regras a outros marketplaces.
- Qualidade aparente usa o sinal do módulo product_quality. Documentação e
  cobertura são dimensões distintas. Desejabilidade é a média de relevância,
  conteúdo, classificação e especificações. Popularidade é 20 × log10(1 + sales),
  limitada a 100, ausente quando desconhecida. Confiabilidade documental do
  anúncio é a fração de seis sinais (vendedor, URL, imagem, link afiliado da API,
  condição nova declarada e consistência API). Nenhum prova qualidade física.
  Ranking e confiança mantêm os pesos existentes. Campos vazios são desconhecidos.
  Pistas textuais não confirmam modelo ou marca. A categoria Perfumes originais
  é o nome do segmento, sem certificação.

### Resultado

Duas simulações, 80 e 20 tentativas. 80 respostas bem-sucedidas e 20 erros
GraphQL. 48/50 e 9/10 reconsultas utilizáveis. Não somar os catálogos nem as
amostras entre execuções. A primeira encontrou falsos positivos de periféricos,
organizadores, jogos e eletrodomésticos. A segunda usou menos consultas e não
é um teste A/B de eficácia.

Na segunda, 110.000 linhas locais, 109.524 IDs, 10.012 pré-candidatos e
93 IDs da descoberta API. 10.103 decisões, com 5.180 para monitoramento,
316 revisões, 4.607 rejeições e zero elegíveis. Vetos sobrepostos incluíram
3.375 preços sem opção definida, 835 ambiguidades de variante, 332 notas
abaixo do piso e 12 ocorrências de tecnologia ultrapassada.

Os totais em resumo.json precedem a revisão final **apenas da amostra**.
Após examinar os resultados, review_sample aplicou novos vetos de categoria
sem repor vagas. Dois itens de maquiagem, um body splash e um volante foram
retirados. Os CSVs definitivos estão em feeds/curadoria_20261216_142536/listas/.
46 candidatos em 28 categorias, 30 rejeitados em 30 categorias, zero elegíveis.
distribuicao.json registra os totais por categoria. A coluna separada
vendas_rodada_anterior usa somente coincidência de ID, nome, URL e vendedor
com a amostra anterior. Não atualiza notas, preço ou ranking. Não disponibilizar
estes arquivos privados na landing.

Possíveis erros restantes incluem fones genéricos interessantes só no papel,
exclusão de variantes de preço uniforme e veto amplo a power bank. Priorizar
identificação do fabricante, validação de origem e preços por opção, coleta
longitudinal e verificação amostral antes de habilitar qualquer envio.

## Correção focada da admissão

Os resultados das simulações anteriores permanecem históricos. Os 5.180 registros
classificados como monitorar antes desta correção não representam uma fila aprovada.
Não houve nova coleta, recalibração em massa ou alteração da admissão do motor principal.

- Desejabilidade indica relevância, conteúdo, classificação e especificações.
  A confiabilidade mede a documentação do anúncio. A oportunidade financeira
  usa histórico comparável. A decisão final de publicação exige todos os controles,
  inclusive aprovação comercial e procedência verificável. O campo admissao
  mostra o resultado intermediário do motor. Consultar publicavel e motivos
  para a decisão da curadoria. Esses dados nunca autorizam um envio diretamente.
- Fones e relógios de identificação fraca vão para revisão. XT11, Y39, 5s Pro
  e S20 Pro Max sem identificação estruturada consistente não entram na fila
  por terem vendas, nota alta ou descrição extensa. Isso não prova má qualidade.
- Cor e tamanho de vestuário podem ser benignos. Bivolt explícito é diferente
  de duas opções 127 V e 220 V. Capacidades, configurações, kits, acessórios,
  opções desalinhadas e variações de preço ficam para revisão quando não há
  outro veto. Conflitos obrigatórios de integridade, produto usado e tecnologia
  ultrapassada continuam prevalecendo. Uma opção válida e coerente no CSV e
  preço pontual no mesmo anúncio consultado na API são o vínculo mínimo inferido.
  Essa associação não comprova o preço final no checkout. Sem vínculo,
  não usar o valor para histórico comparável nem liberar publicação.
- Apenas candidatos com vendedor, condição nova declarada, descrição, identificação
  de família, marca ou modelo e opção única ou bivolt entram na seleção de prioridades.
  O parâmetro `--watch-limit` define prioridades por rodada (padrão 50,
  0 desliga a lista, máximo técnico 10.000). Não amplia o orçamento de requisições,
  não limita os candidatos do Radar e não desliga revalidação de elegíveis.
  Consultar primeiro os menos recentemente verificados dentro dela e respeitar
  o orçamento. A próxima exportação recalcula a fila sem importar automaticamente
  os IDs antigos, preservando o histórico válido. Candidatos fora da fila permanecem
  em candidatos.jsonl na pasta privada de cada rodada. Revisões não geram consultas
  recorrentes por si mesmas.

### Política de procedência

1. **Verificável** permite seguir na admissão. Exige registro documental vigente,
   correspondência de itemId, shopId, vendedor, título, URL oficial, marca quando
   estruturada e condição nova declarada. Mantém todos os demais controles.
2. **Insuficiente** exige revisão complementar para publicar. Ausência de documento,
   verificação vencida, identidade incompleta ou falta de confirmação da condição
   não provam baixa qualidade. O candidato pode continuar no Radar.
3. **Contraditória** bloqueia por revogação, divergência documental ou inconsistência
   crítica. Veto de falsificação, usado e tecnologia obsoleta segue independente.

O administrador deve validar em fonte oficial o vínculo do fabricante, loja
oficial ou revendedor autorizado com a marca e o escopo do anúncio. Guardar
somente evidência necessária e sem credenciais em `feeds/procedencia/`, com
escrita restrita aos administradores. Não aceitar arquivos do navegador ou do
coletor. O registro é a raiz de confiança local. O hash detecta alteração do
arquivo, não comprova a declaração nem protege contra troca de ambos os arquivos.
Não atribuir autenticidade física, reputação ou garantia por um selo ou pelo nome.

`registro.json` é um objeto indexado pelo itemId decimal como texto. Para cada
chave usar apenas os campos abaixo, todos strings:

- `shop_id`, `seller`, `brand`, `title` delimitam o vendedor e o anúncio.
- `relationship` aceita `fabricante`, `loja_oficial`, `revendedor_autorizado` ou
  `revogado`. Revogação prevalece até nova verificação.
- `checked` e `expires` são instantes ISO 8601 com fuso. O fim é exclusivo.
- `digest` é o SHA-256 hexadecimal minúsculo do comprovante salvo como
  `<digest>.bin` na mesma pasta. O programa apenas calcula o hash, sem executar
  conteúdo. Registro de até 1 MiB, documentos de até 8 MiB e total de 64 MiB.

Sem registro, não há aprovação automática. Registro malformado ou comprovante
corrompido interrompe a rodada antes da rede. A checagem é repetida na avaliação
da reconsulta por ID com o registro carregado no início. Recarregar antes de
qualquer publicação futura. O campo `publicacao` distingue revisão, bloqueio e
elegibilidade mesmo quando `decisao` descreve acompanhamento. A projeção privada
admite filtro `provenance` e omite documentos, hashes e dados de sessão.

CSV fornece condição declarada, opções, descrição e nota da loja conforme
catálogo. API fornece IDs, faixa de preço, sales sem janela confirmada, nota,
período e links. Ambas são da mesma plataforma. A amostra não demonstrou estoque
por opção, preço individual de cada variante, volume de avaliações, procedência
do fabricante ou autenticidade física. Buscar evidência oficial adicional ou
revisão documental dos sócios. Decisão humana de interesse não comprova origem.

### Contrato interno para M

Em shopee_curation.py, candidate_record restringe campos e query_candidates
filtra o mapa por categoria, decisão, prioridade de monitoramento, elegibilidade
e motivo, com paginação de até 100 e desempate por ID. A projeção JSONL contém
somente candidatos comerciais. Revisões e rejeições são consultáveis no mapa
da execução, sem histórico integral persistido de decisões. Antes de expor
consultas no painel, prever persistência privada versionada, autenticação,
autorização por destino, auditoria, escape de textos e limites. Não servir a
pasta feeds na web. Nenhum endpoint ou interface foi criado nesta etapa.

## Descoberta M.2.1

Em 16/12/2026, das 16h13 às 16h14 de Brasília, foram feitas dez tentativas reais pelo backend do painel, com conta temporária, MFA e orçamento compartilhado. O modo isolado `admin.validate_discovery --real` requer autorização explícita. A flag operacional continuou desligada. Não repetir para abrir o painel.

| Rota | Resultado observado |
|---|---|
| TOP_PERFORMING e ALL | 20 linhas de cada, sete retidas em cada rota antes da revisão das peças |
| Campanhas recentes | 20 entradas temáticas de afiliados, sem collectionId utilizável |
| Lojas, termo JBL | Três correspondências textuais, nenhuma comprovação de fabricante |
| Categoria 100578, termo JBL Tune e produtos de uma loja | Três erros GraphQL. Causa ainda não confirmada |
| Air Fryer Electrolux | 20 linhas, cinco peças passaram pela classificação inicial. O novo filtro impede que sejam tratadas como aparelhos |
| Kingston Fury | 20 linhas, nove retidas, sete rejeitadas por critérios comerciais |
| Consulta individual | Um anúncio reencontrado. Não comprova estoque ou preço no checkout |

Das 81 ocorrências de produto, 52 ficaram fora do Global. Das 29 restantes, 25 IDs eram distintos. Cinco peças permanecem no acervo para auditoria, fora da descoberta principal. A nova projeção contém dez em revisão, dois candidatos, oito rejeitados. Nenhum atingiu prioridade de monitoramento ou oportunidade qualificada. Os 109.524 IDs originais estão preservados, com 24 novos. Não se conhece o número de IDs únicos entre os descartes iniciais.

### Plano anterior de investigação

- Consultar o [portal oficial](https://affiliate.shopee.com.br/open_api/document) com autorização do titular. A página pública não trouxe definições estáticas dessas operações. Os campos e argumentos já confirmados estão nos laboratórios acima. O [Bot Achadinhos, callAPIShoppe](https://github.com/vinniciusnascimento/bot-achadinhos/blob/c39ee681e70b67865c9e1be9067d793ca0aa8a54/index.js#L42) usa keyword, page e limit em productOfferV2. O arquivo revisado não demonstra descoberta de cupons ou participação em campanhas.
- Comparar amostras pequenas antes e durante 01/01, 02/02, 11/11 e 12/12. Guardar origem e fuso de periodStartTime e periodEndTime. Não transferir a janela de comissão para o desconto, Flash Sale ou Superofertas. Solicitar à Shopee documentação de feed ou operação autorizada para essas ações.
- Exigir evidência explícita ligando campanha, item, variante e período. Não deduzir participação de categoria, texto, matchId, collectionId ou promotionId. Para cupons, confirmar código, elegibilidade, mínimo, teto, validade e itens participantes. Sem essas evidências, manter o preço sem cupom.
- Diagnosticar os três erros por operação com código sanitizado e parâmetros mínimos, sem registrar payloads privados. Verificar permissões e pertinência da loja antes de consultar seus produtos. Preservar ordenação local e não inferir demanda mensal de sales.

## M.2.2

Sondagem controlada com teto de 20 tentativas, sem retries nem exportação para o catálogo. O módulo admin.validate_promotions exige --real e usa a reserva horária local. O resumo reproduzível de 18 tentativas mostrou os seguintes resultados.

- productCatId 100578 retornou 40 produtos distintos em duas páginas. A primeira teve 20/20 correspondências. JBL Tune falhou com GraphQL 10000 mesmo reduzindo campos e limite. A loja anterior retornou zero em dois formatos. shopType [1] retornou cinco lojas e a consulta de produtos da primeira falhou com 10000. Não há código histórico para atribuir uma causa comum aos erros do M.2.1. O painel valida categoria e loja e preserva páginas válidas sinalizando falha parcial.
- shopeeOfferV2 retornou 30 entradas distintas por nome, categoria, coleção e período. As buscas 01.01, 11.11, 12.12, relâmpago, superofertas e cupom voltaram vazias. Voucher repetiu uma entrada. As 31 ocorrências tinham datas e nenhuma coleção utilizável. Nenhum vínculo demonstrado com SKU, preço, vendedor participante de evento ou produto selecionado.
- No esquema consultado não apareceu consulta explícita de voucher ou cupom. A presença de promotionId e collectionId em tipos do esquema não comprova relação entre operações. Não usar matchId por tentativa. A [campanha 11.11](https://help.shopee.com.br/portal/4/article/224984-%5BFAQ%5D-Campanha-Shopee-%2B-Nubank-11.11) e as [Ofertas Relâmpago](https://help.shopee.com.br/portal/4/article/76205?seo=1) têm comunicação própria. Superofertas e eventos sazonais seguem sem vínculo automatizado comprovado.
- A Shopee descreve [tipos de cupom](https://help.shopee.com.br/portal/4/article/76177-) e [divulgação por afiliados](https://help.shopee.com.br/portal/10/article/141886-Como-Divulgar-Cupons-para-Engajar-Seus-Seguidores?previousPage=secondary+category&source=10). Isso permite investigar ofertas divulgadas ao titular. Não comprova acesso automático a códigos, limites, acúmulo ou elegibilidade por plataforma, loja, campanha, afiliado, categoria ou item.
- Nos caminhos revistos do [benchmark](BENCHMARK_REPOSITORIES.md), Pega Oferta extrai código de texto em cupons/capturar e usa a API para produtos e links. Bot Achadinhos pesquisa produtos por termo. O rastreador com Selenium do smart-affiliate-bot e os links do Bot-ofertas-Telegram não demonstram acesso oficial aos vínculos procurados. Nenhum código incorporado.

A simulação combinada descrita nas seções anteriores é histórica. Em M.2.2 tools.shopee_curate consulta somente a API. A investigação não autoriza envios. Para a futura gestão de cupons, cadastrar evidência oficial com escopo, preço BRL antes e depois, vendedor, variante, código ou resgate, validade e restrições. Reutilizar commercial.Coupon e pricing.calculate para percentual ou valor fixo, mínimo, teto, quantidade, perfil, pagamento e combinação. CouponPublication descreve a saída após revalidação, sem conferir permissão de envio. Restrições regionais e pessoais desconhecidas impedem anunciar o valor condicionado. Solicitar ao suporte documentação específica de campanhas e cupons antes de automatizar.

## M.2.2.1

16/12/2026, 20h21–20h22 de Brasília. Validação autenticada via backend local, 16 tentativas reais sem retries. TOP_PERFORMING com sortType 2 trouxe 23 IDs em duas páginas. Fone falhou com e sem ordenação. As seis categorias falharam com ordenação. Sem ela, 101998 trouxe 20 IDs e 100578, 101218, 100198, 100287 e 101999 falharam. Todos os 13 erros retornaram código GraphQL 10000. A ordenação não é condição necessária para a falha. Causa interna desconhecida. Não ampliar orçamento por erro.

43 ocorrências, 25 fora do recorte, 18 IDs retidos distintos, cinco vetados, 12 em revisão e um candidato sem aprovação. Não há medição de sobreposição entre os descartes das duas rodadas. A faixa comum de R$ 45,90 a R$ 52,90 em dois anúncios do mesmo vendedor com título idêntico é pista de duplicação. As URLs das imagens diferem. Manter IDs separados. Nenhuma oportunidade comprovada.

## M.2.3

No Explorer V2, o administrador observou sucesso com palavra-chave ordenada, TOP_PERFORMING e item. Termo sem ordenação, categoria com e sem ordenação, loja e coleção 14105036 retornaram 10000. Em 16/12/2026, a rodada da KW Promos pelo backend autenticado consumiu 10 de até 60 tentativas, incluindo retries. TOP_PERFORMING 2/2, recomendações 2/2, item 1/1, categoria 1/3 e palavra-chave com sortType 2 0/2. Os quatro erros 10000 não permitem concluir uma causa. A pausa interrompeu duas modalidades. Nenhum Request ID em formato aceito foi registrado.

Das 83 ocorrências, 76 IDs distintos, 42 descartes de escopo e 36 anúncios distintos gravados ou reconhecidos. Nenhum novo, 26 atualizados e dez sem alteração. Nove vetados e 27 em revisão comercial, sem referência suficiente para confirmar oportunidade. Os termos alternativos e a retomada foram verificados offline. A expansão efetiva do catálogo permanece pendente. Não repetir a rodada automaticamente.
