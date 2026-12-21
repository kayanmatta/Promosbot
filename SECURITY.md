# Segurança do PromosBot

## Administração M.1 em loopback

O [guia privado](admin/README.md) descreve provisionamento, revogação, limites e recuperação. O serviço local aceita apenas HTTPS em 127.0.0.1:8443. A identificação individual combina Argon2id e TOTP. A sessão opaca tem hash persistido e cookie Secure, HttpOnly e SameSite Strict. O servidor verifica autorização para a página e cada consulta. Requisições de escrita exigem origem exata, cabeçalho próprio e JSON com tamanho limitado. Não há CORS aberto. O HTML usa CSP com hashes dos scripts do build, proteção contra framing e respostas sem cache.

Os segredos TOTP e a chave TLS dependem das permissões e da criptografia do host. A auditoria local pode ser alterada por quem controla a máquina. O certificado autoassinado e a vinculação a loopback são exclusivos da operação local. Acesso remoto, recuperação de backup e auditoria independente ainda exigem validação antes da implantação privada.

## Descoberta M.2

Proteja a pasta local `admin/.catalog` e suas cópias como dados comerciais privados. Não publique o diretório administrativo. As rotas de consulta, imagem, ficha, situação e início de tarefa exigem sessão e registram a ação. POST exige a mesma origem e proteção CSRF. Pesquisas aceitam apenas modos conhecidos e parâmetros limitados. O serviço carrega a configuração das APIs exclusivamente com `--sources`. Nunca encaminha credenciais ao navegador.

O navegador solicita imagens pelo ID do anúncio. O backend restringe HTTPS, domínio e caminho, usa o transporte anti-SSRF do motor, recusa redirecionamentos pelo orçamento de um GET, limita a 1 MiB e seis segundos e valida assinaturas de JPEG, PNG e WebP. Sem imagem suportada, mostra um ícone. As imagens não atestam autorização de uso comercial.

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

## Entrada privada do Radar

O Radar exige sessão administrativa com MFA e proteção CSRF. Somente o POST exato de `/api/radar` admite até 8 KiB de JSON. O servidor restringe campos, tamanho, destinos HTTPS e conteúdo, sem obter imagens ou resolver links. Links encurtados permanecem pendentes. Dados de formulário são texto e não geram HTML ou navegação externa. O log de acesso registra a ação autorizada e as revisões guardam autoria no catálogo privado. Não insira segredos, convites privados ou dados pessoais nas fichas. Proteja o catálogo e suas cópias, inclusive versões anteriores. Não confie em dados declarados ao ampliar o fluxo para aprovação ou publicação.

## Mercado Livre no KW Admin

O [OAuth local](admin/README.md#oauth-privado-do-mercado-livre) usa credenciais separadas do motor. Somente o identificador público do app, desafio S256 e estado transitório seguem ao provedor. O código temporário chega pela URL do protocolo. A página de retorno remove a consulta do histórico e envia o par código/estado ao backend por POST de mesma origem, com MFA de sessão, cookie Strict e controles CSRF. O GET de retorno só fornece HTML estático. Não registre URLs, corpos, cabeçalhos, telas ou traces desse fluxo. Mantenha o log de acesso desligado. Não use proxies públicos.

Uma autorização pendente por servidor, vinculada ao hash da sessão e válida por cinco minutos. Reiniciar invalida a tentativa. Execute um servidor local. O cofre Fernet em `admin/.private/mercadolivre.enc` exige chave externa, permissões privadas, volume e backups protegidos. A trava de arquivo serializa processos e a substituição é atômica. Antes da renovação, um marcador impede reuso de token em caso de queda ou resposta perdida. A recuperação conservadora pode exigir nova autorização mesmo após falha temporária. Não restaure tokens rotacionados. Revogação local não desfaz a concessão no provedor. A expiração local não detecta revogação remota antecipada.

O antigo `ml_oauth_state` do motor continua legível no SQLite. Não migre ou compartilhe tokens entre esse fluxo e o painel. Evite herança das variáveis por processos filhos. O administrador do sistema com acesso à chave e ao cofre continua dentro da fronteira de confiança.
