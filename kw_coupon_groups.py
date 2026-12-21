"""Read-only capture of coupon messages from explicitly selected WhatsApp groups."""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from notifiers import BaileysWorker

GROUPS_TABLE = "coupon_groups"

# Um cliente so para captura manual + captador continuo + listar grupos.
# BaileysWorker() vira cliente do servico unico do admin
# (kw_whatsapp_service): a captura usa o MESMO worker/sessao da
# postagem, serializado na fila do servico, sem processo node proprio
# substituindo a conexao. Sem servico (admin fechado), cai para o
# worker local com lease, como antes.
_worker_lock = threading.Lock()
_worker_compartilhado = None
_worker_grupos: tuple = ()


def _obter_worker(grupos, lease_timeout):
    """Reaproveita o worker vivo; recria se os grupos autorizados mudaram
    (a lista vai no ambiente do processo) ou se ele morreu."""
    global _worker_compartilhado, _worker_grupos
    grupos = tuple(sorted(grupos))
    worker = _worker_compartilhado
    vivo = worker is not None and (
        not hasattr(worker, "_alive") or worker._alive())
    if worker is None or not vivo or _worker_grupos != grupos:
        if worker is not None:
            try:
                worker.close()
            except Exception:
                pass
        worker = BaileysWorker(
            lease_timeout=lease_timeout,
            allowed_coupon_groups=list(grupos),
            request_timeout=300,
        )
        _worker_compartilhado = worker
        _worker_grupos = grupos
    return worker


def _descartar_worker():
    global _worker_compartilhado, _worker_grupos
    if _worker_compartilhado is not None:
        try:
            _worker_compartilhado.close()
        except Exception:
            pass
    _worker_compartilhado = None
    _worker_grupos = ()


def _token(group_id: str) -> str:
    return hashlib.sha256(group_id.encode("utf-8")).hexdigest()[:24]


def _connect(db_path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.execute(
        """CREATE TABLE IF NOT EXISTS coupon_groups (
            token TEXT PRIMARY KEY,
            group_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            selected INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT (unixepoch())
        )"""
    )
    # Marca d'agua por grupo: ultima mensagem ja processada. Captura
    # repetida nao reprocessa o historico inteiro nem duplica cupom.
    colunas = {linha[1] for linha in con.execute("PRAGMA table_info(coupon_groups)")}
    for nome, tipo in (("last_message_id", "TEXT"),
                       ("last_message_at", "INTEGER"),
                       ("last_capture_at", "INTEGER"),
                       ("last_error", "TEXT")):
        if nome not in colunas:
            con.execute(f"ALTER TABLE coupon_groups ADD COLUMN {nome} {tipo}")
    con.execute(
        """CREATE TABLE IF NOT EXISTS coupon_listener (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            ligado_desde INTEGER,
            ultima_mensagem_em INTEGER,
            ultimo_cupom TEXT,
            ultimo_cupom_em INTEGER,
            ultimo_erro TEXT,
            atualizado_em INTEGER
        )""")
    con.commit()
    return con


@contextmanager
def _database(db_path: str | Path):
    con = _connect(db_path)
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def selected_group_ids(db_path: str | Path) -> list[str]:
    """Ids dos grupos autorizados para captura (alimenta o servico
    unico do WhatsApp na subida do admin e ao salvar a selecao)."""
    with _database(db_path) as con:
        return [row[0] for row in con.execute(
            "SELECT group_id FROM coupon_groups WHERE selected=1")]


def group_status(db_path: str | Path) -> dict:
    with _database(db_path) as con:
        rows = con.execute(
            "SELECT token, name, selected, last_message_at, last_capture_at,"
            " last_error FROM coupon_groups ORDER BY name COLLATE NOCASE"
        ).fetchall()
        listener = con.execute(
            "SELECT ligado_desde, ultima_mensagem_em, ultimo_cupom,"
            " ultimo_cupom_em, ultimo_erro, atualizado_em"
            " FROM coupon_listener WHERE id = 1").fetchone()
    return {"ok": True, "grupos": [
        {"token": token, "nome": name, "selecionado": bool(selected),
         "ultima_mensagem_em": last_msg, "ultima_captura_em": last_cap,
         "ultimo_erro": last_err}
        for token, name, selected, last_msg, last_cap, last_err in rows
    ], "captador": {
        "ligado_desde": listener[0] if listener else None,
        "ultima_mensagem_em": listener[1] if listener else None,
        "ultimo_cupom": listener[2] if listener else None,
        "ultimo_cupom_em": listener[3] if listener else None,
        "ultimo_erro": listener[4] if listener else None,
        "atualizado_em": listener[5] if listener else None,
    }}


def refresh_groups(db_path: str | Path) -> dict:
    with _worker_lock:
        with _database(db_path) as con:
            selecionados = [r[0] for r in con.execute(
                "SELECT group_id FROM coupon_groups WHERE selected=1")]
        worker = _obter_worker(selecionados, lease_timeout=30)
        result = worker.request({"cmd": "coupon-groups"})
        if result.get("ok") is not True:
            _descartar_worker()
    if result.get("ok") is not True or not isinstance(result.get("groups"), list):
        return {"ok": False, "erro": "Não foi possível listar os grupos"}

    with _database(db_path) as con:
        group_ids = []
        for item in result["groups"]:
            group_id = item.get("id") if isinstance(item, dict) else None
            name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(group_id, str) or not group_id.endswith("@g.us"):
                continue
            group_ids.append(group_id)
            token = _token(group_id)
            safe_name = str(name or "Grupo WhatsApp")[:120]
            con.execute(
                """INSERT INTO coupon_groups(token, group_id, name) VALUES(?,?,?)
                   ON CONFLICT(token) DO UPDATE SET name=excluded.name, updated_at=unixepoch()""",
                (token, group_id, safe_name),
            )
        if group_ids:
            placeholders = ",".join("?" for _ in group_ids)
            con.execute(f"DELETE FROM coupon_groups WHERE group_id NOT IN ({placeholders})", group_ids)
        else:
            con.execute("DELETE FROM coupon_groups")
    return group_status(db_path)


def save_groups(db_path: str | Path, tokens: list[str]) -> dict:
    if not isinstance(tokens, list) or any(
        not isinstance(token, str) or len(token) != 24 or
        any(char not in "0123456789abcdef" for char in token)
        for token in tokens
    ):
        return {"ok": False, "erro": "Seleção de grupos inválida"}
    selected = set(tokens)
    with _database(db_path) as con:
        known = {row[0] for row in con.execute("SELECT token FROM coupon_groups")}
        if not selected.issubset(known):
            return {"ok": False, "erro": "Atualize a lista de grupos antes de selecionar"}
        con.execute("UPDATE coupon_groups SET selected=0")
        con.executemany(
            "UPDATE coupon_groups SET selected=1 WHERE token=?",
            [(token,) for token in selected],
        )
    return {"ok": True, "selecionados": len(selected)}


def registrar_status_captador(db_path, *, ligado_desde=None,
                               ultima_mensagem_em=None, ultimo_cupom=None,
                               ultimo_cupom_em=None, ultimo_erro="__manter__"):
    """Status persistido do captador (sobrevive a restart do admin)."""
    with _database(db_path) as con:
        con.execute(
            """INSERT INTO coupon_listener(id, ligado_desde, atualizado_em)
               VALUES(1, ?, unixepoch())
               ON CONFLICT(id) DO UPDATE SET atualizado_em = unixepoch()""",
            (ligado_desde,))
        if ligado_desde is not None:
            con.execute("UPDATE coupon_listener SET ligado_desde = ? WHERE id = 1",
                        (ligado_desde,))
        if ultima_mensagem_em is not None:
            con.execute(
                "UPDATE coupon_listener SET ultima_mensagem_em = MAX("
                "COALESCE(ultima_mensagem_em, 0), ?) WHERE id = 1",
                (int(ultima_mensagem_em),))
        if ultimo_cupom:
            con.execute(
                "UPDATE coupon_listener SET ultimo_cupom = ?,"
                " ultimo_cupom_em = ? WHERE id = 1",
                (ultimo_cupom, int(ultimo_cupom_em or time.time())))
        if ultimo_erro != "__manter__":
            con.execute("UPDATE coupon_listener SET ultimo_erro = ? WHERE id = 1",
                        (ultimo_erro,))


def _erro_legivel(resultado) -> str:
    erro = str((resultado or {}).get("error") or "")
    baixo = erro.lower()
    if "comando desconhecido" in baixo:
        return ("Worker do WhatsApp antigo, sem captura de histórico: "
                "extraia kw-worker-historico.zip na raiz do promos e "
                "reinicie o admin")
    if "ocupado" in baixo or "lease" in baixo:
        return ("Sessão do WhatsApp ocupada por outra operação "
                "(postagem); o captador tenta de novo sozinho")
    if "session_logged_out" in baixo or "logged_out" in baixo:
        return ("Sessão do WhatsApp deslogada: reconecte o WhatsApp na "
                "aba Automação")
    if "session_replaced" in baixo or "connectionreplaced" in baixo:
        return ("Conexão do WhatsApp substituída por outro processo "
                "com a mesma sessão; feche o outro processo — o "
                "captador aguarda sem reconectar em loop")
    if "session_missing" in baixo:
        return ("Sessão do WhatsApp não pareada: reconecte o WhatsApp "
                "na aba Automação")
    if "encerrou" in baixo:
        return ("Worker do WhatsApp encerrou durante a captura "
                "(causa no log do worker, linhas [worker]); "
                "o captador tenta de novo sozinho")
    if "desconectado" in baixo or "não conectou" in baixo:
        return ("WhatsApp não conectou para a captura; "
                "o captador tenta de novo sozinho")
    if "não autorizados" in baixo:
        return "Grupos selecionados não autorizados; salve a seleção de novo"
    if erro:
        return f"Captura de grupos falhou ({erro[:120]}); tenta de novo sozinho"
    return "Captura de grupos indisponível; o captador tenta de novo sozinho"


def capture_groups(db_path: str | Path, *, historico: bool = True,
                   escuta_ms: int = 5000, janela_horas: int = 48,
                   limite: int = 100, lease_timeout: float = 20,
                   agora: float | None = None, worker_factory=None,
                   cfg=None, log=None, resolver_ofertas=None) -> dict:
    """Historico recente (48h / ~100 msgs por grupo) + escuta curta.

    Alem dos cupons, as OFERTAS das mensagens dos grupos monitorados
    entram na fila (fonte principal de diversidade, kw_grupo_ofertas):
    mesma leitura do worker unico, sem leitura nova. cfg/log vem do
    admin; sem cfg usa AutoConfig padrao.

    Antes era so escuta de 45s de mensagens novas: cupom que caiu fora da
    janelinha (ex.: PROTETORSOLAR as 16:13, captura as 16:20) nunca entrava.
    Marca d'agua por grupo evita reprocessar; dedup por codigo na tabela.
    """
    agora = time.time() if agora is None else agora
    with _database(db_path) as con:
        rows = con.execute(
            "SELECT group_id, name, last_message_id, last_message_at"
            " FROM coupon_groups WHERE selected=1 ORDER BY token"
        ).fetchall()
    if not rows:
        return {"ok": False, "erro": "Selecione pelo menos um grupo antes de capturar"}

    group_names = {group_id: name for group_id, name, _id, _at in rows}
    marcas = {group_id: (last_id, last_at or 0)
              for group_id, _n, last_id, last_at in rows}
    # Um pedido por grupo (pedacos curtos): entre grupos a fila do
    # servico unico libera e uma postagem (send, prioridade) passa na
    # frente do proximo grupo, em vez de esperar o historico inteiro.
    def _pedido(group_id):
        return {
            "cmd": "coupon-history",
            "groups": [group_id],
            "historico": historico,
            "duration_ms": escuta_ms,
            "janela_horas": janela_horas,
            "limite": limite,
            "desde": {group_id: marcas[group_id][1]},
        }

    def _juntar(parciais):
        mensagens, por_grupo, erros = [], {}, []
        for parcial in parciais:
            if isinstance(parcial, dict):
                if isinstance(parcial.get("messages"), list):
                    mensagens.extend(parcial["messages"])
                if isinstance(parcial.get("por_grupo"), dict):
                    por_grupo.update(parcial["por_grupo"])
                if parcial.get("ok") is not True and parcial.get("error"):
                    erros.append(str(parcial["error"]))
        if mensagens or por_grupo:
            return {"ok": not erros, "partial": bool(erros),
                    "error": erros[0] if erros else None,
                    "messages": mensagens, "por_grupo": por_grupo}
        return parciais[0] if parciais else {"ok": False,
                                             "error": "sem resposta"}

    if worker_factory is not None:
        worker = worker_factory(
            lease_timeout=lease_timeout,
            allowed_coupon_groups=list(group_names),
            request_timeout=300,
        )
        try:
            result = _juntar([worker.request(_pedido(g))
                              for g in group_names])
        finally:
            worker.close()
    else:
        # Serializa captura manual x captador continuo x listar grupos no
        # mesmo worker vivo: sem reconexao a cada ciclo, sem disputa interna.
        # _worker_lock e solto entre grupos? Nao: ele protege o worker
        # compartilhado deste processo; a prioridade send x captura e
        # da fila do servico unico, entre pedidos.
        with _worker_lock:
            parciais = []
            for group_id in group_names:
                parcial = _obter_worker(
                    list(group_names), lease_timeout).request(
                        _pedido(group_id))
                erro = str((parcial or {}).get("error") or "").lower()
                if parcial.get("ok") is not True and (
                        "encerrou" in erro or "desconectado" in erro
                        or "não conectou" in erro) and not (
                        "session_" in erro or "substitu" in erro):
                    _descartar_worker()
                    time.sleep(3)
                    parcial = _obter_worker(
                        list(group_names), lease_timeout).request(
                            _pedido(group_id))
                parciais.append(parcial)
                if (parcial.get("ok") is not True
                        and not parcial.get("partial")
                        and not parcial.get("messages")):
                    _descartar_worker()
            result = _juntar(parciais)
    if not isinstance(result, dict) or not isinstance(result.get("messages"), list):
        erro = _erro_legivel(result if isinstance(result, dict) else {})
        with _database(db_path) as con:
            con.executemany(
                "UPDATE coupon_groups SET last_error = ? WHERE group_id = ?",
                [(erro, g) for g in group_names])
        registrar_status_captador(db_path, ultimo_erro=erro)
        return {"ok": False, "erro": erro, "mensagens_lidas": 0,
                "capturados": 0, "codigos": [], "por_grupo": []}
    partial = result.get("partial") is True
    if result.get("ok") is not True and not partial:
        erro = _erro_legivel(result)
        registrar_status_captador(db_path, ultimo_erro=erro)
        return {"ok": False, "erro": erro, "mensagens_lidas": 0,
                "capturados": 0, "codigos": [], "por_grupo": []}

    from kw_cupons import Cupons, parse_cupons, parse_esgotados

    piso = agora - janela_horas * 3600
    mensagens = [m for m in result["messages"] if isinstance(m, dict)]
    mensagens.sort(key=lambda m: (m.get("captured_at") or 0,
                                  str(m.get("message_id") or "")))
    por_grupo = {nome: {"nome": nome, "mensagens": 0, "novos": 0,
                        "conhecidos": 0, "esgotados": 0, "codigos": [],
                        "ofertas": 0, "ofertas_novas": 0,
                        "ofertas_ignoradas": 0, "ofertas_motivos": {}}
                 for nome in group_names.values()}
    mensagens_ofertas = []
    with Cupons(db_path) as loja:
        conhecidos = {linha[0] for linha in
                      loja._con.execute("SELECT codigo FROM cupons")}
        ativos_antes = {c.codigo for c in loja.ativos(agora)}
        vistos: set[tuple] = set()
        ultima_mensagem_em = None
        ultimo_cupom = ultimo_cupom_em = None
        novas_marcas = dict(marcas)
        for message in mensagens:
            group_id = message.get("group")
            text = message.get("text")
            captured_at = message.get("captured_at")
            message_id = message.get("message_id")
            if (group_id not in group_names or not isinstance(text, str)
                    or type(captured_at) is not int):
                continue
            if captured_at < piso:
                continue  # fora da janela de 48h
            marca_id, marca_at = marcas[group_id]
            if captured_at < marca_at or (
                    captured_at == marca_at and message_id
                    and message_id == marca_id):
                continue  # ja processada numa captura anterior
            chave = (group_id, message_id or f"{captured_at}:{text[:60]}")
            if chave in vistos:
                continue
            vistos.add(chave)
            nome = group_names[group_id]
            stats = por_grupo[nome]
            stats["mensagens"] += 1
            mensagens_ofertas.append({
                "text": text, "fonte_grupo": nome,
                "captured_at": captured_at,
                "imagem": message.get("imagem") or message.get("image")})
            ultima_mensagem_em = max(ultima_mensagem_em or 0, captured_at)
            if captured_at > novas_marcas[group_id][1]:
                novas_marcas[group_id] = (message_id, captured_at)
            esgotados = parse_esgotados(text)
            gravados = loja.registrar_texto(
                text, fonte=nome, capturado_em=captured_at)
            codigos_msg = {c.codigo for c in parse_cupons(text)}
            codigos_msg.update(c.codigo for c in gravados)
            for codigo in sorted(codigos_msg):
                if codigo in conhecidos:
                    stats["conhecidos"] += 1
                else:
                    stats["novos"] += 1
                    conhecidos.add(codigo)
                    ultimo_cupom, ultimo_cupom_em = codigo, captured_at
                if codigo not in stats["codigos"]:
                    stats["codigos"].append(codigo)
            for codigo in esgotados:
                if codigo in ativos_antes or codigo in conhecidos:
                    stats["esgotados"] += 1
                    ativos_antes.discard(codigo)
    ofertas_stats = {"ofertas": 0, "novas": 0, "ignoradas": 0,
                     "por_grupo": []}
    try:
        from kw_auto import AutoConfig, Fila, enfileirar_ofertas_grupo
        cfg_ofertas = cfg or AutoConfig()
        if getattr(cfg_ofertas, "usar_ofertas_grupo", True) \
                and mensagens_ofertas:
            with Fila(db_path) as fila_ofertas:
                ofertas_stats = enfileirar_ofertas_grupo(
                    mensagens_ofertas, fila_ofertas, cfg_ofertas, log=log,
                    resolver=resolver_ofertas, agora=agora)
            for st in ofertas_stats["por_grupo"]:
                alvo = por_grupo.get(st["nome"])
                if alvo is not None:
                    alvo["ofertas"] = st["ofertas"]
                    alvo["ofertas_novas"] = st["novas"]
                    alvo["ofertas_ignoradas"] = st["ignoradas"]
                    alvo["ofertas_motivos"] = st["motivos"]
    except Exception as exc:
        # Oferta de grupo nao pode derrubar a captura de cupons.
        if log:
            log(f"Grupos: ofertas nao enfileiraram "
                f"({type(exc).__name__}: {exc}); cupons seguem.")
    with _database(db_path) as con:
        for group_id, (message_id, message_at) in novas_marcas.items():
            con.execute(
                "UPDATE coupon_groups SET last_message_id = ?,"
                " last_message_at = ?, last_capture_at = ?, last_error = NULL"
                " WHERE group_id = ?",
                (message_id, message_at or None, int(agora), group_id))
    registrar_status_captador(
        db_path, ultima_mensagem_em=ultima_mensagem_em,
        ultimo_cupom=ultimo_cupom, ultimo_cupom_em=ultimo_cupom_em,
        ultimo_erro=("Conexão interrompida durante a captura"
                     if partial else None))
    lista = list(por_grupo.values())
    codigos = sorted({c for stats in lista for c in stats["codigos"]})
    return {
        "ok": not partial,
        "parcial": partial,
        "erro": "Conexão interrompida durante a captura" if partial else None,
        "mensagens_lidas": sum(s["mensagens"] for s in lista),
        "capturados": sum(s["novos"] for s in lista),
        "conhecidos": sum(s["conhecidos"] for s in lista),
        "esgotados": sum(s["esgotados"] for s in lista),
        "codigos": codigos,
        "por_grupo": lista,
        "ultima_mensagem_em": ultima_mensagem_em,
        "ultimo_cupom": ultimo_cupom,
        "ofertas_lidas": ofertas_stats["ofertas"],
        "ofertas_novas": ofertas_stats["novas"],
        "ofertas_ignoradas": ofertas_stats["ignoradas"],
    }
