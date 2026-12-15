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
