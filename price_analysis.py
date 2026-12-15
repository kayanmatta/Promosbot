"""Histórico analítico em UTC, separado da série legada de publicação."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median, fmean


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS observations (
        listing_id INTEGER NOT NULL REFERENCES listings(id), currency TEXT NOT NULL,
        observed_at TEXT NOT NULL, price REAL NOT NULL CHECK(price>0), reference REAL,
        PRIMARY KEY(listing_id,currency,observed_at)) WITHOUT ROWID""")


@dataclass(frozen=True)
class History:
    minimum: float | None
    maximum: float | None
    median: float | None
    mean: float | None
    latest: float | None
    count: int
    days: int
    sources: int
    variation_pct: float | None
    age_days: float | None
    coverage: float
    sufficient: bool
    daily: tuple
    by_source: dict
    latest_at: datetime | None
    currency: str
    window: int
    spreads: tuple


def history(conn, *, before, listing_id=None, canonical_id=None, currency="BRL",
            days=30, min_days=5, current=None):
    if (listing_id is None) == (canonical_id is None) or before.utcoffset() is None:
        raise ValueError("Escolha um anúncio ou produto e uma data com fuso")
    if not 1 <= days <= 180 or min_days < 1:
        raise ValueError("Janela ou amostra inválida")
    end = before.astimezone(timezone.utc)
    start = end - timedelta(days=days)
    field, value = ("l.id", listing_id) if listing_id is not None else ("l.canonical_id", canonical_id)
    rows = conn.execute(f"""SELECT l.source,o.observed_at,o.price FROM listings l
        JOIN observations o ON o.listing_id=l.id WHERE {field}=? AND o.currency=?
        AND o.observed_at>=? AND o.observed_at<? ORDER BY o.observed_at,l.id""",
                        (value, currency, start.isoformat(), end.isoformat()))
    return summarize(rows, end, days, min_days, current, currency)


def summarize(rows, end, days, min_days, current, currency):
    groups = defaultdict(list)
    low = high = latest = first = last = None
    count = 0
    for source, stamp, price in rows:
        groups[stamp[:10], source].append(price)
        low = price if low is None else min(price, low)
        high = price if high is None else max(price, high)
        latest = price
        first = first or stamp
        last = stamp
        count += 1
    per_day = defaultdict(list)
    per_source = defaultdict(list)
    for (date, source), values in groups.items():
        center = median(values)
        per_day[date].append(center)
        per_source[source].append(center)
    daily = tuple((day, median(values)) for day, values in sorted(per_day.items()))
    centers = [value for _, value in daily]
    center = median(centers) if count else None
    change = (current / center - 1) * 100 if current is not None and center else None
    age = (end - datetime.fromisoformat(first)).total_seconds() / 86400 if first else None
    return History(low, high, center, fmean(centers) if count else None, latest,
                   count, len(daily), len(per_source), change, age, min(1, len(daily) / days),
                   len(daily) >= min_days, daily, {s: median(v) for s, v in per_source.items()},
                   datetime.fromisoformat(last) if last else None, currency, days,
                   tuple(100 * (max(v) / min(v) - 1) for v in per_day.values() if len(v) > 1))
