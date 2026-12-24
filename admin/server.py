import asyncio
import base64
import csv
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .auth import Auth, Denied, Limited, LIFETIME, digest
from . import kw_auto_admin, radar, radar_input, pilot
from .ml_oauth import MercadoOAuth, MlAuthError, CALLBACK
from .reports import Reports, STATES
from .catalog import Catalog, ROOT, image_url
from .discovery import Discovery, Market, Search, reserve, lab
from image_download import download
from collection_budget import active, Budget, Policy
from utils import HttpError

BASE = Path(__file__).resolve().parent
PRIVATE = BASE / ".private"
BUILD = BASE / "web" / "out"
ORIGIN = "https://127.0.0.1:8443"
COOKIE = "__Host-kw"


class RadarInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=4000)


class RadarBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=24000)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(pattern=r"^[0-9]{6}$")

class KwAutoAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    acao: str = Field(pattern=r"^(buscar|dry-run|postar|diagnostico|login|reativar|confirmar|loop-ligar|loop-parar|limpar-fila|limpar-e-buscar|campanha-aviso|reiniciar|desligar)$")


class KwAutoRecusar(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int = Field(ge=1)


class KwAutoColarCupom(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    texto: str = Field(min_length=1, max_length=4000)


class KwAutoDesativarCupom(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    codigo: str = Field(min_length=4, max_length=24, pattern=r"^[A-Za-z0-9]+$")


class KwCupomGrupos(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tokens: list[str] = Field(max_length=100)


class KwAutoConfig(BaseModel):
    # Alinhado com CAMPOS (kw_auto_admin) e KwCfg (page.tsx): salvar
    # ajustes nao pode tomar 422 por campo que a tela envia.
    model_config = ConfigDict(extra="forbid", strict=True)
    intervalo_minutos: float = Field(ge=0.5, le=1440)
    hora_inicio: int = Field(ge=0, le=23)
    hora_fim: int = Field(ge=1, le=24)
    desconto_min: float = Field(ge=0, le=90)
    nota_min: float = Field(ge=0, le=5)
    vendidos_min: int = Field(ge=0, le=10000000)
    limite_dia: int = Field(ge=0, le=1000)
    exigir_qualidade: bool
    usar_amazon: bool = True
    usar_shopee: bool = True
    testar_cupom: bool = True
    cupons_ativos: bool = True
    usar_hub: bool = True
    usar_ofertas_grupo: bool = True
    busca_propria_complemento: bool = True
    fontes_busca: str = Field(default="cinco_abas",
                              pattern=r"^(cinco_abas|completa)$")
    so_entrega_antes_limite: bool = False
    entrega_limite: str = Field(default="", max_length=10,
                                pattern=r"^$|^\d{4}-\d{2}-\d{2}$")
    campanha_ativa: bool = False
    campanha_nome: str = Field(default="", max_length=60)
    campanha_inicio: str = Field(default="", max_length=10,
                                 pattern=r"^$|^\d{4}-\d{2}-\d{2}$")
    campanha_fim: str = Field(default="", max_length=10,
                              pattern=r"^$|^\d{4}-\d{2}-\d{2}$")
    campanha_intervalo_minutos: float = Field(default=5, ge=3, le=1440)
    campanha_hora_inicio: float | None = Field(default=None, ge=0, le=24)
    campanha_hora_fim: float | None = Field(default=None, ge=0, le=24)
    campanha_avisos: bool = True
    campanha_aviso_intervalo_minutos: float = Field(default=60, ge=5, le=1440)
    campanha_aviso_desconto_min: float = Field(default=20, ge=0, le=90)
    campanha_aviso_valor_min: float = Field(default=30, ge=0, le=100000)
    # Faltava: estado envia buscas_editadas e o strict recusava
    # TODO salvar ajustes com 422 (Wallaci nao editava pelo celular).
    buscas_editadas: list[str] | None = Field(default=None,
                                              max_length=60)


class KwEncomendaBuscar(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    termo: str = Field(min_length=2, max_length=80)
    relaxar: bool = True
    carrossel: bool = False
    preco_max: float | None = Field(default=None, gt=0, le=100000)


class KwEncomendaAcao(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int = Field(ge=1)
    enviar: bool = False
    acao: str = ""


def html(page):
    data = (BUILD / page).read_bytes()
    hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(body).digest()).decode() + "'"
                      for body in re.findall(rb"<script\b[^>]*>(.*?)</script>", data, re.S) if body)
    return HTMLResponse(data, headers={"Content-Security-Policy": policy(hashes)})


def policy(hashes=""):
    return ("default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
            f"script-src 'self' {hashes}; style-src 'self'; img-src 'self' data: https:; "
            "connect-src 'self'; font-src 'self'; object-src 'none'")


class OAuthReturn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    state: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    code: str = Field(max_length=1024)


def create_app(auth=None, reports=None, discovery=None, *, port=8443, ml_env=None):
    origin = f"https://127.0.0.1:{port}"
    auth = auth or Auth(PRIVATE)
    reports = reports or Reports(BASE.parent / "feeds")
    discovery = discovery or Discovery(Catalog(ROOT if auth.directory == PRIVATE else auth.directory / "catalog"))
    catalog = discovery.catalog
    ml = MercadoOAuth(auth.directory, ml_env or {})
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @api.on_event("startup")
    async def _silenciar_reset():
        # Navegador fechando conexao gera ConnectionResetError no Windows;
        # e ruido, nao erro do sistema. Nao poluir o terminal.
        loop = asyncio.get_running_loop()
        anterior = loop.get_exception_handler()
        def handler(loop_, contexto):
            if isinstance(contexto.get("exception"), ConnectionResetError):
                return
            if anterior:
                anterior(loop_, contexto)
            else:
                loop_.default_exception_handler(contexto)
        loop.set_exception_handler(handler)
        # Captador de cupons ligado sozinho: grupos salvos = escuta +
        # historico recente sem precisar clicar Capturar.
        kw_auto_admin.iniciar_captador()

    @api.middleware("http")
    async def protect(request, call_next):
        headers = request.headers
        error = 0
        # Host local ou da rede Tailscale (100.64.0.0/10): celular e
        # Kayan acessam pelo endereco 100.x do PC, com login+authenticator.
        host = headers.get("host", "")
        host_ok = host == origin[8:] or bool(re.fullmatch(
            r"100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}:" + str(port), host))
        if request.url.scheme != "https" or not host_ok:
            error = 403
        elif request.method not in ("GET", "HEAD"):
            if (headers.get("origin") != "https://" + host or headers.get("x-kw-request") != "admin"
                    or headers.get("sec-fetch-site", "same-origin") != "same-origin"):
                error = 403
            elif headers.get("content-type", "").split(";")[0] != "application/json":
                error = 415
            elif (not re.fullmatch("[0-9]{1,6}", headers.get("content-length", ""))
                  or int(headers["content-length"]) > (150000 if request.url.path == "/api/radar/batch" else 16384 if request.url.path in ("/api/kw-auto/cupons/manual", "/api/kw-auto/cupons/colar", "/api/kw-auto/cupons/grupos") else 9999 if request.url.path == "/api/radar/interpret" else 8192 if request.url.path == "/api/radar" else 8192 if request.url.path == "/api/kw-auto/config" else 2048)
                  or "transfer-encoding" in headers):
                error = 413
        try:
            response = JSONResponse({"detail": "Solicitação recusada"}, error) if error else await call_next(request)
        except Exception:
            response = JSONResponse({"detail": "Serviço indisponível"}, 500)
        response.headers.setdefault("Content-Security-Policy", policy())
        response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
                                 "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                                 "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                                 "X-Robots-Tag": "noindex, nofollow", "Cross-Origin-Opener-Policy": "same-origin"})
        return response

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Dados inválidos"}, 422)

    def access(request, action):
        try:
            return auth.authorize(request.cookies.get(COOKIE, ""), action)
        except Denied:
            raise HTTPException(401, "Acesso restrito") from None

    @api.exception_handler(MlAuthError)
    async def oauth_error(request, exc):
        return JSONResponse({"detail": "Confira configuração, autorização e estado local."}, 400)

    @api.get("/oauth/mercadolivre")
    def ml_page(request: Request):
        access(request, "ml_setup")
        return HTMLResponse('<!doctype html><meta charset="utf-8"><title>KW Admin</title>'
            '<h1>Mercado Livre</h1><pre id="status"></pre>'
            '<button id="start">Autorizar via Mercado Livre</button> '
            '<button id="revoke">Revogar acesso local</button>'
            '<script src="/ml-oauth.js"></script>')

    @api.get("/ml-oauth.js")
    def ml_script():
        return Response((BASE / "ml-oauth.js").read_bytes(), media_type="application/javascript")

    @api.get(CALLBACK)
    def ml_callback():
        # A navegação externa não envia a sessão Strict. A página vazia efetua
        # um POST de mesma origem, com sessão e CSRF, sem interpolar a URL.
        return HTMLResponse('<!doctype html><meta charset="utf-8"><title>KW Admin</title>'
            '<p id="status">Verificando retorno…</p><script src="/ml-oauth.js"></script>')

    @api.get("/api/ml/status")
    def ml_status(request: Request):
        access(request, "ml_status")
        return ml.status()

    @api.post("/api/ml/start")
    def ml_start(request: Request):
        access(request, "ml_start")
        return {"url": ml.start(digest(request.cookies[COOKIE]))}

    @api.post("/api/ml/finish")
    def ml_finish(request: Request, data: OAuthReturn):
        access(request, "ml_finish")
        ml.complete(digest(request.cookies[COOKIE]), data.state, data.code)
        return ml.status()

    @api.post("/api/ml/revoke")
    def ml_revoke(request: Request):
        access(request, "ml_revoke")
        ml.revoke()
        return ml.status()

    @api.get("/login")
    def login_screen():
        return html("login.html")

    @api.get("/")
    def dashboard(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("index.html")

    @api.post("/api/login")
    def login(data: Login, request: Request):
        try:
            token = auth.login(data.username, data.password, data.code, request.client.host)
        except Limited:
            raise HTTPException(429, "Aguarde dez minutos", headers={"Retry-After": "600"}) from None
        except Denied:
            raise HTTPException(401, "Credenciais inválidas") from None
        response = Response(status_code=204)
        response.set_cookie(COOKIE, token, max_age=LIFETIME, secure=True, httponly=True, samesite="strict")
        return response

    @api.post("/api/logout")
    def logout(request: Request):
        access(request, "logout")
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
        return response

    @api.get("/automacao")
    def automation_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("automacao.html")

    @api.get("/teste-mensagem")
    def teste_mensagem_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("teste-mensagem.html")

    @api.get("/curadoria")
    def curadoria_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("curadoria.html")

    @api.get("/grupos")
    def grupos_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("grupos.html")

    @api.get("/esteira")
    def esteira_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("esteira.html")

    @api.get("/cupons")
    def cupons_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("cupons.html")

    @api.get("/encomenda")
    def encomenda_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("encomenda.html")

    @api.get("/configuracoes")
    def configuracoes_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("configuracoes.html")

    @api.get("/indicadores")
    def indicadores_page(request: Request):
        try:
            access(request, "dashboard")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("indicadores.html")

    @api.get("/api/automation")
    def automation_status(request: Request):
        actor = access(request, "dashboard")
        from config import Settings
        from kw_v23 import admin_status
        settings = Settings.from_env(read_only=True)
        return dict(admin_status(settings.db_path, settings), admin=actor)


    @api.get("/api/kw-auto")
    def kw_auto_state(request: Request):
        actor = access(request, "dashboard")
        try:
            return dict(kw_auto_admin.estado(), admin=actor)
        except Exception:
            import traceback
            traceback.print_exc()
            raise HTTPException(503, "Motor KW indisponível") from None

    @api.post("/api/kw-auto/action")
    def kw_auto_action(request: Request, data: KwAutoAction):
        access(request, "kw_auto_" + data.acao.replace("-", "_"))
        return kw_auto_admin.acao(data.acao)

    @api.post("/api/kw-auto/sistema")
    def kw_sistema(request: Request, data: KwAutoAction):
        access(request, "kw_auto_sistema")
        return kw_auto_admin.sistema(data.acao)

    @api.post("/api/kw-auto/config")
    def kw_auto_config(request: Request, data: KwAutoConfig):
        access(request, "kw_auto_config")
        return kw_auto_admin.salvar_config(data.model_dump())

    @api.post("/api/kw-auto/oferta")
    def kw_oferta_acao(request: Request, data: KwEncomendaAcao):
        access(request, "kw_auto_encomenda")
        return kw_auto_admin.oferta_acao(
            data.id, data.acao if data.acao in ("aprovar", "testar", "recusar")
            else ("aprovar" if data.enviar else "recusar"))

    @api.post("/api/kw-auto/encomenda")
    def kw_encomenda_buscar(request: Request, data: KwEncomendaBuscar):
        access(request, "kw_auto_encomenda")
        return kw_auto_admin.encomenda_buscar(data.termo, data.relaxar,
                                              data.carrossel, data.preco_max)

    @api.post("/api/kw-auto/encomenda/enfileirar")
    def kw_encomenda_enfileirar(request: Request, data: KwEncomendaAcao):
        access(request, "kw_auto_encomenda")
        return kw_auto_admin.encomenda_enfileirar(data.id)

    @api.post("/api/kw-auto/encomenda/preparar")
    def kw_encomenda_preparar(request: Request, data: KwEncomendaAcao):
        access(request, "kw_auto_encomenda")
        return kw_auto_admin.encomenda_preparar(data.id, data.enviar)

    @api.post("/api/kw-auto/encomenda/limpar")
    def kw_encomenda_limpar(request: Request):
        access(request, "kw_auto_encomenda")
        return kw_auto_admin.encomenda_limpar()

    @api.get("/api/kw-auto/modulos")
    def kw_auto_modulos(request: Request):
        actor = access(request, "dashboard")
        try:
            return dict(kw_auto_admin.modulos(), admin=actor)
        except Exception:
            raise HTTPException(503, "Motor KW indisponível") from None

    @api.get("/api/kw-auto/metricas")
    def kw_auto_metricas(request: Request):
        actor = access(request, "dashboard")
        try:
            return dict(kw_auto_admin.metricas(), admin=actor)
        except Exception:
            raise HTTPException(503, "Métricas indisponíveis") from None

    @api.post("/api/kw-auto/metricas/atualizar")
    def kw_auto_metricas_atualizar(request: Request):
        access(request, "kw_auto_metricas")
        return kw_auto_admin.acao("metricas")

    @api.post("/api/kw-auto/recusar")
    def kw_auto_recusar(request: Request, data: KwAutoRecusar):
        access(request, "kw_auto_recusar")
        return kw_auto_admin.recusar(data.id)

    @api.get("/api/kw-auto/cupons/grupos")
    def kw_cupons_grupos(request: Request):
        access(request, "kw_cupons_grupos")
        return kw_auto_admin.cupons_grupos()

    @api.post("/api/kw-auto/cupons/grupos/atualizar")
    def kw_cupons_atualizar_grupos(request: Request):
        access(request, "kw_cupons_atualizar_grupos")
        return kw_auto_admin.cupons_atualizar_grupos()

    @api.post("/api/kw-auto/cupons/grupos")
    def kw_cupons_salvar_grupos(request: Request, data: KwCupomGrupos):
        access(request, "kw_cupons_salvar_grupos")
        return kw_auto_admin.cupons_salvar_grupos(data.tokens)

    @api.post("/api/kw-auto/cupons/capturar")
    def kw_cupons_capturar(request: Request):
        access(request, "kw_cupons_capturar")
        return kw_auto_admin.cupons_capturar()

    @api.post("/api/kw-auto/cupons/manual")
    @api.post("/api/kw-auto/cupons/colar")
    def kw_auto_colar_cupom(request: Request, data: KwAutoColarCupom):
        access(request, "kw_auto_cupons")
        return kw_auto_admin.colar_cupom(data.texto)

    @api.post("/api/kw-auto/cupons/desativar")
    def kw_auto_desativar_cupom(request: Request, data: KwAutoDesativarCupom):
        access(request, "kw_auto_cupons")
        return kw_auto_admin.desativar_cupom(data.codigo)

    @api.get("/api/kw-auto/image/{oferta_id}")
    def kw_auto_image(request: Request, oferta_id: int):
        access(request, "image")
        url = kw_auto_admin.imagem_oferta(oferta_id)
        if not url or not re.fullmatch(
                r"https://(?:http2\.mlstatic\.com|m\.media-amazon\.com|images-na\.ssl-images-amazon\.com|down-br\.img\.susercontent\.com|cf\.shopee\.com\.br)/[^\s]+", url):
            raise HTTPException(404)
        try:
            data = download(url, 1 << 20, 6)
        except (ValueError, OSError, RuntimeError, HttpError):
            return Response(status_code=204)
        mime = "image/png" if data.startswith(b"\x89PNG") else "image/webp" if data.startswith(b"RIFF") else "image/jpeg"
        return Response(data, media_type=mime)

    @api.get("/api/kw-plans")
    def kw_plans(request: Request, limit: int = Query(100, ge=1, le=500)):
        actor = access(request, "kw_plans")
        import os
        from config import Settings
        from kw_admin_results import snapshot
        sources = {s.strip() for s in os.environ.get("KW_RADAR_SOURCES", "").split(",") if s.strip()}
        settings = Settings.from_env(read_only=True)
        if settings.v23_enabled:
            from kw_v23 import source_ids
            sources.update(source_ids(settings))
        return dict(snapshot(settings.db_path, sources, limit), admin=actor)

    @api.get("/api/candidates")
    def candidates(request: Request, page: int = Query(1, ge=1, le=35000),
                   size: int = Query(8, ge=1, le=50), state: str = Query("", max_length=20),
                   category: str = Query("", max_length=64), search: str = Query("", max_length=80)):
        actor = access(request, "candidates")
        if state and state not in STATES:
            raise HTTPException(422, "Estado inválido")
        try:
            return dict(admin=actor, **reports.page(page, size, state, category, search))
        except (ValueError, KeyError, TypeError, AttributeError, OSError, csv.Error, RecursionError):
            raise HTTPException(503, "Rodada indisponível") from None

    @api.get("/radar")
    def radar_page(request: Request):
        try:
            access(request, "radar")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("radar.html")

    @api.get("/api/radar")
    def radar_items(request: Request, page: int = Query(1, ge=1, le=150000)):
        actor = access(request, "radar_list")
        return dict(radar.inbox(catalog, page), admin=actor)

    @api.post("/api/radar/interpret")
    def radar_interpret(request: Request, data: RadarInput):
        access(request, "radar_interpret")
        try:
            result = radar_input.interpret(data.text)
        except ValueError:
            raise HTTPException(422, "Entrada inválida") from None
        # Não devolver URLs não utilizadas nem atribuir links de afiliado.
        return {k: result[k] for k in ("campos", "avisos", "publicavel")}

    @api.post("/api/radar/batch")
    def radar_batch(request: Request, data: RadarBatch):
        access(request, "radar_interpret")
        try:
            return {"items": radar_input.interpret_batch(data.text)}
        except ValueError:
            raise HTTPException(422, "Lote inválido") from None

    @api.post("/api/radar/archive")
    def radar_archive(request: Request, data: radar.Archive):
        actor = access(request, "radar_archive")
        return radar.archive(catalog, data, actor)

    @api.post("/api/radar/pilot")
    def radar_pilot(request: Request, data: pilot.Action):
        actor = access(request, "radar_pilot_" + data.action)
        return pilot.run(catalog, data, actor)

    @api.post("/api/radar")
    def radar_save(request: Request, data: radar.Draft):
        actor = access(request, "radar_edit" if data.key else "radar_create")
        return radar.save(catalog, data, actor)

    @api.get("/descoberta")
    def discovery_screen(request: Request):
        try:
            access(request, "discovery")
        except HTTPException:
            return RedirectResponse("/login", 303)
        return html("descoberta.html")

    @api.get("/api/discovery")
    def browse(request: Request, market: Market, page: int = Query(1,ge=1,le=150000),
               size: int = Query(12,ge=1,le=48), search: str = Query("",max_length=80),
               category: str = Query("",max_length=120), state: str = Query("",max_length=24),
               provenance: str = Query("",max_length=24), minimum: float | None = Query(None,ge=0,le=1e9),
               maximum: float | None = Query(None,ge=0,le=1e9), sales: int | None = Query(None,ge=0,le=10**15),
               commission: float | None = Query(None,ge=0,le=1e9), rating: float | None = Query(None,ge=0,le=5),
               brand: str = Query("",max_length=80), shop_type: str = Query("",pattern="^[0-9]{0,4}$"),
               sort: str | None = Query(None,max_length=16), descending: bool = True,
               route: str = Query("",pattern="^(?:[0-9a-f]{64})?$"),
               view: str = Query("recent",pattern="^(recent|popular|audit|qualified|validation|shops|campaigns)$")):
        actor = access(request,"browse")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise HTTPException(422,"Faixa inválida")
        try:
            reserve(catalog,"browse_"+actor,1200)
            if view in ("shops","campaigns"):
                if market!="shopee":
                    raise HTTPException(422,"Fonte incompatível")
                return dict(admin=actor,**catalog.directory(view,page,size,route))
            return dict(admin=actor,**catalog.page(market,page,size,search,category,state,provenance,
                        minimum,maximum,sales,rating,commission,sort,descending,route,view,brand,shop_type))
        except ValueError:
            raise HTTPException(422,"Consulta inválida") from None
        except lab.Stop:
            raise HTTPException(429,"Limite de consultas") from None

    @api.get("/api/discovery/status")
    def status(request: Request):
        access(request,"sources")
        return discovery.info()

    @api.get("/api/discovery/health")
    def health(request: Request):
        access(request,"discovery_health")
        return discovery.health()

    @api.post("/api/discovery/search",status_code=202)
    def start(request: Request, spec: Search):
        access(request,"search_"+spec.market+"_"+spec.mode)
        try:
            return discovery.submit(spec)
        except lab.Stop as exc:
            raise HTTPException(429 if str(exc)=="orcamento" else 409,str(exc)) from None

    @api.get("/api/discovery/{market}/{key}")
    def detail(request: Request, market: Market, key: str):
        access(request,"detail")
        if not re.fullmatch("(?:MLB)?[0-9]{1,20}",key):
            raise HTTPException(404)
        result = catalog.detail(market,key)
        if not result:
            raise HTTPException(404)
        return result

    @lru_cache(maxsize=32)
    def cached_image(url):
        reserve(catalog,"images",480)
        # O primeiro GET usa todo o orçamento. Não seguir redirecionamentos.
        token = active.set(Budget(Policy(requests=1,seconds=6)))
        try:
            return download(url, 1 << 20, 6)
        finally:
            active.reset(token)

    @api.get("/api/images/{key}")
    def image(request: Request,key: str):
        access(request,"image")
        if not re.fullmatch("[0-9]{1,19}",key):
            raise HTTPException(404)
        with catalog.db() as db:
            row = db.execute("SELECT photo FROM offers WHERE market='shopee' AND id=?", (key,)).fetchone()
        if not row or not image_url(row[0]):
            raise HTTPException(404)
        try:
            data = cached_image(row[0])
        except (ValueError,OSError,RuntimeError,HttpError,lab.Stop):
            return Response(status_code=204)
        mime = "image/png" if data.startswith(b"\x89PNG") else "image/webp" if data.startswith(b"RIFF") else "image/jpeg"
        return Response(data,media_type=mime)

    # Nenhum mount da raiz, dos relatórios, da landing ou do diretório privado.
    api.mount("/_next/static", StaticFiles(directory=BUILD / "_next" / "static", check_dir=False))
    api.mount("/brand", StaticFiles(directory=BASE / "web" / "public" / "brand", check_dir=False))
    return api
