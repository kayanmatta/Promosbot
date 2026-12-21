"""Instalador local da distribuição KW PROMOS. Não lê .env, bancos ou sessões."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
MANIFEST = "MANIFESTO.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def paths():
    entries = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))["files"]
    for rel, expected in entries.items():
        path = Path(rel)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != rel:
            raise ValueError("Caminho inválido no manifesto")
        source = ROOT / path
        if not source.is_file() or source.is_symlink() or digest(source) != expected:
            raise ValueError("Arquivo da distribuição ausente ou alterado: " + rel)
        yield path


def safe_target(root, rel):
    target = root / rel
    if not target.resolve().is_relative_to(root):
        raise ValueError("Destino externo ao projeto")
    for component in (target, *target.parents):
        if component == root:
            break
        if component.is_symlink() or getattr(component, "is_junction", lambda: False)():
            raise ValueError("Destino com vínculo simbólico")
    return target


def install(project, *, apply=False, build=False):
    project = project.resolve()
    if not (project / "main.py").is_file() or not (project / "config.py").is_file():
        raise ValueError("Informe a pasta promos existente.")
    if project == ROOT:
        raise ValueError("Extraia o ZIP em pasta separada antes de atualizar.")
    files = list(paths())
    targets = [(rel, safe_target(project, rel)) for rel in files]
    changes = [(rel, target) for rel, target in targets
               if not target.is_file() or digest(target) != digest(ROOT / rel)]
    print(f"Distribuição verificada: {len(files)} arquivos; {len(changes)} atualizações.")
    if not apply:
        return 0
    # Validate the clean source archive, not the local production configuration.
    result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=ROOT)
    if result.returncode:
        return result.returncode
    backup = project.parent / "kw-backups" / ("consolidado-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(parents=True, exist_ok=False)
    applied = []
    try:
        for rel, target in changes:
            existed = target.is_file()
            if existed:
                saved = backup / rel
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
            applied.append((rel, target, existed))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, target)
    except BaseException:
        for rel, target, existed in reversed(applied):
            if existed:
                shutil.copy2(backup / rel, target)
            else:
                target.unlink(missing_ok=True)
        raise
    print("Atualização concluída. Backup:", backup)
    print("Configurações privadas, bancos, dependências e sessões não foram incluídos nem substituídos.")
    if build:
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            print("npm não encontrado; atualização de fontes aplicada, painel ainda precisa de build.")
            return 2
        result = subprocess.run([npm, "run", "build"], cwd=project / "admin" / "web")
        if result.returncode:
            print("Fontes instaladas; build do painel não concluído. Consulte INICIAR.md.")
            return result.returncode
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--build-panel", action="store_true")
    args = parser.parse_args()
    try:
        return install(args.project, apply=args.apply, build=args.build_panel)
    except (OSError, ValueError, KeyError) as exc:
        print("Atualização interrompida:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
