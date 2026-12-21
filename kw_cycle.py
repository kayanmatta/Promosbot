"""Optional planning sidecar for the existing collection cycle. Never sends."""
from collections import Counter
import os
from kw_autopilot_scan import scan


def plan_cycle(store, products, settings, now, *, failed_sources=(), environ=None):
    env = os.environ if environ is None else environ
    if env.get('KW_PLAN_ON_CYCLE', '').strip() != '1':
        return None
    sources = {s.strip() for s in env.get('KW_RADAR_SOURCES', '').split(',') if s.strip()}
    if getattr(settings, 'v23_enabled', False) is True:
        from kw_v23 import source_ids
        sources.update(source_ids(settings))
    if not sources:
        return None
    accounts = {market: env.get('KW_ACCOUNT_' + market.upper(), '').strip()
                for market in ('mercadolivre', 'shopee', 'amazon')}
    # Only independently collected products from this cycle; no stale backlog.
    eligible = [p for p in products if p.source not in failed_sources]
    results, done = scan(store, sources, eligible, settings, accounts, now)
    return {'states': dict(Counter(p.state for _, p in results)),
            'sweep_complete': done, 'publication': False}
