# KW Autopilot V19 — diagnóstico e descoberta contínua Shopee

## Problema confirmado

Em V18, `main.build_collectors` não registra Shopee (API, CSV ou URL genérica).
A descoberta oficial vive em `admin.discovery`, com catálogo API-only separado.
Com ML_API_ENABLED ausente (padrão false), nenhuma fonte comercial pode estar ativa.
Por isso 0 produtos / 0 erros não comprova que a API Shopee esteja com problema.

## Mudanças V19

- `main.py --once --collect-only` conserva o diagnóstico comercial sem gravar
  banco ou publicar. Acrescenta uma amostra da API Shopee, se
  SHOPEE_API_ENABLED=true, em seção explícita separada; informa se ML está
  desligado ou sem token estático. Até duas consultas, listType 0 e 2, página
  inicial de 20 registros cada, sem retentativa, sem mutação ou paginação.
- Deduplica IDs e descarta conflitos entre preço mínimo/máximo, anunciante,
  título ou destino. Usa a curadoria existente (36 categorias, prioridades,
  vetos de obsolescência e condição). Exibe até 10 amostras sem veto,
  com faixa de preço, não um desconto comprovado. Não importa essa amostra
  no histórico comercial, catálogo ou fila.
- `python -m admin.kw_discovery --once` executa uma rota adaptativa oficial,
  persistindo somente no catálogo privado admin/.catalog/discovery.sqlite.
- `python -m admin.kw_discovery --watch` repete em segundo plano enquanto
  o processo estiver ativo. Usa a própria Discovery, incluindo cache, rotação,
  paginação, pausa por modalidade e orçamento horário persistente compartilhado
  com o painel. Tem lock por scheduler headless e espera progressiva em erros.
  Sem Telegram, WhatsApp, renovação OAuth, alteração do .env ou envio.
- Para evitar dois agendadores, use **ou** o headless **ou** o painel
  `python -m admin serve --sources --auto`. O painel sem --auto pode consultar
  o mesmo catálogo. O orçamento e a trava de consultas são compartilhados;
  laboratórios e a amostra de --collect-only são independentes: interrompa a
  automação de descoberta antes de executar diagnósticos externos.
- Use o interpretador do ambiente virtual admin para o comando headless.
  Nenhuma dependência nova; nenhuma alteração de frontend ou schema comercial.

## Operação (PowerShell na raiz do projeto)

1. Parar os processos de coleta, descoberta e publicação antes da instalação.
2. Aplicar V19 sobre V18, com o instalador do pacote. Não reaplicar V18.
3. Testar amostra: `python main.py --once --collect-only`.
   O comando pode continuar mostrando 0 produtos no subtotal comercial; a
   seção Shopee apresenta os dados API em separado. Falha da amostra devolve
   código 1. --demo permanece inteiramente offline.
4. Testar rota persistente: `.admin.venvScriptspython.exe -m admin.kw_discovery --once`.
   Se a resposta for cached/empty ou orçamento indisponível, não forçar
   sucessivas consultas: respeitar o limite e a pausa existentes.
5. Somente após verificar o retorno: iniciar descoberta contínua com
   `.admin.venvScriptspython.exe -m admin.kw_discovery --watch`.
   Ctrl+C encerra o agendador. Alternativamente, já existe --auto no painel.
   Não inicia automaticamente com o Windows.

## Limites e próximos passos

API não comprova por si só autenticidade, condição nova, opção exata,
disponibilidade, desconto histórico ou cupom aplicável. Não usar o preço
mínimo de uma faixa como preço final. Link informado não comprova atribuição
de comissão. Shopee legado continua suspenso em main.run_cycle. As decisões
de V19 não são autorização de publicação. Para Mercado Livre, V18 mantém
OAuth e links oficiais, sem geração automática de links não autorizada.
A automação de envio depende de evidência, validação imediata do produto,
link próprio confirmado e piloto autorizado. Não copiar textos ou imagens
de grupos terceiros sem autorização.
