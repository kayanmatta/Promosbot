"""Independent, fail-closed ML URL normalization; never proves affiliation."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from kw_ml_bridge import HOSTS, account_check, original_identity


def normalize(url):
    if not isinstance(url, str) or len(url) > 1200 or any(ord(c) < 33 for c in url):
        raise ValueError('invalid_url')
    p = urlsplit(url)
    if p.scheme != 'https' or p.netloc not in HOSTS or p.username or p.fragment:
        raise ValueError('unsafe_url')
    params = parse_qsl(p.query, keep_blank_values=True, max_num_fields=50)
    # Remove only tracking. Preserve seller, listing and variation selectors.
    params = [(k, v) for k, v in params
              if not k.lower().startswith(('matt_', 'utm_')) and k.lower() != 'ref']
    clean = urlunsplit((p.scheme, p.netloc, p.path, urlencode(params), ''))
    original_identity(clean)
    return clean


def experimental_link(url, settings):
    """Return an unverified candidate, never an official registry entry."""
    account_check(settings.ml_matt_word, settings.ml_matt_tool)
    clean = normalize(url)
    p = urlsplit(clean)
    params = parse_qsl(p.query, keep_blank_values=True)
    params.extend([('matt_word', settings.ml_matt_word), ('matt_tool', settings.ml_matt_tool)])
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(params), ''))
