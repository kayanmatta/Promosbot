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
