"""Explicit local planning entry point. No collectors, transports or OAuth."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from storage import SeenStore
from kw_autopilot_scan import scan


def run(settings, lock_factory, environ=None):
    env = os.environ if environ is None else environ
    sources = {s.strip() for s in env.get('KW_RADAR_SOURCES', '').split(',') if s.strip()}
    accounts = {market: env.get('KW_ACCOUNT_' + market.upper(), '').strip()
                for market in ('mercadolivre', 'shopee', 'amazon')}
    if not sources or not Path(settings.db_path).is_file():
        print('Planejamento exige banco existente e fontes autorizadas explícitas.')
        return 2
    lock = lock_factory(f'{settings.db_path}.lock')
    if not lock.acquire():
        print('Banco ocupado por outra instância.')
        return 1
    try:
        with SeenStore(settings.db_path) as store:
            products = store.load_backlog()
            results, done = scan(store, sources, products, settings, accounts,
                                 datetime.now(timezone.utc))
            print(json.dumps({'states': dict(Counter(p.state for _, p in results)),
                              'sweep_complete': done, 'publication': False}))
        return 0
    finally:
        lock.release()
