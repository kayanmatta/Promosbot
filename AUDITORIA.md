# Auditoria e validação — KW PROMOS V23.3

Base: KW-PROMOS-COMPLETO.zip recebido pelo proprietário, versão V23.2.
A distribuição é uma cópia independente consolidada; não altera o ZIP original.

## Preservado
- Motor Python, SQLite, deduplicação, filas, estados de entrega incerta, políticas das 36 categorias, histórico de preços, curadoria, formatadores, controles de destino e integridade.
- V23/V23.1/V23.2, fontes RSS/Telegram autorizadas e integração local Pega-Oferta opcional, módulos Shopee e Amazon, Baileys e Telegram.
- Extensão Edge e fluxo oficial de lotes, ferramentas administrativas, documentação e testes existentes, atribuições de licença MIT do Pega-Oferta.
- Frontend próprio, login/MFA e landing. Inclui exportação estática nova do painel; não contém dependências instaladas.

## Removido somente da cópia distribuída
- Três feeds CSV históricos (246 MB descompactados): dados locais e dispensáveis para o código; mantenha os originais no computador.
- Capturas de telas e exportação anterior do painel, substituída por uma nova compilação.
- Um backup de autenticação do WhatsApp: material sensível não deve ser enviado. Por precaução, revogue vinculações que possam ter sido expostas e faça novo pareamento privado se necessário.
- Lock do banco, cópia de depuração, caches Python, node_modules, .next e arquivos intermediários.

## Alterações
- Coleta ML isolada, diagnóstico comum e modo de operação explícito; sinais não se transformam em preços ou anúncios aprovados. Históricos persistidos apenas na coleta sem envio ou no motor real.
- Famílias de catálogo ML de Telegram/RSS não são descartadas: entram como sinais, nunca são tratadas como ID de anúncio.
- Novo quadro de prévia privada na aba Automação, gravado pela coleta isolada.
- Exemplos de parâmetros V23 em .env.example, atualização local com manifesto e backup, contexto Docker ampliado para módulos importados pelo motor.

## Verificação
- Testes núcleo: 814 executados, todos aprovados (incluindo 7 novos testes).
- Testes JavaScript da ponte Edge e OAuth: 8 aprovados.
- Python compileall e sintaxe dos scripts WhatsApp: aprovados.
- npm ci e build Next.js: aprovados, incluindo rota /automacao.
- Testes administrativos: executados com dependências presentes no ambiente; não se presumem as versões de produção do Windows.
- Nenhuma coleta real, uso de credenciais, login, conversão comercial, envio real ou compra foi efetuada. Docker não foi construído/testado.
- Os módulos legados foram conservados quando documentação, testes ou operações os referenciam. Não removemos código sem prova de que era descartável.

## Bloqueios comerciais
Os parâmetros de rastreamento não comprovam atribuição. A solução não fornece um endpoint real de conversão de afiliados ML nem uma nova autorização comercial: as integrações existentes precisam de credenciais e permissões reais. O piloto de envio é simulado nos testes. A prévia não autoriza publicar e não substitui conferência de preço, disponibilidade, vendedor, histórico e condições. A automação completa depende desses bloqueios externos.
