# AGENTS.md

## Commands & Verification
- **Run tests:** `python -m unittest discover -s tests -t .`
- **Run specific test file:** `python -m unittest tests/test_storage.py`
- **Run bot (demo):** `python main.py --demo`
- **Run bot (collect only):** `python main.py --collect-only`
- **Run bot (dry run):** `python main.py --once --dry-run`
- **Lint check:** `ruff check .` (uses configuration in `pyproject.toml`)

## Architecture & Quirks
- **Tech Stack:** Pure Python 3.10+ standard library for core bot logic (`main.py`, `collectors.py`, `storage.py`, etc.), with Node.js (`whatsapp-test/worker.mjs` using Baileys) for WhatsApp integration.
- **Database:** SQLite (`promos.db`) handles deduplication, tracking per-channel sends, pricing history, and KV state (including auto-renewing Mercado Livre refresh tokens).
- **WhatsApp Worker:** Communicates with Python via subprocess JSON protocol. Do not run WhatsApp tests/workers while the main bot is actively using the same session path unless intended.
- **Affiliates & Disclosure:** `REQUIRE_AFFILIATE=true` drops deals missing tracked links. Disclosure text is appended *only* when tracked affiliate links are present.

## Regras de desenvolvimento

- Consulte apenas os arquivos necessários à tarefa. Evite refatorações fora do escopo e mantenha as respostas objetivas.
- Preserve inicialmente Python, Node.js e SQLite. Justifique qualquer nova dependência antes de adicioná-la.
- Não acesse nem exponha credenciais, arquivos de segredos ou sessões autenticadas.
- Não execute o bot real durante testes. Use mocks, o worker simulado e bancos em memória ou temporários. Nunca envie mensagens reais nos testes.
- `--demo` usa exemplos locais. `--dry-run` e `--collect-only` consultam fontes externas quando executados pelo usuário, sem renovar tokens ou abrir o banco real. Nos testes, simule a rede e a configuração.
- Execute os testes relevantes e depois a suíte de regressão. Informe falhas e verificações indisponíveis.
- Após validar cada tarefa, atualize [ROADMAP.md](ROADMAP.md), revise o diff e crie commits pequenos e focados. Consulte [ARCHITECTURE.md](ARCHITECTURE.md) quando a tarefa envolver o fluxo do sistema.
