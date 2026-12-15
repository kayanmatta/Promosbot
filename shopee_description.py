"""Texto simples para evidências, sem renderizar HTML ou carregar recursos."""
import re
import unicodedata
from html.parser import HTMLParser


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "iframe", "template", "object", "svg"} and not self.hidden:
            self.hidden = tag

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def description_text(raw):
    if not raw:
        return "", "vazia"
    fragment = raw[:16384]
    if "<" in fragment or "&" in fragment:
        parser = PlainText()
        try:
            parser.feed(fragment)
            parser.close()
        except (ValueError, AssertionError):
            return "", "rejeitada_html"
        fragment = " ".join(parser.parts)
    fragment = re.sub(r"<[^<>]*>", " ", fragment).replace("<", " ").replace(">", " ")
    text = " ".join(unicodedata.normalize("NFC", fragment).split())
    text = "".join(c for c in text if c.isprintable()).strip()
    if not any(c.isalnum() for c in text[:2048]):
        return "", "rejeitada_sem_texto"
    return text[:2048], "truncada" if len(raw) > 16384 or len(text) > 2048 else "válida"
