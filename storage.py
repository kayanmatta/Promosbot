"""Histórico em SQLite.

deliveries: uma linha por (oferta, canal). Assim, falha no WhatsApp não reenvia pro Telegram.
price_history: preços vistos, para filtro de mediana histórica e menor preço.
delivery_queue: estado por oferta e destino. backlog: entrada legada da versão 3.
Linhas com channel='*' vêm do schema antigo (tabela 'posted') e valem para todos os canais.
"""
from __future__ import annotations

import json
import math
import sqlite3
import statistics
from dataclasses import asdict
from commercial import Availability, Coupon, Terms
from datetime import datetime, timedelta, timezone
from itertools import islice
from pathlib import Path

import identity
import matching
import price_analysis
from config import _restrict_permissions
from models import Product

SCHEMA_VERSION = 8
PRICE_HEARTBEAT_HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_product(product: Product) -> str:
    return json.dumps(
        {
            "source": product.source,
            "external_id": product.external_id,
            "title": product.title,
            "url": product.url,
            "price": product.price,
            "original_price": product.original_price,
            "image_url": product.image_url,
            "currency": product.currency,
            "note": product.note,
            "affiliate_url": product.affiliate_url,
            "rating": product.rating,
            "rating_count": product.rating_count,
            "seller_reputation_pct": product.seller_reputation_pct,
            "category": product.category,
            "source_category_id": product.source_category_id,
            "category_key": product.category_key,
            "identity": identity.attributes(product.identity),
            "enrichment": product.enrichment,
            "availability": asdict(product.availability) if product.availability else None,
            "cached": product.cached,
            "refresh_failed": product.refresh_failed,
            "terms": asdict(product.terms) if product.terms else None,
            "promotion": asdict(product.promotion) if product.promotion else None,
            "seller": product.seller,
            "coupon": product.coupon,
            "coupon_note": product.coupon_note,
            "price_context": product.price_context,
            "fetched_at": product.fetched_at.isoformat(),
            "recheck_after": product.recheck_after.isoformat() if product.recheck_after else None,
            "sold_count": product.sold_count,
            "retry_channels": product.retry_channels,
        }
    )


def _deserialize_product(raw: str) -> Product | None:
    try:
        data = json.loads(raw)
        fetched_raw = data.get("fetched_at")
        fetched_at = datetime.fromisoformat(fetched_raw) if fetched_raw else _now()
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        return Product(
            source=str(data["source"]),
            external_id=str(data["external_id"]),
            title=str(data["title"]),
            url=str(data["url"]),
            price=float(data["price"]),
            original_price=float(data["original_price"]) if data.get("original_price") is not None else None,
            image_url=data.get("image_url"),
            currency=str(data.get("currency") or "BRL"),
            note=data.get("note"),
            affiliate_url=data.get("affiliate_url"),
            rating=float(data["rating"]) if data.get("rating") is not None else None,
            rating_count=data.get("rating_count"),
            seller_reputation_pct=data.get("seller_reputation_pct"),
            category=data.get("category"),
            source_category_id=data.get("source_category_id"),
            category_key=data.get("category_key"),
            identity=identity.attributes(data.get("identity")),
            enrichment=data["enrichment"] if isinstance(data.get("enrichment"), dict) else {},
            availability=Availability(**data["availability"]) if data.get("availability") is not None else None,
            cached=data.get("cached", False),
            refresh_failed=data.get("refresh_failed", False),
            terms=Terms(**data["terms"]) if data.get("terms") is not None else None,
            promotion=Coupon(**data["promotion"]) if data.get("promotion") is not None else None,
            seller=data.get("seller"),
            coupon=data.get("coupon"),
            coupon_note=data.get("coupon_note"),
            price_context=data.get("price_context"),
            fetched_at=fetched_at,
            recheck_after=datetime.fromisoformat(data["recheck_after"]) if data.get("recheck_after") else None,
            retry_channels=tuple(data.get("retry_channels", ())),
            sold_count=int(data["sold_count"]) if data.get("sold_count") is not None else None,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


class SeenStore:
    def __init__(self, db_path: str = "promos.db", *, uri: bool = False) -> None:
        if db_path and db_path != ":memory:" and not uri:
            _restrict_permissions(Path(db_path), create=True)
            for ext in ("-wal", "-shm", "-journal"):
                sidecar = Path(str(db_path) + ext)
                if sidecar.exists():
                    _restrict_permissions(sidecar)
        self.conn = sqlite3.connect(db_path, uri=uri)
        self.conn.execute('PRAGMA foreign_keys=ON')
        try:
            self._migrate()
        except Exception:
            self.conn.close()
            raise

    def __enter__(self) -> "SeenStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("Versão do banco mais recente que a aplicação")
        if version == SCHEMA_VERSION:
            return
        self.conn.execute("PRAGMA journal_mode=WAL")
        with self.conn:
            if not self.conn.in_transaction:
                self.conn.execute("BEGIN IMMEDIATE")
            self._create_schema(version)
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _create_schema(self, version: int) -> None:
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
        if version < 2:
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
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS backlog (
                dedupe_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        self.conn.execute("""CREATE TABLE IF NOT EXISTS delivery_queue (
            id INTEGER PRIMARY KEY, dedupe_key TEXT NOT NULL, channel TEXT NOT NULL,
            payload TEXT NOT NULL, price REAL NOT NULL,
            state TEXT NOT NULL CHECK(state IN
                ('PENDING','PROCESSING','SENT','RETRY','UNKNOWN','FAILED','EXPIRED')),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, next_attempt TEXT, last_error TEXT, message_id TEXT
        )""")
        self.conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS queue_active
            ON delivery_queue(dedupe_key, channel)
            WHERE state IN ('PENDING','RETRY','PROCESSING','UNKNOWN')""")
        self.conn.execute("""CREATE INDEX IF NOT EXISTS queue_lookup
            ON delivery_queue(dedupe_key, channel, state, expires_at)""")

        self.conn.execute("""CREATE TABLE IF NOT EXISTS delivery_resolutions (
            job_id INTEGER PRIMARY KEY, action TEXT NOT NULL CHECK(action IN ('sent','retry','expire')),
            resolved_at TEXT NOT NULL, previous_error TEXT, replacement_id INTEGER UNIQUE
        )""")

        identity.schema(self.conn)
        matching.schema(self.conn, version)
        price_analysis.schema(self.conn)

    def _batches(self, products, operation):
        """Confirma o lote antes de expor seus resultados. A fila usa transações separadas."""
        iterator = iter(products)
        while batch := list(islice(iterator, 250)):
            with self.conn:
                result = [operation(p) for p in batch]
            yield from result

    def resolve_listings(self, products):
        return self._batches(products, lambda p: identity.resolve(self.conn, p))

    def record_prices(self, products):
        return sum(self._batches(products, lambda p: self._record(p, p.fetched_at)))

    def resolve_listing(self, product):
        with self.conn:
            return identity.resolve(self.conn, product)

    def recover_queue(self, now: datetime, max_attempts: int) -> None:
        """Somente o publicador exclusivo pode recuperar tentativas interrompidas."""
        stamp = now.isoformat()
        with self.conn:
            self.conn.execute("""UPDATE delivery_queue SET state='UNKNOWN', updated_at=?,
                last_error='interrupted' WHERE state='PROCESSING'""", (stamp,))
            self.conn.execute("""UPDATE delivery_queue SET state='EXPIRED', updated_at=?, next_attempt=NULL
                WHERE state IN ('PENDING','RETRY') AND expires_at < ?""", (stamp, stamp))

            self.conn.execute("""UPDATE delivery_queue SET state='FAILED',updated_at=?,next_attempt=NULL,
                last_error='attempt_limit' WHERE state='RETRY' AND attempts>=?""", (stamp, max_attempts))

    def pause_destination(self, channel: str, now: datetime, seconds: float) -> None:
        until = now + timedelta(seconds=min(seconds, (datetime.max.replace(tzinfo=now.tzinfo) - now).days * 86400))
        self.set_kv("delivery_pause:" + channel, until.isoformat())

    def destination_order(self) -> dict[str, str]:
        """Dê prioridade aos destinos atendidos há mais tempo quando o orçamento for curto."""
        return dict(self.conn.execute("""SELECT channel,MAX(updated_at) FROM delivery_queue
            WHERE attempts>0 GROUP BY channel"""))

    def stage(self, entries, now: datetime, *, superseded=(), held=()) -> None:
        """Persiste o lote inteiro antes do primeiro envio, inclusive itens adiados por limites."""
        stamp = now.isoformat()
        with self.conn:
            for item in held:
                payload = _serialize_product(item)
                self.conn.execute("""UPDATE delivery_queue SET payload=? WHERE dedupe_key=?
                    AND state IN ('PENDING','RETRY')""", (payload, item.dedupe_key))
                self.conn.execute("UPDATE backlog SET payload=? WHERE dedupe_key=?", (payload, item.dedupe_key))
            for key in superseded:
                self.conn.execute("""UPDATE delivery_queue SET state='EXPIRED', updated_at=?,
                    last_error='superseded' WHERE dedupe_key=? AND state IN ('PENDING','RETRY')""",
                    (stamp, key))
                self.conn.execute("DELETE FROM backlog WHERE dedupe_key=?", (key,))
            for product, channels, expiry in entries:
                key = product.dedupe_key
                payload = _serialize_product(product)
                for channel in channels:
                    self.conn.execute("""INSERT INTO delivery_queue
                        (dedupe_key,channel,payload,price,state,created_at,updated_at,expires_at,next_attempt)
                        SELECT ?,?,?,?,'PENDING',?,?,?,? WHERE NOT EXISTS (
                            SELECT 1 FROM delivery_queue WHERE dedupe_key=? AND channel=?
                            AND state IN ('FAILED','EXPIRED') AND expires_at >= ?)
                        ON CONFLICT DO NOTHING""",
                        (key, channel, payload, product.price, stamp, stamp, expiry.isoformat(), stamp,
                         key, channel, stamp))
                # Uma nova observação pode atualizar o preço, nunca o prazo ou as tentativas.
                self.conn.execute("""UPDATE delivery_queue SET payload=?,price=?,updated_at=?
                    WHERE dedupe_key=? AND state IN ('PENDING','RETRY') AND payload<>?""",
                    (payload, product.price, stamp, key, payload))
                self.conn.execute("DELETE FROM backlog WHERE dedupe_key=?", (key,))

    def format_failed(self, product, channel, now, permanent):
        # Uma segunda falha de preparação encerra a entrega sem reservar envio.
        with self.conn:
            self.conn.execute("""UPDATE delivery_queue SET
                state=CASE WHEN ? OR last_error='format' THEN 'FAILED' ELSE state END,
                last_error='format', updated_at=?
                WHERE dedupe_key=? AND channel=? AND state IN ('PENDING','RETRY')""",
                (permanent, now.isoformat(), product.dedupe_key, channel))

    def claim(self, product: Product, channel: str, now: datetime) -> int | None:
        stamp = now.isoformat()
        if (self.get_kv("delivery_pause:" + channel) or "") > stamp:
            return None
        with self.conn:
            cursor = self.conn.execute("""UPDATE delivery_queue SET state='PROCESSING',
                attempts=attempts+1, updated_at=?, next_attempt=NULL
                WHERE dedupe_key=? AND channel=? AND state IN ('PENDING','RETRY')
                  AND expires_at>=? AND next_attempt<=?""", (stamp, product.dedupe_key, channel, stamp, stamp))
            if not cursor.rowcount:
                return None
            return self.conn.execute("""SELECT id FROM delivery_queue
                WHERE dedupe_key=? AND channel=? AND state='PROCESSING'""",
                (product.dedupe_key, channel)).fetchone()[0]

    def attempt_info(self, job: int) -> tuple[int, datetime]:
        attempts, expires = self.conn.execute(
            "SELECT attempts,expires_at FROM delivery_queue WHERE id=?", (job,)).fetchone()
        return attempts, datetime.fromisoformat(expires)

    def finish(self, job: int, state: str, now: datetime, *, retry_at: datetime | None = None,
               message_id: str | None = None) -> None:
        if state not in ('SENT', 'UNKNOWN', 'RETRY', 'FAILED', 'EXPIRED'):
            raise ValueError(state)
        stamp = now.isoformat()
        with self.conn:
            cursor = self.conn.execute("""UPDATE delivery_queue SET state=?,updated_at=?,
                next_attempt=?,message_id=?,last_error=? WHERE id=? AND state='PROCESSING'""",
                (state, stamp, (retry_at or now).isoformat() if state == 'RETRY' else None, message_id,
                 {'UNKNOWN': 'unconfirmed', 'RETRY': 'rejected', 'FAILED': 'failed'}.get(state), job))
            if not cursor.rowcount:
                raise RuntimeError("Transição de entrega inválida")
            if state == 'SENT':
                self._publish_history(job, now)

    def resolve_unknown(self, job: int, action: str, now: datetime) -> None:
        """Decisão local explícita, sem envio. A repetição mantém a validade original."""
        if action not in ("sent", "retry", "expire"):
            raise ValueError("Ação inválida")
        stamp = now.isoformat()
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute("""SELECT expires_at,last_error FROM delivery_queue
                WHERE id=? AND state='UNKNOWN'""", (job,)).fetchone()
            if not row:
                raise ValueError("Entrega ausente ou já resolvida")
            expiry, error = row
            replacement = None
            if action == "sent":
                self._publish_history(job, now)
                self.conn.execute("""UPDATE delivery_queue SET state='SENT',updated_at=?,last_error=NULL
                    WHERE id=?""", (stamp, job))
            elif action == "expire":
                if datetime.fromisoformat(expiry) >= now:
                    raise ValueError("Oferta ainda válida")
                self.conn.execute("""UPDATE delivery_queue SET state='EXPIRED',updated_at=?,
                    last_error='manual_expiry' WHERE id=?""", (stamp, job))
            else:
                if datetime.fromisoformat(expiry) <= now:
                    raise ValueError("Oferta expirada")
                self.conn.execute("""UPDATE delivery_queue SET state='FAILED',updated_at=?,
                    last_error='manual_retry' WHERE id=?""", (stamp, job))
                replacement = self.conn.execute("""INSERT INTO delivery_queue
                    (dedupe_key,channel,payload,price,state,created_at,updated_at,expires_at,next_attempt)
                    SELECT dedupe_key,channel,payload,price,'PENDING',?,?,expires_at,?
                    FROM delivery_queue WHERE id=?""", (stamp, stamp, stamp, job)).lastrowid
            self.conn.execute("""INSERT INTO delivery_resolutions
                (job_id,action,resolved_at,previous_error,replacement_id) VALUES (?,?,?,?,?)""",
                (job, action, stamp, error, replacement))

    def _publish_history(self, job: int, now: datetime) -> None:
        payload, channel = self.conn.execute(
            "SELECT payload, channel FROM delivery_queue WHERE id=?", (job,)).fetchone()
        product = _deserialize_product(payload)
        if product is None:
            raise ValueError("Payload inválido")
        self._write_sent(product, channel, now)

    def _last_delivery(self, dedupe_key: str, channel: str) -> tuple[float, datetime] | None:
        row = self.conn.execute(
            """SELECT price, sent_at FROM deliveries
               WHERE dedupe_key = ? AND channel IN (?, ?, '*')
               ORDER BY CASE WHEN channel = ? THEN 0 ELSE 1 END, sent_at DESC
               LIMIT 1""",
            (dedupe_key, channel, "telegram" if channel.startswith("telegram:") else channel, channel),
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
        return self._due(product, last, now, cooldown_days, drop_pct)

    @staticmethod
    def _due(product, last, now, cooldown_days, drop_pct):
        if last is None:
            return True
        last_price, sent_at = last
        now = now or _now()
        if now - sent_at < timedelta(days=cooldown_days):
            return False
        return product.price <= last_price * (1 - drop_pct / 100)

    def selection_batches(self, filtered, channels, settings, now):
        """Lotes de chaves já deduplicadas, sem mudar reservas ou gravar estado."""
        cutoff = (now - timedelta(days=settings.price_history_window_days)).isoformat()
        while batch := list(islice(filtered, 250)):
            keys = [p.dedupe_key for _, p in batch]
            marks = ",".join("?" for _ in keys)
            deliveries = {}
            for key, channel, price, stamp in self.conn.execute(
                    f"SELECT dedupe_key,channel,price,sent_at FROM deliveries WHERE dedupe_key IN ({marks})", keys):
                deliveries.setdefault(key, {})[channel] = (stamp, price)
            waiting = []
            for rank, p in batch:
                seen = deliveries.get(p.dedupe_key, {})
                needed = []
                for name in channels:
                    alias = "telegram" if name.startswith("telegram:") else name
                    if p.retry_channels and name not in p.retry_channels and alias not in p.retry_channels:
                        continue
                    last = seen.get(name)
                    if not last:
                        last = max((seen[k] for k in ("*", alias) if k in seen),
                                   key=lambda value: value[0], default=None)
                    delivery = (last[1], datetime.fromisoformat(last[0])) if last else None
                    if self._due(p, delivery, now, settings.repost_cooldown_days, settings.repost_price_drop_pct):
                        needed.append(name)
                if needed:
                    waiting.append((rank, p, needed))

            prices = {}
            if settings.price_history_filter and waiting:
                values = ",".join("(?,?)" for _ in waiting)
                params = [x for _, p, _ in waiting for x in
                          (p.dedupe_key, p.fetched_at.astimezone(timezone.utc).isoformat())]
                rows = self.conn.execute(f"""WITH w(k,b) AS (VALUES {values})
                    SELECT h.dedupe_key,h.price FROM w JOIN price_history h
                    ON h.dedupe_key=w.k AND h.seen_at>=? AND h.seen_at<w.b""", [*params, cutoff])
                for key, price in rows:
                    prices.setdefault(key, []).append(float(price))
            for rank, p, needed in waiting:
                sample = prices.get(p.dedupe_key, ())
                median = statistics.median(sample) if len(sample) >= settings.price_history_min_points else None
                yield rank, p, needed, median

    def mark_sent(self, product: Product, channel: str, now: datetime | None = None) -> None:
        with self.conn:
            self._write_sent(product, channel, now or _now())

    def _write_sent(self, product: Product, channel: str, now: datetime) -> None:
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

    def record_price(self, product: Product, now: datetime | None = None) -> bool:
        """Grava no histórico quando o preço muda ou após 24h desde o último registro."""
        with self.conn:
            return self._record(product, now or product.fetched_at)

    def history(self, **options):
        return price_analysis.history(self.conn, **options)

    def _record(self, product, when):
        if (when.utcoffset() is None or product.currency != "BRL" or product.unavailable
                or product.commercial_error or product.cached
                or (product.terms and product.terms.included_coupon)
                or product.recheck_after or type(product.price) not in (int, float)
                or not math.isfinite(product.price) or product.price <= 0):
            return False
        when = when.astimezone(timezone.utc)
        listing = identity.resolve(self.conn, product)
        reference = product.original_price
        if type(reference) not in (int, float) or not math.isfinite(reference) or reference <= 0:
            reference = None
        inserted = self.conn.execute("""INSERT INTO observations VALUES (?,?,?,?,?)
            ON CONFLICT(listing_id,currency,observed_at) DO NOTHING""",
            (listing.id, product.currency, when.isoformat(), product.price, reference))
        if not inserted.rowcount:
            return False
        last = self.conn.execute(
            """SELECT price, seen_at FROM price_history
               WHERE dedupe_key = ?
               ORDER BY seen_at DESC, rowid DESC
               LIMIT 1""",
            (product.dedupe_key,),
        ).fetchone()
        if last is not None:
            last_price = float(last[0])
            last_seen = datetime.fromisoformat(last[1])
            if last_seen.tzinfo is None:
                last_seen = last_seen.replace(tzinfo=timezone.utc)
            if (
                abs(last_price - product.price) < 1e-6
                and abs((when - last_seen).total_seconds()) < PRICE_HEARTBEAT_HOURS * 3600
            ):
                return False
        self.conn.execute(
            "INSERT INTO price_history (dedupe_key, price, seen_at) VALUES (?, ?, ?)",
            (product.dedupe_key, product.price, when.isoformat()),
        )
        return True

    def price_median(
        self,
        dedupe_key: str,
        *,
        window_days: int = 30,
        min_points: int = 5,
        before: datetime | None = None,
        now: datetime | None = None,
    ) -> float | None:
        """Mediana dos preços vistos na janela, ou None se ainda não há histórico suficiente."""
        cutoff = ((now or _now()) - timedelta(days=window_days)).isoformat()
        rows = self.conn.execute(
            "SELECT price FROM price_history WHERE dedupe_key = ? AND seen_at >= ? AND seen_at < ?",
            (dedupe_key, cutoff, before.astimezone(timezone.utc).isoformat() if before else "9999"),
        ).fetchall()
        if len(rows) < min_points:
            return None
        return float(statistics.median(float(row[0]) for row in rows))

    def load_backlog(self) -> list[Product]:
        rows = self.conn.execute("SELECT payload FROM backlog ORDER BY updated_at ASC").fetchall()
        products: list[Product] = []
        for (raw,) in rows:
            product = _deserialize_product(raw)
            if product is None:
                raise ValueError("Payload legado inválido")
            products.append(product)
        # Projeção para seleção e relatórios. Nunca regravar essa lista como fila.
        queued: dict[str, Product] = {}
        for key, channel, raw in self.conn.execute("""SELECT dedupe_key,channel,payload
                FROM delivery_queue WHERE state IN ('PENDING','RETRY') ORDER BY id"""):
            if key not in queued:
                item = _deserialize_product(raw)
                if item is None:
                    raise ValueError("Payload inválido")
                item.retry_channels = ()
                queued[key] = item
            queued[key].retry_channels += (channel,)
        return products + list(queued.values())

    def save_backlog(self, products: list[Product], now: datetime | None = None) -> None:
        when = (now or _now()).isoformat()
        with self.conn:
            self.conn.execute("DELETE FROM backlog")
            for product in products:
                self.conn.execute(
                    "INSERT OR REPLACE INTO backlog (dedupe_key, payload, updated_at) VALUES (?, ?, ?)",
                    (product.dedupe_key, _serialize_product(product), when),
                )

    def prune_price_history(self, keep_days: int = 181, now: datetime | None = None) -> int:
        cutoff = ((now or _now()) - timedelta(days=keep_days)).isoformat()
        with self.conn:
            cursor = self.conn.execute("DELETE FROM price_history WHERE seen_at < ?", (cutoff,))
            self.conn.execute("DELETE FROM observations WHERE observed_at < ?", (cutoff,))
        return cursor.rowcount

    def get_kv(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_kv(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
