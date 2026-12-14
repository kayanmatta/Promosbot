"""Consulta e resolução locais de entregas incertas. Não lê configurações nem envia mensagens."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from main import InstanceLock
from utils import redact
from storage import SCHEMA_VERSION, SeenStore


def list_unknown(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""SELECT id,dedupe_key,channel,price,attempts,updated_at,expires_at,message_id
        FROM delivery_queue WHERE state='UNKNOWN' ORDER BY id""")

    def fingerprint(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()[:16]

    return [
        dict(id=job, offer=fingerprint(key), destination=fingerprint(channel), price=price,
             attempts=attempts, updated_at=updated, expires_at=expiry, message_id=redact(message) if message else message)
        for job, key, channel, price, attempts, updated, expiry, message in rows
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("action", choices=("list", "sent", "retry", "expire"))
    parser.add_argument("--id", type=int)
    parser.add_argument("--confirm", help="Repita a ação e o ID, por exemplo retry:42")
    args = parser.parse_args(argv)
    if not args.db.is_absolute() or not args.db.is_file() or args.db.is_symlink():
        parser.error("Informe um banco local existente por caminho absoluto")
    path = args.db.resolve(strict=True)
    if args.action != "list" and (not args.id or args.confirm != f"{args.action}:{args.id}"):
        parser.error("Confirmação explícita obrigatória: --id N --confirm ACAO:N")
    lock = InstanceLock(f"{path}.lock")
    try:
        if args.action != "list" and not lock.acquire():
            parser.error("Pare o publicador antes de resolver entregas")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                parser.error("Versão incompatível. A ferramenta não migra bancos")
            if args.action == "list":
                print(json.dumps(list_unknown(conn), ensure_ascii=True))
                return 0
        with SeenStore(path.as_uri() + "?mode=rw", uri=True) as store:
            store.resolve_unknown(args.id, args.action, datetime.now(timezone.utc))
        print(f"Resolução registrada: {args.action}:{args.id}")
        return 0
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.error(f"Falha administrativa ({type(exc).__name__})")
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
