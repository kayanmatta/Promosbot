"""Política local. Uma falha de transporte nunca comprova falta de estoque."""
import json
import re
from datetime import timedelta
from functools import lru_cache

from commercial import instant


@lru_cache(maxsize=16)
def freshness(value):
    rules = json.loads(value)
    if not isinstance(rules, dict) or len(rules) > 100 or any(
            not re.fullmatch("[a-z0-9_-]{1,50}", key) or type(minutes) is not int or not 1 <= minutes <= 43200
            for key, minutes in rules.items()):
        raise ValueError("Política inválida")
    return rules


def lifetime(product, settings):
    feed = product.source in settings.awin_feeds or (product.source == "shopee" and settings.shopee_feed_url)
    minutes = settings.feed_max_age_minutes if feed else settings.backlog_max_age_minutes
    return timedelta(minutes=min(minutes, freshness(settings.freshness_minutes).get(product.source, minutes)))


def expires_at(product, settings):
    duration = lifetime(product, settings)
    end = product.fetched_at + duration
    info = product.availability
    if info and info.checked_at:
        end = min(end, instant(info.checked_at) + duration)
    if info and info.expires:
        end = min(end, instant(info.expires))
    return end


def availability(product, settings, now, region=None):
    if product.unavailable:
        return "unavailable"
    info = product.availability
    if info and (info.variant and info.variant != product.identity.get("mpn")
                 or info.region and info.region != region or info.confidence == "unknown"):
        return "inconclusive"
    if info and info.checked_at and instant(info.checked_at) > now:
        return "inconclusive"
    if now > expires_at(product, settings) or (info and info.expires and now >= instant(info.expires)):
        return "stale"
    return info.state if info else "unknown"


def publishable(state, policy="standard"):
    return state in ("available", "limited") or (state == "unknown" and policy == "standard")
