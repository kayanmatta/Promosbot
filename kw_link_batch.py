"""Prepare official link conversion batches offline, without trusting response order."""
from dataclasses import dataclass
from hashlib import sha256
import json
from destinations import allowed_url

@dataclass(frozen=True)
class ConversionRequest:
    request_id: str
    source: str
    external_id: str
    original_url: str
    account: str


def prepare(products, account, limit=100):
    if not isinstance(account, str) or not account.strip() or not 1 <= limit <= 100:
        raise ValueError('Conta ou limite invalido')
    requests = {}
    identities = {}
    for p in products:
        if not p.is_valid() or not allowed_url(p.source, p.url):
            raise ValueError('Produto invalido')
        identity = (p.source, p.external_id)
        if identity in identities and identities[identity] != p.url:
            raise ValueError('Identidade com URLs conflitantes')
        identities[identity] = p.url
        fields = [p.source, p.external_id, p.url, account]
        key = sha256(json.dumps(fields, ensure_ascii=True).encode()).hexdigest()
        requests[key] = ConversionRequest(key, *fields)
        if len(requests) > limit:
            raise ValueError('Lote excede limite')
    return tuple(requests.values())


def match(requests, responses):
    """Return matched candidates only; no attestation, storage or publication."""
    expected = {r.request_id: r for r in requests}
    matched = {}
    used = set()
    for response in responses:
        key = response['request_id']
        if key not in expected or key in matched:
            raise ValueError('Resposta desconhecida ou duplicada')
        req = expected[key]
        if any(response.get(field) != getattr(req, field) for field in
               ('source', 'external_id', 'original_url', 'account')):
            raise ValueError('Resposta nao corresponde ao pedido')
        url = response.get('affiliate_url')
        if not allowed_url(req.source, url, affiliate=True) or url == req.original_url or url in used:
            raise ValueError('Link invalido ou repetido')
        used.add(url)
        matched[key] = url
    return matched, tuple(r for key, r in expected.items() if key not in matched)
