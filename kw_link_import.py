"""Offline conversion import. Attestations are not commission verification."""
from kw_link_batch import match
from kw_link_registry import LinkEvidence


def import_batch(registry, requests, responses, products, account, now, expires_at):
    """Validate the whole batch before writing; unmatched requests remain pending.

    Each response must include an operator attestation. No network or publishing.
    """
    requests = tuple(requests)
    responses = tuple(responses)
    if not account or any(r.account != account for r in requests):
        raise ValueError('Conta divergente')
    matched, pending = match(requests, responses)
    by_id = {r['request_id']: r for r in responses}
    by_product = {}
    for p in products:
        key = (p.source, p.external_id)
        if key in by_product and by_product[key].url != p.url:
            raise ValueError('Produto ambiguo')
        by_product[key] = p
    entries = []
    for req in requests:
        if req.request_id not in matched:
            continue
        product = by_product.get((req.source, req.external_id))
        if product is None or product.url != req.original_url or not product.is_valid():
            raise ValueError('Produto ausente ou alterado')
        attestation = by_id[req.request_id].get('evidence')
        if not isinstance(attestation, str) or not attestation.strip():
            raise ValueError('Declaracao de origem ausente')
        evidence = LinkEvidence(req.source, req.external_id, req.original_url,
                                matched[req.request_id], account, now, expires_at, attestation)
        if not evidence.valid(product, account, now):
            raise ValueError('Evidencia invalida')
        entries.append((registry.key(req.source, req.external_id, account), evidence))
    registry.put_many(entries)
    return len(entries), pending
