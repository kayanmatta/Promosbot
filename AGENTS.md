# KW Promos — promos

Sistema local (PC do Kayan) que capta ofertas, gera link de afiliado e posta
no grupo de WhatsApp KW PROMOS. Esteira unica: Mercado Livre (enfase) +
Amazon + Shopee. Operacao visual pelo admin existente; Kayan nao quer shell.

## Mapa rapido
- `kw_auto.py` — motor da esteira: captar -> filtrar -> fila SQLite
  (`kw_auto.db`) -> revalidar preco -> link afiliado -> WhatsApp.
- `kw_ml_native.py` — navegador Edge dedicado do ML: cartoes, revalidacao
  de preco, gerador oficial de afiliados (link curto meli.la).
- `admin/` — FastAPI + Next.js; pagina Automacao = Motor KW; Descoberta =
  produtos da esteira. Backend do motor: `admin/kw_auto_admin.py`.
- `whatsapp-test/worker.mjs` — worker Baileys (nao oficial). ACK real =
  SERVER_ACK+; status PENDING nao confirma envio.
- `config.py` / `.env` — configuracao. NUNCA ler, imprimir ou pedir o `.env`.
- Codigo antigo (V23, radar, telegram, pega-oferta) esta fora do fluxo.

## Comandos
- Status: `python -m kw_auto status`
- Buscar: `python -m kw_auto buscar --authorized`
- Testar sem enviar: `python -m kw_auto ciclo --authorized --dry-run`
- Admin: atalho "KW Admin" (https://127.0.0.1:8443/automacao)
- Testes: `python -m pytest tests/test_kw_auto.py tests/test_kw_ml_native.py`

## Regras que nao se quebram
- Nunca inventar preco, desconto, nota, vendidos ou cupom. Cupom so com
  codigo explicito comprovavel.
- Antes de postar, revalidar o preco na pagina. Subiu ou nao confirmou:
  nao posta.
- Link ML so pelo gerador oficial, curto. Amazon so com a tag do Kayan.
  Shopee so pelo feed de afiliados (link curto do feed).
- Envio incerto nunca e reenviado sozinho: conferir no grupo antes.
- Nao contornar captcha, login, 401/403/429 ou bloqueio de marketplace.
- Qualidade: marcas reconhecidas, categorias prioritarias em
  `tools/global_catalog.py` (fones, tenis, perfumes, skincare, academia).
- Nao criar frontend novo: implementar no admin existente.
- Nao expor telefone, ID de grupo, sessao do WhatsApp ou segredos em log,
  codigo ou resposta.

## Como trabalhar aqui
- Tarefa grande: plano curto primeiro, aprovacao, depois codigo.
- Investigacao e leitura vao para subagente Luna (leaf); o principal decide.
- Log: filtrar (ultimas linhas / so o erro), nunca despejar log inteiro.
- Mudanca em `admin/web` exige build novo (`npm run build` em `admin/web`)
  e extrair `out/`; avisar o Kayan do passo manual no Explorer.
