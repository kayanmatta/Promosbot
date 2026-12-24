"""Motor KW (Mercado Livre -> link curto oficial -> WhatsApp) no admin.

Servico por tras da pagina Automacao: estado, fila, acoes em thread,
automatico liga/desliga e ajustes persistidos em kw_auto_admin.json.
Reaproveita kw_auto/kw_ml_native; nao abre servidor proprio.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # promos/
CONFIG = BASE / "kw_auto_admin.json"
CAMPOS = ("intervalo_minutos", "hora_inicio", "hora_fim", "desconto_min",
          "nota_min", "vendidos_min", "exigir_qualidade", "limite_dia",
          "usar_amazon", "usar_shopee", "testar_cupom", "usar_hub",
          "usar_ofertas_grupo", "busca_propria_complemento", "fontes_busca",
          # Integracao 2026-12-22: filtro de entrega + modo campanha.
          "so_entrega_antes_limite", "entrega_limite",
          "campanha_ativa", "campanha_nome", "campanha_inicio",
          "campanha_fim", "campanha_intervalo_minutos",
          "campanha_hora_inicio", "campanha_hora_fim", "campanha_avisos",
          "campanha_aviso_intervalo_minutos",
          "campanha_aviso_desconto_min", "campanha_aviso_valor_min",
          "buscas_editadas", "cupons_ativos")

_estado = {"rodando": None, "loop_ligado": False, "ultimo_resultado": "", "log": []}
_lock = threading.Lock()
_parar = threading.Event()


def _settings():
    from config import Settings
    return Settings.from_env(read_only=True)


def _cfg():
    from kw_auto import AutoConfig
    cfg = AutoConfig()
    if CONFIG.exists():
        try:
            dados = json.loads(CONFIG.read_text(encoding="utf-8"))
            for campo in CAMPOS:
                if campo in dados:
                    setattr(cfg, campo, dados[campo])
            cfg.intervalo_minutos = max(0.5, float(cfg.intervalo_minutos))
            cfg.campanha_intervalo_minutos = max(
                3, float(cfg.campanha_intervalo_minutos or 5))
            cfg.campanha_aviso_intervalo_minutos = max(
                5, float(cfg.campanha_aviso_intervalo_minutos or 60))
            if getattr(cfg, "fontes_busca", "cinco_abas") not in (
                    "cinco_abas", "completa"):
                cfg.fontes_busca = "cinco_abas"
        except (ValueError, OSError):
            pass
    return cfg


def _persistir_automatico(ligado: bool) -> None:
    atual = {}
    if CONFIG.exists():
        try:
            atual = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            atual = {}
    atual["automatico_ligado"] = bool(ligado)
    try:
        CONFIG.write_text(json.dumps(atual, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    except OSError:
        pass


def _automatico_deve_ligar() -> bool:
    """Religa na subida so se estava ligado antes do reinicio.
    Aprovar no painel nao depende do automatico (acao propria)."""
    if CONFIG.exists():
        try:
            dados = json.loads(CONFIG.read_text(encoding="utf-8"))
            if "automatico_ligado" in dados:
                return bool(dados["automatico_ligado"])
        except (ValueError, OSError):
            pass
    return False

def salvar_config(dados: dict) -> dict:
    atual = {}
    if CONFIG.exists():
        try:
            atual = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            atual = {}
    for campo in CAMPOS:
        if campo in dados:
            atual[campo] = dados[campo]
    CONFIG.write_text(json.dumps(atual, ensure_ascii=False, indent=2), encoding="utf-8")
    _log("Ajustes do motor KW salvos pelo painel.")
    return {"ok": True}


class _Log:
    def __init__(self):
        from kw_auto import Registro
        self._registro = Registro()

    def __call__(self, texto: str) -> None:
        self._registro(texto)
        with _lock:
            _estado["log"].append(f"[{datetime.now():%H:%M:%S}] {texto}")
            _estado["log"] = _estado["log"][-120:]


_log = None


def log():
    global _log
    if _log is None:
        _log = _Log()
    return _log


def _rodar(nome, funcao) -> dict:
    with _lock:
        if _estado["rodando"]:
            return {"ok": False, "erro": f"Ja esta rodando: {_estado['rodando']}"}
        _estado["rodando"] = nome

    def alvo():
        try:
            resultado = funcao()
            with _lock:
                _estado["ultimo_resultado"] = str(resultado or "")
            log()(f"{nome}: concluido. {resultado or ''}")
        except Exception as exc:
            log()(f"{nome}: ERRO {type(exc).__name__}: {exc}")
            with _lock:
                _estado["ultimo_resultado"] = f"Erro: {exc}"
        finally:
            with _lock:
                _estado["rodando"] = None

    threading.Thread(target=alvo, daemon=True).start()
    return {"ok": True}


def _python_motor() -> str:
    """Python que tem Playwright (o venv do admin nao tem)."""
    candidatos = [os.environ.get("KW_PYTHON", ""),
                  str(Path(os.environ.get("LOCALAPPDATA", "")) /
                      "Programs" / "Python" / "Python312" / "python.exe"),
                  shutil.which("python") or "", sys.executable]
    for candidato in candidatos:
        if candidato and Path(candidato).is_file():
            return candidato
    return sys.executable


def _rodar_cli(*args: str, modulo: str = "kw_auto") -> str:
    cfg = _cfg()
    comando = [_python_motor(), "-m", modulo, *args]
    if args and args[0] in ("buscar", "ciclo", "encomenda",
                            "encomenda-preparar", "campanha-aviso"):
        comando += ["--desconto-min", str(cfg.desconto_min),
                    "--nota-min", str(cfg.nota_min),
                    "--vendidos-min", str(cfg.vendidos_min)]
        if not cfg.exigir_qualidade:
            comando.append("--aceitar-genericos")
        if not getattr(cfg, "usar_hub", True):
            comando.append("--sem-hub")
        if not cfg.usar_amazon:
            comando.append("--sem-amazon")
        if not cfg.usar_shopee:
            comando.append("--sem-shopee")
        if not getattr(cfg, "testar_cupom", True):
            comando.append("--sem-testar-cupom")
        if not getattr(cfg, "cupons_ativos", True):
            comando.append("--sem-cupons")
        comando += ["--fontes-busca",
                    getattr(cfg, "fontes_busca", "cinco_abas")
                    if getattr(cfg, "fontes_busca", "cinco_abas") in
                    ("cinco_abas", "completa") else "cinco_abas"]
        if getattr(cfg, "so_entrega_antes_limite", False):
            comando.append("--entrega-antes-limite")
            if getattr(cfg, "entrega_limite", ""):
                comando += ["--entrega-limite", str(cfg.entrega_limite)]
        if getattr(cfg, "campanha_ativa", False):
            comando.append("--campanha-ativa")
        for campo, flag in (
                ("campanha_nome", "--campanha-nome"),
                ("campanha_inicio", "--campanha-inicio"),
                ("campanha_fim", "--campanha-fim"),
                ("campanha_intervalo_minutos", "--campanha-intervalo-minutos"),
                ("campanha_hora_inicio", "--campanha-hora-inicio"),
                ("campanha_hora_fim", "--campanha-hora-fim"),
                ("campanha_aviso_intervalo_minutos",
                 "--campanha-aviso-intervalo-minutos"),
                ("campanha_aviso_desconto_min", "--campanha-aviso-desconto-min"),
                ("campanha_aviso_valor_min", "--campanha-aviso-valor-min")):
            valor = getattr(cfg, campo, None)
            if valor not in (None, ""):
                comando += [flag, str(valor)]
        if not getattr(cfg, "campanha_avisos", True):
            comando.append("--campanha-sem-avisos")
    log()("Motor: " + " ".join(comando[1:]))
    # Postagem e CLIENTE do servico unico do WhatsApp (mesma sessao da
    # captura): nunca KW_WA_OWNER no subprocesso, senao ele subiria um
    # worker proprio e substituiria a conexao do captador.
    ambiente = {chave: valor for chave, valor in os.environ.items()
                if chave != "KW_WA_OWNER"}
    ambiente["KW_WA_SERVICE_FILE"] = str(BASE / "whatsapp-test" / "service.json")
    # Emoji da mensagem nao pode derrubar o motor no Windows (charmap).
    ambiente["PYTHONIOENCODING"] = "utf-8"
    ambiente["PYTHONUTF8"] = "1"
    processo = subprocess.Popen(comando, cwd=BASE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace",
                                env=ambiente,
                                # Motor sem console na frente do operador.
                                creationflags=getattr(
                                    subprocess, "CREATE_NO_WINDOW", 0))
    ultima = ""
    for linha in processo.stdout:
        linha = linha.rstrip()
        if linha:
            log()(linha)
            ultima = linha
    codigo = processo.wait()
    if codigo:
        raise RuntimeError(f"motor saiu com codigo {codigo}: {ultima}")
    return ultima


def _buscar():
    return _rodar_cli("buscar", "--authorized")


def _ciclo(enviar: bool):
    return _rodar_cli("ciclo", "--authorized", "--enviar" if enviar else "--dry-run")


def _diagnostico():
    log()("Diagnostico pausado: se houver captcha, a janela do navegador "
          "dedicado fica aberta por ate 10 min para voce resolver "
          "manualmente. Nao feche antes de resolver; ao voltar a pagina "
          "de ofertas, o diagnostico confirma sozinho.")
    return _rodar_cli("diagnostico", "--authorized", "--pausar")


def _login():
    log()("Abrindo o navegador dedicado para login manual no Mercado Livre. "
          "Faca o login na janela e depois feche a janela.")
    return _rodar_cli("login")


def _metricas():
    log()("Metricas: lendo o portal de afiliados do Mercado Livre "
          "(somente leitura, perfil dedicado do bot).")
    return _rodar_cli("coletar", "--authorized", modulo="kw_metricas")


def _metricas_periodica() -> None:
    """Coleta de metricas vencida roda junto do automatico, sem travar
    a postagem: falha aqui so registra no log/snapshot e segue."""
    try:
        import kw_metricas
        if kw_metricas.snapshot_vencido():
            _metricas()
    except Exception as exc:
        log()(f"Metricas: coleta periodica nao saiu "
              f"({type(exc).__name__}: {exc}).")


def _loop_alvo():
    import kw_campanha
    while not _parar.is_set():
        cfg = _cfg()
        vigente = kw_campanha.campanha_vigente(cfg)
        if kw_campanha.dentro_da_janela(cfg):
            # Nunca dois ciclos ao mesmo tempo (manual + automatico
            # disputando o perfil deixava janela do Brave aberta).
            with _lock:
                ocupado = _estado["rodando"]
                if not ocupado:
                    _estado["rodando"] = "Automatico"
            if ocupado:
                log()(f"Automatico aguardando terminar: {ocupado}.")
                _parar.wait(15)
                continue
            try:
                _ciclo(True)
            except Exception as exc:
                log()(f"Automatico: erro no ciclo ({type(exc).__name__}: {exc}). "
                      "Nova tentativa no proximo intervalo.")
            if vigente and getattr(cfg, "campanha_avisos", True):
                try:
                    _rodar_cli("campanha-aviso", "--authorized")
                except Exception as exc:
                    log()(f"Campanha: aviso nao saiu ({type(exc).__name__}: "
                          f"{exc}).")
            # Metricas do portal: poucas vezes ao dia, depois do ciclo
            # de postagem (mesmo perfil dedicado, sem disputar com ele).
            _metricas_periodica()
            with _lock:
                if _estado["rodando"] == "Automatico":
                    _estado["rodando"] = None
            espera = kw_campanha.intervalo_efetivo(cfg) * 60
            if not vigente:
                espera = max(0.5, cfg.intervalo_minutos) * 60
        else:
            log()("Automatico: fora do horario"
                  + (" da campanha" if vigente else
                     f" ({cfg.hora_inicio}h-{cfg.hora_fim}h)")
                  + ", aguardando.")
            espera = 600
        _parar.wait(espera)
    with _lock:
        _estado["loop_ligado"] = False
    log()("Automatico desligado.")


def acao(nome: str) -> dict:
    log()(f"Acao recebida pelo painel: {nome}.")
    if nome == "buscar":
        return _rodar("Buscar ofertas", _buscar)
    if nome == "dry-run":
        return _rodar("Teste sem enviar", lambda: _ciclo(False))
    if nome == "postar":
        return _rodar("Postar 1 agora", lambda: _ciclo(True))
    if nome == "diagnostico":
        return _rodar("Diagnostico", _diagnostico)
    if nome == "login":
        return _rodar("Login Mercado Livre", _login)
    if nome == "metricas":
        return _rodar("Metricas do portal", _metricas)
    if nome == "reativar":
        from kw_auto import Fila
        with Fila(_cfg().db_path) as fila:
            quantas = fila.reativar_incertas()
        log()(f"{quantas} oferta(s) incerta(s) voltaram para a fila.")
        return {"ok": True, "reativadas": quantas}
    if nome == "confirmar":
        from kw_auto import Fila
        with Fila(_cfg().db_path) as fila:
            quantas = fila.confirmar_incertas()
        log()(f"{quantas} oferta(s) incerta(s) marcadas como postadas (conferidas no grupo).")
        return {"ok": True, "confirmadas": quantas}
    if nome in ("limpar-fila", "limpar-e-buscar"):
        with _lock:
            rodando, loop = _estado["rodando"], _estado["loop_ligado"]
        if rodando:
            erro = f"Espere terminar: {rodando} em andamento."
            log()(f"Limpar fila recusado: {erro}")
            return {"ok": False, "erro": erro}
        if loop:
            erro = "Pare o automatico antes de limpar a fila."
            log()(f"Limpar fila recusado: {erro}")
            return {"ok": False, "erro": erro}
        from kw_auto import Fila
        with Fila(_cfg().db_path) as fila:
            removidas = fila.limpar_fila(log=log())
        if nome == "limpar-fila":
            total = removidas.get("total", 0) if isinstance(removidas, dict) else removidas
            return {"ok": True, "removidas": removidas,
                    "mensagem": f"Fila limpa: {total} produto(s) removido(s)."}
        # Limpar e buscar: a busca so comeca porque ele clicou nisso.
        resultado = _rodar("Buscar ofertas", _buscar)
        return {**resultado, "removidas": removidas}
    if nome == "campanha-aviso":
        return _rodar("Aviso de cupons da campanha",
                      lambda: _rodar_cli("campanha-aviso", "--authorized",
                                         "--manual"))
    if nome == "loop-ligar":
        with _lock:
            if _estado["loop_ligado"]:
                return {"ok": False, "erro": "automatico ja ligado"}
            _estado["loop_ligado"] = True
        _persistir_automatico(True)
        _parar.clear()
        threading.Thread(target=_loop_alvo, daemon=True).start()
        cfg = _cfg()
        log()(f"Automatico ligado: 1 oferta a cada {cfg.intervalo_minutos:g} min, "
              f"das {cfg.hora_inicio}h as {cfg.hora_fim}h.")
        return {"ok": True}
    if nome == "loop-parar":
        _persistir_automatico(False)
        _parar.set()
        log()("Parando o automatico...")
        return {"ok": True}
    log()(f"Acao desconhecida recusada: {nome}.")
    return {"ok": False, "erro": f"acao desconhecida: {nome}"}


def oferta_acao(oferta_id: int, acao: str) -> dict:
    if acao == "aprovar":
        return _rodar(f"Aprovar oferta {oferta_id}",
                      lambda: _rodar_cli("oferta-aprovar", "--authorized",
                                         "--id", str(int(oferta_id))))
    if acao == "testar":
        return _rodar(f"Testar oferta {oferta_id}",
                      lambda: _rodar_cli("oferta-testar", "--authorized",
                                         "--id", str(int(oferta_id))))
    if acao == "recusar":
        return _rodar(f"Recusar oferta {oferta_id}",
                      lambda: _rodar_cli("oferta-recusar", "--authorized",
                                         "--id", str(int(oferta_id))))
    return {"ok": False, "erro": "acao desconhecida"}


def encomenda_buscar(termo: str, relaxar: bool = True,
                     carrossel: bool = False, preco_max=None) -> dict:
    termo = " ".join(str(termo or "").split())[:80]
    if len(termo) < 2:
        return {"ok": False, "erro": "digite o produto procurado"}
    args = ["encomenda", "--authorized", "--termo", termo]
    if not relaxar:
        args.append("--sem-relaxar")
    if carrossel:
        args.append("--carrossel")
        if preco_max:
            args += ["--preco-max", str(float(preco_max))]
    return _rodar(f"Busca sob encomenda: {termo}",
                  lambda: _rodar_cli(*args))


def encomenda_enfileirar(resultado_id: int) -> dict:
    from kw_auto import enfileirar_encomenda
    resultado = enfileirar_encomenda(_cfg(), int(resultado_id), log=log())
    return resultado


def encomenda_preparar(resultado_id: int, enviar: bool = False) -> dict:
    args = ["encomenda-preparar", "--authorized", "--id", str(int(resultado_id))]
    if enviar:
        args.append("--enviar")
    nome = "Postar encomenda" if enviar else "Preparar encomenda"
    return _rodar(nome, lambda: _rodar_cli(*args))


def encomenda_limpar() -> dict:
    import kw_encomenda
    cfg = _cfg()
    with kw_encomenda.Encomendas(cfg.db_path) as loja:
        apagado = loja.limpar()
    log()(f"Buscas sob encomenda limpas: {apagado['buscas']} busca(s), "
          f"{apagado['resultados']} resultado(s). Fila intacta.")
    return {"ok": True, **apagado}


def _encomenda_estado(cfg) -> dict | None:
    try:
        import kw_encomenda
        from kw_auto import reais
        with kw_encomenda.Encomendas(cfg.db_path) as loja:
            ultima = loja.ultima()
        if not ultima:
            return None
        for resultado in ultima["resultados"]:
            oferta = resultado["oferta"]
            resultado["titulo"] = oferta.get("titulo", "")
            resultado["loja"] = oferta.get("loja", "")
            resultado["preco"] = reais(oferta.get("preco") or 0)
            resultado["preco_antigo"] = (
                reais(oferta["preco_antigo"])
                if oferta.get("preco_antigo") else "")
            resultado["preco_final_texto"] = reais(
                resultado["preco_final"] or oferta.get("preco") or 0)
            resultado["nota"] = oferta.get("nota")
            resultado["vendidos"] = oferta.get("vendidos")
            resultado["tem_imagem"] = bool(oferta.get("imagem"))
            resultado.pop("oferta", None)
        return ultima
    except Exception:
        return None


def _campanha_estado(cfg) -> dict:
    try:
        import kw_campanha
        with kw_campanha.EstadoCampanha(cfg.db_path) as loja:
            estado = loja.ler()
        return {"vigente": kw_campanha.campanha_vigente(cfg),
                "intervalo_efetivo": kw_campanha.intervalo_efetivo(cfg),
                "ultimo_aviso_em": estado.get("ultimo_aviso_em") or 0,
                "inicio_anunciado": bool(estado.get("inicio_anunciado"))}
    except Exception:
        return {"vigente": False, "intervalo_efetivo": cfg.intervalo_minutos,
                "ultimo_aviso_em": 0, "inicio_anunciado": False}


def estado() -> dict:
    from kw_auto import (Fila, marca_qualidade, prioridade_categoria, reais,
                         score_qualidade, status as kw_status)
    settings, cfg = _settings(), _cfg()
    st = kw_status(settings, cfg)
    with Fila(cfg.db_path) as fila:
        _pend = fila.pendentes(200)
        pendentes = _pend + fila.monitorando(100)
        _posicoes = {o.id: i + 1 for i, o in enumerate(_pend)}
    with _lock:
        atual = dict(_estado)
    return {
        "status": st,
        "rodando": atual["rodando"],
        "loop_ligado": atual["loop_ligado"],
        "ultimo_resultado": atual["ultimo_resultado"],
        "log": atual["log"][-60:],
        "buscas": list(cfg.buscas_editadas) if getattr(cfg, "buscas_editadas", None) is not None else list(settings.search_queries),
        "cfg": {campo: getattr(cfg, campo) for campo in CAMPOS},
        "encomenda": _encomenda_estado(cfg),
        "campanha": _campanha_estado(cfg),
        "fila": [{
            "id": o.id, "posicao": _posicoes.get(o.id),
            "titulo": o.titulo, "preco": reais(o.preco),
            "preco_antigo": reais(o.preco_antigo) if o.preco_antigo else "",
            "desconto": round(o.desconto), "nota": o.nota, "vendidos": o.vendidos,
            "tem_imagem": bool(o.imagem), "categoria": o.categoria or "",
            "prioridade": prioridade_categoria(o.categoria) or "",
            "status": o.status,
            "marca": marca_qualidade(o.titulo) or "",
            **_curadoria_resumo(o),
            "cupom": o.cupom or "", "loja": o.loja,
            "cupom_afiliado": bool(getattr(o, "cupom_afiliado", False)),
            "ganhos_extras_pct": getattr(o, "ganhos_extras_pct", None),
            "fonte_hub": getattr(o, "fonte_hub", None) or "",
            "fonte_grupo": getattr(o, "fonte_grupo", None) or "",
            "chamada_grupo": getattr(o, "chamada_grupo", None) or "",
            "preco_pix": bool(getattr(o, "preco_pix", False)),
            "entrega_ate": getattr(o, "entrega_ate", None) or "",
            "chega_antes_natal": bool(getattr(o, "chega_antes_natal", False)),
            "fonte_encomenda": getattr(o, "fonte_encomenda", None) or "",
            "link": o.link_afiliado or "",
        } for o in pendentes],
    }


def imagem_oferta(oferta_id: int) -> str | None:
    """URL da imagem da oferta (validada no chamador antes de baixar)."""
    from kw_auto import Fila
    with Fila(_cfg().db_path) as fila:
        for status in ("pendente", "postada", "incerta"):
            for oferta in fila._linhas(status, 500):
                if oferta.id == oferta_id:
                    return oferta.imagem
    return None


# --- Modulos basicos: Curadoria, Grupos, Esteira, Cupons, Indicadores ---
# Somente leitura do kw_auto.db/kw_auto.log, exceto recusar() na Curadoria.

def _curadoria_resumo(o) -> dict:
    from kw_auto import avaliar_curadoria
    try:
        av = avaliar_curadoria(o, _cfg())
    except Exception:
        av = {"total": getattr(o, "score_curadoria", None) or 0,
              "estado": getattr(o, "estado_curadoria", None) or "monitorar",
              "faixa": "", "prioridade": "", "score_minimo": None,
              "criterios": getattr(o, "criterios_curadoria", None) or {},
              "desconto_min_categoria": None}
    return {
        "score": av.get("total"),
        "estado_curadoria": av.get("estado"),
        "faixa_curadoria": av.get("faixa"),
        "prioridade_curadoria": av.get("prioridade"),
        "score_minimo": av.get("score_minimo"),
        "criterios_curadoria": av.get("criterios"),
        "desconto_min_categoria": av.get("desconto_min_categoria"),
    }


def _oferta_resumo(o) -> dict:
    from kw_auto import reais
    return {
        **_curadoria_resumo(o),
        "id": o.id, "titulo": o.titulo, "preco": reais(o.preco),
        "preco_antigo": reais(o.preco_antigo) if o.preco_antigo else "",
        "desconto": round(o.desconto), "nota": o.nota, "vendidos": o.vendidos,
        "tem_imagem": bool(o.imagem), "categoria": o.categoria or "",
        "cupom": o.cupom or "", "loja": o.loja,
        "cupom_afiliado": bool(getattr(o, "cupom_afiliado", False)),
        "ganhos_extras_pct": getattr(o, "ganhos_extras_pct", None),
        "fonte_hub": getattr(o, "fonte_hub", None) or "",
        "fonte_grupo": getattr(o, "fonte_grupo", None) or "",
        "chamada_grupo": getattr(o, "chamada_grupo", None) or "",
        "status": o.status, "link": o.link_afiliado or "",
        "criada_em": o.criada_em, "postada_em": o.postada_em,
    }


def recusar(oferta_id: int) -> dict:
    """Curadoria: marca uma pendente como recusada (nao posta, nao apaga)."""
    from kw_auto import Fila
    with Fila(_cfg().db_path) as fila:
        for oferta in fila._linhas("pendente", 500):
            if oferta.id == oferta_id:
                oferta.status = "recusada"
                oferta.ultimo_erro = "recusada_na_curadoria"
                fila.atualizar(oferta)
                log()(f"Curadoria: oferta recusada: {oferta.titulo[:80]}")
                return {"ok": True}
    return {"ok": False, "erro": "oferta pendente nao encontrada"}


def _cupons_do_banco(con) -> tuple[list, list]:
    """(ativos utilizaveis, ignorados de outra loja).

    Sem validade escrita, TTL da ultima vez visto. Link capturado era
    de afiliado de terceiro: nunca exposto. Cupom fora da esteira
    (Centauro etc.) vai para a lista separada, fora do cruzamento."""
    tabelas = {linha[0] for linha in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "cupons" not in tabelas:
        return [], []
    colunas = [linha[1] for linha in con.execute("PRAGMA table_info(cupons)")]
    agora = time.time()
    try:
        import kw_cupons
        ttl_horas = kw_cupons.cupom_sem_validade_horas()
    except Exception:
        ttl_horas = 48.0
    cupons, ignorados = [], []
    for linha in con.execute(
            "SELECT * FROM cupons ORDER BY "
            "COALESCE(ultimo_visto_em, capturado_em) DESC LIMIT 200"
            if "ultimo_visto_em" in colunas else
            "SELECT * FROM cupons ORDER BY capturado_em DESC LIMIT 200"):
        bruto = dict(zip(colunas, linha))
        if not bruto.get("ativo", 1) or bruto.get("esgotado") or bruto.get("expirado_em"):
            continue
        validade = bruto.get("validade")
        capturado_em = bruto.get("capturado_em")
        ultimo_visto_em = bruto.get("ultimo_visto_em") or capturado_em
        if isinstance(validade, (int, float)):
            expira_em = validade
            validade_informada = True
        elif isinstance(ultimo_visto_em, (int, float)):
            expira_em = ultimo_visto_em + ttl_horas * 3600
            validade_informada = False
        else:
            continue
        if expira_em < agora:
            continue
        if bruto.get("codigo"):
            item = {
                "id": bruto.get("id"), "codigo": str(bruto["codigo"]),
                "percentual": bruto.get("percentual"), "valor": bruto.get("valor"),
                "compra_minima": bruto.get("compra_minima"),
                "desconto_maximo": bruto.get("desconto_maximo"),
                "validade": validade, "fonte": str(bruto.get("fonte") or ""),
                "link": "",
                "validade_texto": bruto.get("validade_texto"),
                "capturado_em": capturado_em,
                "ultimo_visto_em": ultimo_visto_em,
                "expira_em": expira_em,
                "validade_informada": validade_informada,
                "sem_validade_horas": ttl_horas,
                "loja": bruto.get("loja"),
                "esgotado": bool(bruto.get("esgotado")),
                "testado_em": bruto.get("testado_em"),
                "teste_resultado": bruto.get("teste_resultado") or "",
                "escopo_tipo": bruto.get("escopo_tipo") or "desconhecido",
                "escopo_valor": bruto.get("escopo_valor"),
                "produto_titulo": bruto.get("produto_titulo"),
                "produto_id": bruto.get("produto_id"),
            }
            item["link"] = ""  # link de terceiro nunca sai daqui
            if item["loja"] and item["loja"] not in (
                    "mercadolivre", "amazon", "shopee"):
                ignorados.append(item)
            else:
                cupons.append(item)
    return cupons, ignorados

def colar_cupom(texto: str) -> dict:
    """Aba Cupons: parseia o texto colado e grava (dedup por codigo)."""
    import kw_cupons
    texto = (texto or "").strip()
    if not texto:
        return {"ok": False, "erro": "cole a mensagem do cupom"}
    with kw_cupons.Cupons(_cfg().db_path) as loja:
        gravados = loja.registrar_texto(texto[:4000], fonte="manual")
    if not gravados:
        return {"ok": False,
                "erro": "nenhum cupom utilizavel reconhecido no texto "
                        "(codigo explicito de Mercado Livre/Amazon/Shopee; "
                        "cupom de outra loja fica ignorado)"}
    log()(f"Cupons: colado(s) na aba: {', '.join(c.codigo for c in gravados)}")
    return {"ok": True, "codigos": [c.codigo for c in gravados],
            "capturados": len(gravados)}


def desativar_cupom(codigo: str) -> dict:
    import kw_cupons
    with kw_cupons.Cupons(_cfg().db_path) as loja:
        ok = loja.desativar(codigo or "")
    if ok:
        log()(f"Cupons: desativado {codigo.upper()}")
    return {"ok": ok, "erro": "" if ok else "cupom ativo nao encontrado",
            "capturados": 1 if ok else 0}


# --- Servico unico do WhatsApp + captador de cupons por grupos ---
# O admin e o DONO da sessao: um worker so (kw_whatsapp_service) para
# postagem e captura, fila serial. Antes a postagem (subprocesso) e o
# captador (neste processo) subiam dois node com a mesma sessao e um
# substituia a conexao do outro. Captador ligado sozinho: sobe com o
# admin se ha grupos salvos, le historico recente e depois le o buffer
# do worker em ciclos curtos (a escuta nao precisa segurar a fila: as
# mensagens acumulam no worker entre ciclos).
_captador = {"ligado": False, "desde": None, "ultimo": "",
             "ultima_mensagem_em": None, "ultimo_cupom": None,
             "ultimo_cupom_em": None, "ultimo_erro": None, "ciclos": 0}
_captador_lock = threading.Lock()


def _db_cupons():
    return _cfg().db_path


def _status_captador() -> dict:
    with _captador_lock:
        status = dict(_captador)
    try:
        import kw_coupon_groups
        persistido = kw_coupon_groups.group_status(_db_cupons()).get("captador") or {}
    except Exception:
        persistido = {}
    for campo in ("ultima_mensagem_em", "ultimo_cupom", "ultimo_cupom_em"):
        if not status.get(campo):
            status[campo] = persistido.get(campo)
    if status["ligado"]:
        status["desde"] = status["desde"] or persistido.get("ligado_desde")
    else:
        status["ultimo_erro"] = status["ultimo_erro"] or persistido.get("ultimo_erro")
    return status


def cupons_grupos() -> dict:
    import kw_coupon_groups
    resultado = kw_coupon_groups.group_status(_db_cupons())
    # Rede de seguranca: abrir a aba tambem garante o captador de pe.
    if any(g.get("selecionado") for g in resultado.get("grupos") or []):
        _ligar_captador()
    status = _status_captador()
    resultado["captador"] = status
    resultado["captador_ligado"] = status["ligado"]
    resultado["captador_ultimo"] = status["ultimo"]
    return resultado


def cupons_atualizar_grupos() -> dict:
    import kw_coupon_groups
    resultado = kw_coupon_groups.refresh_groups(_db_cupons())
    log()("Cupons: listar grupos: "
          + ("concluida." if resultado.get("ok") else str(resultado.get("erro"))))
    return resultado


def cupons_salvar_grupos(tokens) -> dict:
    import kw_coupon_groups
    resultado = kw_coupon_groups.save_groups(_db_cupons(), tokens)
    if resultado.get("ok"):
        log()(f"Cupons: {resultado.get('selecionados', 0)} grupo(s) "
              "autorizado(s) para leitura.")
        try:
            _iniciar_servico_whatsapp()
            import kw_whatsapp_service
            kw_whatsapp_service.atualizar_grupos_captura(
                kw_coupon_groups.selected_group_ids(_db_cupons()))
        except Exception as exc:
            log()(f"WhatsApp: nao consegui atualizar os grupos no "
                  f"servico unico: {type(exc).__name__}: {exc}")
        if resultado.get("selecionados"):
            _ligar_captador()
    return resultado


def _resumo_captura(resultado) -> str:
    partes = []
    for stats in resultado.get("por_grupo") or []:
        partes.append(
            f"{stats['nome']}: {stats['mensagens']} msg, "
            f"{stats['novos']} cupom(ns) novo(s), "
            f"{stats.get('ofertas_novas', 0)} oferta(s) nova(s) na fila "
            f"({stats.get('ofertas', 0)} lida(s), "
            f"{stats.get('ofertas_ignoradas', 0)} ignorada(s))")
    return "; ".join(partes)


def cupons_capturar() -> dict:
    """Captura manual = reforco: historico recente + escuta curta."""
    import kw_coupon_groups
    resultado = kw_coupon_groups.capture_groups(
        _db_cupons(), historico=True, escuta_ms=2000, lease_timeout=30,
        cfg=_cfg(), log=log())
    log()(f"Grupos: capturar (historico+escuta): "
          f"{resultado.get('mensagens_lidas', 0)} mensagem(ns), "
          f"{resultado.get('ofertas_novas', 0)} oferta(s) nova(s) na fila, "
          f"{resultado.get('capturados', 0)} cupom(ns) novo(s) "
          f"{resultado.get('codigos') or ''} | {_resumo_captura(resultado)}"
          + (f" erro={resultado.get('erro')}" if resultado.get("erro") else ""))
    _ligar_captador()
    resultado["captador"] = _status_captador()
    return resultado


def _iniciar_servico_whatsapp() -> None:
    """Sobe (uma vez) o servico dono da sessao: destinos da postagem
    (settings) + grupos de captura salvos, no mesmo worker."""
    import kw_coupon_groups
    import kw_whatsapp_service
    if kw_whatsapp_service.servico_atual() is not None:
        return
    settings = _settings()
    grupos = kw_coupon_groups.selected_group_ids(_db_cupons())
    if not (getattr(settings, "whatsapp_configured", False) or grupos):
        log()("WhatsApp: sem destinos nem grupos de captura; servico "
              "unico nao iniciado.")
        return
    from notifiers import BaileysWorkerLocal
    kw_whatsapp_service.iniciar_servico(
        allowed_targets=list(getattr(settings, "whatsapp_targets", []) or []),
        allowed_coupon_groups=grupos,
        worker_factory=lambda **kw: BaileysWorkerLocal(**kw),
        log=log(),
    )


def iniciar_captador() -> None:
    """Chamado na subida do admin: servico unico sempre; grupos salvos
    = captador ligado. Em thread: conectar o WhatsApp leva ~1 min e
    nao pode segurar o painel de abrir (reinicio parecia quebrado)."""
    # Wallaci 22/12: filtro de Natal sempre DESLIGADO ao reiniciar
    # o painel (ele voltava ligado e segurava a fila inteira).
    # Ligar de novo so na mao, em Configuracoes, depois da subida.
    try:
        atual = {}
        if CONFIG.exists():
            atual = json.loads(CONFIG.read_text(encoding="utf-8"))
        if atual.get("so_entrega_antes_limite"):
            atual["so_entrega_antes_limite"] = False
            CONFIG.write_text(json.dumps(atual, ensure_ascii=False,
                                         indent=2), encoding="utf-8")
            log()("Filtro de entrega antes do Natal desligado na "
                  "subida do painel (padrao ao reiniciar).")
    except Exception:
        pass
    import threading
    threading.Thread(target=_iniciar_captador_agora, daemon=True,
                     name="kw-captador-subida").start()
    if _automatico_deve_ligar():
        log()("Automatico: estava ligado antes, religando na subida.")
        acao("loop-ligar")


def _iniciar_captador_agora() -> None:
    try:
        _iniciar_servico_whatsapp()
    except Exception as exc:
        log()(f"WhatsApp: nao consegui iniciar o servico unico na "
              f"subida: {type(exc).__name__}: {exc}. Postagem/captura "
              "caem para o worker local com lease.")
    try:
        import kw_coupon_groups
        status = kw_coupon_groups.group_status(_db_cupons())
        if any(g.get("selecionado") for g in status.get("grupos") or []):
            log()("Cupons: grupos salvos encontrados; ligando captador "
                  "continuo (historico recente + buffer do worker unico).")
            _ligar_captador()
    except Exception as exc:
        log()(f"Cupons: nao consegui ligar o captador na subida: "
              f"{type(exc).__name__}: {exc}")


def _ligar_captador() -> None:
    with _captador_lock:
        if _captador["ligado"]:
            return
        _captador.update(ligado=True, desde=int(time.time()),
                         ultimo_erro=None)

    def alvo():
        import kw_coupon_groups
        falhas = 0
        ultimo_historico = 0.0
        try:
            kw_coupon_groups.registrar_status_captador(
                _db_cupons(), ligado_desde=_captador["desde"],
                ultimo_erro=None)
            while True:
                status = kw_coupon_groups.group_status(_db_cupons())
                if not any(g.get("selecionado")
                           for g in status.get("grupos") or []):
                    log()("Cupons: nenhum grupo selecionado; captador parado.")
                    break
                # Historico na subida e a cada 10 min (recupera o que
                # caiu com admin fechado); entre isso, leitura curta
                # do buffer do worker unico — a escuta longa so
                # segurava a fila e atrasava a postagem, porque as
                # mensagens ja acumulam no worker entre ciclos.
                historico = time.time() - ultimo_historico >= 600
                resultado = kw_coupon_groups.capture_groups(
                    _db_cupons(), historico=historico, escuta_ms=2000,
                    lease_timeout=2, cfg=_cfg(), log=log())
                if historico and resultado.get("ok"):
                    ultimo_historico = time.time()
                with _captador_lock:
                    _captador["ciclos"] += 1
                    _captador["ultimo"] = (
                        f"{resultado.get('mensagens_lidas', 0)} msg, "
                        f"{resultado.get('ofertas_novas', 0)} oferta(s) "
                        f"nova(s), {resultado.get('capturados', 0)} "
                        "cupom(ns) novo(s)")
                    if resultado.get("ultima_mensagem_em"):
                        _captador["ultima_mensagem_em"] = \
                            resultado["ultima_mensagem_em"]
                    if resultado.get("ultimo_cupom"):
                        _captador["ultimo_cupom"] = resultado["ultimo_cupom"]
                        _captador["ultimo_cupom_em"] = int(time.time())
                    _captador["ultimo_erro"] = resultado.get("erro")
                if resultado.get("capturados") or resultado.get("ofertas_novas"):
                    log()(f"Grupos: captador gravou "
                          f"{resultado.get('ofertas_novas', 0)} oferta(s) "
                          f"nova(s) na fila e "
                          f"{resultado.get('capturados', 0)} cupom(ns) "
                          f"novo(s): {', '.join(resultado.get('codigos') or [])} | "
                          f"{_resumo_captura(resultado)}")
                    falhas = 0
                elif not resultado.get("ok") and not resultado.get("parcial"):
                    falhas += 1
                    if falhas in (1, 10, 30):
                        log()(f"Cupons: captador aguardando "
                              f"({resultado.get('erro') or 'sessao ocupada'}); "
                              "tenta de novo sozinho.")
                    time.sleep(min(60, 10 * falhas))
                    continue
                else:
                    falhas = 0
                time.sleep(5)
        except Exception as exc:
            with _captador_lock:
                _captador["ultimo_erro"] = f"{type(exc).__name__}: {exc}"
            log()(f"Cupons: captador parou com erro "
                  f"{type(exc).__name__}: {exc}. "
                  "Reabra a aba Cupons ou reinicie o admin para religar.")
        finally:
            with _captador_lock:
                _captador["ligado"] = False

    threading.Thread(target=alvo, daemon=True, name="kw-captador-cupons").start()


def _ultimas_buscas() -> list:
    arquivo = BASE / "kw_auto.log"
    if not arquivo.exists():
        return []
    try:
        linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    vistas, resumo = set(), []
    for linha in reversed(linhas):
        if "Esteira:" in linha or "Buscar ofertas:" in linha:
            texto = linha.split("] ", 1)[-1].strip()
            if texto not in vistas:
                vistas.add(texto)
                resumo.append(linha.strip()[:300])
        if len(resumo) >= 8:
            break
    return resumo


ROTULOS_RECUSA = {
    "recusada_sem_marca_qualidade": "sem marca de qualidade",
    "recusada_desconto_abaixo_do_minimo": "desconto abaixo do mínimo",
    "recusada_desconto_acima_do_maximo": "desconto acima do máximo",
    "recusada_sem_nota_comprovada": "sem nota comprovada",
    "recusada_nota_abaixo_da_minima": "nota abaixo da mínima",
    "recusada_vendidos_abaixo_do_minimo": "vendidos abaixo do mínimo",
    "recusada_categoria_so_otimo_preco": "categoria só com ótimo preço",
    "recusada_categoria_baixa_sem_desconto_forte": "categoria baixa sem desconto forte",
    "titulo_parecido_ja_na_fila": "título parecido já na fila",
    "ja_conhecidas": "já conhecida",
    "fora_curadoria": "fora da curadoria",
    "cartao_invalido": "cartão inválido",
    "referencia_sem_variante_confirmada": "referência sem variante confirmada",
    "preco_sem_elemento_inequivoco": "preço sem elemento inequívoco",
    "conflitos": "conflitos de preço",
}


def _ultima_busca_detalhe() -> dict | None:
    """Parseia a linha 'Esteira: N novas na fila (ML x, Amazon y, Shopee z).
    Detalhe: {...}' mais recente do kw_auto.log."""
    import ast
    import re
    arquivo = BASE / "kw_auto.log"
    if not arquivo.exists():
        return None
    try:
        linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for linha in reversed(linhas):
        m = re.search(r"\[(\d{2}/\d{2} [\d:]+)\].*Esteira: (\d+) novas na fila "
                      r"\(ML (\d+), Amazon (\d+), Shopee (\d+)\)", linha)
        if not m:
            continue
        detalhe = {}
        md = re.search(r"Detalhe: (\{.*\})", linha)
        if md:
            try:
                bruto = ast.literal_eval(md.group(1))
                if isinstance(bruto, dict):
                    detalhe = {str(k): int(v) for k, v in bruto.items()
                               if isinstance(v, (int, float))}
            except (ValueError, SyntaxError):
                detalhe = {}
        recusas = sorted(
            ({"motivo": ROTULOS_RECUSA.get(k, k.replace("_", " ")), "quantidade": v}
             for k, v in detalhe.items()
             if v > 0 and (k.startswith("recusada") or k in ROTULOS_RECUSA)),
            key=lambda r: -r["quantidade"])[:6]
        return {
            "quando": m.group(1), "novas": int(m.group(2)),
            "novas_por_loja": {"mercadolivre": int(m.group(3)),
                               "amazon": int(m.group(4)),
                               "shopee": int(m.group(5))},
            "cartoes_lidos": detalhe.get("cards_lidos"),
            "paginas_ok": detalhe.get("paginas_ok"),
            "recusas": recusas,
        }
    return None


def _ultimo_teste():
    try:
        return json.loads((BASE / "ultima-mensagem-teste.json")
                          .read_text(encoding="utf-8"))
    except Exception:
        return None


def metricas() -> dict:
    """Snapshot do portal de afiliados + cruzamento com as postagens.

    O portal diz o que clicou/vendeu; o banco diz o que o bot postou.
    Cruzamento simples e honesto: postadas do ML por categoria/marca
    ao lado das vendas por categoria do portal, e venda marcada como
    postada_pelo_bot so quando o titulo casa com uma postada.
    """
    import kw_metricas
    from kw_auto import Fila, categoria_diversidade, marca_diversidade
    snapshot = kw_metricas.carregar_snapshot()
    cfg = _cfg()
    with Fila(cfg.db_path) as fila:
        postadas = [o for o in fila._linhas("postada", 1000)
                    if (o.loja or "mercadolivre") == "mercadolivre"]
    por_categoria: dict[str, int] = {}
    por_marca: dict[str, int] = {}
    for oferta in postadas:
        categoria = categoria_diversidade(oferta)
        por_categoria[categoria] = por_categoria.get(categoria, 0) + 1
        marca = marca_diversidade(oferta)
        if marca:
            por_marca[marca] = por_marca.get(marca, 0) + 1
    titulos = [kw_metricas._sem_acento(o.titulo) for o in postadas]
    vendas = []
    for venda in snapshot.get("vendas") or []:
        titulo = kw_metricas._sem_acento(
            (venda.get("produto") or "").rstrip(".… "))
        postada = bool(titulo) and any(
            titulo in postado or postado.startswith(titulo[:40])
            for postado in titulos)
        vendas.append({**venda, "postada_pelo_bot": postada})
    categorias_portal = {
        kw_metricas._sem_acento(c.get("categoria") or ""): c
        for c in snapshot.get("categorias") or []}
    cruzamento = []
    for categoria, total in sorted(por_categoria.items(),
                                   key=lambda item: -item[1]):
        portal = categorias_portal.get(kw_metricas._sem_acento(categoria))
        cruzamento.append({
            "categoria": categoria,
            "postadas": total,
            "unidades_vendidas": portal.get("unidades") if portal else None,
            "ganho_estimado": portal.get("ganho_estimado") if portal else None,
        })
    return {
        **snapshot,
        "vendas": vendas,
        "cruzamento": {
            "postadas_ml_total": len(postadas),
            "postadas_por_categoria": cruzamento,
            "postadas_por_marca": [
                {"marca": marca, "postadas": total}
                for marca, total in sorted(por_marca.items(),
                                           key=lambda item: -item[1])[:15]],
        },
    }


def modulos() -> dict:
    """Dados das abas Curadoria/Grupos/Esteira/Cupons/Indicadores."""
    import sqlite3
    from kw_auto import Fila
    cfg = _cfg()
    settings = _settings()
    with Fila(cfg.db_path) as fila:
        pendentes = fila.pendentes(200) + fila.monitorando(100)
        incertas = fila._linhas("incerta", 60)
        postadas = fila._linhas("postada", 500)
        contagens = fila.contagens()
        hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        postadas_hoje = fila.postadas_desde(hoje.timestamp())
    ultimas = sorted(postadas + incertas,
                     key=lambda o: o.postada_em or o.criada_em, reverse=True)[:20]
    por_loja, por_loja_postadas = {}, {}
    con = sqlite3.connect(cfg.db_path)
    try:
        for dados, status in con.execute("SELECT dados, status FROM ofertas"):
            try:
                loja = json.loads(dados).get("loja") or "mercadolivre"
            except ValueError:
                continue
            por_loja.setdefault(loja, {})[status] = por_loja.setdefault(loja, {}).get(status, 0) + 1
            if status == "postada":
                por_loja_postadas[loja] = por_loja_postadas.get(loja, 0) + 1
        cupons, cupons_ignorados = _cupons_do_banco(con)
    finally:
        con.close()
    descontos = [o.desconto for o in postadas if o.desconto > 0]
    desc_por_loja: dict[str, list] = {}
    for o in postadas:
        if o.desconto > 0:
            desc_por_loja.setdefault(o.loja or "mercadolivre", []).append(o.desconto)
    desconto_medio_por_loja = {
        loja: round(sum(v) / len(v)) for loja, v in desc_por_loja.items() if v}
    # Postadas por dia (ultimos 7 dias, incluindo hoje), do banco.
    from datetime import timedelta
    hoje0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    por_dia = []
    for delta in range(6, -1, -1):
        dia = hoje0 - timedelta(days=delta)
        fim = dia + timedelta(days=1)
        do_dia = [o for o in postadas
                  if o.postada_em and dia.timestamp() <= o.postada_em < fim.timestamp()]
        lojas_dia: dict[str, int] = {}
        for o in do_dia:
            lojas_dia[o.loja or "mercadolivre"] = lojas_dia.get(o.loja or "mercadolivre", 0) + 1
        por_dia.append({"dia": f"{dia:%d/%m}", "total": len(do_dia),
                        "por_loja": lojas_dia})
    with _lock:
        loop_ligado, rodando = _estado["loop_ligado"], _estado["rodando"]
    return {
        "curadoria": {
            "pendentes": [_oferta_resumo(o) for o in pendentes],
            "incertas": [_oferta_resumo(o) for o in incertas],
        },
        "grupos": {
            "whatsapp_configurado": bool(settings.whatsapp_configured),
            "whatsapp_enabled": bool(getattr(settings, "whatsapp_enabled", False)),
            "whatsapp_modo": getattr(settings, "whatsapp_mode", None),
            "destinos": len(getattr(settings, "whatsapp_targets", []) or []),
            "loop_ligado": loop_ligado, "rodando": rodando,
            "ultimas_postagens": [_oferta_resumo(o) for o in ultimas],
        },
        "esteira": {
            "por_loja": por_loja, "por_status": contagens,
            "ultimas_buscas": _ultimas_buscas(),
            "ultima_busca": _ultima_busca_detalhe(),
            "usar_amazon": cfg.usar_amazon, "usar_shopee": cfg.usar_shopee,
        },
        "ultimo_teste": _ultimo_teste(),
        "cupons": cupons,
        "cupons_ignorados": cupons_ignorados,
        "indicadores": {
            "postadas_hoje": postadas_hoje,
            "postadas_total": contagens.get("postada", 0),
            "pendentes": contagens.get("pendente", 0),
            "monitorando": contagens.get("monitorando", 0),
            "incertas": contagens.get("incerta", 0),
            "recusadas": contagens.get("recusada", 0),
            "expiradas": contagens.get("expirada", 0),
            "postadas_por_loja": por_loja_postadas,
            "desconto_medio_postadas": round(sum(descontos) / len(descontos)) if descontos else None,
            "desconto_medio_por_loja": desconto_medio_por_loja,
            "postadas_por_dia": por_dia,
        },
    }


def sistema(acao: str) -> dict:
    """Reiniciar/desligar o admin pelo proprio painel (22/12).

    Reiniciar: sobe um admin novo solto (ele espera a porta liberar)
    e este processo sai sozinho 2s depois da resposta. Sem taskkill,
    sem matar a arvore, sem depender de timing de porta.
    Desligar: este processo sai sozinho depois da resposta.
    """
    import os
    import subprocess
    import threading
    if acao not in ("reiniciar", "desligar"):
        return {"ok": False, "erro": "acao desconhecida"}
    # Quem religa e o vigia do KW-Admin.pyw (processo ja vivo);
    # filho do admin morrendo nao sobrevive no Windows (22/12).
    (BASE / f".kw-{acao}").write_text("1", encoding="ascii")
    log()(f"Sistema: {acao} o painel pelo botao do painel.")
    threading.Timer(2, os._exit, args=(0,)).start()
    return {"ok": True, "acao": acao}
