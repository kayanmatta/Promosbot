"""Pega Oferta 1.4.1 (MIT), adapted to KW's bounded, allowlisted transport.

Discovery signals never carry commercial claims or an affiliate attestation.
"""
from dataclasses import dataclass
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
import re
import json
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

from collection_budget import active
from kw_ml_bridge import HOSTS, original_identity
from kw_ml_urls import normalize
from limits import bounded_read
from outbound import BlockedURL, _addresses, _exchange, parse_url

SHORT = {"meli.la", "shope.ee", "shp.ee", "s.shopee.com.br", "amzn.to", "amzn.asia", "a.co"}
AMAZON = {"www.amazon.com.br", "amazon.com.br"}
SHOPEE = {"www.shopee.com.br", "shopee.com.br"}
ML_INTERMEDIATE = {"mercadolivre.com", "www.mercadolivre.com"}
MARKET_HOSTS = HOSTS | AMAZON | SHOPEE | SHORT | ML_INTERMEDIATE
TRACK = {"tag", "ref", "ref_", "fbclid", "gclid", "linkcode", "linkid", "ascsubtag",
         "creative", "creativeasin", "camp", "af_siteid", "aff_fcid", "aff_fsk",
         "aff_platform", "sk", "mmp_pid", "uls_trackid", "sp_atk", "xptdk", "af_sub_siteid",
         "af_click_lookback", "forceinapp"}
CHANNEL = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")
URL = re.compile(r'https://[^\s<>"\x00-\x1f]+')
MAX_HTML = 1_500_000


@dataclass(frozen=True)
class Signal:
    event: str
    observed: datetime
    urls: tuple[str, ...]


def safe_url(url, hosts=None):
    p, host, port = parse_url(url)
    if (p.scheme != "https" or port != 443 or p.netloc != host or p.fragment
            or len(url) > 2000 or (hosts is not None and host not in hosts)):
        raise BlockedURL()
    return p


def strip_tracking(url):
    p = safe_url(url, MARKET_HOSTS)
    pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=50)
    keep = [(k, v) for k, v in pairs if k.lower() not in TRACK
            and not k.lower().startswith(("utm_", "matt_"))]
    # Do not carry session/secret or redirect parameters into storage or operators' links.
    if any(re.search(r"token|secret|session|cookie|password|signature|auth", k, re.I)
           or re.search(r"https?://", v, re.I) for k, v in keep):
        raise BlockedURL()
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(keep), ""))


def product_url(url):
    """Return (market, stable identity, clean link); never guess a listing."""
    p = safe_url(url, MARKET_HOSTS)
    if p.hostname in HOSTS:
        clean = normalize(strip_tracking(url))
        key, kind = original_identity(clean)
        return ("mercadolivre", key, clean) if kind == "listing" else None
    if p.hostname in AMAZON:
        match = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:/|$)", p.path, re.I)
        if match:
            # Amazon ASIN expresses the exact product, not a third-party affiliate link.
            key = match[1].upper()
            return "amazon", key, f"https://www.amazon.com.br/dp/{key}"
    if p.hostname in SHOPEE:
        match = (re.fullmatch(r"/product/(\d{3,15})/(\d{3,20})/?", p.path)
                 or re.fullmatch(r"/[^/]+-i\.(\d{3,15})\.(\d{3,20})/?", p.path))
        if match:
            return "shopee", f"{match[1]}:{match[2]}", strip_tracking(url)
    return None


def request_once(url, deadline):
    p = safe_url(url)
    host = p.hostname
    budget = active.get()
    if budget:
        budget.request()
        deadline = min(deadline, budget.end)
    with _exchange(p, host, 443, _addresses(host, 443), "GET",
                   {"User-Agent": "KW-PROMOS/23", "Accept": "text/html,application/rss+xml,application/xml"}, None,
                   deadline) as response:
        status = response.status
        location = response.headers.get("Location", "")
        body = bounded_read(response, MAX_HTML, deadline) if status == 200 else b""
        return status, location, body


def featured_ml(html):
    """Port of produtoDoHtmlDaVitrineML, stricter: reject missing/multiple featured URLs."""
    html = html.replace(r"\u002F", "/").replace(r"\/", "/")
    markers = list(re.finditer(r'"id"\s*:\s*"card-featured"', html))
    if len(markers) != 1:
        return None
    # The card must be a real JSON object. Never search a neighbouring carousel
    # merely because its URL happens to occur close to the featured marker.
    start = html.rfind("{", max(0, markers[0].start()-40000), markers[0].start())
    if start < 0:
        return None
    try:
        card, _ = json.JSONDecoder().raw_decode(html[start:start+40000])
    except (ValueError, RecursionError):
        return None
    if not isinstance(card, dict) or card.get("id") != "card-featured":
        return None
    pending = [card]
    found = {}
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        if not isinstance(node, dict):
            continue
        pending.extend(value for value in node.values() if isinstance(value, (dict,list)))
        raw = node.get("url")
        if not isinstance(raw, str):
            continue
        raw = unescape(raw)
        if not raw.startswith("https://"):
            raw = "https://" + raw
        try:
            target = product_url(raw)
        except ValueError:
            continue
        if target and target[0] == "mercadolivre":
            found[target[2]] = target
    return next(iter(found.values()))[2] if len(found) == 1 else None


def resolve(url, *, request=request_once, timeout=15):
    seen = set()
    deadline = time.monotonic() + timeout
    for _ in range(6):
        p = safe_url(url, MARKET_HOSTS)
        direct = product_url(url) if p.hostname not in SHORT and not p.path.startswith(("/social/", "/sec/")) else None
        if direct:
            return direct
        if url in seen or time.monotonic() >= deadline:
            break
        seen.add(url)
        # Only known shorteners and ML storefronts; never follow an arbitrary aggregator.
        if p.hostname not in SHORT and not (p.hostname in HOSTS | ML_INTERMEDIATE and p.path.startswith(("/social/", "/sec/"))):
            break
        status, location, body = request(url, deadline)
        if status in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            continue
        if status == 200 and p.hostname in HOSTS and p.path.startswith("/social/"):
            clean = featured_ml(body.decode("utf-8", "replace"))
            return product_url(clean) if clean else None
        break
    return None


def urls_in(text):
    result = []
    for raw in URL.findall(text[:16000]):
        url = unescape(raw.rstrip(".,;!)]"))
        try:
            safe_url(url, MARKET_HOSTS)
        except ValueError:
            continue
        if url not in result:
            result.append(url)
        if len(result) == 20:
            break
    return tuple(result)


class PostText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.parts.append(" " + (dict(attrs).get("href") or "") + " ")
        elif tag == "br":
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def telegram_posts(html, channel):
    """Port of lerPostsDaPrevia; require the configured channel rather than redirected alias."""
    if not CHANNEL.fullmatch(channel):
        raise ValueError("invalid_channel")
    result = {}
    for block in re.split(r'<div class="tgme_widget_message_wrap', html)[1:101]:
        ref = re.search(r'data-post="([A-Za-z0-9_]+)/(\d+)"', block)
        stamp = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        message = re.search(r'<div class="tgme_widget_message_text js-message_text"[^>]*>(.*?)</div>', block, re.S)
        if not ref or ref[1].lower() != channel.lower() or not stamp or not message:
            continue
        try:
            observed = datetime.fromisoformat(stamp[1].replace("Z", "+00:00"))
            if observed.utcoffset() is None:
                continue
            parser = PostText()
            parser.feed(message[1])
            urls = urls_in(" ".join(parser.parts))
        except (ValueError, TypeError):
            continue
        if urls:
            result[int(ref[2])] = Signal(ref[2], observed, urls)
    return [result[i] for i in sorted(result)]


def rss_posts(raw):
    """Adapt Pega RSS ingestion: extract links only; require dated entries."""
    from email.utils import parsedate_to_datetime
    if len(raw) > MAX_HTML or re.search(br'<!\s*(?:DOCTYPE|ENTITY)', raw, re.I):
        raise ValueError("invalid_feed")
    root = ElementTree.fromstring(raw.decode("utf-8-sig"))
    results = []
    for entry in list(root.iter())[:10000]:
        if entry.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {node.tag.split("}")[-1]: node for node in entry}
        def value(*keys):
            for key in keys:
                if key in fields:
                    return fields[key].get("href") or "".join(fields[key].itertext())
            return ""
        stamp = value("pubDate", "published", "updated", "date")
        try:
            try:
                observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError:
                observed = parsedate_to_datetime(stamp)
            if observed.utcoffset() is None:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        parser = PostText()
        parser.feed(value("description", "content", "summary"))
        urls = urls_in(value("link") + " " + " ".join(parser.parts))
        event = value("guid", "id", "link")
        if event and urls:
            from hashlib import sha256
            results.append(Signal(sha256(event.encode()).hexdigest(), observed, urls))
        if len(results) >= 100:
            break
    return results
