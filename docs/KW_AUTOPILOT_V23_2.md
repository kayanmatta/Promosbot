# KW PROMOS V23.2 — captação automática pelo Pega-Oferta local

## Instalação e configuração (uma vez)
Pare o KW, faça backup, extraia o ZIP diretamente na raiz do projeto, sem substituir .env, banco ou sessões. Mantenha o Pega-Oferta rodando em localhost:3000, como no painel do operador.

1. No Pega-Oferta, abra **Conexões → API do Sistema & Tokens**, crie um token dedicado chamado **KW PROMOS**. O valor integral aparece uma única vez.
2. No .env do KW, mantenha as configurações existentes e adicione `KW_V23_PEGA_TOKEN=...` (valor po_live_... gerado no próprio Pega) e `KW_V23_PEGA_PORT=3000`. A flag KW_V23_ENABLED=true deve permanecer ativa. Não compartilhe o token. Revogue-o no Pega se parar de utilizar a integração.
3. O KW só faz GET, embora o token do Pega possa ter outras permissões. Não há mudança de conta, fonte ou grupo pelo conector. Se o KW for publicar em um grupo, mantenha o envio automático do Pega desativado para esse mesmo destino a fim de evitar duplicatas. Escolha somente uma ferramenta de publicação.

```powershell
python -m unittest tests.test_pega_local -v
python -m kw_pega_local
python main.py --once --dry-run
```

A CLI kw_pega_local consulta a instância local e imprime apenas contagens, sem buscar sites externos, abrir o banco de produção ou publicar. Se state=ok e pega_received>0, a comunicação funciona; pega_usable_hints conta entradas aproveitáveis dentro de 30 minutos. Se pega_outside_window>0, as ofertas podem estar antigas e não serão liberadas. ml_catalog_family indica que um produto de catálogo não identifica vendedor/anúncio específico. needs_resolution conta links que precisam de resolução no ciclo completo. Códigos 401 indicam token inválido/revogado; outros erros podem indicar que o Pega não está aberto na porta configurada. Não envie credenciais pelo chat.

O ciclo normal `python main.py` passa a fazer a captação automaticamente sem copiar produtos, importar JSON ou aprovar itens manualmente. A opção de diagnóstico `--dry-run` mostra a contagem V23 sinais e não grava na base de produção, não converte links, não envia mensagens. No ciclo real os sinais desduplicados são persistidos no Radar como não verificados. O painel Automação mostra a fonte, as contagens e erros; após atualização, recompile admin/web conforme instalação anterior.

## Contrato e segurança
O código original Pega (package.json 1.4.1; rodapé do painel v4.0) implementa GET /api/v1/ofertas retornando {"ofertas":[...]} com os 50 registros mais recentes e autenticação Bearer. KW utiliza estritamente HTTP GET em 127.0.0.1, caminho fixo, porta local configurável, sem proxy/redirecionamentos, limite de 2 MiB e prazo limitado. O token fica na configuração local, não em logs, SQLite ou chamadas externas. Não faz POST, não altera filas do Pega, não importa sessões.
- Só registros novos/recentes, não exemplificativos e não descartados.
- A URL original tem preferência. Se for agregador externo, a URL de afiliado do registro pode entrar unicamente como sinal da loja, nunca como o link de publicação. Se a original for uma família ML e a alternativa for um anúncio ML direto, este anúncio pode ser um candidato independente.
- Identidade exata, parâmetros limpos e deduplicação. Famílias de catálogo ML ficam em Radar, sem consulta de item ou publicação. Redirecionamentos externos são tratados pela política já existente, somente quando autorizado no ciclo.
- Nenhum título, preço, cupom, imagem, estoque ou garantia de atribuição do Pega é importado para publicação. Mercado Livre continua exigindo observação independente autorizada e conversor oficial válido. Shopee/Amazon seguem as regras V23 e não são liberadas por um sinal captado.
- Captação e publicação são etapas separadas. A aplicação do ML aprovada não comprova permissão comercial; o histórico do projeto ainda registra a negativa e revisão pendente. Este pacote não simula uma API oficial, nem prova que o link Pega gera comissão.

Limite: API Pega retorna até 50 itens, sem paginação; não garante capturar todos se o volume ultrapassar essa quantidade entre ciclos. Mantém o intervalo existente do KW (POLL_MINUTES). Não foi testado com a sessão real do usuário. Testes usam resposta compatível simulada e canal de envio simulado.

## Testes
800 testes Python da suíte principal (10 novos) e 8 testes Node de protocolo aprovados. Suíte admin completa e build frontend não executados neste ambiente por dependências ausentes; npm ci --offline retornou ENOTCACHED para use-sidecar. A compilação deverá ser validada no Windows com npm ci e npm run build. Não houve consulta à sessão real do Pega nem envio de mensagens.
