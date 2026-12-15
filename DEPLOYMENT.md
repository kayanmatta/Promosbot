# Implantação e recuperação

## Situação atual

O motor local usa Python, SQLite e worker Node.js opcional. Os procedimentos de backup e restauração estão na [arquitetura](ARCHITECTURE.md). Os passos seguintes são propostas para ambientes futuros. Nenhuma infraestrutura foi instalada no Bloco K.

## K.7 e M

1. Gerar a Landing a partir de dados públicos aprovados. Testar em celular, com uma, duas e nenhuma plataforma disponível. Conferir links, transparência, privacidade, contato e ausência de arquivos privados no pacote.
2. Publicar apenas arquivos estáticos por HTTPS em hospedagem separada, com CSP e cabeçalhos restritivos. Manter versão anterior revisada para reversão. O host público não precisa de acesso administrativo.
3. Antes de instalar a [stack proposta](ARCHITECTURE.md), avaliar dependências, licenças, atualizações, concorrência do SQLite, isolamento e recuperação. Em M, testar rede privada e autorização antes de conectar o exportador.

## Preparação para R

- Separar ambientes e contas de serviço. Restringir firewall, portas, saída, volumes e permissões. Executar com menor privilégio. Manter segredos no backend, revisar dependências e aplicar correções de segurança.
- Cifrar backups, manter cópia independente com acesso restrito e registrar origem e integridade fora do arquivo. Definir com os sócios perda máxima aceitável e prazo de recuperação. Ensaiar restauração sem canais ativos, conferir schema, histórico, fila, UNKNOWN e cooldown.
- Verificar bloqueio global, limites por destino, alertas e revogação de sessão. Fazer testes contínuos e revisão independente antes de liberar operação experimental com volume reduzido.
- Se a validação falhar, suspender envios, preservar evidências e reverter para versão compatível. Reconciliar efeitos externos antes de retomar conforme o [plano de incidentes](INCIDENT_RESPONSE.md).
## Artefato KW Promos disponível localmente

Seguir o [manual de publicação](landing/README.md). Gerar com `node tools/package-landing.cjs ../kw-public-v1` em pasta nova. Somente essa saída pode seguir para o host estático, separada da rede privada. Validar HTTPS, cabeçalhos e revogação antes de divulgar. O Bloco M deverá manter a exportação unidirecional e aprovação dos campos públicos. Nenhum deploy foi realizado.
