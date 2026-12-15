"""Configuração privada dos catálogos operacionais Shopee."""
import json
import re
from dataclasses import dataclass, field

from outbound import parse_url


@dataclass(frozen=True)
class Part:
    catalog: str
    number: int
    url: str = field(repr=False)
    priority: int = 0
    refresh_minutes: int = 1440

    @property
    def key(self):
        return f"{self.catalog}.{self.number}"


@dataclass(frozen=True)
class Sources:
    parts: tuple[Part, ...] = ()
    configured: bool = False
    file_mib: int = 256
    total_mib: int = 512
    rows: int = 150000
    total_rows: int = 250000

    @classmethod
    def parse(cls, env):
        def integer(value, cap, low=1):
            if type(value) is not int or not low <= value <= cap:
                raise ValueError
            return value

        try:
            data = json.loads(env.get("SHOPEE_FEEDS") or "[]")
            if not isinstance(data, list) or len(data) > 12:
                raise ValueError
            ids, urls, parts = set(), set(), []
            for item in data:
                if set(item) - {"id", "url", "parts", "priority", "refresh_minutes", "enabled"}:
                    raise ValueError
                name = item["id"]
                if not re.fullmatch("[a-z][a-z0-9_-]{0,23}", name) or name in ids:
                    raise ValueError
                ids.add(name)
                enabled = item.get("enabled", True)
                if type(enabled) is not bool:
                    raise ValueError
                priority = integer(item.get("priority", 0), 100, 0)
                minutes = integer(item.get("refresh_minutes", 1440), 10080, 5)
                links = item.get("parts", [item.get("url")])
                if not isinstance(links, list) or not links or ("url" in item and "parts" in item):
                    raise ValueError
                for n, url in enumerate(links, 1):
                    if (not isinstance(url, str) or parse_url(url)[0].scheme != "https"
                            or "#" in url or url in urls or len(urls) >= 12):
                        raise ValueError
                    urls.add(url)
                    if enabled:
                        parts.append(Part(name, n, url, priority, minutes))
            limits = [integer(int(env.get("SHOPEE_MULTI_" + key, default)), cap)
                      for key, default, cap in (("FILE_MIB", 256, 512), ("TOTAL_MIB", 512, 1024),
                                                ("ROWS", 150000, 300000), ("TOTAL_ROWS", 250000, 500000))]
            return cls(tuple(sorted(parts, key=lambda p: (-p.priority, p.key))), bool(data), *limits)
        except (TypeError, ValueError, KeyError, RecursionError):
            raise ValueError("Configuração SHOPEE_FEEDS ou SHOPEE_MULTI inválida") from None
