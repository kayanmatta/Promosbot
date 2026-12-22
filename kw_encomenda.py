"""Busca sob encomenda: resultados persistidos + motivos do filtro.

Quem busca e o subprocesso do motor (kw_auto encomenda); quem exibe
e o admin, por polling. Por isso os resultados vivem em tabela no
kw_auto.db, nao em arquivo JSON solto. Historico = ultimas buscas
na mesma tabela (termo + quando), resultados da busca mais recente
sao os exibidos.

Regras: encomenda NAO corta pelo filtro de entrega nem pela
curadoria -- quem pediu ve os resultados, fora do filtro marcado
com o motivo. Preco final com cupom so quando a regra e conhecida
e o escopo casa; senao ordena pelo preco e rotula como preco.
Nunca link sem etiqueta: mensagem so sai depois do preparar().
"""
import json
import math
import sqlite3
from datetime import date, timedelta
import time
from dataclasses import asdict
from pathlib import Path


def motivos_fora_do_filtro(oferta, cfg) -> list[str]:
    motivos = []
    desconto_min = float(getattr(cfg, "desconto_min", 20) or 0)
    if oferta.desconto < desconto_min:
        motivos.append(f"desconto {oferta.desconto:.0f}% abaixo de "
                       f"{desconto_min:g}%")
    nota_min = float(getattr(cfg, "nota_min", 4.3) or 0)
    if oferta.nota is None:
        motivos.append("sem nota comprovada")
    elif oferta.nota < nota_min:
        motivos.append(f"nota {oferta.nota:g} abaixo de {nota_min:g}")
    vendidos_min = int(getattr(cfg, "vendidos_min", 20) or 0)
    if oferta.vendidos is None:
        motivos.append("sem vendidos comprovados")
    elif oferta.vendidos < vendidos_min:
        motivos.append(f"{oferta.vendidos} vendidos, minimo {vendidos_min}")
    return motivos


def gatilho_vendas(oferta, preco_max=None, *, vendidos_min=500,
                   desconto_min=20.0, nota_min=4.3, hoje=None):
    """Modo carrossel (Wallaci 22/12): muitos vendidos + desconto
    alto + entrega Full. Devolve (score, motivos); score None quando
    fora. Full = selo FULL lido do cartao/pagina OU prazo provado
    ate amanha (pronta entrega); sem evidencia, fora. Nunca inventa
    vendidos/nota/prazo."""
    hoje = hoje or date.today()
    motivos = []
    if preco_max and oferta.preco > preco_max:
        motivos.append(f"preco acima de R$ {preco_max:g}")
    if oferta.desconto < desconto_min:
        motivos.append(f"desconto {oferta.desconto:.0f}% abaixo de {desconto_min:g}%")
    if oferta.nota is None:
        motivos.append("sem nota comprovada")
    elif oferta.nota < nota_min:
        motivos.append(f"nota {oferta.nota:g} abaixo de {nota_min:g}")
    if oferta.vendidos is None:
        motivos.append("sem vendidos comprovados")
    elif oferta.vendidos < vendidos_min:
        motivos.append(f"{oferta.vendidos} vendidos, gatilho pede {vendidos_min}+")
    full = bool(getattr(oferta, "entrega_full", False))
    if not full and getattr(oferta, "entrega_ate", None):
        try:
            full = date.fromisoformat(str(oferta.entrega_ate)[:10]) <= hoje + timedelta(days=1)
        except ValueError:
            full = False
    if not full:
        motivos.append("sem entrega Full/prazo ate amanha comprovado")
    if motivos:
        return None, motivos
    score = (math.log10(oferta.vendidos + 1) * 20 + oferta.desconto
             + (oferta.nota or 0) * 5)
    return round(score, 1), []

def preco_final_estimado(oferta, cupons_ativos) -> tuple[float, str | None]:
    """(preco para ordenar, codigo) so com cupom de regra conhecida
    e escopo compativel; o preco final provado e no preparar()."""
    try:
        import kw_cupons
        compativeis = [
            c for c in kw_cupons.cupons_compativeis(
                cupons_ativos or [], oferta.preco, loja=oferta.loja,
                titulo=oferta.titulo, categoria=oferta.categoria,
                url=oferta.url)
            if c.escopo_conhecido and c.desconto_para(oferta.preco) > 0]
    except Exception:
        compativeis = []
    if not compativeis:
        return oferta.preco, None
    melhor = max(compativeis, key=lambda c: c.desconto_para(oferta.preco))
    return round(oferta.preco - melhor.desconto_para(oferta.preco), 2), \
        melhor.codigo


class Encomendas:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self._con = sqlite3.connect(self.db_path)
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS encomendas ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, termo TEXT NOT NULL,"
            " relaxar INTEGER NOT NULL DEFAULT 1, criada_em REAL NOT NULL)")
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS encomenda_resultados ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " encomenda_id INTEGER NOT NULL, dados TEXT NOT NULL,"
            " motivos TEXT NOT NULL DEFAULT '[]',"
            " preco_final REAL, cupom TEXT, mensagem TEXT,"
            " oferta_id INTEGER)")
        self._con.commit()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._con.close()

    def registrar_busca(self, termo, relaxar, resultados) -> int:
        """resultados: [(oferta, motivos, preco_final, cupom)] ja
        ordenados por preco final."""
        cur = self._con.execute(
            "INSERT INTO encomendas (termo, relaxar, criada_em) "
            "VALUES (?, ?, ?)", (termo, 1 if relaxar else 0, time.time()))
        encomenda_id = cur.lastrowid
        for oferta, motivos, preco_final, cupom in resultados:
            self._con.execute(
                "INSERT INTO encomenda_resultados "
                "(encomenda_id, dados, motivos, preco_final, cupom) "
                "VALUES (?, ?, ?, ?, ?)",
                (encomenda_id, json.dumps(asdict(oferta), ensure_ascii=False),
                 json.dumps(motivos, ensure_ascii=False), preco_final, cupom))
        # Historico curto: mantem as 20 buscas mais recentes.
        self._con.execute(
            "DELETE FROM encomenda_resultados WHERE encomenda_id IN "
            "(SELECT id FROM encomendas ORDER BY id DESC LIMIT -1 OFFSET 20)")
        self._con.execute(
            "DELETE FROM encomendas WHERE id IN "
            "(SELECT id FROM encomendas ORDER BY id DESC LIMIT -1 OFFSET 20)")
        self._con.commit()
        return encomenda_id

    def limpar(self) -> dict:
        """Apaga resultados e historico de encomendas.

        So as tabelas de encomenda: fila de ofertas e ofertas ja
        enfileiradas/postadas nao sao tocadas.
        """
        resultados = self._con.execute(
            "DELETE FROM encomenda_resultados").rowcount
        buscas = self._con.execute("DELETE FROM encomendas").rowcount
        self._con.commit()
        return {"buscas": buscas, "resultados": resultados}

    def ultima(self) -> dict | None:
        linha = self._con.execute(
            "SELECT id, termo, relaxar, criada_em FROM encomendas "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if not linha:
            return None
        resultados = []
        for rid, dados, motivos, preco_final, cupom, mensagem, oferta_id in \
                self._con.execute(
                    "SELECT id, dados, motivos, preco_final, cupom, "
                    "mensagem, oferta_id FROM encomenda_resultados "
                    "WHERE encomenda_id = ? ORDER BY preco_final, id",
                    (linha[0],)):
            resultados.append({
                "id": rid, "oferta": json.loads(dados),
                "motivos": json.loads(motivos),
                "preco_final": preco_final, "cupom": cupom,
                "mensagem": mensagem or "", "oferta_id": oferta_id})
        return {"id": linha[0], "termo": linha[1],
                "relaxar": bool(linha[2]), "criada_em": linha[3],
                "resultados": resultados}

    def resultado(self, resultado_id: int) -> dict | None:
        linha = self._con.execute(
            "SELECT id, dados, motivos, preco_final, cupom, mensagem, "
            "oferta_id FROM encomenda_resultados WHERE id = ?",
            (int(resultado_id),)).fetchone()
        if not linha:
            return None
        return {"id": linha[0], "oferta": json.loads(linha[1]),
                "motivos": json.loads(linha[2]), "preco_final": linha[3],
                "cupom": linha[4], "mensagem": linha[5] or "",
                "oferta_id": linha[6]}

    def gravar_mensagem(self, resultado_id, mensagem, oferta_id) -> None:
        self._con.execute(
            "UPDATE encomenda_resultados SET mensagem = ?, oferta_id = ? "
            "WHERE id = ?", (mensagem, oferta_id, int(resultado_id)))
        self._con.commit()
