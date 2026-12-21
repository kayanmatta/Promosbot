# KW PROMOS V23.1 — Mercado Livre

## Instalação sobre V23
Pare bot/painel e faça backup. Extraia o pacote diretamente na raiz do projeto, sem substituir o .env ou o banco. Execute:
```powershell
python -m unittest tests.test_ml_v231 tests.test_v23 -v
python -m kw_ml_v231
python main.py --once --dry-run
```

A CLI imprime apenas indicadores de configuração, sem credenciais, acesso remoto, leitura de banco ou publicação. Se publicar efetivamente, mantenha as regras de V23 e os destinos existentes. Recompile o painel em admin/web com npm ci e npm run build.

## Mudanças
- Na API oficial, resultados de busca são apenas candidatos. A consulta individual precisa confirmar anúncio direto, preço, vendedor, estado ativo, produto novo, disponibilidade, moeda e ausência explícita de variantes. Só observações verificadas entram no histórico, inclusive preços sem desconto, e na curadoria. Respeita o orçamento e gira os IDs verificados entre ciclos.
- Sem acesso à API oficial próprio, pode ser usado um catálogo comercial **real e autorizado**, configurado uma única vez. A lista fornece observações explícitas; a consulta individual revalida antes da conversão. Tokens nunca são exibidos no painel.
- O conversor existente é obrigatório para ML: valida novamente preço, preço de referência, anúncio, condição, vendedor, título, atributos e termos, além de etiqueta, ferramenta e destino do link oficial. Nunca publica uma URL sem ref oficial.
- Erros HTTP 401/403/429 na consulta ou conversão interrompem novas tentativas daquela etapa no ciclo. Não há contorno de bloqueios. As demais categorias, admissão, histórico, cooldown, dedupe e transportes não são alterados.

## Contrato opcional do provedor autorizado
Definir KW_V23_ML_VERIFIED_API_URL e KW_V23_ML_VERIFIED_API_TOKEN no .env **somente** após obter acesso legítimo para coleta comercial e redistribuição. O endpoint HTTPS não deve ter query. GET com Bearer retorna uma lista de objetos; GET com ?external_id=MLB... e mesmo cabeçalho retorna um único objeto, com o preço e estoque atuais. Exemplo fictício, para desenvolvimento do contrato (não é uma oferta real):

```json
{
  "id": "MLB123456789",
  "title": "Fone de ouvido sem fio Bluetooth Sony WH-1000XM5",
  "url": "https://produto.mercadolivre.com.br/MLB-123456789-fone",
  "price": 50,
  "original_price": 100,
  "currency_id": "BRL",
  "condition": "new",
  "status": "active",
  "variations": [],
  "seller": "123",
  "identity": {"brand": "Sony", "model": "WH-1000XM5"},
  "observed_at": "2026-12-18T00:00:00Z",
  "availability": {"state": "available", "origin": "authorized", "confidence": "verified", "checked_at": "2026-12-18T00:00:00Z"}
}
```
Não aceitar preço por faixa, opção incerta, oferta sem vendedor ou observação de mais de 30 min. O provedor não deve emitir registros com evidência não confirmada. O catálogo não é conversor de link; manter o contrato KW_V23_ML_CONVERTER_URL/TOKEN da V23. O próprio afiliado não precisa inserir produtos ou aprovar cada oferta. Configuração não é homologação.

## Limitação atual
O histórico do projeto registra negativa do suporte à finalidade de afiliados para os endpoints oficiais de consulta (chamado 503233232), e a revisão sem resposta conclusiva. Não altere ML_API_ENABLED para true com base somente na aprovação do aplicativo. O novo contrato permite conectar um fornecedor autorizado sem depender dessa API, mas não cria um fornecedor ou autorização. A conversão oficial de afiliado segue pendente de integração autorizada. Não foi executado acesso real, geração real de link ou envio. Não alteramos Shopee ou Amazon nesta atualização.

## Verificações locais
790 testes Python da suíte principal (incluindo 9 casos V23.1), 8 testes Node de protocolo passaram. A suíte completa do admin continua sem dependências pyotp/segno/argon2 neste ambiente. O build frontend não foi executado: npm ci --offline retornou ENOTCACHED (use-sidecar). Valide a compilação na instalação Windows já funcional. A API de diagnóstico do painel é coberta pela suíte Python; o teste de publicações usa canal simulado.
