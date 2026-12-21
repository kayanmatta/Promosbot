"""Limpar fila: apaga o que a busca achou, mantem o resto."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kw_auto import Fila, Oferta

AGORA = 1_800_000_000.0


def oferta(n, **kw):
    base = dict(
        titulo=f"Produto Teste Numero {n} Marca Boa",
        url=f"https://www.mercadolivre.com.br/produto-{n}/p/MLB10000000{n}",
        preco=100.0 + n, preco_antigo=200.0, nota=4.8, vendidos=1000)
    base.update(kw)
    return Oferta(**base)


class LimparFilaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self.fila = Fila(self.db)
        self.logs = []

    def tearDown(self):
        self.fila.fechar()
        self.tmp.cleanup()

    def _por_status(self, n, status, erro=None):
        o = oferta(n)
        self.assertTrue(self.fila.adicionar(o, agora=AGORA))
        o.status = status
        o.ultimo_erro = erro
        if status in ("postada", "incerta"):
            o.postada_em = AGORA
            self.fila.registrar_postagem(o, status, AGORA)
        self.fila.atualizar(o)
        return o

    def test_limpa_pendentes_expiradas_e_recusadas_automaticas(self):
        self._por_status(1, "pendente")
        self._por_status(2, "pendente")
        self._por_status(3, "expirada")
        self._por_status(4, "recusada", "teto_categoria_excedente")
        removidas = self.fila.limpar_fila(log=self.logs.append)
        self.assertEqual(removidas["pendente"], 2)
        self.assertEqual(removidas["expirada"], 1)
        self.assertEqual(removidas["recusada"], 1)
        self.assertEqual(removidas["total"], 4)
        self.assertEqual(self.fila.contagens(), {})
        self.assertTrue(any("Fila limpa: 2 pendente(s)" in linha
                            for linha in self.logs))

    def test_mantem_postadas_incertas_historico_e_curadoria(self):
        postada = self._por_status(1, "postada")
        self._por_status(2, "incerta")
        self._por_status(3, "recusada", "recusada_na_curadoria")
        self._por_status(4, "pendente")
        # Cupom na mesma base nao pode sumir.
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE IF NOT EXISTS cupons (codigo TEXT)")
        con.execute("INSERT INTO cupons VALUES ('TESTE10')")
        con.commit()
        con.close()
        removidas = self.fila.limpar_fila(log=self.logs.append)
        self.assertEqual(removidas["total"], 1)
        self.assertEqual(removidas["recusada_curadoria_mantida"], 1)
        self.assertEqual(self.fila.contagens(),
                         {"postada": 1, "incerta": 1, "recusada": 1})
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM cupons").fetchone()[0], 1)
        self.assertEqual(con.execute(
            "SELECT COUNT(*) FROM postagens").fetchone()[0], 2)
        con.close()
        # Anti-repetido continua valendo apos limpar.
        de_novo = oferta(1, titulo=postada.titulo)
        self.assertFalse(self.fila.adicionar(
            de_novo, agora=AGORA + 3600, log=self.logs.append))

    def test_fila_vazia_nao_quebra(self):
        removidas = self.fila.limpar_fila(log=self.logs.append)
        self.assertEqual(removidas["total"], 0)


if __name__ == "__main__":
    unittest.main()
