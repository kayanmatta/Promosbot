# KW PROMOS — distribuição consolidada V23.4

## Atualizar o projeto existente (Windows)
1. Pare os processos Python/Node do KW PROMOS e o servidor admin. Não desconecte o aparelho do WhatsApp.
2. Extraia este ZIP em uma pasta nova de Downloads. Na pasta extraída, execute:

```powershell
python atualizar.py --project "C:\Users\Kayan\Documents\promo-sistema\promos" --apply
```

O instalador verifica o manifesto, roda os testes do núcleo sem rede, salva cópia dos arquivos de código substituídos e atualiza o projeto. Não substitui .env, SQLite, autenticação, dependências ou sessões. Não usa Codex. Não apaga arquivos antigos na instalação existente. A distribuição ZIP, por outro lado, não contém as saídas descartáveis identificadas na auditoria. A distribuição contém o painel estático compilado e validado. Se quiser recompilar localmente use `--build-panel`; caso falhe, instale as dependências em `admin/web` com `npm ci` e execute `npm run build`.

## Operação
A partir da pasta do projeto:

```powershell
python -m kw_production status
```

Este comando não acessa a rede, não exibe tokens e não envia mensagens. Reporta as configurações efetivamente presentes. **Configuração presente não é homologação comercial.**

Se `KW_V23_ENABLED=true` e houver fontes autorizadas configuradas:

```powershell
python -m kw_production preview
```

Consulta as fontes configuradas e mostra sinais/observações verificadas, sem enviar, converter ou abrir o banco de produção. Para manter histórico e atualizar a aba Automação, sem mensagens reais:

```powershell
python -m kw_production collect --watch
```

A coleta isolada usa o banco local e o lock do motor. Não rode o motor comercial simultaneamente. Ctrl+C encerra. A prévia distingue sinais sem preço confirmado, ofertas aguardando curadoria e ofertas qualificadas que ainda aguardam link oficial. Os dados expiram e não representam garantia de preço futuro. O histórico precisa de observações independentes ao longo do tempo; não invente dados para inicializá-lo.

Somente após autorização de consulta e conversão comercial, configuração do destino e validação real das comissões e canais, o comando explícito `python -m kw_production start` chama o motor existente. Ele exige configuração de publicação ML e valida as regras existentes; não substitui a homologação externa. Use apenas destinos próprios com participantes que aceitaram comunicações.

## O que ainda depende do operador/provedor
- Fonte de consulta ML autorizada: OAuth habilitado para a finalidade ou catálogo comercial autorizado conforme V23.1.
- Conversor de afiliados autorizado: URL e token do contrato V23. O gerador oficial em lotes permanece disponível como alternativa supervisionada, não como conversão desassistida.
- Telegram/RSS próprios ou autorizados; Pega-Oferta local opcional (somente sinais, não obrigatório).
- Uma conta de WhatsApp compatível e destinos permitidos; Baileys é uma integração não oficial existente, não tem garantia contra bloqueios. Telegram é independente.
- Nenhuma geração de ref artificial nem garantia de comissão por matt_word/matt_tool isolados.

## Instalação limpa (alternativa)
Em instalação nova, copie .env.example para .env e configure localmente os valores autorizados. Para o painel, use o procedimento de admin/README.md. Para WhatsApp, instale as dependências em whatsapp-test com npm ci e siga a documentação de pareamento. Dados antigos devem ser migrados separadamente com o processo parado e backup consistente. Nunca envie bancos de produção ou sessões em chats.

## Auditoria da distribuição
Veja AUDITORIA.md para verificações e limites.

## Piloto nativo Mercado Livre (V23.4)

Não depende do Pega-Oferta. Usa o Edge instalado e Playwright (opcional para os demais módulos). A automação de navegador deve estar autorizada pelo marketplace. Se faltar Playwright, instale com `python -m pip install playwright`.

Abra o perfil dedicado e autentique-se manualmente se necessário:

```powershell
python -m kw_production native --login
```

Com autorização para automação, execute a descoberta e teste uma geração:

```powershell
python -m kw_production native --authorized --convert-one --limit 20
```

O navegador é visível, usa ofertas e termos de busca configurados, e fecha ao final. Não reutiliza o perfil pessoal, não contorna bloqueios e não exporta credenciais. O comando mostra prévias de cartões e um resultado candidato do gerador, se disponível. Não prova estoque, condição, desconto real nem comissão, não altera o banco e não publica. O caminho normal de publicação permanece bloqueado até validação de dados e atribuição. Se o gerador pedir login, execute o comando de login e repita o piloto. Em caso de restrição, interrompa em vez de tentar contorná-la.

## Automático captar → converter → postar (KW-AUTO.md)

Ciclo completo implementado em `kw_auto.py` (20/12/2026), a partir do pacote `kw-promos-para-o-kayan`: busca ofertas, filtra, revalida o preço na página do produto, gera o link no gerador oficial e posta no WhatsApp pelo worker Baileys existente. Instruções, testes em etapas e riscos em `KW-AUTO.md`. Resumo:

```powershell
python -m kw_auto status
python -m kw_auto buscar --authorized
python -m kw_auto ciclo --authorized --dry-run
python -m kw_auto ciclo --authorized --enviar
python -m kw_auto loop --authorized --enviar
```
