"""Resolve authorized ML short links without cookies or affiliate attestation."""
import time
from urllib.parse import urljoin, urlsplit
from outbound import parse_url, _addresses, _exchange, BlockedURL
from kw_ml_bridge import HOSTS
from kw_ml_urls import normalize


def resolve(url, timeout=12):
    deadline = time.monotonic() + min(30, max(1, timeout))
    for hop in range(6):
        parts, host, port = parse_url(url)
        if parts.scheme != 'https' or port != 443 or parts.netloc != host or host not in HOSTS | {'meli.la'}:
            raise BlockedURL()
        if host in HOSTS:
            # Do not guess the product behind a social storefront.
            return normalize(url)
        if parts.fragment or parts.query or not parts.path.strip('/'):
            raise BlockedURL()
        if hop == 5:
            raise BlockedURL()
        with _exchange(parts, host, port, _addresses(host, port), 'GET',
                       {'User-Agent': 'KW-PROMOS/22', 'Accept': 'text/html'}, None, deadline) as response:
            location = response.headers.get('Location')
            if response.status not in (301, 302, 303, 307, 308) or not location:
                raise BlockedURL()
            url = urljoin(url, location)
    raise BlockedURL()
