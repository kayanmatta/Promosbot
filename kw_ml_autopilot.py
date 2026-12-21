"""ML-only pilot: authorized Telegram discovery, existing Radar planning, internal WA test.
No commercial publication or automatic affiliate attestation.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from config import Settings, load_dotenv
from kw_ml_discovery import cycle
from kw_ml_urls import experimental_link
from kw_autopilot_scan import scan
from kw_ml_bridge import original_identity


def run_round(store, settings, token, sources, *, discover=cycle, planner=scan, sender=None):
    discovery = discover(store, token, sources)
    now = datetime.now(timezone.utc)
    products = [p for p in store.load_backlog() if p.source == 'mercadolivre']
    results, done = planner(store, sources, products, settings,
                            {'mercadolivre': settings.ml_matt_word}, now)
    counts = Counter()
    pilot = 'not_requested' if sender is None else 'no_candidate'
    for candidate, decision in results:
        if candidate.get('market') != 'mercadolivre':
            continue
        counts[decision.state] += 1
        if sender is None or pilot != 'no_candidate':
            continue
        url = candidate['received_url']
        try:
            identity, kind = original_identity(url)
            experimental_link(url, settings)
        except ValueError:
            continue
        # No price or clickable affiliate link in an unverified internal test.
        key = 'kw:ml-pilot:' + hashlib.sha256(url.encode()).hexdigest()
        with store.conn:
            claim = store.conn.execute('INSERT OR IGNORE INTO kv(key,value) VALUES (?,?)', (key, 'unknown'))
        if not claim.rowcount:
            continue
        pilot = 'unknown'
        try:
            result = sender('KW PROMOS — TESTE INTERNO AUTOMATICO\nProduto detectado: '+identity+' ('+kind+')\nCuradoria: '+decision.state+'\nSem oferta comercial ou afiliacao comprovada.')
            if result.ok and result.message_id and not result.dry_run:
                pilot = 'confirmed'
            elif not result.uncertain and not result.ok:
                pilot = 'failed'
        finally:
            store.set_kv(key, pilot)
    return {'discovery': discovery, 'states': dict(counts), 'sweep_complete': done,
            'pilot': pilot, 'publication': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--test-whatsapp', action='store_true')
    frequency = parser.add_mutually_exclusive_group(required=True)
    frequency.add_argument('--once', action='store_true')
    frequency.add_argument('--watch', action='store_true')
    args = parser.parse_args()
    if args.watch and args.test_whatsapp:
        parser.error('Piloto WhatsApp somente --once')
    env = dict(os.environ)
    load_dotenv(Path(__file__).with_name('.env'), env, read_only=True)
    settings = Settings.from_env(environ=env, dotenv=None, read_only=True)
    token = env.get('KW_DISCOVERY_TELEGRAM_TOKEN','').strip()
    sources = {s.strip() for s in env.get('KW_RADAR_SOURCES','').split(',') if s.strip().startswith('telegram:')}
    if not token or token == settings.telegram_bot_token or not sources or not Path(settings.db_path).is_file():
        print('Bloqueio: configure bot exclusivo, canais autorizados e banco existente.')
        return 2
    from main import InstanceLock
    from storage import SeenStore
    from notifiers import BaileysWorker, BaileysWhatsAppChannel
    target = env.get('KW_ML_TEST_GROUP','').strip()
    if args.test_whatsapp and target != '120363434566082587@g.us':
        print('Bloqueio: configure explicitamente KW_ML_TEST_GROUP com o grupo interno KW PROMOS.')
        return 2
    while True:
        lock = InstanceLock(str(settings.db_path)+'.lock')
        if not lock.acquire():
            print('Banco ocupado; pause o bot principal.')
            if args.once: return 2
        else:
            worker = None
            try:
                with SeenStore(settings.db_path) as store:
                    sender = None
                    if args.test_whatsapp:
                        worker = BaileysWorker(secrets=list(settings.secrets()))
                        sender = BaileysWhatsAppChannel(target, worker=worker).send
                    print(json.dumps(run_round(store, settings, token, sources, sender=sender)), flush=True)
            except Exception as exc:
                print('Piloto interrompido: '+type(exc).__name__, flush=True)
                if args.once: return 2
            finally:
                try:
                    if worker: worker.close()
                finally: lock.release()
        if args.once: return 0
        time.sleep(60)

if __name__ == '__main__':
    raise SystemExit(main())
