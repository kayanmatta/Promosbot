"""Textos das mensagens. O chamador decide o aviso de afiliado (só entra em links rastreados)."""
from __future__ import annotations

import html
import re

from coupon_publication import displayable_discount
from models import Product
from commercial import money as amount

TELEGRAM_CAPTION_MAX = 1024
TELEGRAM_TEXT_MAX = 4096


class MessageTooLong(ValueError):
    """Campos obrigatórios não cabem numa mensagem."""


def telegram_size(text: str) -> int:
    # Somente HTML gerado aqui. Remova tags antes de decodificar texto escapado.
    visible = html.unescape(re.sub(r"<[^>]*>", "", text))
    return len(visible.encode("utf-16-le")) // 2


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
    text = f"{amount(value):,.2f}"
    return "R$ " + text.replace(",", "§").replace(".", ",").replace("§", ".")


def shorten(title: str, limit: int = TITLE_MAX) -> str:
    """Prefere palavras inteiras, com limite rígido mesmo sem espaços."""
    if limit <= 0:
        return ""
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    cut = title[:limit - 1]
    if title[limit - 1] != " " and " " in cut:
        boundary = cut.rfind(" ")
        if boundary >= len(cut) // 2:
            cut = cut[:boundary]
    return cut.rstrip(" ,;:-–") + "…"


def _store_line(product: Product, escape) -> str:
    parts = [f"🏪 {escape(store_label(product.source))}"]
    if product.rating is not None:
        parts.append(f"⭐ {product.rating:.1f}")
    return " · ".join(parts)


def commercial_lines(product, cost):
    if (product.availability and product.availability.state == "limited"
            and product.availability.confidence != "unknown"):
        yield "Estoque limitado segundo a fonte."
    if not cost:
        return
    c = cost.coupon
    if c and cost.status in ("conditional", "confirmed", "payment_required"):
        conditions = []
        for flag, description in ((c.first_purchase, "primeira compra"), (c.selected, "clientes selecionados"),
                                  (c.app, "somente no aplicativo")):
            if flag:
                conditions.append(description)
        if c.payment:
            method = {"cash": "à vista", "pix": "PIX", "installment_total": "parcelado"}.get(c.payment, c.payment)
            conditions.append("pagamento " + method)
        if c.seller:
            conditions.append("vendedor " + c.seller)
        if c.minimum is not None:
            conditions.append("mínimo " + money(amount(c.minimum)))
        if c.cap is not None:
            conditions.append("teto " + money(amount(c.cap)))
        if c.uses:
            conditions.append(f"limite de usos {c.uses}")
        if c.expires:
            conditions.append("até " + c.expires)
        if not c.stackable:
            conditions.append("não combinar")
        detail = " · ".join(conditions)
        if displayable_discount(product, cost):
            price = " se elegível" if cost.conditional else ""
            yield f"🎟️ Com cupom {c.code}{price} — {money(cost.subtotal)} sem frete"
        else:
            yield f"🎟️ Cupom {c.code} · resgate se elegível, sujeito às condições"
        if detail:
            yield detail
    if cost.terms_verified:
        for field, name in (("pix", "PIX"), ("cash", "À vista"), ("installment_total", "Total parcelado")):
            value = getattr(cost.terms, field)
            if value is not None:
                yield f"{name} sem cupom adicional — {money(amount(value))}"
        if cost.cashback:
            yield f"Cashback informado — {money(cost.cashback)} (crédito posterior, sem abater do pagamento)"
    if cost.shipping is not None:
        yield f"Frete — {money(cost.shipping)}"
    else:
        yield "Frete a consultar."


def format_html(product: Product, link_url: str, disclosure: str = "", *, calculation=None) -> str:
    """Texto para Telegram (parse_mode=HTML). Todo texto dinâmico é escapado.
    Ordem: título, preço, cupom, loja e nota, botão de compra, aviso de afiliado."""
    lines = [f"🔥 <b>{html.escape(shorten(product.title))}</b>", ""]
    if product.has_discount:
        lines.append(
            f"💸 De <s>{money(product.original_price or 0)}</s> por "
            f"<b>{money(product.price)}</b> (-{product.discount_pct:.0f}%)"
        )
    else:
        lines.append(f"💸 Por <b>{money(product.price)}</b>")
    if product.price_context:
        lines.append(f"📉 {html.escape(product.price_context)}")
    if product.coupon and not product.promotion:
        cond = f" ({html.escape(product.coupon_note)})" if product.coupon_note else ""
        lines.append(f"🎟️ Cupom não verificado: <b>{html.escape(product.coupon)}</b>{cond}")
    if product.coupon_note and not product.coupon and not product.promotion:
        lines.append(f"ℹ️ {html.escape(product.coupon_note)}")
    if product.note and product.note != product.coupon_note:
        lines.append(f"ℹ️ Fonte, sem verificação — {html.escape(product.note)}")
    lines.extend(html.escape(line) for line in commercial_lines(product, calculation))
    store_index = len(lines)
    lines.append(_store_line(product, html.escape))
    lines += ["", f'🛒 <a href="{html.escape(link_url, quote=True)}">Comprar</a>']
    if disclosure:
        lines += ["", f"<i>{html.escape(disclosure)}</i>"]

    def fits():
        return telegram_size("\n".join(lines)) <= TELEGRAM_TEXT_MAX

    if not fits():
        del lines[store_index]
    if not fits() and product.price_context:
        del lines[3]
    if not fits():
        title = shorten(product.title)
        lines[0] = ""
        available = TELEGRAM_TEXT_MAX - telegram_size("\n".join(lines))
        if available < 0:
            raise MessageTooLong()
        for size in range(len(title), 0, -1):
            candidate = f"🔥 <b>{html.escape(shorten(title, size))}</b>"
            if telegram_size(candidate) <= available:
                lines[0] = candidate
                break
    return "\n".join(lines)


def format_plain(product: Product, link_url: str, disclosure: str = "", *, calculation=None) -> str:
    """Texto puro para WhatsApp (a URL aparece completa, como o WhatsApp exibe)."""
    lines = [f"🔥 {shorten(product.title)}", ""]
    if product.has_discount:
        lines.append(
            f"💸 De {money(product.original_price or 0)} por {money(product.price)}"
            f" (-{product.discount_pct:.0f}%)"
        )
    else:
        lines.append(f"💸 Por {money(product.price)}")
    if product.price_context:
        lines.append(f"📉 {product.price_context}")
    if product.coupon and not product.promotion:
        cond = f" ({product.coupon_note})" if product.coupon_note else ""
        lines.append(f"🎟️ Cupom não verificado: {product.coupon}{cond}")
    if product.note and not product.coupon:
        lines.append(f"ℹ️ Fonte, sem verificação — {product.note}")
    lines.extend(commercial_lines(product, calculation))
    lines.append(_store_line(product, lambda t: t))
    lines += ["", f"🛒 {link_url}"]
    if disclosure:
        lines += ["", disclosure]
    return "\n".join(lines)
