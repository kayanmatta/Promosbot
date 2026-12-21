# Calibração humana do Global

## Fluxo privado e reproduzível

A amostra local `feeds/avaliacao_1011.csv` usa a seed 1011 sobre `global_20261215_162811.csv`. O arquivo `feeds/descoberta_1011.csv` cruza as duas regras, a categoria e a prioridade. Os arquivos permanecem ignorados. Para reproduzir em outra pasta de trabalho com as mesmas entradas, execute `python -X utf8 -m tools.calibrate_global --seed 1011 --generate`. A ferramenta recusa sobrescrita. Outra seed produz outros arquivos.

1. Visualize com `python -X utf8 -m tools.calibrate_global --block 1` até `--block 10`. Cada bloco contém três anúncios de cada prioridade sem os alertas da triagem, quatro com alertas e quatro fora do catálogo. Os 20 casos fora com pista textual incluem menções incidentais, os outros 20 são controles. Não são falsos negativos comprovados.
2. Trabalhe em cópias privadas independentes para os dois avaliadores. Abra como texto UTF-8 separado por ponto e vírgula. Preserve referências, ordem, cabeçalho e evidências. Edite só as oito últimas colunas. Sugestão de vocabulário para decisão — recomendar, revisar, rejeitar, fora. Registre categoria correta, desejabilidade, identidade, autenticidade, qualidade e oportunidade separadamente. Use desconhecida quando necessário. Justifique sem incluir dados pessoais, links ou segredos.
3. Com a cópia preenchida no caminho da amostra, execute `python -X utf8 -m tools.calibrate_global --archive A` ou `--archive B`. Cada execução cria outro JSONL datado, só com avaliações iniciadas. Mantenha a cópia original vazia para o segundo revisor. Os campos em branco viram nulos. O arquivo registra versão, fonte, referência, seed, avaliador, observação e opinião separadas. A marca verified permanece falsa. A ferramenta não altera classificações.
4. Para regressões futuras, comparar por referência e versão da entrada, reconciliar discordâncias e criar casos sintéticos revisados. Desejabilidade não comprova autenticidade, qualidade física ou preço vantajoso. Não versionar registros reais.

## Método e limitações

Reutilização das linhas da simulação com junção por hash do anúncio. Uma leitura sequencial dos dois catálogos por geração recupera dados ausentes apenas para o Global e reservatórios externos de até 1.500 por grupo. Não há nova coleta, banco ou reexecução do ranking completo. São verificados preço, qualidade documental e totais da referência. O cenário usa os padrões de Settings(), sem ler o ambiente privado. A amostra equilibra repetição de vendedor, categoria, família ou subcategoria e faixas de preço (limites em R$ 50, 100, 250, 500 e 1.000). O sorteio resolve empates. Casos sem título legível e a categoria externa Shooting Survival Games ficam fora do sorteio. Amostra deliberadamente balanceada, inadequada para estimar prevalência sem ponderação.

Sem alerta significa novo declarado, sem conflito documental ou risco de variante identificado. Ainda exige revisão comercial. O título é sanitizado e limitado a 512 caracteres, e as variantes a 320. O preço é o do arquivo. Preço anterior só aparece quando superior ao de venda. Histórico e vendas indisponíveis. Curtidas separadas. Ausência de fabricante explícito deixa marca declarada vazia. Elegibilidade corresponde às rotas antes do corte e da admissão.

## Descoberta por categoria

Cada anúncio conta uma vez. As duas rotas de `shopee_discovery.Routes.classify` param na primeira barreira. Consulta representa falha conjunta de busca e tema. Nota reúne a barreira comum abaixo de 4,5 (303, incluindo três notas zero). Categoria reúne categoria de promoção e tema incompatível. Veto agrega 14 exclusões globais em promoções com tema incompatível, duas em achadinhos com consulta incompatível e uma nas duas rotas. Faixa reúne consulta incompatível e preço fora da faixa temática. Passam 348 por promoções e 13 por achadinhos, sem sobreposição.

| Categoria | Consulta | Nota | Categoria | Veto | Faixa | Passam |
|---|---:|---:|---:|---:|---:|---:|
| Fones sem fio | 36 | 9 | 0 | 4 | 0 | 122 |
| Tênis | 1430 | 33 | 0 | 0 | 0 | 0 |
| Perfumes originais | 262 | 13 | 0 | 0 | 0 | 1 |
| Cosméticos e skincare | 2406 | 54 | 31 | 2 | 0 | 5 |
| Produtos para academia | 668 | 24 | 0 | 0 | 0 | 0 |
| Teclados gamer | 26 | 2 | 0 | 0 | 0 | 1 |
| Notebooks convencionais | 3 | 1 | 1 | 3 | 0 | 37 |
| Mouses gamer | 36 | 1 | 0 | 0 | 0 | 0 |
| Controles | 21 | 0 | 0 | 0 | 0 | 0 |
| Power banks | 11 | 0 | 0 | 3 | 0 | 1 |
| Carregadores e cabos | 116 | 3 | 0 | 4 | 1 | 52 |
| Cafeteiras e air fryers | 69 | 4 | 6 | 1 | 0 | 97 |
| Panelas | 370 | 9 | 0 | 0 | 2 | 0 |
| Secadores de cabelo | 39 | 4 | 0 | 0 | 0 | 0 |
| Mouses de escritório | 2 | 0 | 0 | 0 | 0 | 0 |
| Webcams | 4 | 0 | 0 | 0 | 0 | 0 |
| Fones com fio | 27 | 2 | 0 | 0 | 0 | 1 |
| Microfones | 54 | 2 | 0 | 0 | 0 | 8 |
| Caixas de som Bluetooth | 61 | 0 | 0 | 0 | 0 | 1 |
| Facas de cozinha | 30 | 3 | 0 | 0 | 0 | 2 |
| Barbeadores elétricos | 13 | 0 | 0 | 0 | 0 | 0 |
| Bonés | 109 | 5 | 0 | 0 | 0 | 0 |
| Produtos para pets | 1980 | 66 | 0 | 0 | 0 | 0 |
| Notebooks gamer | 3 | 0 | 0 | 0 | 0 | 5 |
| Monitores | 84 | 10 | 0 | 0 | 0 | 1 |
| SSD e RAM | 33 | 0 | 0 | 0 | 0 | 2 |
| Placas de vídeo e processadores | 64 | 2 | 0 | 0 | 0 | 1 |
| Consoles | 14 | 0 | 0 | 0 | 0 | 1 |
| Smartwatches | 48 | 1 | 0 | 0 | 0 | 0 |
| Projetores | 9 | 3 | 0 | 0 | 0 | 1 |
| Smartphones | 56 | 8 | 0 | 0 | 0 | 22 |
| Tablets | 21 | 0 | 0 | 0 | 0 | 0 |
| Ferramentas elétricas | 420 | 14 | 1 | 0 | 0 | 0 |
| Cadeiras gamer e escritório | 85 | 7 | 0 | 0 | 0 | 0 |
| Robôs aspiradores | 18 | 2 | 0 | 0 | 0 | 0 |
| Relógios convencionais | 430 | 21 | 0 | 0 | 0 | 0 |
| Total | 9058 | 303 | 39 | 17 | 3 | 361 |

| Prioridade | Consulta | Nota | Categoria | Veto | Faixa | Passam |
|---|---:|---:|---:|---:|---:|---:|
| Prioritária | 4802 | 133 | 31 | 6 | 0 | 128 |
| Alta | 691 | 24 | 7 | 11 | 3 | 188 |
| Baixa | 2280 | 78 | 0 | 0 | 0 | 12 |
| Só ótimo preço | 1285 | 68 | 1 | 0 | 0 | 33 |

O filtro comum de nota e a faixa atendem aos critérios atuais. Nota sem volume não comprova baixa qualidade. Revisar manualmente os 17 vetos, inclusive colisões com a lista do Global. Os 9.097 casos de consulta/tema ou categoria são perda potencial de cobertura, não oportunidades aprovadas. Dos 43 usados do Global, cinco falharam por nota, 19 por consulta e 19 passaram. A descoberta não assegura condição nova.

## Identidade e confiança

A média documental dos 9.781 foi conferida com `product_quality.evaluate`. Médias por dimensão, com o respectivo peso — identificação 4,6519 (20%), especificações 0,2508 (20%), variante 0 (15%), conteúdo 99,8533 (25%), avaliações 0 (10%), classificação 57,8213 (10%). Resultado após arredondamento individual de 31,73/100. Algumas famílias simples usam categoria e subcategoria para identificação. Conteúdo preenchido responde por cerca de 24,96 pontos.

`ranking.confidence(local_file=True)` conta apenas procedência em nove dimensões. Atualidade, observação direta, amostra histórica, cobertura temporal, fontes independentes, identidade forte, estoque e custo total ficam desconhecidos. Arredondar 100/9 produz 11. Este indicador não diferencia os produtos desta entrada.

`shopee_evidence.enrich` reconhece campos explícitos e pares nome/valor. Os CSVs não trazem marca e modelo próprios diretamente. Os códigos de atributos ainda carecem de mapeamento validado. A simulação mantém compatibilidade, pistas textuais e opções separadas. A confiança de identidade é calculada a partir de `identity.normalized(p)`, sem promover essas pistas. Não há evidência de que baixar limites resolva a lacuna. Validar primeiro compatibilidade, variantes, códigos e a aplicabilidade das especificações por família.
