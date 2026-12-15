# Segurança do PromosBot

## Controles existentes e revisão local K.5

- Logs passam por redação de URLs e segredos conhecidos. O worker recebe ambiente restrito. Tokens de renovação podem estar no SQLite e nos backups. Sessões Baileys são arquivos privados. Em POSIX há restrições de permissões nos arquivos e no diretório de sessão. Windows exige ACLs verificadas pelo operador.
- outbound valida destino e DNS, fixa IP, limita saltos e remove cabeçalhos sensíveis na mudança de origem. POST não segue redirecionamentos. Limites de bytes e tempo restringem downloads. A exceção local da integração Evolution deve ficar isolada. HTTP público para imagens e GET genérico não garante integridade.
- Valores SQL usam parâmetros nas consultas revisadas. Partes dinâmicas observadas são marcas de parâmetros, colunas internas ou versão de schema. A fila usa reserva transacional e índice parcial único. UNKNOWN requer reconciliação. Limites por ciclo não impedem erros de configuração.
- Demo e testes usam dados locais. Dry-run e collect-only podem consultar fontes reais quando acionados pelo operador. Não são ambientes offline.
- Snapshots adulterados com gatilho, índice único incorreto ou observações órfãs passavam na verificação anterior. A nova validação bloqueia esses casos antes de copiar para o destino. Ainda é preciso confiar na origem e proteger a pasta.
- O exame local de nomes rastreados e padrões de segredos em código e documentação não apontou correspondências nos padrões verificados. Não abrange histórico completo, credenciais reais, infraestrutura, serviços remotos ou auditoria de dependências. Baileys é não oficial, com risco de bloqueio, incompatibilidade e perda de sessão.
