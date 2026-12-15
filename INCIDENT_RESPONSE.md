# Resposta a incidentes

Procedimento proposto para os dois sócios. Um coordena a contenção e o outro registra a cronologia e verifica a recuperação. Registrar horários, escopo, versões e efeitos observados sem copiar segredos para chamados.

1. **Conter.** Em caso de envios indevidos, interromper o publicador e impedir reinício automático. Quando disponível, acionar também o Kill Switch. Preservar fila e registros. Uma chamada em andamento pode já ter chegado ao canal.
2. **Isolar.** Em exposição de tokens ou sessão, revogar acessos no provedor, rotacionar credenciais e revisar dispositivos. Em desvio de convite, revogar o link, retirar o destino, publicar versão revisada e invalidar caches. Em suspeita de adulteração, isolar o host e preservar cópias protegidas.
3. **Investigar.** Identificar janela de exposição, destinos, ações e dados afetados. Restringir acesso às evidências. Avaliar comunicações aos afetados e plataformas conforme impacto e obrigações aplicáveis.
4. **Recuperar.** Corrigir a causa e validar com dados sintéticos. Restaurar somente cópia de origem confiável em ambiente isolado. Conferir entregas posteriores ao snapshot e reconciliar UNKNOWN manualmente. Nunca reenviar em massa para compensar lacunas.
5. **Retomar.** Após revisão dos dois sócios, liberar um destino autorizado com limites reduzidos e observar erros e duplicatas. Se houver recorrência, pausar novamente. Documentar causa, ações, responsáveis, prazos e teste preventivo.
