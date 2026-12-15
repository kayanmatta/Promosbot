# Visão do produto

Construir uma plataforma própria de descoberta, curadoria, publicação, monetização e marketing de promoções. A pessoa escolhe um grupo por interesse e recebe ofertas com preço, condições e origem verificáveis. A equipe acompanha cada publicação desde a observação de preço até a comissão confirmada, quando disponível.

## Ponto de partida implementado

O bot em Python alterna buscas, normaliza categorias, monitora IDs nas respostas recebidas e respeita orçamentos por fonte. Coleta anúncios, filtra e ordena ofertas, registra histórico por anúncio no SQLite e controla entregas por destino. Há integração em código com Telegram e WhatsApp, inclusive um worker Node.js. A validação local de links não comprova atribuição. Consulte [arquitetura](ARCHITECTURE.md) e [afiliados](AFFILIATES.md).

O motor de achadinhos já avalia observações locais com ranking próprio e forma coleções temáticas opcionais. O padrão continua desabilitado. O PromosBot Admin poderá revisar temas e evidências, o Public poderá exibir coleções aprovadas e o Studio poderá usar imagens após conferir os direitos. Essas interfaces são propostas. Auditoria independente, validação comercial e produção permanecem pendentes.

## Hipótese de lançamento

Um número comercial dedicado já foi adquirido para uso futuro. A hipótese é operar esse número com vários grupos especializados. Começar por **Hardware/Games**, **Celulares/Eletrônicos** e **Casa/Achadinhos**. Comparar interesse, frequência tolerada e retorno por grupo antes de ampliar. Baileys é não oficial e há risco de bloqueio. Avaliar alternativas autorizadas, suporte a grupos e custos antes de depender desse canal.

## Componentes planejados

| Componente | Experiência e critério de qualidade |
| --- | --- |
| Engine | Descobrir por categoria, comparar lojas e histórico do mesmo produto, aplicar cupons elegíveis e revalidar preço e disponibilidade antes da publicação. Explicar a pontuação. |
| Motor de achadinhos | Calibrar o ranking separado para itens baratos, curiosos, visualmente atraentes e com potencial de compra por impulso. Exibir preço atual mesmo sem referência confiável para alegar desconto. |
| Admin | Painel web autenticado para cadastrar e pausar grupos, definir categorias, horários, limites e pontuação mínima, inserir ofertas manuais e acompanhar integrações e filas. |
| Public | Site público com seleção de grupos, convites, grupos espelhados e páginas de produto por publicação. Exibir data, condições e aviso de expiração. |
| Studio | Montar carrosséis semiautomáticos para TikTok e Instagram. Selecionar tema, loja, faixa de preço e quantidade. Aplicar templates e exportar slides, legendas e hashtags. |
| Analytics | Associar campanhas e UTM a publicações, medir cliques, entradas confirmadas quando disponíveis, conversões, comissões e custos. Separar cliques em convites de adesões verificadas. |

## Fluxo editorial planejado

O curador escolhe uma seleção, revisa preços reais e condições e confirma direitos sobre as fotos. O carrossel começa com uma capa chamativa, apresenta produtos numerados e termina com uma chamada para o link na bio. Publicação manual inicialmente. Groq é uma opção para classificação e redação. Preços, descontos, estoque, cupons e comissões devem vir de dados verificáveis. Nunca inventar dados comerciais.

## Dependências externas

Atribuição e receita dependem de elegibilidade e relatórios dos programas. Entradas e conversões sem confirmação ficam como desconhecidas. Validar integrações, permissões de conteúdo e custos operacionais antes de projetar margem. As [fases](ROADMAP.md) orientam a execução e as [ideias](IDEAS.md) registram hipóteses sem compromisso de entrega.
