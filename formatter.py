"""Textos das mensagens. O chamador decide o aviso de afiliado (só entra em links rastreados)."""
from __future__ import annotations

import html

from models import Product

STORE_LABELS = {
    "mercadolivre": "Mercado Livre",
    "shopee": "Shopee",
    "amazon": "Amazon",
    "kabum": "KaBuM!",
    "demo": "Demo",
}
TITLE_MAX = 90


def store_label(source: str) -> str:
    return STORE_LABELS.get(source, source.title())


def money(value: float) -> str:
    text = f"{value:,.2f}"  # 1,299.90 -> padrão brasileiro
    return "R$ " + text.replace(",", "§").replace(".", ",").replace("§", ".")


def shorten(title: str, limit: int = TITLE_MAX) -> str:
    title = " ".join(title.split())
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def format_html(product: Product, link_url: str, disclosure: str = "") -> str:
    """Texto para Telegram (parse_mode=HTML). Todo texto dinâmico é escapado."""
    lines = [f"🔥 <b>{html.escape(shorten(product.title))}</b>", ""]
    if product.has_discount:
        lines.append(
            f"💸 De <s>{money(product.original_price or 0)}</s> por "
            f"<b>{money(product.price)}</b> (-{product.discount_pct:.0f}%)"
        )
    else:
        lines.append(f"💸 Por <b>{money(product.price)}</b>")
    lines.append(f"🏪 {html.escape(store_label(product.source))}")
    if product.note:
        lines.append(f"ℹ️ {html.escape(product.note)}")
    lines += ["", f'🛒 <a href="{html.escape(link_url, quote=True)}">Comprar</a>']
    if disclosure:
        lines += ["", f"<i>{html.escape(disclosure)}</i>"]
    return "\n".join(lines)


def format_plain(product: Product, link_url: str, disclosure: str = "") -> str:
    """Texto puro para WhatsApp (a URL aparece completa, como o WhatsApp exibe)."""
    lines = [f"🔥 {shorten(product.title)}", ""]
    if product.has_discount:
        lines.append(
            f"💸 De {money(product.original_price or 0)} por {money(product.price)}"
            f" (-{product.discount_pct:.0f}%)"
        )
    else:
        lines.append(f"💸 Por {money(product.price)}")
    lines.append(f"🏪 {store_label(product.source)}")
    if product.note:
        lines.append(f"ℹ️ {product.note}")
    lines += ["", f"🛒 {link_url}"]
    if disclosure:
        lines += ["", disclosure]
    return "\n".join(lines)
