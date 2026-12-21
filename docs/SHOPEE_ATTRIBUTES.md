# Shopee — atributos dos dois CSVs locais

Os mapeamentos propostos dependem de validação por categoria. Esta análise descreve os arquivos disponíveis em 15/12/2026. Não houve consulta ao marketplace, alteração de filtros ou avaliação de autenticidade.

## Método e cobertura

Leitura sequencial com CSV UTF-8, contadores, amostras limitadas e índices de chaves. Brasil tem 22.249.357 bytes e Oficial BR, 198.213.822. As contagens são por registro de cada catálogo. Há 476 anúncios comuns, sem confirmação independente. Os exemplos omitem dados de lojas, links e identificadores de anúncios.

- **Brasil** — 10.000 linhas em 28 categorias. 9.023 (90,23%) têm listas de atributos preenchidas e 977 não têm. São 63.099 objetos, até 40 por anúncio e 920 valores distintos de `attr_id`. As oito colunas específicas do Oficial BR abaixo estão ausentes.
- **Oficial BR** — 100.000 linhas em 29 categorias. Não há coluna `global_item_attributes`. As seis colunas de variantes, loja, condição e curtidas estão preenchidas em todas as linhas. O terceiro nível de categoria cobre 93,37%.

Por categoria de primeiro nível, a coluna Brasil conta linhas com lista de atributos. No Oficial, várias opções significa mais de um identificador separado por `|`. N3 conta a presença conjunta de ID e nome. Os totais incluem todos os segmentos.

| Categoria | Brasil com lista / total | Oficial total | Várias opções | N3 |
|---|---:|---:|---:|---:|
| Peças e acessórios de veículos | 671/723 | 34.941 | 3.972 | 34.761 |
| Casa e decoração | 2.488/2.751 | 21.300 | 5.102 | 20.759 |
| Beleza | 719/828 | 6.910 | 814 | 6.388 |
| Livros e revistas | 43/53 | 3.702 | 27 | 3.687 |
| Esportes | 326/376 | 3.512 | 1.856 | 3.494 |
| Alimentos e bebidas | 160/174 | 3.027 | 193 | 2.911 |
| Mãe e bebê | 321/376 | 2.803 | 468 | 2.784 |
| Eletrodomésticos | 234/246 | 2.710 | 953 | 2.595 |
| Papelaria | 433/547 | 2.350 | 396 | 2.279 |
| Saúde | 222/245 | 1.880 | 320 | 1.842 |
| Moda infantil | 461/493 | 1.858 | 1.718 | 1.840 |
| Pets | 200/227 | 1.829 | 178 | 1.824 |
| Acessórios de moda | 451/470 | 1.796 | 854 | 678 |
| Informática e acessórios | 61/71 | 1.754 | 109 | 1.643 |
| Hobbies e coleções | 222/263 | 1.710 | 323 | 1.516 |
| Calçados femininos | 219/234 | 1.628 | 1.581 | 801 |
| Roupas femininas | 765/789 | 1.475 | 1.434 | 1.094 |
| Celulares e dispositivos | 369/405 | 976 | 311 | 838 |
| Roupas masculinas | 286/306 | 917 | 832 | 656 |
| Calçados masculinos | 81/94 | 798 | 781 | 348 |
| Áudio | 58/60 | 681 | 193 | 157 |
| Relógios | 35/37 | 575 | 311 | 11 |
| Bolsas femininas | 66/77 | 210 | 111 | 24 |
| Bolsas masculinas | 26/29 | 179 | 64 | 63 |
| Games e consoles | 26/30 | 152 | 6 | 124 |
| Câmeras e drones | 23/25 | 149 | 43 | 135 |
| Viagem e bagagem | 56/70 | 140 | 34 | 86 |
| Automóveis | 1/1 | 29 | 8 | 29 |
| Motocicletas | — | 9 | 4 | 6 |
| **Total** | **9.023/10.000** | **100.000** | **22.996** | **93.373** |

## Brasil — hipóteses sobre os atributos

Em todos os objetos, `attr_id`, `attr_val_id` e `status` são inteiros e `formatted_value` contém texto. O status foi sempre 1, sem significado comercial demonstrado. Em 24.580 objetos o ID do valor é zero apesar do texto preenchido. Nos outros 38.519, cada um dos 2.286 pares distintos de IDs apresentou um único texto nesta amostra. Usar o par como pista para revisão de vocabulário. Não inferir significado do zero ou estabilidade entre versões.

Confiança qualitativa na interpretação do conteúdo observado. Alta indica padrão consistente, média indica dependência de contexto, baixa indica hipótese frágil. Nenhum mapeamento foi confirmado oficialmente. Um ID pode repetir no mesmo anúncio. As dez primeiras linhas estão em ordem de frequência de objetos.

| attr_id | Objetos / anúncios | Exemplos | Hipótese e confiança |
|---|---:|---|---|
| 100134 | 6.426/4.483 | Cotton, Plastic, Synthetic | Material, alta. Multivalorado, inclui Others e ruído |
| 100999 | 5.016/5.016 | 1, 2, 10 | Quantidade, baixa. Só 4.195 textos inteiros, unidade incerta |
| 100037 | 5.004/5.004 | Brasil, Mainland China | País, alta. Origem de fabricação ou envio indeterminada |
| 101219 | 3.142/3.142 | Yes, No | Desconhecida. Sem regra |
| 100162 | 2.845/1.917 | Plain, Print, Lisa | Estampa ou padrão, média |
| 100169 | 2.644/1.067 | Basic, Modern, Retro | Estilo, média |
| 101029 | 2.460/2.460 | 20CM, 1Pack, 1Piece | Medida ou embalagem, baixa para tamanho único |
| 101639 | 1.904/869 | casual, elegante | Texto heterogêneo, significado desconhecido |
| 100370 | 1.877/1.877 | Manufacturer Warranty, No Warranty | Tipo de garantia declarada, alta |
| 100130 | 1.645/654 | BPA Free, Waterproof | Características declaradas, média. Sem comprovação física |
| 100121 | 1.503/1.503 | 1 Month, No Warranty | Prazo de garantia aparente, média |
| 100413 | 1.339/1.339 | New, Novo, Nova | Condição provável, média. 1.316 correspondências exatas sem distinguir caixa |
| 100942 | 829/829 | 50x50, 26X16X21cm | Dimensões, média. 594 com números separados por x, unidades variáveis |
| 100248 | 380/380 | 100ml, 200ml | Volume, alta quando há unidade |
| 100488 | 187/187 | Samsung, Apple, Xiaomi | Marca compatível provável, média. Todos em Accessories. Baixa para fabricante do item |
| 101040 | 120/120 | BTE-61, SX-959 | Referência ou modelo possível, baixa. Também há descrições genéricas |
| 100323 | 85/85 | 5V, 127V, 220V | Tensão, alta para a unidade. 15 valores 0V sem utilidade para elegibilidade |
| 100490 | 75/75 | A54 5g, Samsung A13 A14 | Compatibilidade provável, média. 74 em Accessories |
| 100465 | 5/5 | 480GB, 8GB, 1GB | Capacidade digital, média. Só duas em Data Storage. Não distinguir RAM e armazenamento pelo ID |

## Oficial BR — evidências disponíveis

| Campos | Resultado e interpretação |
|---|---|
| `model_ids`, `model_names` | Separação exploratória por barra vertical. 77.004 linhas com um ID e 22.996 com vários. Em 97.619 coincidem as quantidades de segmentos. Em 2.381 há mais nomes que IDs. Três linhas têm algum segmento de nome vazio. Alta confiança na existência de opções, baixa na associação ao modelo ou preço. Exemplos incluem Preto, M, GG e 220V |
| `shop_rating`, `shop_name` | Notas entre 4,0 e 5,0. Alta confiança de que são metadados da loja. Sem volume de avaliações comprovado. Nome de exibição não identifica univocamente o vendedor nem prova autorização |
| `condition` | 99.940 New e 60 Second hand. Alta confiança no rótulo declarado. A presença no catálogo Oficial BR não assegura que um item é novo ou original |
| `like` | 100.000 inteiros, 6.738 zeros, máximo 323.455. Possível sinal de interesse, sem janela temporal. Não contabilizar como vendas |
| `global_catid3`, `global_category3` | 93.373 pares e 6.627 ausências conjuntas. 1.013 IDs distintos, cada um com um nome observado. Alta confiança para contexto taxonômico local |

Busca textual em `model_names` encontrou 3.198 linhas com 110, 127 ou 220 seguidos de V, ou bivolt, e 263 com número seguido de GB ou TB. Em 1.289 aparecem tanto 110V ou 127V quanto 220V. Uma lista pode descrever opções separadas. Não concluir bivolt nem vincular o menor preço à opção desejada.

## Recomendações para validação futura

1. Em `shopee_evidence.py`, propor mapeamentos versionados por fonte, categoria e ID. Guardar valor original, campo, procedência e confiança. Começar por N3, condição, unidades explícitas e ambiguidade de variantes. Cruzar com família e título. Preservar valores múltiplos e desconhecidos. Submeter divergências e opções sem preço individual à revisão.
2. Testar offline o veto de usados declarados e a revisão de condição ausente. Exigir evidência independente de originalidade e qualidade. Separar material, dimensões, volume, tensão, capacidade e compatibilidade. Não usar loja ou curtidas para confirmar atributos.
3. Em `identity.py`, reutilizar `normalize_fields()` só após validação. Manter compatibilidade separada de marca e modelo próprios. Não promover IDs de opções a MPN ou GTIN. Testar variantes incompatíveis e diferenças entre item principal e acessório antes de permitir associações.
4. Revisar amostras por categoria com os sócios, incluindo falsos positivos, valores zero e pares inconsistentes. Comparar a simulação local com a consolidação da K.10.11.3 antes de alterar o pipeline.
