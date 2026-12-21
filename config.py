from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from affiliate import validate_templates
from limits import Limits
from shopee_sources import Sources
from availability import freshness
from find_collections import policy as finds_policy
from ranking import thresholds, weights
from collection_budget import Policy
from discovery import configured

ROOT = Path(__file__).resolve().parent
DEFAULT_QUERIES = ["iphone", "notebook", "tv 4k", "air fryer", "fone bluetooth", "ps5"]
DEFAULT_KABUM_CATEGORIES = ["hardware", "smartphones", "eletroportateis", "perifericos"]
DEFAULT_DISCLOSURE = "Links de afiliado: você não paga nada a mais e isso ajuda a manter o canal."
MIN_POLL_MINUTES = 5
DEFAULT_SHOPEE_CATEGORIES = [
    "Mobile & Gadgets", "Audio", "Computers & Accessories", "Gaming & Consoles", "Home Appliances",
]
DEFAULT_SHOPEE_EXCLUDE = [
    "capa", "capinha", "película", "pelicula", "case", "adesivo", "chaveiro",
    "tapete", "forma", "kit reposição", "reposicao", "bolo", "pão",
    "substituto", "portão", "portao", "adaptador", "chip", "espatulas", "remoto", "pulseira",
    "pilha", "pilhas", "mouse pad", "mousepad", "bolsa", "borracha", "ventilador", "interruptor",
    "hub", "garagem", "estojo", "power bank",
]


def _restrict_permissions(path: Path, *, create: bool = False) -> None:
    if os.name != "posix":
        return
    # Abrir e fechar outro descritor pode liberar locks POSIX do SQLite.
    if create:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            return
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("arquivo privado inválido")
    os.chmod(path, 0o600)


def load_dotenv(path: Path, environ: dict[str, str], *, read_only: bool = False) -> None:
    """Lê KEY=VALUE. Aceita 'export', aspas e comentário no fim da linha. Não sobrescreve o que já existe."""
    if not path.exists():
        return
    if not read_only and path.name != ".env.example":
        _restrict_permissions(path)
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        value = value.strip()
        if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:
            value = value[1 : value.find(value[0], 1)]
        else:
            value = value.split(" #", 1)[0].strip()
        environ.setdefault(key.strip(), value)


def _str(env: Mapping[str, str], name: str, default: str = "") -> str:
    return env.get(name, default).strip()


def _bool(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    value = env.get(name, "").strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "sim", "on"}


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        return int(env.get(name, "").strip() or default)
    except ValueError:
        return default


def _delivery_limit(env: Mapping[str, str], name: str, default: int) -> int:
    # Zero é inválido e será sinalizado por validate(), inclusive para texto não numérico.
    return _int(env, name, 0) if name in env else default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    try:
        return float(env.get(name, "").strip() or default)
    except ValueError:
        return default


def _list(env: Mapping[str, str], name: str, default: list[str]) -> list[str]:
    items = [item.strip() for item in env.get(name, "").split(",") if item.strip()]
    return items or list(default)


@dataclass(repr=False)
class Settings:
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    whatsapp_enabled: bool = False
    whatsapp_mode: str = "evolution"  # "evolution" (API HTTP) ou "baileys" (sessão local)
    whatsapp_api_url: str = ""
    whatsapp_api_key: str = ""
    whatsapp_instance: str = ""
    whatsapp_targets: list[str] = field(default_factory=list)
    poll_minutes: int = 15
    min_discount_pct: float = 20.0
    max_discount_pct: float = 80.0
    max_posts_per_cycle: int = 5
    delivery_max_attempts: int = 5
    delivery_attempts_per_cycle: int = 30
    send_interval_seconds: float = 3.0
    search_queries: list[str] = field(default_factory=lambda: list(DEFAULT_QUERIES))
    awin_feeds: dict[str, str] = field(default_factory=dict)  # fonte -> URL do feed da Awin
    awin_refresh_minutes: int = 60
    kabum_unofficial: bool = False  # API interna da KaBuM: não oficial, desligada por padrão
    shopee_api_enabled: bool = False  # apenas descoberta oficial, não publicação
    shopee_scan_rows: int = 50000
    shopee_subcategories: list[str] = field(default_factory=list)
    shopee_promo_exclude: list[str] = field(default_factory=list)
    shopee_find_categories: list[str] = field(default_factory=list)
    shopee_find_subcategories: list[str] = field(default_factory=list)
    shopee_find_queries: list[str] = field(default_factory=list)
    shopee_find_exclude: list[str] = field(default_factory=list)
    shopee_feed_url: str = ""  # feed de produto do painel de afiliados da Shopee (CSV)
    shopee_min_rating: float = 4.5
    shopee_refresh_minutes: int = 1440
    shopee_categories: list[str] = field(default_factory=lambda: list(DEFAULT_SHOPEE_CATEGORIES))
    shopee_exclude: list[str] = field(default_factory=lambda: list(DEFAULT_SHOPEE_EXCLUDE))
    exclude_words: list[str] = field(default_factory=lambda: list(DEFAULT_SHOPEE_EXCLUDE))  # todas as fontes
    min_sold: int = 0  # 0 = sem mínimo de vendas
    require_sales_data: bool = False  # se True, descarta ofertas sem dado de vendas
    sort_by: str = "score"  # "score" (desconto + nota + vendas) ou "vendas"
    max_per_category_per_cycle: int = 2
    kabum_categories: list[str] = field(default_factory=lambda: list(DEFAULT_KABUM_CATEGORIES))
    kabum_pause_seconds: float = 2.0
    ml_api_enabled: bool = False
    ml_pagination_enabled: bool = False
    ml_access_token: str = ""
    ml_client_id: str = ""
    ml_client_secret: str = ""
    ml_refresh_token: str = ""
    ml_matt_tool: str = ""
    ml_matt_word: str = ""
    ml_pause_seconds: float = 1.5
    amazon_tag: str = ""
    affiliate_templates: dict[str, str] = field(default_factory=dict)
    generic_api_urls: dict[str, str] = field(default_factory=dict)
    require_affiliate: bool = True
    repost_cooldown_days: int = 7
    repost_price_drop_pct: float = 10.0
    backlog_max_age_minutes: int = 60
    feed_max_age_minutes: int = 2880  # idade máxima do dado vindo de feed em cache (Shopee/Awin)
    price_history_filter: bool = True  # postar só bem abaixo da mediana histórica
    price_history_drop_pct: float = 10.0  # % mínimo abaixo da mediana
    price_history_window_days: int = 30
    price_history_min_points: int = 5  # abaixo disso o histórico ainda é frio: não filtra
    alert_after_empty_cycles: int = 3
    disclosure_text: str = DEFAULT_DISCLOSURE
    db_path: str = "promos.db"
    log_level: str = "INFO"
    log_file: str = ""
    admission_mode: str = "disabled"
    promo_admission: str = "50,35,40,40"
    find_admission: str = "45,45,30,40"
    quality_weights: str = "20,20,15,25,10,10"
    ranking_mode: str = 'legacy'
    confidence_levels: str = '45,75'
    availability_policy: str = 'standard'
    finds_mode: str = "disabled"
    finds_collection: str = "{}"
    finds_weights: str = '25,25,15,15,15,5'
    ranking_weights: str = '35,25,15,10,10,5'
    freshness_minutes: str = "{}"
    category_queries: str = "{}"
    watchlist: str = "[]"
    collection: Policy = field(default_factory=Policy)
    downloads: Limits = field(default_factory=Limits)
    telegram_test_chat_id: str = ""
    shopee_sources: Sources = field(default_factory=Sources)
    v23_enabled: bool = False
    v23_telegram_channels: list[str] = field(default_factory=list)
    v23_rss_urls: list[str] = field(default_factory=list)
    v23_pega_token: str = ""
    v23_pega_port: int = 3000
    v23_ml_verified_url: str = ""
    v23_ml_verified_token: str = ""
    v23_ml_converter_url: str = ""
    v23_ml_converter_token: str = ""
    v23_shopee_verified_url: str = ""
    v23_shopee_app: str = ""
    v23_shopee_secret: str = ""

    @property
    def shopee_enabled(self):
        return bool(self.shopee_sources.parts if self.shopee_sources.configured else self.shopee_feed_url)

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        dotenv: Path | None = ROOT / ".env",
        *,
        read_only: bool = False,
    ) -> "Settings":
        env = dict(os.environ) if environ is None else dict(environ)
        if dotenv is not None:
            load_dotenv(dotenv, env, read_only=read_only)
        templates = {}
        for source in ("shopee", "amazon", "kabum", "mercadolivre"):
            if value := _str(env, f"AFFILIATE_TEMPLATE_{source.upper()}"):
                templates[source] = value
        generic = {}
        for source in ("shopee", "amazon", "mercadolivre"):
            if value := _str(env, f"{source.upper()}_GENERIC_API_URL"):
                generic[source] = value
        awin = {
            key[len("AWIN_FEED_"):].lower(): value.strip()
            for key, value in env.items()
            if key.startswith("AWIN_FEED_") and value.strip()
        }
        return cls(
            v23_enabled=_bool(env, "KW_V23_ENABLED", False),
            v23_telegram_channels=_list(env, "KW_V23_TELEGRAM_CHANNELS", []),
            v23_rss_urls=_list(env, "KW_V23_RSS_URLS", []),
            v23_pega_token=_str(env, "KW_V23_PEGA_TOKEN"),
            v23_pega_port=_delivery_limit(env, "KW_V23_PEGA_PORT", 3000),
            v23_ml_verified_url=_str(env, "KW_V23_ML_VERIFIED_API_URL"),
            v23_ml_verified_token=_str(env, "KW_V23_ML_VERIFIED_API_TOKEN"),
            v23_ml_converter_url=_str(env, "KW_V23_ML_CONVERTER_URL"),
            v23_ml_converter_token=_str(env, "KW_V23_ML_CONVERTER_TOKEN"),
            v23_shopee_verified_url=_str(env, "KW_V23_SHOPEE_VERIFIED_API_URL"),
            v23_shopee_app=_str(env, "SHOPEE_API_APP_ID"),
            v23_shopee_secret=_str(env, "SHOPEE_API_SECRET"),
            telegram_bot_token=_str(env, "TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_str(env, "TELEGRAM_CHAT_ID"),
            telegram_test_chat_id=_str(env, "TELEGRAM_TEST_CHAT_ID"),
            whatsapp_enabled=_bool(env, "WHATSAPP_ENABLED"),
            whatsapp_mode=_str(env, "WHATSAPP_MODE", "evolution").lower() or "evolution",
            whatsapp_api_url=_str(env, "WHATSAPP_API_URL").rstrip("/"),
            whatsapp_api_key=_str(env, "WHATSAPP_API_KEY"),
            whatsapp_instance=_str(env, "WHATSAPP_INSTANCE"),
            whatsapp_targets=_list(env, "WHATSAPP_TARGETS", []),
            poll_minutes=_int(env, "POLL_MINUTES", 15),
            min_discount_pct=_float(env, "MIN_DISCOUNT_PCT", 20.0),
            max_discount_pct=_float(env, "MAX_DISCOUNT_PCT", 80.0),
            max_posts_per_cycle=max(_int(env, "MAX_POSTS_PER_CYCLE", 5), 1),
            delivery_max_attempts=_delivery_limit(env, "DELIVERY_MAX_ATTEMPTS", 5),
            delivery_attempts_per_cycle=_delivery_limit(env, "DELIVERY_ATTEMPTS_PER_CYCLE", 30),
            send_interval_seconds=max(_float(env, "SEND_INTERVAL_SECONDS", 3.0), 0.0),
            search_queries=_list(env, "SEARCH_QUERIES", DEFAULT_QUERIES),
            awin_feeds=awin,
            awin_refresh_minutes=max(_int(env, "AWIN_REFRESH_MINUTES", 60), 1),
            kabum_unofficial=_bool(env, "KABUM_UNOFFICIAL_API", False),
            shopee_api_enabled=_bool(env, "SHOPEE_API_ENABLED", False),
            shopee_scan_rows=_delivery_limit(env, "SHOPEE_SCAN_ROWS", 50000),
            shopee_subcategories=_list(env, "SHOPEE_SUBCATEGORIES", []),
            shopee_promo_exclude=_list(env, "SHOPEE_PROMO_EXCLUDE", []),
            shopee_find_categories=_list(env, "SHOPEE_FIND_CATEGORIES", []),
            shopee_find_subcategories=_list(env, "SHOPEE_FIND_SUBCATEGORIES", []),
            shopee_find_queries=_list(env, "SHOPEE_FIND_QUERIES", []),
            shopee_find_exclude=_list(env, "SHOPEE_FIND_EXCLUDE", []),
            shopee_sources=Sources.parse(env),
            shopee_feed_url=_str(env, "SHOPEE_FEED_URL"),
            shopee_min_rating=_float(env, "SHOPEE_MIN_RATING", 4.5),
            shopee_refresh_minutes=max(_int(env, "SHOPEE_REFRESH_MINUTES", 1440), 60),
            shopee_categories=_list(env, "SHOPEE_CATEGORIES", DEFAULT_SHOPEE_CATEGORIES),
            shopee_exclude=_list(env, "SHOPEE_EXCLUDE", DEFAULT_SHOPEE_EXCLUDE),
            exclude_words=_list(env, "EXCLUDE_WORDS", _list(env, "SHOPEE_EXCLUDE", DEFAULT_SHOPEE_EXCLUDE)),
            min_sold=max(_int(env, "MIN_SOLD", 0), 0),
            require_sales_data=_bool(env, "REQUIRE_SALES_DATA", False),
            sort_by=_str(env, "SORT_BY", "score").lower() or "score",
            max_per_category_per_cycle=max(_int(env, "MAX_PER_CATEGORY_PER_CYCLE", 2), 1),
            kabum_categories=_list(env, "KABUM_CATEGORIES", DEFAULT_KABUM_CATEGORIES),
            kabum_pause_seconds=max(_float(env, "KABUM_PAUSE_SECONDS", 2.0), 0.0),
            ml_api_enabled=_bool(env, "ML_API_ENABLED", False),
            ml_pagination_enabled=_bool(env, "ML_PAGINATION_ENABLED", False),
            ml_access_token=_str(env, "ML_ACCESS_TOKEN"),
            ml_client_id=_str(env, "ML_CLIENT_ID"),
            ml_client_secret=_str(env, "ML_CLIENT_SECRET"),
            ml_refresh_token=_str(env, "ML_REFRESH_TOKEN"),
            ml_matt_tool=_str(env, "MERCADOLIVRE_MATT_TOOL"),
            ml_matt_word=_str(env, "MERCADOLIVRE_MATT_WORD"),
            ml_pause_seconds=max(_float(env, "ML_PAUSE_SECONDS", 1.5), 0.0),
            amazon_tag=_str(env, "AMAZON_TAG"),
            affiliate_templates=templates,
            generic_api_urls=generic,
            require_affiliate=_bool(env, "REQUIRE_AFFILIATE", True),
            repost_cooldown_days=max(_int(env, "REPOST_COOLDOWN_DAYS", 7), 0),
            repost_price_drop_pct=_float(env, "REPOST_PRICE_DROP_PCT", 10.0),
            backlog_max_age_minutes=max(_int(env, "BACKLOG_MAX_AGE_MINUTES", 60), 1),
            feed_max_age_minutes=max(_int(env, "FEED_MAX_AGE_MINUTES", 2880), 1),
            price_history_filter=_bool(env, "PRICE_HISTORY_FILTER", True),
            price_history_drop_pct=_float(env, "PRICE_HISTORY_DROP_PCT", 10.0),
            price_history_window_days=max(_int(env, "PRICE_HISTORY_WINDOW_DAYS", 30), 1),
            price_history_min_points=max(_int(env, "PRICE_HISTORY_MIN_POINTS", 5), 1),
            alert_after_empty_cycles=max(_int(env, "ALERT_AFTER_EMPTY_CYCLES", 3), 1),
            disclosure_text=_str(env, "DISCLOSURE_TEXT", DEFAULT_DISCLOSURE),
            db_path=_str(env, "DB_PATH", "promos.db") or "promos.db",
            log_level=_str(env, "LOG_LEVEL", "INFO").upper(),
            log_file=_str(env, "LOG_FILE"),
            downloads=Limits.from_env(env),
            admission_mode=_str(env, "ADMISSION_MODE", "disabled").lower(),
            promo_admission=_str(env, "PROMO_ADMISSION", "50,35,40,40"),
            find_admission=_str(env, "FIND_ADMISSION", "45,45,30,40"),
            quality_weights=_str(env, "QUALITY_WEIGHTS", "20,20,15,25,10,10"),
            ranking_mode=_str(env, 'RANKING_MODE', 'legacy').lower(),
            confidence_levels=_str(env, 'CONFIDENCE_LEVELS', '45,75'),
            availability_policy=_str(env, 'AVAILABILITY_POLICY', 'standard').lower(),
            finds_mode=_str(env, "FINDS_MODE", "disabled").lower(),
            finds_collection=_str(env, "FINDS_COLLECTION", "{}"),
            finds_weights=_str(env, 'FINDS_WEIGHTS', '25,25,15,15,15,5'),
            ranking_weights=_str(env, 'RANKING_WEIGHTS', '35,25,15,10,10,5'),
            freshness_minutes=_str(env, "SOURCE_FRESHNESS_MINUTES", "{}"),
            category_queries=_str(env, "CATEGORY_QUERIES", "{}"),
            watchlist=_str(env, "WATCHLIST", "[]"),
            collection=Policy(
                pages=_delivery_limit(env, "COLLECT_PAGES", 2),
                products=_delivery_limit(env, "COLLECT_PRODUCTS", 500),
                requests=_delivery_limit(env, "COLLECT_REQUESTS", 20),
                interval=_float(env, "COLLECT_INTERVAL", -1) if "COLLECT_INTERVAL" in env else 0.5,
                seconds=_delivery_limit(env, "COLLECT_SECONDS", 90),
            ),
        )

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def whatsapp_configured(self) -> bool:
        if not (self.whatsapp_enabled and self.whatsapp_targets):
            return False
        if self.whatsapp_mode == "baileys":
            return (ROOT / "whatsapp-test" / "worker.mjs").exists()
        return bool(self.whatsapp_api_url and self.whatsapp_instance)

    def channel_names(self) -> list[str]:
        names = ["telegram"] if self.telegram_configured else []
        if self.whatsapp_configured:
            names += [f"whatsapp:{target}" for target in self.whatsapp_targets]
        return names

    def secrets(self) -> list[str]:
        values = (self.telegram_bot_token, self.whatsapp_api_key, self.ml_access_token,
                  self.ml_client_secret, self.ml_refresh_token, self.whatsapp_api_url,
                  self.shopee_feed_url, *(p.url for p in self.shopee_sources.parts),
                  self.v23_pega_token, self.v23_ml_verified_url, self.v23_ml_verified_token,
                  self.v23_ml_converter_url, self.v23_ml_converter_token, self.v23_shopee_secret,
                  self.v23_shopee_app, self.v23_shopee_verified_url, *self.v23_rss_urls,
                  *self.awin_feeds.values(), *self.generic_api_urls.values(),
                  *self.affiliate_templates.values())
        return [s for s in values if s]

    def warnings(self, *, diagnostic: bool = False) -> list[str]:
        """Avisos que não impedem o bot de rodar, mas que o dono precisa conhecer."""
        notes = []
        if not diagnostic and not self.require_affiliate:
            notes.append(
                "REQUIRE_AFFILIATE=false: ofertas sem link de afiliado serão publicadas "
                "(sem o aviso de afiliado)"
            )
        if not diagnostic and self.ml_access_token and not self.ml_client_id:
            notes.append("ML_ACCESS_TOKEN sem renovação: expira em cerca de 6 horas. "
                         "Use ML_CLIENT_ID, ML_CLIENT_SECRET e ML_REFRESH_TOKEN.")
        if self.kabum_unofficial:
            notes.append(
                "KABUM_UNOFFICIAL_API=true: usa a API interna da KaBuM, não oficial. "
                "Risco de bloqueio e de violação dos termos. Prefira o feed da Awin."
            )
        return notes

    def validate(self, dry_run: bool = False) -> list[str]:
        from admission import thresholds as admission_thresholds
        errors = self.downloads.errors() + self.collection.errors()
        if self.v23_enabled:
            from kw_v23 import config_errors
            errors.extend(config_errors(self))
        if self.admission_mode not in ("disabled", "shadow", "active"):
            errors.append("ADMISSION_MODE inválido")
        for key in ("promo_admission", "find_admission"):
            try:
                admission_thresholds(getattr(self, key))
            except ValueError:
                errors.append(key.upper() + " inválido")
        try:
            thresholds(self.confidence_levels)
        except ValueError:
            errors.append('CONFIDENCE_LEVELS inválido')
        try:
            weights(self.quality_weights)
        except ValueError:
            errors.append("QUALITY_WEIGHTS inválido")
        try:
            weights(self.finds_weights)
        except ValueError:
            errors.append('FINDS_WEIGHTS inválido')
        try:
            weights(self.ranking_weights)
        except ValueError:
            errors.append('RANKING_WEIGHTS inválido')
        try:
            freshness(self.freshness_minutes)
        except (ValueError, RecursionError):
            errors.append("SOURCE_FRESHNESS_MINUTES inválida")
        try:
            configured(self.category_queries, self.watchlist)
        except (TypeError, ValueError, OverflowError, RecursionError):
            errors.append("CATEGORY_QUERIES ou WATCHLIST inválida")
        if not self.search_queries:
            errors.append("SEARCH_QUERIES está vazio")
        if not 0 <= self.min_discount_pct < self.max_discount_pct <= 100:
            errors.append("é preciso 0 <= MIN_DISCOUNT_PCT < MAX_DISCOUNT_PCT <= 100")
        if self.poll_minutes < MIN_POLL_MINUTES:
            errors.append(f"POLL_MINUTES deve ser no mínimo {MIN_POLL_MINUTES}")
        if bool(self.telegram_bot_token) != bool(self.telegram_chat_id):
            errors.append("TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID precisam ser preenchidos juntos")
        if self.whatsapp_enabled and not self.whatsapp_configured:
            if self.whatsapp_mode == "baileys":
                errors.append("WHATSAPP_MODE=baileys exige WHATSAPP_TARGETS e whatsapp-test/worker.mjs")
            else:
                errors.append("WHATSAPP_ENABLED=true exige WHATSAPP_API_URL, WHATSAPP_INSTANCE e WHATSAPP_TARGETS")
        if self.whatsapp_mode not in {"evolution", "baileys"}:
            errors.append(f"WHATSAPP_MODE inválido: {self.whatsapp_mode}")
        if self.availability_policy not in ('standard', 'strict'):
            errors.append('AVAILABILITY_POLICY inválida')
        if self.finds_mode not in ("disabled", "shadow", "active"):
            errors.append("FINDS_MODE inválido")
        try:
            finds_policy(self.finds_collection)
        except (ValueError, TypeError, RecursionError, OverflowError):
            errors.append("FINDS_COLLECTION inválida")
        if self.ranking_mode not in ('legacy', 'shadow', 'intelligent'):
            errors.append('RANKING_MODE inválido')
        if self.sort_by not in {"score", "vendas"}:
            errors.append(f"SORT_BY inválido: {self.sort_by} (use score ou vendas)")
        if self.log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            errors.append(f"LOG_LEVEL inválido: {self.log_level}")
        if bool(self.ml_client_id) != bool(self.ml_client_secret):
            errors.append("ML_CLIENT_ID e ML_CLIENT_SECRET precisam ser preenchidos juntos")
        if self.ml_client_id and not self.ml_refresh_token:
            errors.append("ML_CLIENT_ID exige ML_REFRESH_TOKEN (gere pelo painel de aplicativos)")
        if not self.shopee_sources.configured and self.shopee_feed_url and not self.shopee_feed_url.startswith("https://"):
            errors.append("SHOPEE_FEED_URL deve começar com https://")
        for key in ('shopee_subcategories', 'shopee_promo_exclude', 'shopee_find_categories', 'shopee_find_subcategories', 'shopee_find_queries', 'shopee_find_exclude'):
            if len(getattr(self, key)) > 100 or any(len(term) > 100 for term in getattr(self, key)):
                errors.append(key.upper() + ' excede limites')
        if not 1 <= self.shopee_scan_rows <= 100000:
            errors.append("SHOPEE_SCAN_ROWS fora do intervalo 1 a 100000")
        if not 0 <= self.shopee_min_rating <= 5:
            errors.append("SHOPEE_MIN_RATING deve estar entre 0 e 5")
        if not 1 <= self.delivery_max_attempts <= 100:
            errors.append("DELIVERY_MAX_ATTEMPTS deve ficar entre 1 e 100")
        if not 1 <= self.delivery_attempts_per_cycle <= 10000:
            errors.append("DELIVERY_ATTEMPTS_PER_CYCLE deve ficar entre 1 e 10000")
        if self.feed_max_age_minutes < 1:
            errors.append("FEED_MAX_AGE_MINUTES deve ser no mínimo 1")
        if not 0 <= self.price_history_drop_pct < 100:
            errors.append("PRICE_HISTORY_DROP_PCT deve estar entre 0 e 100")
        if self.price_history_window_days < 1:
            errors.append("PRICE_HISTORY_WINDOW_DAYS deve ser no mínimo 1")
        if self.price_history_min_points < 1:
            errors.append("PRICE_HISTORY_MIN_POINTS deve ser no mínimo 1")
        for source, url in self.awin_feeds.items():
            if not url.startswith("https://"):
                errors.append(f"AWIN_FEED_{source.upper()} deve começar com https://")
        errors.extend(validate_templates(self.affiliate_templates))
        if not dry_run and not self.channel_names():
            errors.append("nenhum canal configurado: defina TELEGRAM_* ou WHATSAPP_* no .env (ou use --dry-run)")
        return errors
