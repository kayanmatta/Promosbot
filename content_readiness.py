"""Leitura local para curadoria. Não resolve DNS nem autoriza downloads."""
import ipaddress
import re
from dataclasses import dataclass

from outbound import _public, parse_url
from utils import normalize


@dataclass(frozen=True)
class Metadata:
    origin: str
    description: str | None = None
    image_url: str | None = None
    width: int | None = None
    height: int | None = None
    format: str | None = None


@dataclass(frozen=True)
class Readiness:
    score: int
    title: bool
    description: bool
    image_reference: bool
    url_valid: bool | None
    dimensions: tuple | None
    format: str | None
    origin: str
    commercial: bool
    metadata_origin: str | None
    reuse_authorized: bool | None = None
    aesthetics: str | None = None


def image_reference(url):
    if not url:
        return None
    try:
        _, host, _ = parse_url(url)
    except (ValueError, TypeError):
        return False
    try:
        return _public(ipaddress.ip_address(host))
    except ValueError:
        labels = host.split(".")
        return (len(labels) > 1 and labels[-1].isalpha() and
                all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels))


def assess_content(p, metadata=None):
    tokens = set(re.findall(r"[a-z]{3,}", normalize(p.title or "")))
    tokens -= {"oferta", "produto", "promocao", "imperdivel", "com", "para", "novo", "super"}
    title = len(tokens) >= 2 and not re.search(r"https?://", p.title, re.I)
    valid = image_reference(p.image_url)
    origin = metadata.origin.strip() if metadata and isinstance(metadata.origin, str) else None
    description = bool(origin and isinstance(metadata.description, str) and metadata.description.strip())
    dimensions = fmt = None
    if valid and origin and metadata.image_url == p.image_url:
        pair = metadata.width, metadata.height
        if all(type(x) is int and x > 0 for x in pair):
            dimensions = pair
        if isinstance(metadata.format, str) and metadata.format.lower() in ("jpeg", "jpg", "png", "webp"):
            fmt = metadata.format.lower()
    commercial = bool(p.source and p.is_valid())
    points = (25 * title + 15 * description + 15 * bool(valid) + 15 * commercial +
              20 * bool(dimensions and min(dimensions) >= 600) + 10 * bool(fmt))
    return Readiness(points, title, description, bool(p.image_url), valid, dimensions, fmt,
                     p.source, commercial, origin or None)
