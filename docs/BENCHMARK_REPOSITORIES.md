# Benchmark de código aberto para o painel privado da KW Promos

Inspeção estática de arquivos públicos em 16/12/2026. Os links abaixo fixam os
commits consultados. Não executamos código dos repositórios, não instalamos
pacotes nem importamos trechos. A ausência de uma função entre os arquivos
inspecionados não demonstra sua inexistência em outras versões.

## Proveniência e dependências

| Projeto e revisão | Licença encontrada | Dependências relevantes |
|---|---|---|
| [Pega Oferta](https://github.com/matheusmongarde/pega-oferta/commit/5ac1a8064c36728ca33fa71e2c1713328c39a263) `5ac1a80` | [MIT](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/LICENSE) | [Next.js, React, Zod, Lucide, Sharp, Playwright Core](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/package.json) e [Baileys, Pino, QRCode](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/servicos/whatsapp/package.json) |
| [Smart Affiliate Bot](https://github.com/acellesantos/smart-affiliate-bot/commit/5e196a33cc51b2acdc40300872078f20ba047e6b) `5e196a3` | Sem licença identificada na raiz. Não copiar | [Python, Requests, pandas, Selenium, Beautiful Soup, Pillow, pywin32](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/requirements.txt) |
| [Bot Ofertas Telegram](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/commit/90f6ec1cfe7896999ff25c57a690511bda9ef5dd) `90f6ec1` | [MIT](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/LICENSE) | [python-telegram-bot, Selenium, Beautiful Soup, lxml, python-dotenv](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/requirements.txt) |
| [Bot Achadinhos](https://github.com/vinniciusnascimento/bot-achadinhos/commit/c39ee681e70b67865c9e1be9067d793ca0aa8a54) `c39ee68` | ISC declarada no [manifesto](https://github.com/vinniciusnascimento/bot-achadinhos/blob/c39ee681e70b67865c9e1be9067d793ca0aa8a54/package.json), sem LICENSE na raiz. Não incorporar código | Node.js, googleapis, groq-sdk, node-cron, node-telegram-bot-api e dotenv |

“Adaptar” significa desenhar uma função equivalente com componentes próprios.
“Reutilizar” refere-se a módulos da KW Promos. Antes de qualquer incorporação
futura, conferir o arquivo, avisos de autoria, versão e licenças transitivas.

## Pega Oferta como principal referência operacional

| Fluxo e evidência no código | Decisão para KW Promos |
|---|---|
| [CentralGrupos, ConversaDoGrupo, Configurar](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/components/central-grupos.tsx) separam grupo, conexão, modo e ações. [GET, POST, PATCH e DELETE](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/app/api/grupos/route.ts) gerem o cadastro. | **Adaptar em M.5.** Destino WhatsApp autorizado, comunidade, regras e pausa. O painel escolhe um grupo cadastrado. Evitar digitação livre de destinatários e importação de conversas. |
| [conectarInstancia, atualizarCacheGrupos, agendarReconexao e enviarComPrazo](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/servicos/whatsapp/src/index.ts#L587) usam estado de sessão por instância, eventos de credenciais, consulta de grupos e prazo de envio. | **Manter nossa implementação.** Reutilizar `whatsapp-test/worker.mjs:connect/handle` e `notifiers.py:BaileysWorker.request`. Expor somente saúde e grupos autorizados por protocolo interno. Nenhum arquivo de sessão ou segredo no frontend. Baileys não oficial continua sujeito a bloqueio. Não adotar espelhamento de mensagens. |
| [motivoDescarte, triarGrupo](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/grupos.ts#L418) associam oferta e grupo, gravam status e motivo com inserção tolerante a repetição. [moverNaEsteira, melhoresDaFila, rodadaDeEnvios e esteiraUnica](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/grupos.ts#L578) sustentam a [EsteiraUnica](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/components/esteira-unica.tsx). | **Adaptar em M.3/M.6.** Uma decisão por destino com motivo e trilha de alterações. Projetar as entregas existentes em vez de duplicar a fila. Revisão não ressuscita vencidas ou UNKNOWN. |
| [coletarFonteRss, passaNosFiltros, jaExisteRecente e reservarDedup](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/coletor.ts#L108) combinam fontes e triagem. [notaOferta](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/nota-oferta.ts#L25) permite até 50 pontos de desconto. | **Manter nossa implementação.** `discovery.Planner`, `shopee_multi.consolidate`, `ranking.score`, `admission.decide`. Separar procedência, economia e demanda. Descartar pontuação dominada pelo desconto anunciado e fontes sem autorização. |
| [checarMonitor e executarCicloAutomacao](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/automacao.ts#L20) acompanham mínimo e alvo. Na falta de preço detectado há fallback para preço anterior. [registrarPrecoHistorico](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/db-v3.ts#L121) armazena a série. A [MonitorPage](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/app/%28painel%29/monitor/page.tsx) permite conferir itens individualmente. | **Adaptar em M.4.** Reutilizar `discovery.Watch`, `price_analysis.history`, `shopee_curation.prioritize`. Mostrar último sucesso, falha, alvo e janela. Nunca atualizar a data de observação com o preço antigo. |
| [extrairCodigoCupom e POST](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/app/api/cupons/capturar/route.ts) identificam código e loja em texto. [gerarLinkCurtoShopee](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/shopee-api.ts) e [converterLinkAfiliado](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/afiliado.ts) tratam conversão. | **Adaptar entrada em M.7.** Usar `commercial.Coupon/eligibility`, `pricing.calculate`, `affiliate.AffiliateLinkBuilder.build` e `destinations.allowed_url`. Código extraído permanece não confirmado. Usar apenas conversões autorizadas. |
| [checarTravas, dentroDaJanela, segundosParaProximoEnvio](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/disparador.ts#L374) aplicam janelas e espaçamento. | **Reutilizar** `storage.py:stage/claim/finish/resolve_unknown`, `main.py:retry_delay` e `revalidation.review`. Acrescentar políticas por destino no momento apropriado. Aguardar vagas e não prometer cadência fixa. |
| [auth.ts](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/auth.ts#L113) contém scrypt, controle de tentativas, conta inicial e cookie HttpOnly com SameSite e Secure condicionado à conexão. [urlPublica e fetchSeguro](https://github.com/matheusmongarde/pega-oferta/blob/5ac1a8064c36728ca33fa71e2c1713328c39a263/src/lib/rede-segura.ts#L69) verificam endereços e tratam redirecionamentos. | **Substituir o fluxo de instalação** por provisionamento privado das duas identidades. Manter proteções de rede locais. Não copiar autenticação nem depender apenas de cookies ou rede privada. |

## Outras referências

| Projeto e evidência | Decisão e equivalente |
|---|---|
| Smart Affiliate Bot — [selecionar_alvos_por_grupo](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/rastreador_ofertas.py#L1410), `processar_feed_mercadolivre`, `rastrear_lista_produtos`, `main` separam listas por grupo e loja. | **Adaptar** o conceito de perfil por comunidade em M.5. Reutilizar `discovery.Planner` e categorias. Uma coleta compartilhada, sem um navegador por grupo. |
| [atualizar_historico, carregar_cache, salvar_cache](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/rastreador_ofertas.py#L397) usam CSV e JSON. [analisar_historico](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/rastreador_ofertas.py#L2276) calcula média das últimas 90 linhas. | **Manter** `price_analysis.summarize` por dia e fonte, identidade do anúncio e SQLite. Noventa linhas podem representar poucos dias. |
| [rastrear_cupons](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/rastreador_ofertas.py#L2205), `validar_link_afiliado`, `gerar_link_afiliado`, [enviar_whatsapp_robusto](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/rastreador_ofertas.py#L2493) e [iniciar_bridge](https://github.com/acellesantos/smart-affiliate-bot/blob/5e196a33cc51b2acdc40300872078f20ba047e6b/TELEGRAM-WPP/telegram_bot.py) dependem de automação local. | **Descartar** controle de navegador e clipboard, sessões interativas e ponte automática entre plataformas. Manter os adaptadores autorizados e as permissões por destino. |
| Bot Ofertas Telegram — [iter_listing_pages e parse_listing](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/scraper.py), [collect_new_offers e send_queued_offers](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/jobs.py#L128), [get_send_interval](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/scheduling.py) e [main](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/bot.py#L104) separam verificações periódicas de busca e envio. | **Adaptar** a separação de cadências para M.6/N. Não importar Selenium ou copiar tempos. Respeitar orçamento de coleta e limites por destino. |
| [generate_offer_hash, add_to_queue e get_next_offer_from_queue](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/database.py#L130) usam hash e SQLite. A retirada exclui a linha antes do resultado do envio em jobs.py. | **Substituir** a retirada destrutiva pelas reservas atômicas existentes. Preservar deduplicação, tentativas, cooldown e recuperação. |
| [admin_only](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/commands.py#L21) restringe comandos por ID. [create_affiliate_link](https://github.com/joaomenkdev-cloud/Bot-ofertas-Telegram/blob/90f6ec1cfe7896999ff25c57a690511bda9ef5dd/ofertas/affiliates.py) monta parâmetros por loja. | **Adaptar** autorização por ação com identidade individual e auditoria. **Manter** validação local de destinos. Um parâmetro não confirma atribuição. |
| Bot Achadinhos — [callAPIShoppe](https://github.com/vinniciusnascimento/bot-achadinhos/blob/c39ee681e70b67865c9e1be9067d793ca0aa8a54/index.js#L42) usa productOfferV2 com termo sorteado e páginas de 50. [inserirLista](https://github.com/vinniciusnascimento/bot-achadinhos/blob/c39ee681e70b67865c9e1be9067d793ca0aa8a54/index.js#L135) atualiza Sheets. [main](https://github.com/vinniciusnascimento/bot-achadinhos/blob/c39ee681e70b67865c9e1be9067d793ca0aa8a54/index.js#L240) combina geração textual, Telegram e cron de 15 minutos. | **Manter** o cliente oficial existente e descoberta determinística por rota. **Descartar** planilha como fila, IA no envio e escolha aleatória. Reutilizar `tools/shopee_curate.py:discover/refresh`. |

No escopo lido dos dois bots Telegram não foi demonstrada uma central privada de
grupos WhatsApp equivalente à do Pega Oferta. Também não se confirmou nos três
projetos secundários um Radar com histórico por variante e procedência documental.
Não foram testados controles de acesso, entrega real, licenças de serviços ou
desempenho. Nenhuma técnica de evasão foi selecionada.

## Decisão para M.1

1. Validar uma única aplicação privada servida pelo backend Python, com HTML
   renderizado no servidor e JavaScript local mínimo. Avaliar FastAPI e templates
   antes de instalar. Manter Next.js como opção do roadmap, sem introduzir dois
   servidores de aplicação no primeiro incremento.
2. Restringir o acesso à rede privada e HTTPS. Provisionar exatamente duas
   identidades individuais com MFA ou passkeys por provedor de identidade
   validado. Sem cadastro, login público ou instalação pública. Conferir identidade
   e autorização no servidor a cada requisição. Sessões revogáveis, expiração,
   cookies Secure/HttpOnly/SameSite, CSRF, CSP, limites, auditoria e logout.
3. Entregar uma tela autenticada somente leitura de última rodada real, com
   data, avisos, candidatos e motivos. Ler a projeção privada por caminho fixo
   validado no servidor, paginar e escapar textos. Mostrar ausência de dados e
   erros reais. Sem servir feeds, expor caminhos, buscar URLs ou enviar mensagens.
4. Aceite: negar acesso anônimo, terceiro usuário, sessão expirada e revogada.
   Testar CSRF, escape de título, cache privado, isolamento da Landing e ausência
   de alterações na fila. Não abrir infraestrutura pública. Se for necessária
   persistência nova, propor migração antes da implementação.
