"""Integracao 2026-12-22: Pix, kit, entrega, formato aprovado,
imagem quadrada, encomenda, campanha, janela fora da tela e
admin invisivel. Sem rede, sem postar nada."""
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import sys
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kw_campanha
import kw_encomenda
import kw_entrega
import kw_ml_native
from kw_auto import (AutoConfig, Fila, Oferta, _enfileirar_lote,
                     _segura_por_entrega, enfileirar_encomenda,
                     montar_mensagem, quantidade_kit, titulo_curto)
from collections import Counter


def oferta(**kw):
    base = dict(titulo="Fone Bluetooth JBL Tune", url="https://x/p/MLB1",
                preco=100.0, preco_antigo=200.0,
                link_afiliado="https://meli.la/abc123")
    base.update(kw)
    return Oferta(**base)


class FormatoAprovadoTests(unittest.TestCase):
    def test_cerave_exato_sem_disclosure_sem_loja(self):
        o = oferta(
            titulo="Loção Hidratante Corporal 3 Ceramidas Hidratação "
                   "120h CeraVe 473ml",
            preco=92.99, preco_antigo=143.90,
            parcelamento="em até 5x de R$ 18,60 sem juros",
            chamada_grupo="CORRE QUE ACABA")
        texto = montar_mensagem(
            o, disclosure="Links de afiliado: você não paga nada a mais")
        self.assertEqual(texto, (
            "🚨 Loção Hidratante Corporal 3 Ceramidas Hidratação "
            "120h CeraVe 473ml\n\n"
            "❌ ~de R$ 143,90~ | 🔥 *por R$ 92,99* 🔥\n"
            "💳 5x de R$ 18,60 sem juros\n\n"
            "🔗 https://meli.la/abc123"))
        self.assertNotIn("🛒", texto)
        self.assertNotIn("CORRE", texto)

    def test_amazon_titulo_longo_pix_link_curto(self):
        o = oferta(
            titulo="MODUS Garrafa Térmica 1700ml Duplamente Isolada a "
                   "Vácuo com Canudo e Base Emborrachada Antiderrapante",
            preco=86.31, preco_antigo=109.0, preco_pix=True, loja="amazon",
            link_afiliado="https://www.amazon.com.br/Garrafa/dp/"
                          "B0FMRD7ZFF?tag=wzpromos-20&extra=1")
        texto = montar_mensagem(o)
        titulo = texto.splitlines()[0]
        self.assertLessEqual(len(titulo) - 2, 90)
        self.assertTrue(titulo.endswith("Emborrachada"))
        self.assertIn("*por R$ 86,31 no Pix*", texto)
        self.assertIn("🔗 https://www.amazon.com.br/dp/B0FMRD7ZFF"
                      "?tag=wzpromos-20", texto)
        self.assertNotIn("extra", texto)

    def test_cupom_final_baixa_preco_e_some_parcelamento(self):
        o = oferta(cupom="BOM25", cupom_preco_final=75.0,
                   parcelamento="3x de R$ 33,33 sem juros")
        texto = montar_mensagem(o)
        self.assertIn("*por R$ 75,00 com cupom*", texto)
        self.assertIn("🎟️ Use o cupom *BOM25* no carrinho (pode esgotar)",
                      texto)
        self.assertNotIn("💳", texto)

    def test_ativacao_so_com_link_direto(self):
        sem_link = oferta(cupom_ativacao="30% OFF em LIQUIDA",
                          cupom_ativacao_url="https://www.mercadolivre"
                                             ".com.br/cupons")
        self.assertNotIn("LIQUIDA", montar_mensagem(sem_link))
        com_link = oferta(
            cupom_ativacao="30% OFF em LIQUIDA",
            cupom_ativacao_url="https://www.mercadolivre.com.br"
                               "/cupons/liquida-123")
        texto = montar_mensagem(com_link)
        self.assertIn("🎟️ Cupom *30% OFF em LIQUIDA*:", texto)
        self.assertIn("*por R$ 100,00*", texto)  # preco nao baixa

    def test_titulo_curto_palavra_inteira(self):
        self.assertEqual(titulo_curto("a " * 60).endswith("a"), True)
        self.assertLessEqual(len(titulo_curto("palavra " * 30)), 90)


class PixKitTests(unittest.TestCase):
    def test_pix_so_com_evidencia(self):
        self.assertTrue(kw_ml_native.parse_pix(
            {"card_text": "R$ 92,99 no Pix"}, Decimal("92.99")))
        self.assertFalse(kw_ml_native.parse_pix(
            {"card_text": "R$ 92,99 em até 5x sem juros. Aceita Pix"},
            Decimal("92.99")))
        self.assertTrue(kw_ml_native.parse_pix(
            {"price_values": [{"fraction": "92", "cents": "99",
                               "pix": True}]}, Decimal("92.99")))
        self.assertFalse(kw_ml_native.parse_pix(
            {"price_values": [{"fraction": "80", "cents": "00",
                               "pix": True}]}, Decimal("92.99")))

    def test_kit_quantidade_segura(self):
        self.assertEqual(quantidade_kit("Kit 6 Pares de Meia"), 6)
        self.assertEqual(quantidade_kit("Pack com 12 unidades"), 12)
        self.assertIsNone(quantidade_kit("Garrafa 500ml"))
        self.assertIsNone(quantidade_kit("Tênis 39-43"))
        self.assertIsNone(quantidade_kit("Air Fryer 6L 220v"))
        self.assertIsNone(quantidade_kit("Kit 500ml Shampoo"))

    def test_preco_por_unidade_com_cupom(self):
        o = oferta(titulo="Kit 6 Pares de Meia Lupo", preco=60.0,
                   preco_antigo=120.0, cupom="X10", cupom_preco_final=54.0)
        self.assertIn("(R$ 9,00 / unid)", montar_mensagem(o))


class EntregaTests(unittest.TestCase):
    def test_parse_e_selo(self):
        info = kw_entrega.parse_entrega("Chega antes do Natal",
                                        hoje=date(2026, 12, 22))
        self.assertTrue(info["antes_natal"])
        self.assertIsNone(kw_entrega.parse_entrega(
            "Frete grátis", hoje=date(2026, 12, 22))["ate"])
        o = oferta(chega_antes_natal=True, entrega_ate="2026-12-24")
        if date.today() <= date(date.today().year, 12, 24):
            self.assertIn("🎄 Chega antes do Natal (confira seu CEP)",
                          montar_mensagem(o))

    def test_filtro_corta_busca_e_segura_fila(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AutoConfig(db_path=Path(tmp) / "kw.db",
                             so_entrega_antes_limite=True,
                             entrega_limite="2026-12-24")
            sem = oferta(titulo="Fone JBL Tune 510BT Bluetooth")
            com = oferta(titulo="Fone JBL Tune 520BT Bluetooth",
                         url="https://x/p/MLB2",
                         entrega_ate="2026-12-23", chega_antes_natal=True)
            contagens = Counter()
            with Fila(cfg.db_path) as fila:
                _enfileirar_lote([sem, com], cfg, fila, contagens, [])
                self.assertEqual(
                    contagens["recusada_entrega_sem_evidencia"], 1)
                self.assertTrue(_segura_por_entrega(sem, cfg, lambda *_: None))
                self.assertFalse(_segura_por_entrega(com, cfg, lambda *_: None))
            cfg.so_entrega_antes_limite = False
            self.assertFalse(_segura_por_entrega(sem, cfg, lambda *_: None))


class ImagemTests(unittest.TestCase):
    def test_fina_e_quadrada_viram_1080(self):
        from PIL import Image
        from kw_imagem import quadrada_bytes
        for tamanho in ((300, 900), (800, 800), (1200, 400)):
            buf = io.BytesIO()
            Image.new("RGB", tamanho, (200, 30, 30)).save(buf, "JPEG")
            saida = quadrada_bytes(buf.getvalue())
            self.assertEqual(Image.open(io.BytesIO(saida)).size, (1080, 1080))
        self.assertIsNone(quadrada_bytes(b"nao e imagem"))

    def test_foto_real_cena_quadrada_cheia_e_escolha_galeria(self):
        # Decisao 22/12: foto real de cenario da galeria, quadrada
        # cheia; fundo branco/infografico nao entra como cena.
        from PIL import Image, ImageDraw
        from kw_imagem import eh_foto_cena, escolher_foto_real, quadrada_bytes
        def jpeg(img):
            buf = io.BytesIO(); img.save(buf, "JPEG"); return buf.getvalue()
        branca = Image.new("RGB", (800, 800), (255, 255, 255))
        ImageDraw.Draw(branca).rectangle((300, 200, 500, 600), fill=(20, 20, 20))
        cena = Image.new("RGB", (1000, 700), (120, 80, 50))
        ImageDraw.Draw(cena).rectangle((350, 150, 650, 550), fill=(30, 30, 90))
        self.assertFalse(eh_foto_cena(jpeg(branca)))
        self.assertTrue(eh_foto_cena(jpeg(cena)))
        fotos = {"branca": jpeg(branca), "cena": jpeg(cena)}
        self.assertEqual(
            escolher_foto_real(["branca", "cena"], fotos.get), "cena")
        self.assertIsNone(escolher_foto_real(["branca"], fotos.get))
        saida = Image.open(io.BytesIO(quadrada_bytes(jpeg(cena))))
        self.assertEqual(saida.size, (1080, 1080))
        canto = saida.getpixel((2, 2))  # sem borda branca
        self.assertLess(canto[0], 200)


class EncomendaTests(unittest.TestCase):
    def test_motivos_e_enfileirar_prioridade(self):
        cfg = AutoConfig()
        fora = oferta(desconto_override=None) if False else oferta(
            preco=90.0, preco_antigo=100.0, nota=4.0, vendidos=5)
        motivos = kw_encomenda.motivos_fora_do_filtro(fora, cfg)
        self.assertEqual(len(motivos), 3)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AutoConfig(db_path=Path(tmp) / "kw.db")
            pedida = oferta(titulo="Blender Philco 900W",
                            fonte_encomenda="blender")
            with kw_encomenda.Encomendas(cfg.db_path) as loja:
                loja.registrar_busca("blender", True,
                                     [(pedida, motivos, 90.0, None)])
                resultado_id = loja.ultima()["resultados"][0]["id"]
            resultado = enfileirar_encomenda(cfg, resultado_id,
                                             log=lambda *_: None)
            self.assertTrue(resultado["ok"])
            with Fila(cfg.db_path) as fila:
                pendentes = fila.pendentes(10)
            self.assertEqual(pendentes[0].fonte_encomenda, "blender")


    def test_limpar_apaga_encomendas_sem_tocar_fila(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "kw.db"
            pedida = oferta(titulo="Blender Philco 900W",
                            fonte_encomenda="blender")
            with kw_encomenda.Encomendas(db) as loja:
                loja.registrar_busca("blender", True,
                                     [(pedida, [], 90.0, None)])
                resultado_id = loja.ultima()["resultados"][0]["id"]
            cfg = AutoConfig(db_path=db)
            self.assertTrue(enfileirar_encomenda(
                cfg, resultado_id, log=lambda *_: None)["ok"])
            with kw_encomenda.Encomendas(db) as loja:
                apagado = loja.limpar()
                self.assertEqual(apagado, {"buscas": 1, "resultados": 1})
                self.assertIsNone(loja.ultima())
            with Fila(db) as fila:
                self.assertEqual(len(fila.pendentes(10)), 1)


class CampanhaTests(unittest.TestCase):
    def _cupom(self, codigo="FORTE25", **kw):
        base = dict(codigo=codigo, percentual=25.0, valor=None,
                    compra_minima=89.0, desconto_maximo=40.0,
                    escopo_tipo="geral")
        base.update(kw)
        return SimpleNamespace(**base)

    def test_desligada_nao_avisa_e_intervalo_minimo(self):
        cfg = AutoConfig()
        texto, _ = kw_campanha.planejar_aviso(cfg, [self._cupom()], [],
                                              kw_campanha.estado_vazio())
        self.assertIsNone(texto)
        cfg = AutoConfig(campanha_ativa=True, campanha_nome="Natal",
                         campanha_intervalo_minutos=1)
        self.assertEqual(kw_campanha.intervalo_efetivo(cfg), 3.0)
        self.assertTrue(kw_campanha.campanha_vigente(cfg))

    def test_inicio_novo_forte_esgotado_e_limite(self):
        cfg = AutoConfig(campanha_ativa=True, campanha_nome="Natal")
        estado = kw_campanha.estado_vazio()
        texto, estado = kw_campanha.planejar_aviso(
            cfg, [self._cupom()], [], estado, agora=1000.0)
        self.assertIn("FORTE25", texto)
        estado = kw_campanha.registrar_envio(estado, agora=1000.0)
        # Limite de 1 por hora.
        texto2, _ = kw_campanha.planejar_aviso(
            cfg, [self._cupom("NOVO30", percentual=30.0)], [], estado,
            agora=1000.0 + 600)
        self.assertIsNone(texto2)
        texto3, estado = kw_campanha.planejar_aviso(
            cfg, [self._cupom(), self._cupom("NOVO30", percentual=30.0)],
            [], estado, agora=1000.0 + 3601)
        self.assertIn("Cupom novo", texto3)
        estado = kw_campanha.registrar_envio(estado, agora=1000.0 + 3601)
        texto4, _ = kw_campanha.planejar_aviso(
            cfg, [], [SimpleNamespace(codigo="FORTE25")], estado,
            agora=1000.0 + 7202)
        self.assertIn("esgotou", texto4)

    def test_escopo_restrito_nao_anuncia(self):
        cfg = AutoConfig(campanha_ativa=True)
        texto, _ = kw_campanha.planejar_aviso(
            cfg, [self._cupom(escopo_tipo="categoria")], [],
            kw_campanha.estado_vazio(), agora=1000.0)
        self.assertIsNone(texto)

    def test_janela_campanha(self):
        cfg = AutoConfig(campanha_ativa=True, campanha_hora_inicio=20,
                         campanha_hora_fim=22.5)
        self.assertTrue(kw_campanha.dentro_da_janela(
            cfg, datetime(2026, 12, 22, 21, 0)))
        self.assertFalse(kw_campanha.dentro_da_janela(
            cfg, datetime(2026, 12, 22, 12, 0)))


class JanelaAdminTests(unittest.TestCase):
    def test_janela_fora_da_tela_e_visivel(self):
        fora = kw_ml_native.opcoes_janela(False)
        self.assertIn("--window-position=-32000,-32000", fora["args"])
        self.assertIn("--window-size=1280,900", fora["args"])
        visivel = kw_ml_native.opcoes_janela(True)
        self.assertIn("--window-position=100,100", visivel["args"])

    def _modulo(self, nome):
        caminho = Path(__file__).resolve().parent.parent / nome
        nome_modulo = nome.replace(".pyw", "").replace("-", "_")
        spec = importlib.util.spec_from_file_location(
            nome_modulo, caminho,
            loader=SourceFileLoader(nome_modulo, str(caminho)))
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    def test_admin_invisivel_e_ja_rodando(self):
        admin = self._modulo("KW-Admin.pyw")
        comando = admin.comando_admin(Path("C:/promos"))
        self.assertTrue(comando[0].endswith(("pythonw.exe", "python.exe")))
        self.assertEqual(comando[1:], ["-m", "admin", "serve"])
        self.assertFalse(admin.no_ar(9))  # porta improvavel

    def test_desligar_admin_parse_netstat(self):
        desligar = self._modulo("DESLIGAR-ADMIN.pyw")
        texto = ("  TCP    127.0.0.1:8443   0.0.0.0:0   LISTENING   1234\n"
                 "  TCP    127.0.0.1:5000   0.0.0.0:0   LISTENING   999\n"
                 "  TCP    127.0.0.1:8443   127.0.0.1:5   ESTABLISHED  777\n")
        self.assertEqual(desligar.pids_na_porta(texto), [1234])


if __name__ == "__main__":
    unittest.main()
