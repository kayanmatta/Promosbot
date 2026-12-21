"""Projeção privada e limitada de rodadas locais concluídas."""
import csv
import io
import json
import math
import re
import stat
from collections import Counter
from datetime import datetime

RUN = re.compile(r"curadoria_(\d{8}_\d{6})")
LABELS = ("elegiveis", "monitorar", "rejeitados")
STATES = (*LABELS, "candidato", "revisao")


def check(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("atalho")
    return info


def read(path, cap):
    info = check(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > cap:
        raise ValueError("limite")
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    if len(raw) > cap:
        raise ValueError("limite")
    return raw.decode("utf-8-sig")


def text(v, size=180):
    if not isinstance(v, str) or re.search(r"(?i)://|www\.|@|bearer |secret|token=|password=|signature=|credential=", v):
        return ""
    return " ".join(v.split())[:size]


def numeric(v, maximum=100):
    if v is None or v == "" or isinstance(v, bool):
        return None
    n = float(v)
    return n if math.isfinite(n) and 0 <= n <= maximum else None


def project(r):
    if not re.fullmatch("[0-9]{1,20}", str(r.get("id"))) or r.get("marketplace") != "shopee":
        raise ValueError("anúncio")
    state = r.get("decisao")
    if state not in STATES:
        raise ValueError("estado")
    return {
        "id": str(r["id"]), "nome": text(r.get("nome")), "categoria": text(r.get("categoria"), 64),
        "marketplace": "Shopee", "decisao": state, "preco": numeric(r.get("preco"), 1e9),
        "desejabilidade": numeric(r.get("desejabilidade")), "confianca": numeric(r.get("confianca")),
        "confiabilidade": numeric(r.get("confiabilidade_anuncio")), "nota": numeric(r.get("nota"), 5),
        "vendas": numeric(r.get("vendas"), 1e12), "vendedor": text(r.get("vendedor"), 80),
        "origem": text(r.get("origem"), 30), "procedencia": text(r.get("procedencia"), 32),
        "condicao": text(r.get("condicao"), 32), "oportunidade": text(r.get("oportunidade"), 64),
        "motivos": text(r.get("motivos"), 512).split(), "vetos": text(r.get("vetos"), 512).split(),
        "evidencias": text(r.get("evidencias"), 512).split(),
    }


def latest(root):
    if not root.exists():
        return None
    check(root)
    runs = []
    for folder in root.iterdir():
        if RUN.fullmatch(folder.name) and stat.S_ISDIR(check(folder).st_mode):
            if (folder / "monitoramento.json").is_file():
                runs.append(folder)
    return max(runs, default=None)


class Reports:
    def __init__(self, root):
        self.root = root
        self.snapshot = None

    def load(self):
        folder = latest(self.root)
        if not folder:
            return None, []
        source = folder / "listas"
        if source.exists():
            check(source)
        else:
            source = folder
        extra = folder / "candidatos.jsonl"
        files = [folder / "resumo.json", *(source / (s + ".csv") for s in LABELS)]
        if extra.exists():
            files.append(extra)
        key = [(p, check(p).st_mtime_ns) for p in files]
        if self.snapshot and key == self.snapshot[0]:
            return self.snapshot[1:]
        summary = json.loads(read(files[0], 512 * 1024))
        counts = summary["decisoes"]
        if not isinstance(counts, dict) or not all(k in STATES and type(v) is int and v >= 0 for k, v in counts.items()):
            raise ValueError("contagens")
        rows = {}
        for state, path in zip(LABELS, files[1:]):
            data = csv.DictReader(io.StringIO(read(path, 16 << 20)), delimiter=";")
            if not {"nome", "id", "decisao", "marketplace"} <= set(data.fieldnames or ()):
                raise ValueError("cabeçalho")
            for row in data:
                item = project(row)
                if item["decisao"] != state or item["id"] in rows:
                    raise ValueError("inconsistência")
                rows[item["id"]] = item
                if len(rows) > 35000:
                    raise ValueError("limite")
        if extra in files:
            for line in read(extra, 24 << 20).splitlines():
                item = project(json.loads(line))
                if item["id"] in rows and rows[item["id"]]["decisao"] != item["decisao"]:
                    raise ValueError("conflito")
                rows.setdefault(item["id"], item)
                if len(rows) > 35000:
                    raise ValueError("limite")
        stamp = datetime.strptime(folder.name, "curadoria_%Y%m%d_%H%M%S")
        meta = dict(data=stamp.strftime("%d/%m/%Y às %H:%M"), total=sum(counts.values()),
                    estados=counts, amostra=source != folder or len(rows) < sum(counts.values()),
                    legado="procedencia" not in summary, disponiveis=len(rows),
                    categorias=sorted({v["categoria"] for v in rows.values() if v["categoria"]}))
        values = sorted(rows.values(), key=lambda r: (STATES.index(r["decisao"]),
                        -(r["desejabilidade"] or 0), r["id"]))
        self.snapshot = (key, meta, values)
        return meta, values

    def page(self, page, size, state, category, search):
        meta, rows = self.load()
        term = search.strip().casefold()
        filtered = [r for r in rows if (not category or r["categoria"] == category)
                    and (not term or term in r["nome"].casefold() or term == r["id"])]
        counts = Counter(r["decisao"] for r in filtered)
        selected = [r for r in filtered if not state or state == r["decisao"]]
        start = (page - 1) * size
        return dict(rodada=meta, contagens=counts, total=len(selected), itens=selected[start:start + size])
