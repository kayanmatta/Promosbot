"""Política local dos links publicados. Não resolve DNS nem segue redirects."""
import re
from urllib.parse import urlsplit

STORES = {
    "mercadolivre": ("mercadolivre.com.br", "mercadolibre.com.br", "meli.la"),
    "amazon": ("amazon.com.br", "amzn.to", "amzn.asia"),
    "kabum": ("kabum.com.br",),
    "shopee": ("shopee.com.br", "shope.ee"),
}
AWIN = ("awin1.com", "tidd.ly")


def allowed_url(source: str, url: str, *, affiliate=False) -> bool:
    if not isinstance(url, str) or re.search(r'[\s\x00-\x1f\x7f\\<>"{}]', url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or parts.port not in (None, 443):
            return False
    except ValueError:
        return False
    if parts.netloc.lower() not in (host, host + ":443") or not parts.netloc.isascii():
        return False
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        return False
    domains = STORES.get(source.lower())
    if domains is None:
        # Anunciante configurado pelo operador. Apenas Awin para deeplinks do feed.
        return not affiliate or any(host == d or host.endswith("." + d) for d in AWIN)
    if source.lower() == "kabum":
        domains += AWIN  # O feed pode fornecer somente aw_deep_link.
    return any(host == d or host.endswith("." + d) for d in domains)
