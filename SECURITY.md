# Segurança do PromosBot

## Controles existentes e revisão local K.5

- Logs passam por redação de URLs e segredos conhecidos. O worker recebe ambiente restrito. Tokens de renovação podem estar no SQLite e nos backups. Sessões Baileys são arquivos privados. Em POSIX há restrições de permissões nos arquivos e no diretório de sessão. Windows exige ACLs verificadas pelo operador.
- outbound valida destino e DNS, fixa IP, limita saltos e remove cabeçalhos sensíveis na mudança de origem. POST não segue redirecionamentos. Limites de bytes e tempo restringem downloads. A exceção local da integração Evolution deve ficar isolada. HTTP público para imagens e GET genérico não garante integridade.
- Valores SQL usam parâmetros nas consultas revisadas. Partes dinâmicas observadas são marcas de parâmetros, colunas internas ou versão de schema. A fila usa reserva transacional e índice parcial único. UNKNOWN requer reconciliação. Limites por ciclo não impedem erros de configuração.
- Demo e testes usam dados locais. Dry-run e collect-only podem consultar fontes reais quando acionados pelo operador. Não são ambientes offline.
- Snapshots adulterados com gatilho, índice único incorreto ou observações órfãs passavam na verificação anterior. A nova validação bloqueia esses casos antes de copiar para o destino. Ainda é preciso confiar na origem e proteger a pasta.
- O exame local de nomes rastreados e padrões de segredos em código e documentação não apontou correspondências nos padrões verificados. Não abrange histórico completo, credenciais reais, infraestrutura, serviços remotos ou auditoria de dependências. Baileys é não oficial, com risco de bloqueio, incompatibilidade e perda de sessão.

## Requisitos planejados para a web

Usar o [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/) como referência de requisitos e o [OWASP Web Security Testing Guide](https://owasp.org/www-project-web-security-testing-guide/) para organizar testes. Validar versões e registrar evidências por requisito antes da implantação. Esta revisão offline não atesta conformidade.

| Área | Requisito proposto | Verificação de aceitação |
|---|---|---|
| Identidade | Admin e Studio exclusivos dos dois sócios, contas individuais sem cadastro público, MFA ou passkeys, rede privada Tailscale ou WireGuard | Negar dispositivos fora da rede, contas revogadas e acesso sem autenticação |
| Autorização | Negar por padrão, menor privilégio, verificar ação e recurso no servidor em todos os endpoints | Testar acesso direto à API e troca de identificador, inclusive em exportações |
| Sessões | HTTPS, cookies Secure, HttpOnly e SameSite, expiração, rotação e revogação, proteção CSRF | Recusar sessão antiga e alterações sem prova de origem válida |
| Entradas | Esquemas estritos, SQL parametrizado, escape contextual contra XSS, CSP e cabeçalhos de segurança, proteção SSRF inclusive em downloads | Exercitar texto hostil, URLs internas, redirecionamentos e campos imprevistos com fixtures |
| Operação | Rate limiting por conta e origem, limites globais e por destino, confirmação de operações críticas e auditoria de ator, horário, alvo e resultado sem segredos | Verificar bloqueio de excesso, alteração de convites, aprovação em lote e rastreabilidade |
| Publicação | Kill Switch global persistente verificado antes de reservar e enviar, incluindo retentativas | Pausar durante uma rodada, reiniciar e confirmar bloqueio até retomada explícita. Reconciliar reservas já iniciadas |
| Infraestrutura | API administrativa sem exposição pública, segredos apenas no backend, ambientes separados, hardening, verificação de dependências e testes contínuos | Inspecionar artefato público e portas, ensaiar recuperação e incidentes |

O acesso pela rede privada também exige autenticação e autorização da aplicação. Riscos e respostas estão no [modelo de ameaças](THREAT_MODEL.md), no [plano de implantação](DEPLOYMENT.md) e no [procedimento de incidentes](INCIDENT_RESPONSE.md).
## KW Promos em K.7

A [landing](landing/README.md) usa arquivos locais, texto via textContent, destinos restritos e links externos isolados. O pacote usa lista explícita e valida o JSON antes de gravar. O navegador consulta apenas a configuração na mesma origem. Cabeçalhos preparados em landing/_headers dependem da hospedagem. Verificar HTTPS, CSP e isolamento após implantação. A configuração e cada convite incluído são públicos. Revisar alterações com os dois sócios.
