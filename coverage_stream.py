"""Leitura limitada do diagnóstico offline, independente do transporte HTTP."""
import gzip
import io
import os
import re
import stat
import time
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field
from pathlib import Path

MB = 1 << 20
INDEX_BYTES = 640  # estimativa conservadora por par (arquivo, anúncio), não é RSS


class Limit(ValueError):
    def __init__(self, code, observed, maximum, unit):
        super().__init__(code)
        self.detail = dict(código=code, observado=observed, limite=maximum, unidade=unit)


@dataclass(frozen=True)
class LocalLimits:
    mib: int = 256
    expanded_mib: int = 384
    rows: int = 250000
    seconds: int = 600
    index_mib: int = 192

    def __post_init__(self):
        for name, maximum in (("mib", 512), ("expanded_mib", 768), ("rows", 500000),
                              ("seconds", 1800), ("index_mib", 384)):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"--coverage-{name.replace('_', '-')} deve estar entre 1 e {maximum}")


@dataclass
class Budget:
    raw: int = 512 * MB
    expanded: int = 768 * MB
    rows: int = 500000
    deadline: float = field(default_factory=lambda: time.monotonic() + 1200)
    index: int = 192 * MB

    @classmethod
    def for_run(cls, limits):
        return cls(2 * limits.mib * MB, 2 * limits.expanded_mib * MB, 2 * limits.rows,
                   time.monotonic() + 2 * limits.seconds, limits.index_mib * MB)


def safe_name(path, alias):
    # Descartar prefixos, sufixos de exportação, IDs e qualquer termo desconhecido.
    name = Path(path).name.lower()
    allowed = "shopee brasil oficial br casa tecnologia ofertas moda beleza pets games audio geral ferramentas"
    words = [w for w in re.findall(r"[a-z]+", name) if w in allowed.split()][:5]
    return " ".join("BR" if w == "br" else w.title() for w in words) or alias


def checked_path(name):
    name = os.fspath(name)
    if (name.startswith(("//", "\\\\")) or ":" in os.path.splitdrive(name)[1]
            or not name.lower().endswith((".csv", ".csv.gz"))):
        raise ValueError
    path = Path(name).absolute()
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError
    if not stat.S_ISREG(info.st_mode):
        raise ValueError
    return path, info.st_size


class Scan:
    def __init__(self, limits, budget):
        self.limits = limits
        self.budget = budget
        self.start = time.monotonic()
        self.size = None
        self.raw = self.expanded = self.total = 0
        self.available = budget.expanded

    def check(self):
        now = time.monotonic()
        if now >= self.budget.deadline:
            raise Limit("tempo_global", round(now-self.start, 3),
                        max(0, round(self.budget.deadline-self.start, 3)), "s disponíveis")
        if now - self.start >= self.limits.seconds:
            raise Limit("tempo_arquivo", round(now-self.start, 3), self.limits.seconds, "s")

    def record(self):
        self.check()
        if self.total >= self.limits.rows:
            raise Limit("registros_arquivo", self.total+1, self.limits.rows, "registros")
        if self.budget.rows <= 0:
            raise Limit("registros_global", 1, 0, "registros restantes")
        self.total += 1
        self.budget.rows -= 1

    def reserve(self):
        if self.budget.index < INDEX_BYTES:
            raise Limit("memoria_indice", INDEX_BYTES, self.budget.index, "bytes disponíveis")
        self.budget.index -= INDEX_BYTES

    @contextmanager
    def text(self, name):
        self.check()
        path, self.size = checked_path(name)
        if self.size > self.limits.mib * MB:
            raise Limit("tamanho_arquivo", self.size, self.limits.mib * MB, "bytes")
        if self.size > self.budget.raw:
            raise Limit("tamanho_global", self.size, self.budget.raw, "bytes disponíveis")
        with ExitStack() as stack:
            raw = stack.enter_context(path.open("rb", buffering=0))
            source = stack.enter_context(io.BufferedReader(Reader(raw, self, False)))
            compressed = source.peek(2)[:2] == b"\x1f\x8b"
            if compressed:
                source = stack.enter_context(gzip.GzipFile(fileobj=source))
            elif path.suffix.lower() == ".gz":
                raise gzip.BadGzipFile()
            content = stack.enter_context(io.BufferedReader(Reader(source, self, True, compressed)))
            yield stack.enter_context(io.TextIOWrapper(content, encoding="utf-8-sig", newline=""))
            if self.raw != self.size:
                raise OSError

    def lines(self, stream):
        while True:
            self.check()
            line = stream.readline(262145)
            if not line:
                return
            if len(line) > 262144:
                raise Limit("tamanho_linha", len(line), 262144, "caracteres")
            commas = line.count(",")
            if commas > 4096:
                raise Limit("virgulas_linha", commas, 4096, "vírgulas")
            yield line


class Reader(io.RawIOBase):
    """Conta bytes físicos e expandidos. Cada leitura é limitada, inclusive no gzip."""
    def __init__(self, source, scan, expanded, compressed=False):
        self.source = source
        self.scan = scan
        self.expanded = expanded
        self.compressed = compressed

    def readable(self):
        return True

    def readinto(self, buf):
        s = self.scan
        s.check()
        if self.expanded:
            caps = [(s.limits.expanded_mib * MB, "expansao_arquivo"), (s.available, "expansao_global")]
            if self.compressed:
                caps.append((max(MB, 100 * s.size), "razao_gzip"))
            cap, code = min(caps)
            remaining = cap - s.expanded
        else:
            remaining = s.size - s.raw
        part = self.source.read(min(len(buf), remaining + 1, 65536))
        n = len(part)
        if self.expanded:
            s.expanded += n
            s.budget.expanded = max(0, s.budget.expanded - n)
            if n > remaining:
                raise Limit(code, s.expanded, cap, "bytes expandidos")
        else:
            s.raw += n
            s.budget.raw -= n
            if n > remaining:
                raise OSError
        buf[:n] = part
        return n
