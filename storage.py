"""Histórico em SQLite.

deliveries: uma linha por (oferta, canal). Assim, falha no WhatsApp não reenvia pro Telegram.
price_history: preços vistos, para o futuro alerta de menor preço.
Linhas com channel='*' vêm do schema antigo (tabela 'posted') e valem para todos os canais.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from models import Product

SCHEMA_VERSION = 2


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SeenStore:
    def __init__(self, db_path: str = "promos.db") -> None:
        self.conn = sqlite3.connect(db_path)
        self._migrate()

    def __enter__(self) -> "SeenStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= SCHEMA_VERSION:
            return
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS deliveries (
                dedupe_key TEXT NOT NULL,
                channel TEXT NOT NULL,
                price REAL NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                PRIMARY KEY (dedupe_key, channel)
            )"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS price_history (
                dedupe_key TEXT NOT NULL,
                price REAL NOT NULL,
                seen_at TEXT NOT NULL
            )"""
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_price_history ON price_history (dedupe_key, seen_at)"
        )
        legacy = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='posted'"
        ).fetchone()
        if legacy:
            self.conn.execute(
                """INSERT OR IGNORE INTO deliveries (dedupe_key, channel, price, title, url, sent_at)
                   SELECT dedupe_key, '*', price, title, url, posted_at FROM posted"""
            )
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.commit()

    def _last_delivery(self, dedupe_key: str, channel: str) -> tuple[float, datetime] | None:
        row = self.conn.execute(
            """SELECT price, sent_at FROM deliveries
               WHERE dedupe_key = ? AND channel IN (?, '*')
               ORDER BY CASE WHEN channel = ? THEN 0 ELSE 1 END, sent_at DESC
               LIMIT 1""",
            (dedupe_key, channel, channel),
        ).fetchone()
        if row is None:
            return None
        return float(row[0]), datetime.fromisoformat(row[1])

    def needs_delivery(
        self,
        product: Product,
        channel: str,
        *,
        now: datetime | None = None,
        cooldown_days: int = 7,
        drop_pct: float = 10.0,
    ) -> bool:
        """Envia se nunca foi enviado para este canal, ou se passou o cooldown e o preço caiu."""
        last = self._last_delivery(product.dedupe_key, channel)
        if last is None:
            return True
        last_price, sent_at = last
        now = now or _now()
        if now - sent_at < timedelta(days=cooldown_days):
            return False
        return product.price <= last_price * (1 - drop_pct / 100)

    def mark_sent(self, product: Product, channel: str, now: datetime | None = None) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO deliveries (dedupe_key, channel, price, title, url, sent_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                product.dedupe_key,
                channel,
                product.price,
                product.title,
                product.url,
                (now or _now()).isoformat(),
            ),
        )
        self.conn.commit()

    def record_price(self, product: Product, now: datetime | None = None) -> None:
        self.conn.execute(
            "INSERT INTO price_history (dedupe_key, price, seen_at) VALUES (?, ?, ?)",
            (product.dedupe_key, product.price, (now or _now()).isoformat()),
        )
        self.conn.commit()

    def prune_price_history(self, keep_days: int = 90, now: datetime | None = None) -> int:
        cutoff = ((now or _now()) - timedelta(days=keep_days)).isoformat()
        cursor = self.conn.execute("DELETE FROM price_history WHERE seen_at < ?", (cutoff,))
        self.conn.commit()
        return cursor.rowcount

    def get_kv(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_kv(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
