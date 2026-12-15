# SQLite no Bloco G

## Reprodução

Windows 11 AMD64, Python 3.12.10, SQLite 3.49.1, banco temporário local em WAL. Sem serviços, configuração privada ou dados de produção. Cada comando cria e fecha um banco novo. Execute cada combinação em um processo separado na raiz do projeto.

```powershell
foreach ($mode in @("single", "batch")) {
    foreach ($size in @(1000, 10000, 50000)) {
        python benchmark_sqlite.py $size $mode
    }
}
```

O prazo cooperativo padrão de 180 segundos por cenário começa antes da geração de dados. A opção `--timeout` ajusta esse prazo. A saída informa tempos, instruções, leituras e commits por etapa. Em caso de timeout, considere parcial a última etapa impressa. O script encerra com código 2 e o banco temporário é descartado.

## Carga e instrumentação

- Cada N representa produtos canônicos sintéticos. Os anúncios alternam SSD de 500 GB e 1 TB, com MPN próprio. A segunda fonte repete 20% dos produtos. A primeira etapa cria os produtos e a segunda resolve os equivalentes de outra fonte.
- Uma leitura de dois dias atrás para todos os anúncios, outra de ontem para os N originais e repetição da segunda leitura para 10%. A atualização acrescenta observações e testa a idempotência. Ao final há 2,2 × N observações.
- Uma consulta histórica por produto. Seleção de N ofertas com 10% de repetições, histórico curto, um canal fictício e nenhum envio. Fila com dois destinos em 10% dos produtos, recuperação, carregamento e uma reserva seguida de RETRY em 1% dos produtos.
- `single` usa as operações individuais da versão anterior à otimização. `batch` usa as mesmas operações internas em transações de até 250 itens. As medições individuais precederam a alteração. No script final as duas opções estão disponíveis. O publicador resolve identidade durante a gravação. O benchmark separa essas etapas para medir custos.
- Soma dos tempos de parede das sete etapas com `perf_counter`. Fora da soma ficam a preparação inicial, os planos e as verificações finais. O rastreador SQL inclui BEGIN e COMMIT. Leituras são instruções SELECT. Banco em MiB por páginas alocadas, excluindo WAL e SHM. Pico do conjunto de trabalho do processo em MiB no Windows, incluindo intérprete e fixtures.

## Resultados completos

| N | Modo | Segundos | SQL | Leituras | Commits | Pico MiB | Banco MiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | single | 2,5714 | 25089 | 9922 | 3522 | 37.5 | 1.48 |
| 10000 | single | 30,2877 | 250809 | 99202 | 35202 | 53.6 | 14.06 |
| 1000 | batch | 0,3866 | 18119 | 9922 | 37 | 37.5 | 1.48 |
| 10000 | batch | 3,6250 | 181089 | 99202 | 342 | 53.4 | 14.06 |
| 50000 | batch | 18,9748 | 905409 | 496002 | 1702 | 124.8 | 70.72 |

### Segundos por etapa

| Etapa | 1 mil individual | 10 mil individual | 1 mil lote | 10 mil lote | 50 mil lote |
| --- | ---: | ---: | ---: | ---: | ---: |
| Identidade | 0,7681 | 8,1495 | 0,0741 | 0,6323 | 4,9015 |
| Correspondência | 0,1530 | 1,4930 | 0,0081 | 0,1450 | 0,8770 |
| Inserção | 0,8290 | 10,6013 | 0,0530 | 0,5968 | 2,2297 |
| Atualização | 0,6729 | 7,9445 | 0,0555 | 0,4440 | 2,0548 |
| Histórico | 0,0161 | 0,2760 | 0,0186 | 0,2339 | 1,2400 |
| Seleção | 0,1090 | 1,6036 | 0,1533 | 1,3585 | 6,4891 |
| Fila | 0,0233 | 0,2198 | 0,0240 | 0,2145 | 1,1827 |

### Medição parcial de 50 mil no modo individual

O limite de 180 segundos interrompeu a atualização. A última linha contém somente o trabalho executado até a interrupção. Não houve medição de histórico, seleção, fila, pico ou tamanho final nesse cenário.

| Etapa | Segundos | SQL | Leituras | Commits |
| --- | ---: | ---: | ---: | ---: |
| Identidade | 59,1062 | 350000 | 100000 | 50000 |
| Correspondência | 10,0109 | 50000 | 20000 | 10000 |
| Inserção | 67,5234 | 360000 | 120000 | 60000 |
| Atualização parcial | 42,9053 | 296520 | 98840 | 49420 |

## Planos e decisão

O `EXPLAIN QUERY PLAN` com 50 mil produtos em lote mostrou os seguintes acessos.

| Consulta | Plano observado |
| --- | --- |
| Identidade | SEARCH por índice único de listings em fonte, ID e impressão dos atributos |
| Correspondência | SEARCH em match_keys pelo token e em canonical_products pelo ID |
| Histórico | SEARCH em listing_product e na chave primária de observations por anúncio, moeda e tempo. Árvore temporária para ordenar |
| Mediana editorial | SEARCH em idx_price_history por chave e tempo |
| Limpeza | SCAN observations |
| Projeção da fila | SCAN delivery_queue |

Com 10 mil produtos, agrupar gravações reduziu os commits da inserção de 12.000 para 48. As leituras totais permaneceram em 99.202. A redução medida justifica os lotes e mantém reservas e confirmações individuais. Os testes exercitam rollback, repetição e equivalência das contagens.

A seleção passou a ser a etapa mais longa em lote com 50 mil produtos. Fez 100 mil consultas, uma de entrega e outra de mediana por candidato. A consulta histórica também é individual. A busca de equivalências usa no máximo 33 candidatos por token. Fila e seleção ainda materializam listas. Medir consultas em lote, retenção por data e paginação da fila com muitos registros encerrados antes de alterar índices ou a ordem de publicação.

Uma execução por combinação, com custo do rastreador e variação de disco e cache. As duas datas históricas não representam 180 dias de tráfego. Números locais não estimam latência de rede nem capacidade de produção.

## Verificação direcionada do Bloco H

Com Python 3.12.10 e SQLite em memória, o ciclo local de 1.000 produtos sintéticos de `benchmark_sqlite.fixture` e cinco envios simulados levou 0,214 s sem os campos opcionais e 0,227 s com disponibilidade explícita, PIX e frete. Mediana de três ciclos após um aquecimento, banco novo por ciclo, histórico inicialmente vazio, limite de cinco por categoria, sem espera e sem exigência de afiliado. Ambos executaram 13.074 instruções SQL, 5.020 SELECTs e 17 commits. O acréscimo medido foi de aproximadamente 13 ms nessa amostra.

A comparação separada de 1.000 anúncios equivalentes de duas fontes previamente associados levou 0,036 s com sete instruções, incluindo cinco lotes de vínculos. As medições incluem rastreamento SQL. São amostras pequenas, sem extrapolação para produção. O gargalo da seleção do Bloco G permanece.

## Bloco I — Seleção e ranking

Execute `python benchmark_ranking.py` na raiz. Para reproduzir o antes, use o mesmo script com a seleção de c9a354f. Windows AMD64, Python 3.12.10, SQLite 3.49.1. Um processo por volume, limite de 120 segundos, banco em memória, um canal simulado, uma observação anterior por anúncio e nenhuma entrega prévia. Todos passam. A preparação fica fora da medição. A seleção inclui deduplicação, filtros e ordem legada com rastreamento SQL e tracemalloc. Pico em MiB de alocações Python adicionais, sem memória nativa SQLite. A etapa inteligente adicional usa os mesmos elegíveis, vínculos existentes e links locais, sem tracemalloc, envio ou gravação da fila.

| Produtos | Consultas antes → depois | Segundos antes → depois | Pico MiB antes → depois | Ranking adicional em s antes → depois | SQL adicional em ambas |
|---:|---:|---:|---:|---:|---:|
| 1.000 | 2.000 → 8 | 0,401 → 0,393 | 2,04 → 2,11 | 0,055 → 0,052 | 12 |
| 10.000 | 20.000 → 80 | 3,876 → 3,810 | 19,25 → 19,27 | 0,488 → 0,499 | 117 |
| 50.000 | 100.000 → 400 | 19,962 → 19,501 | 96,76 → 96,79 | 2,783 → 2,739 | 584 |

Duas leituras a cada 250 chaves reduziram as consultas em 99,6%. O tempo variou pouco e as listas de candidatos ainda crescem com o volume. Uma execução por caso não permite inferir ganho estável. Os tempos não são diretamente comparáveis ao Bloco G. Medir bases em disco com histórico denso, muitos destinos e distribuição real de categorias antes de alterar índices ou a materialização dos candidatos.

### Simulação de ordem

`python benchmark_ranking.py simulate` usa dez anúncios fictícios, datas fixas, até 15 dias de observações e duas fontes. Para isolar a ordenação, desliga o filtro opcional de mediana e amplia limites de publicação e categoria apenas na simulação. A venda popular tem desconto histórico pequeno apesar de passar pelo mínimo anunciado. As notas e confiança estão em escala de 0 a 100.

| Cenário | Legado | Inteligente | Nota | Confiança |
|---|---:|---:|---:|---:|
| Equivalente A | 6 | 1 | 92 | 100 |
| Pouco conhecido com excelente preço | 4 | 2 | 82 | 78 |
| Histórico favorável | 7 | 3 | 84 | 78 |
| Popular | 3 | 4 | 69,74 | 78 |
| Cupom condicional | 9 | 5 | 68 | 50 |
| Sem histórico | 1 | 6 | 36 | 56 |
| Possível desconto artificial | 2 | 7 | 24 | 78 |
| Baixa confiança | 5 | 8 | 24,75 | 11 |
| Equivalente B | 8 | adiado | 82 | 100 |
| Dados vencidos | filtrado | filtrado | — | — |

A diversidade por faixa de preço favoreceu o item abaixo de R$ 50 na segunda posição. Evidência confiável também pode sustentar um diagnóstico desfavorável. Estes exemplos verificam regras e não demonstram conversão ou qualidade comercial. Calibrar com cliques, vendas, conversões e feedback real.

## Bloco J

`python benchmark_finds.py` usa Python 3.12.10, SQLite 3.49.1 em memória, Windows AMD64, relógio fixo, links de teste e canal simulado. Nenhuma chamada externa. Na simulação de oito anúncios, o filtro de promoções selecionou o produto popular caro e o item elegível nos dois motores. A coleção pediu dez e retornou cinco.

| Cenário | Nota de achadinho | Confiança |
|---|---:|---:|
| Cupom de primeira compra, estoque informado | 53 | 30 |
| URL de imagem sem metadados | 50,75 | 33 |
| Uma das duas lojas equivalentes | 48,5 | 44 |
| Item elegível nos dois motores | 48,5 | 33 |
| Item útil pelo tema sem desconto | 48,5 | 33 |

Preço elevado ficou fora da faixa temática. O item diferenciado indisponível ficou fora de ambos. A referência de imagem contribuiu apenas pela URL. O cupom permaneceu condicional. Não houve preenchimento artificial nem avaliação estética.

### Ciclo de 1.000 anúncios

Uma execução por modo, banco novo, uma categoria, metade dos anúncios com desconto, coleção de até dez, limite de dois envios simulados por categoria. Inclui gravação de observações, fila, seleção e entregas. O rastreamento contabiliza todas as instruções SQL, inclusive transações. A medição do Bloco I isolava apenas seleção e ranking.

| Modo | Segundos | Instruções SQL | Envios simulados |
|---|---:|---:|---:|
| disabled | 0,1474 | 7.548 | 2 |
| shadow | 0,2826 | 7.564 | 2 |
| active | 0,2820 | 7.586 | 2 |

Ambos os modos opcionais selecionaram dez, quatro também elegíveis para promoção. A leitura de associações e históricos foi agrupada. O custo adicional observado foi cerca de 135 ms por ciclo. Tempos locais não estabelecem capacidade em produção nem validam a eficácia comercial.
### K.10.11.2 — Dois feeds simulados

`python -m tests.benchmark_shopee_multi` no Windows, Python 3.12.10. Respostas HTTP simuladas por arquivos temporários de 22.249.357 e 198.213.822 bytes, sem gzip, intervalo zero, orçamento 300 s, 1 título temático a cada 20 IDs. A geração das entradas fica fora da medição.

Em uma execução, 13,172 s para ler 10.000 + 100.000 linhas, 109.524 IDs únicos, 476 sobreposições divergentes em sale_price e description (preenchimento sintético). 5.454 candidatos, 500 retidos, 4.954 fora do corte. Estado parcial pelo limite de candidatos. Repetição imediata em memória em 0,015 s, sem transferência. Sem medição de rede, banco, envio, memória máxima ou qualidade comercial real. Nenhuma inferência sobre os campos em conflito nos catálogos privados.
