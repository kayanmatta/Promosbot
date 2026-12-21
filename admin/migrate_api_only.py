"""Migração explícita do catálogo privado v2. Nunca abre o banco de entregas."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile

from .catalog import ROOT, check, encode, suggestion_key
from tools.global_catalog import classify, PRIORITY, OUT
from shopee_curation import policy


def verify(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("integridade")


def counts(db):
    return tuple(db.execute(sql).fetchone()[0] for sql in (
        "SELECT count(*) FROM offers WHERE market='shopee' AND origin='CSV'",
        "SELECT count(*) FROM offers WHERE market='shopee' AND origin LIKE 'API%'",
        "SELECT count(*) FROM history WHERE market='shopee' AND json_extract(data,'$.origem')='CSV'",
        "SELECT count(*) FROM history WHERE market='shopee' AND json_extract(data,'$.origem') IN ('API','API+CSV')"))


def upgrade(db):
    if db.execute("PRAGMA user_version").fetchone()[0] != 2 or not db.in_transaction:
        raise ValueError("versao ou transacao")
    before = counts(db)
    # v2 carimbava todas as linhas CSV com mtime do par de arquivos, sem data de observação.
    db.execute("DELETE FROM history WHERE market='shopee' AND json_extract(data,'$.origem')='CSV'")
    db.execute("DELETE FROM offers WHERE market='shopee' AND origin='CSV'")
    db.execute("DELETE FROM sources WHERE name='CSV'")
    db.execute("DELETE FROM routes")
    db.execute("DELETE FROM hits WHERE id NOT IN (SELECT id FROM offers WHERE market='shopee')")
    db.execute("""CREATE TEMP TABLE unused AS SELECT id,canonical_id FROM listings WHERE source='shopee'
                  AND id NOT IN (SELECT listing FROM offers UNION SELECT listing FROM history)""")
    db.execute("DELETE FROM listings WHERE id IN (SELECT id FROM unused)")
    db.execute("""CREATE TEMP TABLE orphan AS SELECT canonical_id FROM unused
                  EXCEPT SELECT canonical_id FROM listings""")
    for table, field in (("match_keys","canonical_id"),("canonical_products","id")):
        db.execute(f"DELETE FROM {table} WHERE {field} IN (SELECT canonical_id FROM orphan)")
    # Reclassificar apenas a projeção. Histórico imutável e nenhuma promoção de estado.
    corrected = 0
    for key, raw in db.execute("SELECT id,data FROM offers WHERE market='shopee' AND origin='API'").fetchall():
        data = json.loads(raw)
        category, _ = classify({"title":data["nome"]},"unknown")
        if category == data["categoria"]:
            continue
        reason = policy("shopee",category,data["nome"])
        data.update(categoria=category,prioridade=PRIORITY.get(category,"fora"),qualificada=False,
                    publicavel=False,candidato=False,prioritario=False)
        if reason or category == OUT:
            data.update(decisao="rejeitados",publicacao="bloqueada",vetos=(data["vetos"]+" "+(reason or "fora_global")).strip())
        elif data["decisao"] != "rejeitados":
            data.update(decisao="revisao",publicacao="revisao")
        data["motivos"]="reclassificado "+data["vetos"]+" "+data["motivos"]
        db.execute("""UPDATE offers SET category=?,state=?,data=?,revision='reclassificado',suggestion=?
                      WHERE market='shopee' AND id=?""",(category,data["decisao"],encode(data),suggestion_key(data),key))
        corrected += 1
    db.execute("CREATE INDEX IF NOT EXISTS by_photo ON offers(market,seller,preco,photo) WHERE photo<>''")
    db.execute("PRAGMA user_version=3")
    if counts(db) != (0,before[1],0,before[3]):
        raise ValueError("contagens")
    verify(db)
    return before,corrected


def migrate(path, apply=False):
    if path.name!="discovery.sqlite" or not path.is_file() or path.is_symlink():
        raise ValueError("arquivo")
    check(path.parent)
    check(path)
    backup=path.with_name("restore-m221.sqlite")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0]!=2:
            raise ValueError("esperado catalogo v2")
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            dest=backup if apply else Path(tmp)/"ensaio.sqlite"
            with dest.open("xb"):
                pass
            dest.chmod(0o600)
            with closing(sqlite3.connect(path)) as reader, closing(sqlite3.connect(dest)) as out:
                reader.backup(out)
            with closing(sqlite3.connect(dest)) as restored:
                verify(restored)
                if counts(db)!=counts(restored):
                    raise ValueError("backup")
                if not apply:
                    restored.execute("PRAGMA foreign_keys=ON")
                    with restored:
                        restored.execute("BEGIN IMMEDIATE")
                        return upgrade(restored)
            result=upgrade(db)
            db.commit()
            return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    print("Aplicação" if args.apply else "Ensaio", migrate(ROOT/"discovery.sqlite", args.apply))
