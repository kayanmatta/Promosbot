"""Cache temporário por parte. Apenas hashes e datas passam ao KV."""
import csv
import gzip
import io
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from tempfile import TemporaryFile
from urllib.error import HTTPError
from urllib.request import Request

from availability import freshness
from collectors import FETCH_ERRORS, _norm_key, _shopee_failure, _ShopeeFormat
from limits import ContentTooLarge, InvalidContent, remaining
from outbound import open_request
from utils import parse_brl, retry_after


def identity(data):
    raw = data.get("itemid", "").strip() or data.get("product_link", "").strip()
    return raw, sha256(raw.encode()).digest()


def rows(file, budget):
    file.seek(0)
    text = io.TextIOWrapper(file, encoding="utf-8-sig", newline="")

    size = 0

    def lines():
        nonlocal size
        while line := text.readline(524289):
            budget.check()
            size += len(line)
            if size > 524288 or line.count(",") > 4096:
                raise _ShopeeFormat("record_size")
            yield line


    try:
        reader = csv.reader(lines(), strict=True)
        header = [_norm_key(x) for x in next(reader, [])]
        if (not {"title", "price", "product_link"} <= set(header)
                or len(header) != len(set(header)) or len(header) > 256):
            raise _ShopeeFormat("header")
        size = 0
        for values in reader:
            size = 0
            if not values:
                continue
            if len(values) != len(header):
                raise _ShopeeFormat("csv")
            yield dict(zip(header, values))
    finally:
        text.detach()


def modified(header, now):
    try:
        parsed = parsedate_to_datetime(header)
        if parsed.tzinfo is None:
            return None
        stamp = parsed.astimezone(timezone.utc)
        return stamp if stamp <= now else None
    except (ValueError, TypeError, OverflowError, IndexError, OSError):
        return None


@dataclass
class Snapshot:
    file: object
    digest: str
    stamp: datetime
    origin: datetime | None
    count: int
    size: int
    index: dict = field(repr=False)
    identified: int
    validators: dict = field(repr=False)


def transfer(response, file, cap, deadline, info):
    length = response.headers.get("Content-Length")
    if length is not None:
        if not re.fullmatch("[0-9]{1,18}", length):
            raise InvalidContent()
        if int(length) > cap:
            raise ContentTooLarge()
    if response.status != 200 or response.headers.get("Content-Encoding", "identity").lower() not in ("identity", "gzip"):
        raise InvalidContent()
    while True:
        remaining(deadline)
        chunk = response.read(min(65536, cap - info["bytes"] + 1))
        if not chunk:
            break
        info["bytes"] += len(chunk)
        if info["bytes"] > cap:
            raise ContentTooLarge()
        file.write(chunk)
    if length is not None and info["bytes"] != int(length):
        raise InvalidContent()


def expand(raw, target, cap, budget, info):
    raw.seek(0)
    compressed = raw.read(2) == b"\x1f\x8b"
    raw.seek(0)
    digest = sha256()
    stream = gzip.GzipFile(fileobj=raw) if compressed else raw
    with stream:
        while True:
            budget.check()
            chunk = stream.read(min(65536, cap - info["expanded"] + 1))
            if not chunk:
                break
            info["expanded"] += len(chunk)
            if info["expanded"] > cap:
                raise ContentTooLarge()
            digest.update(chunk)
            target.write(chunk)
    return digest.hexdigest()


class Cache:
    def __init__(self, settings):
        self.cfg = settings
        self.files = {}
        self.due = {}
        self.age = min(settings.feed_max_age_minutes, freshness(settings.freshness_minutes).get(
            "shopee", settings.feed_max_age_minutes)) * 60

    def close(self):
        for snap in self.files.values():
            snap.file.close()
        self.files.clear()

    def refresh(self, part, budget, checkpoint, now, info, caps):
        old = self.files.get(part.key)
        headers = old.validators if old else {}
        budget.request()
        timeout = min(self.cfg.downloads.timeout_seconds, budget.end - budget.clock())
        deadline = time.monotonic() + timeout
        try:
            with TemporaryFile() as raw:
                with open_request(Request(part.url, headers=headers), timeout) as response:
                    transfer(response, raw, caps[0], deadline, info)
                    validators = {}
                    for name, key in (("ETag", "If-None-Match"), ("Last-Modified", "If-Modified-Since")):
                        value = response.headers.get(name, "")
                        if re.fullmatch("[ -~]{1,512}", value):
                            validators[key] = value
                file = TemporaryFile()
                try:
                    digest = expand(raw, file, caps[1], budget, info)
                    origin = modified(validators.get("If-Modified-Since", ""), now)
                    if old and old.digest == digest:
                        if origin and origin < old.stamp:
                            old.stamp = origin
                            if checkpoint is not None:
                                checkpoint.set_kv("shopee:version:" + digest, origin.isoformat())
                        if origin and (not old.origin or origin > old.origin):
                            old.origin = origin
                        old.validators = validators
                        return old, True
                    if old and old.origin and origin and origin < old.origin:
                        raise _ShopeeFormat("older_version")
                    valid = False
                    index = {}
                    identified = 0
                    for data in rows(file, budget):
                        info["rows"] += 1
                        if info["rows"] > caps[2]:
                            raise _ShopeeFormat("scan_limit")
                        raw_key, hashed = identity(data)
                        if raw_key:
                            identified += 1
                            # Formato canônico independe da ordem das colunas.
                            fields = sorted((k, v.strip()) for k, v in data.items() if v.strip())
                            signature = sha256(repr(fields).encode()).digest()
                            if index.setdefault(hashed, signature) != signature:
                                index[hashed] = None
                        if not valid and data["title"].strip() and data["product_link"].startswith("https://"):
                            valid = parse_brl(data["price"]) is not None
                    if not valid:
                        raise _ShopeeFormat("rows")
                    stamp = origin or now
                    if old and (now - stamp).total_seconds() >= self.age:
                        raise _ShopeeFormat("stale")
                    repeated = False
                    if checkpoint is not None:
                        key = "shopee:version:" + digest
                        previous = checkpoint.get_kv(key) or checkpoint.get_kv("csv:" + digest)
                        legacy, _, first = (checkpoint.get_kv("shopee:last_csv") or "").partition("|")
                        if not previous and legacy == digest:
                            previous = first
                        if previous:
                            stamp = min(stamp, datetime.fromisoformat(previous))
                            repeated = digest not in self.new_versions
                        else:
                            self.new_versions.add(digest)
                        latest = "shopee:part:" + part.key
                        prior_origin = checkpoint.get_kv(latest + ":modified")
                        if origin and prior_origin and origin < datetime.fromisoformat(prior_origin):
                            raise _ShopeeFormat("older_version")
                        if repeated and checkpoint.get_kv(latest) not in (None, "", digest):
                            raise _ShopeeFormat("older_version")
                        checkpoint.set_kv(key, stamp.isoformat())
                        checkpoint.set_kv(latest, digest)
                        if origin:
                            checkpoint.set_kv(latest + ":modified", origin.isoformat())
                    snap = Snapshot(file, digest, stamp, origin, info["rows"], info["expanded"], index, identified, validators)
                    self.files[part.key] = snap
                    if old:
                        old.file.close()
                    return snap, repeated
                finally:
                    if part.key not in self.files or self.files[part.key].file is not file:
                        file.close()
        except HTTPError as exc:
            if exc.code == 304 and headers:
                return old, True
            if exc.headers:
                wait = retry_after(exc.headers.get("Retry-After"), "")
                budget.resume = max(budget.resume, budget.clock() + wait)
            raise

    def cycle(self, budget, checkpoint=None, clock=lambda: datetime.now(timezone.utc)):
        cfg = self.cfg.shopee_sources
        total = cfg.total_mib << 20
        wire = expanded = count = 0
        self.report = {}
        self.new_versions = set()
        available = {}
        for part in cfg.parts:
            start = budget.clock()
            now = clock()
            snap = self.files.get(part.key)
            info = self.report[part.key] = dict(bytes=0, expanded=0, rows=0, cache=False, candidates=0,
                                              unique=0, duplicates=0, last_modified=None, first_seen_or_modified=None)
            caps = (min(total - wire, cfg.file_mib << 20), min(total - expanded, cfg.file_mib << 20),
                    min(cfg.total_rows - count, cfg.rows))
            # Reserve espaço para as demais partes ainda residentes entre ciclos.
            others = [s for name, s in self.files.items() if name != part.key]
            caps = (caps[0], min(caps[1], total - sum(s.size for s in others)),
                    min(caps[2], cfg.total_rows - sum(s.count for s in others)))
            try:
                if min(caps) <= 0:
                    raise _ShopeeFormat("global_limit")
                if snap and start < self.due.get(part.key, 0) and (now - snap.stamp).total_seconds() < self.age:
                    repeated = True
                else:
                    snap, repeated = self.refresh(part, budget, checkpoint, now, info, caps)
                    self.due[part.key] = budget.clock() + part.refresh_minutes * 60
                info.update(state="unchanged" if repeated else "updated", cache=repeated)
            except FETCH_ERRORS as exc:
                failure = _shopee_failure(exc)
                info.update(state="expired" if failure.status in (401, 403, 410) else "unavailable",
                            reason=failure.reason or "download", status=failure.status, cache=bool(snap))
            wire += info["bytes"]
            expanded += info["expanded"]
            count += info["rows"]
            if snap:
                info.update(unique=len(snap.index), duplicates=snap.identified - len(snap.index))
                info.update(first_seen_or_modified=snap.stamp.isoformat(),
                            last_modified=snap.origin.isoformat() if snap.origin else None)
                if (clock() - snap.stamp).total_seconds() >= self.age:
                    info.update(state="stale", cache=False)
                    self.due.pop(part.key, None)
                elif snap.count > cfg.total_rows - count + info["rows"] or snap.size > total - expanded + info["expanded"]:
                    info.update(state="unavailable", reason="global_limit", cache=False)
                else:
                    count += max(0, snap.count - info["rows"])
                    expanded += max(0, snap.size - info["expanded"])
                    info["rows"] = snap.count
                    available[part.key] = snap
            if info.get("reason") in ("older_version", "stale"):
                info["state"] = "stale"
            info["seconds"] = round(budget.clock() - start, 4)
        return available
