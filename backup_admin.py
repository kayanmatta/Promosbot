"""Snapshots locais. Não carrega configuração nem inicia o publicador."""
import argparse
import hashlib
import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from main import InstanceLock
from storage import SCHEMA_VERSION, SeenStore


def existing(path):
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("arquivo local absoluto necessário")
    return path.resolve(strict=True)


def validate(conn):
    if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise ValueError("versão incompatível")
    conn.execute("PRAGMA trusted_schema=OFF")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
        raise ValueError("objetos não previstos")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("referências inválidas")
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("integridade inválida")
    with SeenStore(":memory:") as reference:
        for (table,) in reference.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ):
            query = f"PRAGMA table_info({table})"
            if conn.execute(query).fetchall() != reference.conn.execute(query).fetchall():
                raise ValueError("estrutura incompatível")
        index_sql = "SELECT sql FROM sqlite_master WHERE type='index' AND name='queue_active'"
        expected = reference.conn.execute(index_sql).fetchone()
        actual = conn.execute(index_sql).fetchone()
        if not actual or not actual[0] or actual[0].split() != expected[0].split():
            raise ValueError("índice de entregas incompatível")


def copy_database(source, target):
    deadline = time.monotonic() + 300

    def progress(status, remaining, total):
        if remaining and time.monotonic() > deadline:
            raise TimeoutError("cópia interrompida")

    source.backup(target, pages=256, progress=progress)


def private_folder(folder):
    if not folder.is_absolute() or folder.is_symlink():
        raise ValueError("diretório absoluto necessário")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and folder.stat().st_mode & 0o077:
        raise ValueError("use diretório privado")



def snapshot(source, folder, prefix, sequence=None):
    private_folder(folder)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(stage)) as target:
            copy_database(source, target)
            target.execute("PRAGMA journal_mode=DELETE")
            validate(target)
        stamp = time.time_ns() if sequence is None else sequence
        final = folder / f"{prefix}-{stamp:020d}-{uuid4().hex}.sqlite"
        os.link(stage, final)
        return final


def backup(db, folder, keep=7):
    db = existing(db)
    if not 1 <= keep <= 365:
        raise ValueError("retenção inválida")
    prefix = "promos-" + hashlib.sha256(str(db).encode()).hexdigest()[:16]
    private_folder(folder)
    lock = InstanceLock(folder / f".{prefix}.lock")
    if not lock.acquire():
        raise RuntimeError("backup em andamento")
    try:
        pattern = re.compile(prefix + r"-[0-9]{20}-[0-9a-f]{32}\.sqlite")
        older = sorted(p for p in folder.iterdir() if pattern.fullmatch(p.name)
                       and not p.is_symlink() and p.is_file()
                       and not p.samefile(db) and p.stat().st_nlink == 1)
        last = int(older[-1].name.split("-")[2]) if older else -1
        sequence = max(time.time_ns(), last + 1)
        if sequence >= 10**20:
            raise ValueError("sequência de backup inválida")
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as source:
            result = snapshot(source, folder, prefix, sequence)
        for path in older[:max(0, len(older) + 1 - keep)]:
            path.unlink()
        return result
    finally:
        lock.release()


def restore(db, archive, folder, confirm):
    db, archive = existing(db), existing(archive)
    if confirm != "RESTORE" or db.samefile(archive):
        raise ValueError("confirme a restauração")
    lock = InstanceLock(str(db) + ".lock")
    if not lock.acquire():
        raise RuntimeError("instância ativa")
    try:
        if any(Path(str(archive) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
            raise ValueError("use snapshot autônomo")
        with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True)) as src:
            src.execute("BEGIN")
            validate(src)
            with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as dest:
                previous = snapshot(dest, folder, "previous")
                # A transação interna do backup reverte uma cópia incompleta.
                copy_database(src, dest)
                validate(dest)
                return previous
    finally:
        lock.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("backup").add_argument("--keep", type=int, default=7)
    sub = commands.add_parser("restore")
    sub.add_argument("archive", type=Path)
    sub.add_argument("--confirm", required=True, choices=["RESTORE"])
    args = parser.parse_args()
    try:
        if args.action == "backup":
            result = backup(args.db, args.folder, args.keep)
        else:
            result = restore(args.db, args.archive, args.folder, args.confirm)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Operação interrompida ({type(exc).__name__}). Confira as cópias antes de iniciar.\n")
    print(result.name)


if __name__ == "__main__":
    main()
