# Modelo de ameaças do PromosBot

## Fronteiras e ativos

Hoje, feeds e links externos entram na Engine. O SQLite contém histórico, decisões de entrega e possíveis tokens. O worker acessa a sessão do canal. Backups cruzam a fronteira do host e precisam da mesma proteção do banco. No desenho futuro, dois operadores administram os serviços privados. Visitantes recebem apenas o artefato público da Landing.

| Ameaça e impacto | Proteção atual | Tratamento planejado e risco residual |
|---|---|---|
| Feed ou imagem induz acesso interno ou esgota recursos | Validação de rede por salto, limites e deadlines | Restringir saída por serviço e testar limites de memória. Conteúdo autorizado pode ser impreciso |
| Credencial ou sessão copiada permite envio indevido | Redação de logs, isolamento do worker e permissões locais parciais | Restringir ACLs, rotacionar segredos e revogar dispositivos. Baileys continua sujeito a bloqueio |
| Timeout após aceitação causa duplicata | Reserva, índice ativo e UNKNOWN manual | Testar pausa global e reconciliar com provedor. Falta de confirmação pode persistir |
| Backup corrompido ou adulterado altera entregas | Validação estrutural, integridade, retenção serializada e cópia anterior | Autenticar origem, cifrar e testar restauração isolada. Dados falsos podem respeitar o schema |
| Convite trocado ou texto malicioso desvia visitantes | Lista de formatos HTTPS, textContent, configuração validada e pacote restrito em K.7 | Conferir titularidade, CSP no host e revogação. Um formato válido também pode apontar para o grupo errado. Convites públicos podem ser copiados |
| Conta comprometida altera regras ou divulga relatórios | Painel e Studio ainda inexistentes | Rede privada, MFA, autorização por ação, trilha de auditoria e confirmação. Dispositivo autorizado pode ser comprometido |
| Campanha atribui adesões ou receita indevidas | Separação conceitual de cliques e confirmações | Deduplicar eventos e exigir evidência do provedor. Lacunas de atribuição permanecem desconhecidas |

Revisar a cada nova integração e mudança de fronteira. Registrar responsável, teste de regressão e risco aceito pelos sócios antes da operação experimental.
