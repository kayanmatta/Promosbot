"""Modo campanha: ritmo proprio + avisos de cupom no grupo.

Adaptado de kwpromos/modo_campanha.py (sistema do Wallaci) na
integracao 2026-12-22, sobre a fonte confiavel atual: cupons ativos
da tabela (grupos monitorados/manual), nunca fonte publica.

Regras:
- Desligado por padrao. Vigente = ligada agora OU dentro das datas.
- Intervalo proprio com minimo travado de 3 min.
- Aviso no maximo 1 a cada X min (padrao 60), nunca repetir o
  mesmo aviso; envio incerto nao e reenviado sozinho.
- So anuncia cupom com regra conhecida (percentual ou valor) e
  escopo geral: anunciar cupom restrito como geral induz erro.
- "Esgotou" so com sinal forte (marcado esgotado na tabela);
  sumir por TTL/validade nao vira aviso de esgotado.
- Estado local em tabela campanha_estado no kw_auto.db.
"""
import json
import sqlite3
import time
from datetime import date, datetime
from pathlib import Path

INTERVALO_MINIMO_MIN = 3.0
AVISO_INTERVALO_MINIMO_MIN = 5.0


def _get(cfg, nome, padrao=None):
    if cfg is None:
        return padrao
    if isinstance(cfg, dict):
        return cfg.get(nome, padrao)
    return getattr(cfg, nome, padrao)


def _data(valor) -> date | None:
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return None


def campanha_vigente(cfg, hoje: date | None = None) -> bool:
    hoje = hoje or date.today()
    inicio, fim = _data(_get(cfg, "campanha_inicio")), _data(
        _get(cfg, "campanha_fim"))
    if inicio or fim:
        if inicio and hoje < inicio:
            return False
        if fim and hoje > fim:
            return False
        return True
    return bool(_get(cfg, "campanha_ativa"))


def intervalo_efetivo(cfg, hoje: date | None = None) -> float:
    """Minutos entre postagens: campanha vigente usa o proprio
    (minimo 3); fora dela, o intervalo normal (minimo 5 no admin)."""
    if campanha_vigente(cfg, hoje):
        return max(INTERVALO_MINIMO_MIN,
                   float(_get(cfg, "campanha_intervalo_minutos", 5) or 5))
    return float(_get(cfg, "intervalo_minutos", 15) or 15)


def dentro_da_janela(cfg, agora: datetime | None = None) -> bool:
    """Janela de horario: campanha com janela propria usa ela
    (aceita fracao, ex. 22.5 = 22h30, e virada de noite); senao a
    janela normal hora_inicio-hora_fim."""
    agora = agora or datetime.now()
    hora = agora.hour + agora.minute / 60.0
    if campanha_vigente(cfg, agora.date()):
        ini = _get(cfg, "campanha_hora_inicio")
        fim = _get(cfg, "campanha_hora_fim")
        if ini is not None and fim is not None:
            ini, fim = float(ini), float(fim)
            if ini <= fim:
                return ini <= hora < fim
            return hora >= ini or hora < fim
    ini = float(_get(cfg, "hora_inicio", 8) or 0)
    fim = float(_get(cfg, "hora_fim", 22) or 24)
    return ini <= hora < fim


def _reais(valor) -> str:
    texto = f"{float(valor):,.2f}"
    return "R$ " + texto.replace(",", "§").replace(".", ",").replace("§", ".")


def cupom_anunciavel(cupom) -> bool:
    """Regra conhecida + escopo geral. Sem isso, nao anuncia."""
    if not (getattr(cupom, "percentual", None)
            or getattr(cupom, "valor", None)):
        return False
    return (getattr(cupom, "escopo_tipo", "desconhecido") or "") == "geral"


def descrever_cupom(cupom) -> str:
    if getattr(cupom, "percentual", None):
        regra = f"{cupom.percentual:g}% OFF"
    else:
        regra = f"{_reais(cupom.valor)} OFF"
    partes = [f"*{cupom.codigo}* — {regra}"]
    if getattr(cupom, "compra_minima", None):
        partes.append(f"acima de {_reais(cupom.compra_minima)}")
    if getattr(cupom, "desconto_maximo", None):
        partes.append(f"ate {_reais(cupom.desconto_maximo)} de desconto")
    return " ".join(partes)


def _forte(cupom, cfg) -> bool:
    return bool(
        (getattr(cupom, "percentual", None) or 0)
        >= float(_get(cfg, "campanha_aviso_desconto_min", 20) or 20)
        or (getattr(cupom, "valor", None) or 0)
        >= float(_get(cfg, "campanha_aviso_valor_min", 30) or 30))


def estado_vazio() -> dict:
    return {"campanha": "", "inicio_anunciado": False,
            "conhecidos": [], "anunciados": [], "esgotados_avisados": [],
            "ultimo_aviso_em": 0.0, "incertos": []}


def planejar_aviso(cfg, cupons_ativos, cupons_esgotados, estado,
                   agora: float | None = None,
                   manual: bool = False) -> tuple[str | None, dict]:
    """(texto ou None, novo_estado). Nao envia nada.

    Ordem: inicio da campanha (lista os anunciaveis) -> codigo novo
    forte -> esgotou (sinal forte). Respeita o limite de frequencia
    salvo no manual. Estado so avanca quando o chamador confirma o
    envio (ok) -- ver registrar_envio.
    """
    agora = time.time() if agora is None else agora
    estado = {**estado_vazio(), **(estado or {})}
    nome = str(_get(cfg, "campanha_nome", "") or "").strip()
    if estado.get("campanha") != nome:
        estado = {**estado_vazio(), "campanha": nome}
    if not manual:
        if not campanha_vigente(cfg):
            return None, estado
        if not _get(cfg, "campanha_avisos", True):
            return None, estado
        intervalo = max(
            AVISO_INTERVALO_MINIMO_MIN,
            float(_get(cfg, "campanha_aviso_intervalo_minutos", 60) or 60))
        ultimo = float(estado.get("ultimo_aviso_em") or 0)
        if ultimo and agora - ultimo < intervalo * 60:
            return None, estado
    anunciaveis = [c for c in cupons_ativos or [] if cupom_anunciavel(c)]
    codigos = [c.codigo for c in anunciaveis]
    titulo = f"🎟️ *Campanha {nome}*" if nome else "🎟️ *Cupons ativos*"
    if not estado["inicio_anunciado"]:
        if not anunciaveis and not manual:
            # Sem cupom anunciavel, nao queima o aviso de inicio.
            estado["conhecidos"] = sorted(set(estado["conhecidos"]) | set(codigos))
            return None, estado
        linhas = [titulo, ""]
        if anunciaveis:
            linhas += [f"🎟️ {descrever_cupom(c)}" for c in anunciaveis[:10]]
            linhas += ["", "Use o cupom no carrinho (pode esgotar)."]
        else:
            linhas.append("Nenhum cupom geral ativo agora; aviso aqui "
                          "quando aparecer um forte.")
        novo = {**estado, "inicio_anunciado": True,
                "conhecidos": sorted(set(codigos)),
                "anunciados": sorted(set(codigos))}
        return "\n".join(linhas), novo
    novos = [c for c in anunciaveis
             if c.codigo not in estado["conhecidos"] and _forte(c, cfg)]
    if novos:
        cupom = novos[0]
        texto = (f"{titulo}\n\n🎟️ Cupom novo: {descrever_cupom(cupom)}\n\n"
                 "Use o cupom no carrinho (pode esgotar).")
        novo = {**estado,
                "conhecidos": sorted(set(estado["conhecidos"]) | set(codigos)),
                "anunciados": sorted(set(estado["anunciados"]) | {cupom.codigo})}
        return texto, novo
    for cupom in cupons_esgotados or []:
        if cupom.codigo in estado["anunciados"] and \
                cupom.codigo not in estado["esgotados_avisados"]:
            texto = (f"{titulo}\n\n⚠️ O cupom *{cupom.codigo}* esgotou. "
                     "Quando aparecer outro forte, aviso aqui.")
            novo = {**estado,
                    "conhecidos": sorted(set(estado["conhecidos"]) | set(codigos)),
                    "esgotados_avisados": sorted(
                        set(estado["esgotados_avisados"]) | {cupom.codigo})}
            return texto, novo
    estado["conhecidos"] = sorted(set(estado["conhecidos"]) | set(codigos))
    if manual:
        linhas = [titulo, ""]
        if anunciaveis:
            linhas += [f"🎟️ {descrever_cupom(c)}" for c in anunciaveis[:10]]
            linhas += ["", "Use o cupom no carrinho (pode esgotar)."]
        else:
            linhas.append("Nenhum cupom geral ativo agora.")
        novo = {**estado, "anunciados": sorted(
            set(estado["anunciados"]) | set(codigos))}
        return "\n".join(linhas), novo
    return None, estado


def registrar_envio(estado, agora: float | None = None) -> dict:
    return {**estado, "ultimo_aviso_em": time.time() if agora is None else agora}


class EstadoCampanha:
    """Estado persistido em tabela propria no kw_auto.db."""

    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self._con = sqlite3.connect(self.db_path)
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS campanha_estado "
            "(id INTEGER PRIMARY KEY CHECK (id = 1), dados TEXT NOT NULL)")
        self._con.commit()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._con.close()

    def ler(self) -> dict:
        linha = self._con.execute(
            "SELECT dados FROM campanha_estado WHERE id = 1").fetchone()
        if not linha:
            return estado_vazio()
        try:
            return {**estado_vazio(), **json.loads(linha[0])}
        except ValueError:
            return estado_vazio()

    def gravar(self, estado: dict) -> None:
        self._con.execute(
            "INSERT INTO campanha_estado (id, dados) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET dados = excluded.dados",
            (json.dumps(estado, ensure_ascii=False),))
        self._con.commit()
