"""Authorized Telegram channel discovery. Never publishes or attests affiliation."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from urllib.request import Request
from outbound import open_request, bounded_read
from kw_ml_resolver import resolve
from kw_radar_intake import RadarIntake


def fetch(token, offset):
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', token):
        raise ValueError('invalid_token')
    body = json.dumps(dict(offset=offset, limit=20, timeout=10,
                           allowed_updates=['channel_post'])).encode()
    req = Request('https://api.telegram.org/bot'+token+'/getUpdates', body,
                  {'Content-Type':'application/json'}, method='POST')
    deadline = time.monotonic()+25
    with open_request(req, 25) as response:
        data = json.loads(bounded_read(response, 1024*1024, deadline))
    if data.get('ok') is not True or not isinstance(data.get('result'), list):
        raise ValueError('invalid_response')
    return data['result']


def cycle(store, token, sources, fetcher=fetch, resolver=resolve, now=None):
    now = now or datetime.now(timezone.utc)
    if not sources or any(not re.fullmatch(r'telegram:-[0-9]+', s) for s in sources):
        raise ValueError('authorized_sources_required')
    key = 'kw:ml-discovery:offset:'+sha256(token.encode()).hexdigest()
    offset = int(store.get_kv(key) or 0)
    updates = fetcher(token, offset)
    if len(updates)>20:
        raise ValueError('batch_limit')
    stats = dict(updates=0, candidates=0, unresolved=0, publication=False)
    radar = RadarIntake(store, sources)
    for update in sorted(updates, key=lambda x:x['update_id']):
        uid = update['update_id']
        if type(uid) is not int or uid < offset:
            continue
        post = update.get('channel_post') or {}
        source = 'telegram:'+str(post.get('chat', {}).get('id'))
        if source in sources:
            observed = datetime.fromtimestamp(post['date'], timezone.utc)
            text = post.get('text') or post.get('caption') or ''
            urls = re.findall(r'https://[^\s<>"\x00-\x1f]+', text[:16000])
            for entity in (post.get('entities') or post.get('caption_entities') or []):
                if entity.get('type')=='text_link' and isinstance(entity.get('url'),str):
                    urls.append(entity['url'])
            for raw in dict.fromkeys(urls[:20]):
                from urllib.parse import urlsplit
                try:
                    if urlsplit(raw).hostname not in {'meli.la','www.mercadolivre.com.br','mercadolivre.com.br','produto.mercadolivre.com.br'}:
                        continue
                    clean = resolver(raw.rstrip('.,;!)]'))
                    event = str(post['message_id'])+':'+sha256(clean.encode()).hexdigest()
                    stats['candidates'] += radar.ingest(source,event,clean,observed,now)
                except (ValueError, OSError):
                    stats['unresolved'] += 1
                    # Keep cursor for retry; successful inserts are idempotent.
                    return stats
        offset = uid+1
        store.set_kv(key,str(offset))
        stats['updates'] += 1
    return stats


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--watch',action='store_true')
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    from config import Settings
    from main import InstanceLock
    from storage import SeenStore
    settings=Settings.from_env(read_only=True)
    token=os.environ.get('KW_DISCOVERY_TELEGRAM_TOKEN','').strip()
    sources={s.strip() for s in os.environ.get('KW_RADAR_SOURCES','').split(',') if s.strip().startswith('telegram:')}
    if not token or token==settings.telegram_bot_token or not sources or not Path(settings.db_path).is_file():
        print('Configure bot exclusivo de descoberta, canais autorizados e banco existente.')
        return 2
    while True:
        lock=InstanceLock(str(settings.db_path)+'.lock')
        if lock.acquire():
            try:
                with SeenStore(settings.db_path) as store:
                    print(json.dumps(cycle(store,token,sources)),flush=True)
            except Exception as exc:
                print('Descoberta interrompida: '+type(exc).__name__,flush=True)
                if not args.watch: return 2
            finally:
                lock.release()
        else:
            print('Banco ocupado.',flush=True)
            if not args.watch: return 2
        if not args.watch: return 0
        time.sleep(60)

if __name__=='__main__':
    raise SystemExit(main())
