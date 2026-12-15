# KW Promos • operação da landing

## Visualização local

Na raiz do repositório, execute `python -m http.server 8000 --bind 127.0.0.1 --directory landing` e abra http://127.0.0.1:8000/. Encerre com Ctrl+C. Abrir o HTML pelo sistema de arquivos impede a leitura normal do JSON. O servidor local inclui este manual e não aplica `_headers`. Mantenha o acesso restrito à máquina.

## Comunidades

Edite apenas dados públicos em `communities.json`. Use um objeto por comunidade, sem campos extras.

- `id` é um slug público estável e único com até 40 caracteres. Começa com letra minúscula e aceita letras ASCII minúsculas, números e hífen. Nunca copie chaves administrativas.
- `name` e `description` usam texto simples com até 140 caracteres. Escolha para `icon` um dos nomes em assets/icons sem a extensão. `order` é inteiro crescente, com desempate pela sequência do JSON.
- `visible: false` retira a comunidade do pacote. Com `visible: true` e `launched: false`, aparece “Em breve”. A vitrine Achadinhos é um interesse do visitante. Cada nicho poderá combinar estratégias comerciais.
- Inicialmente deixe `whatsapp` e `telegram` em null. Só após os sócios conferirem o destino e aprovarem exposição pública, defina `launched: true` e cole os convites autorizados. Nunca use convite privado, mesmo em item oculto. O repositório pode manter versões anteriores.
- A política local aceita HTTPS em chat.whatsapp.com com segmento de 22 caracteres ou t.me com prefixo + ou joinchat/ e código de 12 a 64 caracteres. Códigos usam letras ASCII, dígitos, hífen e sublinhado. Sem credenciais, porta, parâmetros ou fragmentos. São limites conservadores, sujeitos a revisão. Validar formato não confirma titularidade, funcionamento nem validade.
- Uma opção abre diretamente o convite. Duas oferecem diálogo com Escape e retorno do foco. Sem link válido, o visitante vê “Em breve”. O empacotamento rejeita convites inválidos ou associados a comunidades ocultas ou não lançadas.

## Antes de publicar

1. Confirmar responsáveis, identificação institucional e dados legais aplicáveis, provedor, tratamento e retenção de registros. Revisar a política preliminar e substituir o aviso em privacy.html pelo contato de privacidade. Adicionar o contato comercial aprovado aos rodapés dos três HTML. Para redes oficiais, usar âncoras estáticas HTTPS para o perfil conferido, com rel="noopener noreferrer" ao abrir em outra aba. Para e-mail público, usar mailto sem parâmetros. Atualizar o teste de links com a lista exata dos endereços autorizados. Não embutir widgets.
2. Manter os PNGs originais fora da publicação. O símbolo SÓLOGO forneceu os WebP e o favicon, com remoção do quadriculado nas cópias. LOGO.png forneceu a arte horizontal de compartilhamento. Os seis PNGs originais eram RGB opacos. Para trocar, exportar cópias otimizadas sem metadados pessoais, conferir alpha e proporções, atualizar dimensões HTML e revisar SVGs sem scripts ou referências remotas. Atualizar listas permitidas e testes ao mudar arquivos.
3. Depois de escolher o domínio, definir og:image absoluto, og:url, canonical e sitemap. Revisar prévias sociais. Manter noindex em previews e na 404. Liberar indexação apenas na produção aprovada, ajustando meta robots e X-Robots-Tag em conjunto. Noindex não restringe acesso.
4. Rodar `node --test tests/landing.test.cjs`. Gerar uma pasta inédita fora do repositório com `node tools/package-landing.cjs ../kw-public-v1`. Usar novo sufixo em cada versão. Conferir os 19 arquivos, conteúdo do JSON e links. O script local exige Node moderno, foi testado com Node 24 e não roda no site.
5. Publicar exclusivamente o conteúdo dessa saída na raiz de um host dedicado Cloudflare Pages ou equivalente. Nunca publicar o repositório, docs, a pasta de trabalho landing ou o perfil de testes. Não habilitar funções, analytics ou injeção de scripts. Exigir HTTPS e redirecionamento HTTP no host.
6. Após implantar, conferir a aba Rede do navegador nas páginas, JSON e erro 404. Comparar os cabeçalhos reais com `_headers`, inclusive CSP, recusa de framing, permissões, referrer, nosniff, indexação e cache do JSON. Validar MIME, certificado, redirecionamento HTTPS e ausência de erros CSP. Se o host ignorar o arquivo, configurar regras equivalentes antes de divulgar.

## Retirada e testes manuais

Revogar primeiro na plataforma, trocar o campo por null, revisar os outros destinos, gerar novo pacote, republicar e purgar cache. Testar que o link anterior não dá acesso e conferir a nova versão. Revisar convites antes de qualquer reversão. Seguir o [procedimento de incidentes](../INCIDENT_RESPONSE.md).

No Chrome headless local, largura útil e imagens foram verificadas em 320, 375, 390, 768, 1024 e 1440 px nas três páginas. Capturas da home revisadas em 320 e 1440 px. Diálogo simulado com Escape e retorno de foco. Ainda testar dispositivos reais, Safari e Firefox, contraste, zoom, leitor de tela, teclado completo, movimento reduzido, estados de rede e convites aprovados. Lighthouse, avaliação WCAG e cabeçalhos em produção pendentes.
## K.8 — Liberação institucional

Antes de divulgar, os sócios devem revisar o ano do rodapé, os dados institucionais, o canal comercial e o de privacidade, a retenção de logs do provedor, o domínio e a indexação. Redes sociais são opcionais. Os oito cards podem ficar em “Em breve” até a aprovação dos respectivos convites. Aplicar também a lista de publicação acima.

O empacotador agora interrompe a geração se houver arquivos ou diretórios inesperados na origem. Apenas README.md é aceito como documentação local e fica fora dos 19 arquivos públicos. Mantenha rascunhos e saídas de teste fora de landing.

Em K.8, o Chrome local exibiu os estados sem plataforma, com WhatsApp, com Telegram e com ambas as opções nas seis larguras, com dados simulados em memória. Nenhum convite foi aberto. O contraste calculado entre texto e fundo sólido dos botões foi de 9,35 para 1 no WhatsApp e 8,43 para 1 no Telegram. Essa amostra não constitui auditoria de acessibilidade.
