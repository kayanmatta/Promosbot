from __future__ import annotations

import urllib.parse
from dataclasses import dataclass

from destinations import AWIN, allowed_url
from models import Product


@dataclass(frozen=True)
class Link:
    url: str
    tracked: bool  # Mecanismo configurado ou campo dedicado, sem comprovação de comissão.


def _add_query(url: str, params: dict[str, str]) -> str:
    parsed = urllib.parse.urlparse(url)
    query = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if k not in params
    ]
    query += list(params.items())
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))


class AffiliateLinkBuilder:
    def __init__(
        self,
        templates: dict[str, str] | None = None,
        amazon_tag: str = "",
        ml_matt_tool: str = "",
        ml_matt_word: str = "",
        *, strict_ml: bool = False,
    ) -> None:
        self.templates = dict(templates or {})
        self.amazon_tag = amazon_tag
        self.ml_matt_tool = ml_matt_tool
        self.ml_matt_word = ml_matt_word
        self.strict_ml = strict_ml

    def build(self, product: Product) -> Link:
        if not product.is_valid():
            raise ValueError("Oferta inválida")
        if self.strict_ml and product.source == "mercadolivre":
            # Nenhum provedor autorizado de conversão foi validado ainda.
            return Link(product.url, False)
        if product.affiliate_url:
            host = urllib.parse.urlsplit(product.affiliate_url).hostname or ""
            feed_link = any(host == d or host.endswith("." + d) for d in AWIN)
            if product.source == "shopee":
                feed_link = host in ("shope.ee", "s.shopee.com.br")
            if feed_link:
                return Link(product.affiliate_url, True)
        template = self.templates.get(product.source)
        if template:
            encoded = urllib.parse.quote(product.url, safe="")
            destination = template.replace("{url}", encoded)
            if "{url}" not in template or not allowed_url(product.source, destination, affiliate=True):
                raise ValueError("Template inválido")
            return Link(destination, True)
        if product.source == "amazon" and self.amazon_tag:
            return Link(_add_query(product.url, {"tag": self.amazon_tag}), True)
        if product.source == "mercadolivre" and self.ml_matt_tool:
            params = {"matt_tool": self.ml_matt_tool}
            if self.ml_matt_word:
                params["matt_word"] = self.ml_matt_word  # etiqueta (ex.: kayanmatta)
            return Link(_add_query(product.url, params), True)
        return Link(product.url, False)


def validate_templates(templates: dict[str, str]) -> list[str]:
    """Template sem {url} daria o mesmo link para todos os produtos."""
    errors = [
        f"AFFILIATE_TEMPLATE_{source.upper()} não contém {{url}}: "
        "o mesmo link seria usado para todos os produtos"
        for source, template in templates.items()
        if "{url}" not in template
    ]
    for source, template in templates.items():
        if "{url}" in template and not allowed_url(source, template.replace("{url}", "test"), affiliate=True):
            errors.append(f"AFFILIATE_TEMPLATE_{source.upper()} com destino inválido")
    return errors
