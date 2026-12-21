"""Opt-in headless discovery in the existing private administrator catalog.

Uses the same rotation, rate budget, per-mode pause, cache and lock as the
admin server. Does not import main, SeenStore, channels, or OAuth renewal.
"""
import argparse
import json
import time


def summarize(status):
    """Allowlist output: no terms, raw responses, links, or credentials."""
    states = {"done", "empty", "partial", "cached", "error", "idle", "previous"}
    result = {"state": status.get("state") if status.get("state") in states else "error",
              "publication": False}
    for key in ("returned", "discovered", "done", "created", "updated", "unchanged",
                "skipped", "irrelevant", "qualified", "catalog_size"):
        if type(status.get(key)) is int and status[key] >= 0:
            result[key] = status[key]
    if status.get("reason") in {"ocupado", "orcamento", "pausa_modalidade", "aguardando_cache",
                               "limite_remoto", "http_401", "http_403", "http_429", "autenticacao",
                               "acesso", "transporte", "sem_novos_ids", "pagina_repetida",
                               "conjunto_repetido", "graphql", "graphql_10000"}:
        result["reason"] = status["reason"]
    return result


def run(discovery, *, once, stop_type, sleep=time.sleep, emit=print):
    """Use an existing Discovery object; do not start a second API client."""
    backoff = max(30, discovery.interval)
    while True:
        try:
            spec = discovery.plan()
            discovery.run(spec, automatic=True)
            status = summarize(discovery.status)
        except stop_type as exc:
            status = summarize({"state": "error", "reason": str(exc)})
        except (OSError, ValueError, TypeError, ArithmeticError):
            status = {"state": "error", "publication": False}
        emit(json.dumps(status, ensure_ascii=False), flush=True)
        if once:
            return 0 if status["state"] in {"done", "empty", "cached"} else 1
        if status.get("reason") in {"http_401", "http_403", "autenticacao"}:
            return 1
        if status["state"] in {"error", "partial"}:
            backoff = min(max(discovery.interval, 900), max(30, backoff * 2))
        else:
            backoff = max(30, discovery.interval)
        sleep(backoff)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--once", action="store_true", help="executa uma rota adaptativa e encerra")
    modes.add_argument("--watch", action="store_true", help="descoberta contínua sem publicar")
    args = parser.parse_args(argv)
    try:
        from .discovery import Discovery, enabled, environment, lab
        from .catalog import Catalog
        from .adaptive import file_lock
        env = environment()
        if not enabled(env):
            print("Shopee API desativada ou configuração inválida.")
            return 2
        catalog = Catalog()
        # Separate lifetime lock for headless schedulers; the existing per-query
        # exclusive lock still serializes calls with the admin interface.
        with file_lock(catalog.path.with_name("kw-discovery-scheduler.lock")):
            return run(Discovery(catalog, env), once=args.once, stop_type=lab.Stop)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Never echo arbitrary exceptions from configuration or transport.
        print("Descoberta indisponível:", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
