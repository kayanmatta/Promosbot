"""Fumaca: pega nome indefinido antes de ir pro PC (24/12 _norm)."""
import ast, pathlib
def test_sem_nomes_indefinidos():
    for nome in ("kw_auto.py", "kw_ml_native.py"):
        src = pathlib.Path(nome).read_text()
        arvore = ast.parse(src)
        import builtins
        definidos = set(dir(builtins)) | {"__file__","__name__"}
        for no in ast.walk(arvore):
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                definidos.add(no.name)
            elif isinstance(no, ast.Import):
                for a in no.names: definidos.add((a.asname or a.name).split(".")[0])
            elif isinstance(no, ast.ImportFrom):
                for a in no.names: definidos.add(a.asname or a.name)
            elif isinstance(no, ast.arg):
                definidos.add(no.arg)
            elif isinstance(no, ast.ExceptHandler) and no.name:
                definidos.add(no.name)
            elif isinstance(no, ast.Name) and isinstance(no.ctx, ast.Store):
                definidos.add(no.id)
        usados = {no.id for no in ast.walk(arvore)
                  if isinstance(no, ast.Name) and isinstance(no.ctx, ast.Load)}
        faltando = usados - definidos
        assert not faltando, f"{nome}: nomes indefinidos {sorted(faltando)}"
