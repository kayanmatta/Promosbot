# Visão do produto

Construir uma plataforma própria de descoberta, curadoria, publicação, monetização e marketing de promoções. A pessoa escolhe um grupo por interesse e recebe ofertas com preço, condições e origem verificáveis. A equipe acompanha cada publicação desde a observação de preço até a comissão confirmada, quando disponível.

## Ponto de partida implementado

O bot em Python alterna buscas, normaliza categorias, monitora IDs nas respostas recebidas e respeita orçamentos por fonte. Coleta anúncios, filtra e ordena ofertas, registra histórico por anúncio no SQLite e controla entregas por destino. Há integração em código com Telegram e WhatsApp, inclusive um worker Node.js. A validação local de links não comprova atribuição. Consulte [arquitetura](ARCHITECTURE.md) e [afiliados](AFFILIATES.md).

O motor de achadinhos já avalia observações locais com ranking próprio e forma coleções temáticas opcionais. O padrão continua desabilitado. O PromosBot Admin poderá revisar temas e evidências, a Landing poderá exibir coleções aprovadas e o Studio poderá usar imagens após conferir os direitos. Essas interfaces são propostas. Auditoria independente, validação comercial e produção permanecem pendentes.

## Hipótese de lançamento

Um número comercial dedicado já foi adquirido para uso futuro. A hipótese é operar esse número com vários grupos especializados. Começar por **Hardware/Games**, **Celulares/Eletrônicos** e **Casa/Achadinhos**. Comparar interesse, frequência tolerada e retorno por grupo antes de ampliar. Baileys é não oficial e há risco de bloqueio. Avaliar alternativas autorizadas, suporte a grupos e custos antes de depender desse canal.

## Operação centralizada proposta

Dois sócios administram uma única operação. O nicho define o interesse da comunidade. Tecnologia, games, decoração, pets, eletrodomésticos, casa e cozinha, celulares e moda devem ser configuráveis sem mudar código. A estratégia determina como selecionar ofertas. Por exemplo, uma comunidade de cozinha pode receber promoções de eletrodomésticos e achadinhos de organização no mesmo grupo, com limites diferentes em outro canal.

Catálogo e coleta são compartilhados. Cada comunidade define fontes, temas, estratégia tradicional, de achadinhos ou híbrida, horários, limites e modo manual, semiautomático ou automático. Cada destino pode restringir essas regras. A distribuição inteligente deverá respeitar pausas, elegibilidade e histórico por destino. Grupos espelhados poderão ampliar a capacidade. SaaS permanece hipótese após validação comercial, sem multitenancy antecipada.

## Componentes do PromosBot

A Engine privada já funciona localmente. Admin e Studio serão exclusivos dos dois sócios. Communities e Analytics também serão privados. A Landing será a única superfície pública prevista no MVP.

| Componente | Experiência e critério de qualidade |
| --- | --- |
| Engine | Descobrir por categoria, comparar lojas e histórico do mesmo produto, aplicar cupons elegíveis e revalidar preço e disponibilidade antes da publicação. Explicar a pontuação. |
| Motor de achadinhos | Calibrar o ranking separado para itens baratos, curiosos, visualmente atraentes e com potencial de compra por impulso. Exibir preço atual mesmo sem referência confiável para alegar desconto. |
| Admin | Painel web autenticado para cadastrar e pausar grupos, definir categorias, horários, limites e pontuação mínima, inserir ofertas manuais e acompanhar integrações e filas. |
| Communities | Configurar comunidades, vários grupos e canais de WhatsApp e Telegram, convites, espelhos e regras independentes por destino. |
| Landing | Apresentar o projeto e levar o visitante ao convite escolhido. Futuramente, exibir coleções vinculadas a publicações com data, condições e aviso de expiração. |
| Studio | Montar carrosséis semiautomáticos para TikTok e Instagram. Selecionar tema, loja, faixa de preço e quantidade. Aplicar templates e exportar slides, legendas e hashtags. |
| Analytics | Associar campanhas e UTM a publicações, medir cliques, entradas confirmadas quando disponíveis, conversões, comissões e custos. Separar cliques em convites de adesões verificadas. |

## K.7 — KW Promos implementada localmente

PromosBot mantém o nome interno. A marca pública de Kayan e Wallace é KW Promos, com a assinatura “Promoções • Ofertas • Achadinhos”. O MVP é uma página estática com identidade visual própria, moderna, responsiva e pensada primeiro para celulares. Apresenta o projeto, explica a monetização por afiliados e inclui política preliminar. Contato comercial e revisão de privacidade aguardam os sócios. Sem cadastro, login público ou formulários desnecessários. Um marketplace completo fica fora do MVP.

1. O visitante escolhe uma comunidade pelo nome, ícone e descrição do nicho.
2. A página mostra apenas as plataformas com convite válido. Com uma opção, mostra só o botão correspondente. Sem convite, a comunidade visível aparece como “Em breve”.
3. O botão abre diretamente o convite de WhatsApp ou Telegram validado para aquela comunidade.

No K.7 a equipe revisa manualmente os dados públicos. A partir de M, o painel deverá controlar ordem, visibilidade e substituição dos convites. Em P, medir cliques por comunidade, plataforma e campanha. Adesão exige confirmação independente. A página poderá apresentar o projeto aos marketplaces, sem garantia de aprovação ou acesso técnico.

## Fluxo editorial planejado

O curador escolhe uma seleção, revisa preços reais e condições e confirma direitos sobre as fotos. O carrossel começa com uma capa chamativa, apresenta produtos numerados e termina com uma chamada para o link na bio. Publicação manual inicialmente. Groq é uma opção para classificação e redação. Preços, descontos, estoque, cupons e comissões devem vir de dados verificáveis. Nunca inventar dados comerciais.

## Dependências externas

Atribuição e receita dependem de elegibilidade e relatórios dos programas. Entradas e conversões sem confirmação ficam como desconhecidas. Validar integrações, permissões de conteúdo e custos operacionais antes de projetar margem. As [fases](ROADMAP.md) orientam a execução e as [ideias](IDEAS.md) registram hipóteses sem compromisso de entrega.
