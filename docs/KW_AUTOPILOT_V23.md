# KW PROMOS V23 — integração Pega Oferta

## Instalação
1. Pare o bot e painel; faça backup do projeto e banco. Extraia o ZIP sobre a pasta da V22, mantendo diretórios existentes. Não há banco, .env, tokens, sessão WhatsApp ou dependências no ZIP. Não exclua sua pasta atual.
2. Acrescente **somente** as variáveis necessárias de .env.v23.example ao seu .env. Mantenha as regras e credenciais atuais. V23 é opt-in: KW_V23_ENABLED=true, REQUIRE_AFFILIATE=true, ADMISSION_MODE=active. KaBuM fica suspensa com V23 habilitada, sem eliminar dados históricos ou suporte legado da V22.
3. Configure, uma única vez, as fontes autorizadas e os serviços oficiais que realmente possui. Não é preciso copiar links de ofertas, importar lotes ou aprovar itens da operação habilitada.
4. Execute **python -m unittest discover -s tests -t .** e, para diagnóstico sem publicação, **python main.py --once --dry-run**. Para operação contínua use o comando normal, **python main.py**, com canais e credenciais existentes. Só o operador pode autorizar a ativação real; os testes neste pacote não enviam mensagens.
5. Atualize o painel: na pasta admin/web, npm ci e npm run build. Inicie o admin conforme admin/README.md. A página **Automação V23** mostra o estado configurado e último ciclo real, contagens de sinais, links, fila, publicações confirmadas/entregas incertas. Não contém credenciais, links captados ou ações que disparem ofertas.

## Módulos incorporados (Pega Oferta 1.4.1, MIT)
- Captura de posts públicos autorizados Telegram e RSS, texto/âncoras, filtragem de data, dedupe por evento, rotação das fontes, orçamento e bloqueio de redirecionamento inseguro.
- Normalização de URLs, ASIN Amazon, shop/item Shopee, anúncio MLB, resolução de encurtadores conhecidos e card destacado da vitrine ML. Um departamento/vitrine genérica ou variante não identificada não é uma oferta.
- Conversão Amazon a partir do ASIN e tag própria; Shopee generateShortLink assinado SHA256 usando orçamento horário compartilhado com admin. Não reutiliza links curtos recebidos nem recorre a UTM como prova de afiliação.
- Pipeline em main.py: coleta regular + sinais externos, validação independente por anúncio, regras comerciais existentes, conversão, curadoria, dedupe, fila, transportes e monitoramento KW. V22 sem a flag continua como antes.
- Atributos e condições só são aceitos de catálogo independente; preço/estoque/cupom captado no post nunca entra na publicação. Apenas novos, categorias Global vigentes, obsoletos e indícios de réplica bloqueados, política estrita de evidência, histórico e disponibilidade; nenhuma frequência ou volume é forçada. A classificação Global permanece nos módulos existentes.
- API admin autenticada GET /api/automation e página Next.js /automacao.

## Limites reais e configuração dos marketplaces
**Mercado Livre.** O Pega Oferta considera suficientes matt_word/matt_tool; não gera um ref oficial. O KW não adota essa suposição. Para automação comercial configure ML_API_ENABLED, OAuth existente e uma integração oficialmente autorizada de conversão, via KW_V23_ML_CONVERTER_URL / KW_V23_ML_CONVERTER_TOKEN. O endpoint HTTPS deve implementar POST com Authorization: Bearer <token> e Content-Type: application/json.
Corpo JSON: url, external_id, account, tool. Resposta JSON: {"external_id":"MLB...","affiliate_url":"https://www.mercadolivre.com.br/social/..."} com referência emitida pelo gerador oficial, não construída por adivinhação. KW consulta o item oficial, compara preço, condição, estoque e identidade, valida conta/tool/ref e resolve o card destacado para o mesmo anúncio. URLs de catálogo e variantes não demonstradas são bloqueadas. **Não há esse provedor no código Pega Oferta nem no ZIP V22.** Não é criada uma API ML fictícia; o adaptador aguarda uma URL de provedor real. Nenhuma comissão está comprovada. Sem conversor autorizado, descoberta continua e publicação ML permanece bloqueada.

**Shopee.** SHOPEE_API_APP_ID, SHOPEE_API_SECRET, SHOPEE_API_ENABLED=true habilitam a API de afiliados quando disponíveis. A API oficial de afiliados usada pela V22/Pega não atesta sozinha estoque, condição e opção de compra; KW_V23_SHOPEE_VERIFIED_API_URL precisa apontar para uma fonte automatizada legítima que forneça tais evidências. O KW usa API oficial para confirmar a identidade e faixa de preço (só valor único), depois gera o link curto com sua conta e sub-ID KW. Sem fonte independente, Shopee fica somente no fluxo de descoberta existente (python -m admin.kw_discovery --watch) e não envia.

**Amazon.** Usa AMAZON_GENERIC_API_URL autorizado e AMAZON_TAG; Pega ASIN/tag sem tracking herdado. A fonte precisa fornecer prova atual da oferta. Não foi incluído um raspador de preço da Amazon nem uma API Amazon fictícia.

### Contrato JSON do catálogo independente (Amazon/Shopee)
Endpoint HTTPS configurado uma vez; retorna lista ou objeto items / results contendo produto com id, title, url, price, original_price, currency_id="BRL", condition="new", observed_at ISO 8601 com fuso, availability={"state":"available","origin":"<origem>","checked_at":"<mesmo observed_at>","confidence":"verified"}. Pode fornecer dados de identidade, vendedor, promoção e termos usando os contratos comerciais já existentes. Sem condição/estoque/timestamp explícitos, ou se idade superior a 30 min, não publica. Shopee: id do item ou shop:item, URL direta do anúncio, sem seleção de variante não confirmada. A fonte deve representar realidade verificada pelo provedor, não incluir sinais de concorrentes como prova. O KW não tem credenciais para testar um fornecedor real.

## Testes
- 767 testes da V22 passaram antes das mudanças.
- Os testes V23 incluem fonte pública simulada, consulta oficial independente, conversão simulada de ML e fila real com canal simulado, deduplicação, Amazon, assinatura Shopee, ausência de evidência, PS4, estoque, fonte não autorizada, links maliciosos e telemetria.
- Nenhuma publicação real, autenticação ou comissão foi validada. Não foram executadas requisições reais.
- O ambiente não contém dependência Python pyotp da administração; a suíte admin completa não pôde importar oito módulos. A instalação offline do frontend falhou (pacotes npm ausentes no cache) e seu build/browser check não foi executado. Instale as dependências declaradas e faça o build local.
- Alguns arquivos de fonte e empacotamento que faltavam no ZIP V22 (auth admin, permissões de sessão, HTML da extensão, ícones, templates e Dockerfile) foram recuperados da última base V21 rastreada do mesmo projeto, sem acessar dados/segredos. As implementações específicas V22 foram mantidas.

Resultado da suíte final: 781 testes Python (767 anteriores + 14 V23), e 8 testes Node de protocolos existentes. Os testes de administração/import/frontend relatados acima não estão incluídos nesses números.
