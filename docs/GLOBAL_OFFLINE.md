# Global — simulação comercial offline

## Reprodução e escopo

Execute `python -X utf8 -m tools.global_offline` na raiz. O comando procura exclusivamente os dois CSVs autorizados em `feeds/` pelos tamanhos de 22.249.357 e 198.213.822 bytes. Exige uma correspondência por tamanho. Confirme a origem local, pois tamanho não autentica conteúdo. Gera `feeds/global_AAAAMMDD_HHMMSS.csv` em UTF-8 com BOM e separador ponto e vírgula, e imprime os totais em JSON. Use apenas saídas de uma execução concluída. O diretório é privado e ignorado pelo Git. Não publique o CSV. A referência é um resumo do identificador do anúncio. URLs, IDs originais, nomes de loja e descrições completas ficam de fora.

Testes direcionados com `python -m unittest tests.test_global_offline tests.test_shopee_merge tests.test_shopee_multi`. Nenhum comando precisa de rede, credenciais, banco ou IA.

O script lê duas vezes os arquivos em fluxo, com teto de 256 MiB e 150 mil linhas por arquivo, e 600 s por execução. Mantém em memória índices de hashes proporcionais ao número de anúncios. Reutiliza `shopee_multi.consolidate` e `MultiFeed.resolved`, incluindo `shopee_merge.Comparison`. A assinatura integral só indica o que comparar. Processa os registros consolidados em blocos de 250, escolha técnica desta medição. A avaliação individual usa a qualidade documental e a confiança local do motor, com estoque desconhecido e histórico vazio. Não concede crédito por recência nem cria identidades. A simulação não executa a admissão de produção.

## Resultado com os arquivos de 15/12/2026

110.000 linhas, 109.524 anúncios únicos, 476 compartilhados, zero conflitos entre arquivos. Tempo de 114,66 s no Windows e pico de memória residente do processo de 78 MiB. Uma execução, incluindo leitura, classificação e escrita das linhas. 109.524 referências distintas conferidas.

| Prioridade | Correspondências | Triagem documental sem alerta | Rotas híbridas padrão | Entre os 500 |
|---|---:|---:|---:|---:|
| Prioritária | 5.100 | 2.313 | 128 | 21 |
| Alta | 924 | 427 | 188 | 53 |
| Baixa | 2.370 | 1.702 | 12 | 2 |
| Só ótimo preço | 1.387 | 697 | 33 | 0 |
| Fora | 99.743 | — | 1.447 | 424 |
| Total | 109.524 | 5.139 | 1.808 | 500 |

A comparação lateral usa `Settings()`, as rotas híbridas do repositório, a nota mínima padrão e a mesma ordenação documental por validade, conflitos, qualidade, relevância e chave. Não lê configurações privadas. Os 2.127 candidatos do diagnóstico anterior vieram de outra execução e não foram reproduzidos aqui. Dos 9.781 anúncios no Global, 361 passaram pelas rotas padrão e 76 ficaram entre os 500. Assim, 9.420 ficaram fora já na descoberta e outros 285 no corte. Nenhuma dessas perdas mede vendas ou qualidade comprovada.

### Funil e decisões

1. Das 109.524 referências, 9.781 tiveram correspondência temática. As 99.743 restantes incluem casos ambíguos. Nenhuma das 36 categorias está bloqueada.
2. 60 anúncios usados foram rejeitados na simulação, sendo 43 smartphones e 17 fora do catálogo. Por precedência da rejeição, o CSV tem 99.726 FORA, 60 REJEITADO e 9.738 REVISAO.
3. Dos 9.738 em revisão, 8.969 declaram condição nova. Outros 105 têm indício indireto e 664 permanecem desconhecidos.
4. Entre os 8.969, restam 5.139 sem alertas de preço por opção nem conflito documental detectado. Destes, 697 dependem ainda da comprovação de ótimo preço. Não há piso de preço ou desconto histórico aprovado.
5. Todos os 9.738 têm evidências insuficientes para recomendação automática. Autenticidade, qualidade física e atualidade continuam pendentes. A triagem não libera envio. Entre os motivos sobrepostos estão 3.318 preços sem vínculo individual com opções, 803 conflitos documentais, 269 pistas de tensões múltiplas, 100 de capacidades múltiplas e 57 divergências de contagem entre IDs e nomes.

### Cobertura das 36 categorias

O catálogo comercial é uma camada independente em `tools/global_catalog.py`. Prioridades foram definidas pelos sócios. Classificações são hipóteses por título, família e categorias da fonte. Cada anúncio ganha no máximo uma categoria. A coluna Novo exige declaração direta da fonte. Risco conta qualquer alerta de variante na categoria, inclusive em usados ou condição desconhecida. Triagem exige integridade, novo declarado e ausência de alertas de variante e de conflitos documentais. O rótulo Perfumes originais indica a categoria pretendida, sem verificar originalidade.

| Prioridade | Categoria | Total | Novo | Risco | Triagem |
|---|---|---:|---:|---:|---:|
| Prioritária | Fones sem fio | 171 | 158 | 100 | 59 |
| Prioritária | Tênis | 1.463 | 1.386 | 1.381 | 7 |
| Prioritária | Perfumes originais | 276 | 243 | 47 | 197 |
| Prioritária | Cosméticos e skincare | 2.498 | 2.339 | 545 | 1.811 |
| Prioritária | Produtos para academia | 692 | 591 | 357 | 239 |
| Alta | Teclados gamer | 29 | 27 | 7 | 20 |
| Alta | Notebooks convencionais | 45 | 43 | 33 | 10 |
| Alta | Mouses gamer | 37 | 37 | 14 | 23 |
| Alta | Controles | 21 | 17 | 5 | 12 |
| Alta | Power banks | 15 | 12 | 7 | 5 |
| Alta | Carregadores e cabos | 176 | 155 | 87 | 72 |
| Alta | Cafeteiras e air fryers | 177 | 174 | 104 | 71 |
| Alta | Panelas | 381 | 350 | 148 | 204 |
| Alta | Secadores de cabelo | 43 | 42 | 32 | 10 |
| Baixa | Mouses de escritório | 2 | 2 | 0 | 2 |
| Baixa | Webcams | 4 | 4 | 0 | 4 |
| Baixa | Fones com fio | 30 | 27 | 14 | 13 |
| Baixa | Microfones | 64 | 61 | 23 | 38 |
| Baixa | Caixas de som Bluetooth | 62 | 57 | 16 | 42 |
| Baixa | Facas de cozinha | 35 | 28 | 8 | 23 |
| Baixa | Barbeadores elétricos | 13 | 10 | 8 | 4 |
| Baixa | Bonés | 114 | 91 | 31 | 62 |
| Baixa | Produtos para pets | 2.046 | 1.829 | 336 | 1.514 |
| Só ótimo preço | Notebooks gamer | 8 | 8 | 4 | 4 |
| Só ótimo preço | Monitores | 95 | 93 | 30 | 63 |
| Só ótimo preço | SSD e RAM | 35 | 33 | 29 | 6 |
| Só ótimo preço | Placas de vídeo e processadores | 67 | 64 | 34 | 32 |
| Só ótimo preço | Consoles | 15 | 13 | 2 | 12 |
| Só ótimo preço | Smartwatches | 49 | 45 | 37 | 9 |
| Só ótimo preço | Projetores | 13 | 10 | 5 | 7 |
| Só ótimo preço | Smartphones | 86 | 41 | 36 | 5 |
| Só ótimo preço | Tablets | 21 | 19 | 18 | 2 |
| Só ótimo preço | Ferramentas elétricas | 435 | 415 | 166 | 254 |
| Só ótimo preço | Cadeiras gamer e escritório | 92 | 90 | 42 | 49 |
| Só ótimo preço | Robôs aspiradores | 20 | 19 | 0 | 19 |
| Só ótimo preço | Relógios convencionais | 451 | 436 | 202 | 235 |

### Evidências e limitações

- Condição no conjunto completo — 99.940 novos declarados, 1.173 novos inferidos por 100413, 8.351 desconhecidos e 60 usados. Não houve confirmação independente.
- Papel estimado — 11.672 principais, 7.867 acessórios, 1.178 peças e 88.807 indeterminados. No Global são 9.562 principais, 204 acessórios e 15 peças. Conferir manualmente as classificações, inclusive itens adicionais citados no título.
- Identificação — zero marcas próprias e zero modelos explícitos confirmados. Há 184 pistas aproveitáveis de compatibilidade e 152 de modelo. A lista de marcas complementares continua pendente. Nomes de opções não identificam automaticamente o modelo.
- Variantes — 2.381 desalinhamentos ao separar IDs e nomes por barra vertical e 33.672 alertas de variante no total. Várias opções podem ter o mesmo preço. A ausência de associação individual exige verificação. A detecção textual de capacidade também pode capturar RAM e armazenamento na mesma descrição.
- Pistas técnicas — tensão em 2.695, capacidade em 331, material em 4.327 e medida ou embalagem em 2.957. Usam os [indícios do diagnóstico](SHOPEE_ATTRIBUTES.md), sem atribuição à identidade canônica. N3 disponível em 93.373, incluindo 7.041 no Global.
- Notas válidas acima de zero — 109.495 de produtos e 100.000 de lojas. No Global, 4.649 notas de produto iguais a 5 sem volume confirmado. Curtidas ficam fora da avaliação. A nota da loja não comprova legitimidade.
- No Global, qualidade documental média de 31,73/100 e cobertura média de 32,81%. A confiança local ficou em 11/100 em todos os anúncios, insuficiente para diferenciar candidatos neste recorte. Os atributos experimentais são mostrados separadamente, sem mudar os pesos.
- Foram ocultados 427 títulos no Global por precaução. Nenhum rótulo de categoria autoriza publicação. Revisar por amostra estratificada e medir falsos positivos e negativos antes de calibrar a política.
