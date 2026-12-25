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
                     _preco_revalidado_absurdo, _preparar_amazon,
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


class TravaPrecoRevalidadoTests(unittest.TestCase):
    """PS5 25/12: fila R$ 4.844,05, pagina leu R$ 439,00 e postou."""

    def test_limiar(self):
        self.assertTrue(_preco_revalidado_absurdo(4844.05, 439.00))
        self.assertTrue(_preco_revalidado_absurdo(100.0, 49.0))
        # Queda normal/moderada continua postando pelo preco novo.
        self.assertFalse(_preco_revalidado_absurdo(4844.05, 3900.0))
        self.assertFalse(_preco_revalidado_absurdo(100.0, 60.0))
        self.assertFalse(_preco_revalidado_absurdo(100.0, 100.0))
        self.assertFalse(_preco_revalidado_absurdo(None, 10.0))
        self.assertFalse(_preco_revalidado_absurdo(100.0, None))

    def _pagina_amazon(self, preco_texto):
        class Pagina:
            def goto(self, *a, **kw):
                pass

            def wait_for_timeout(self, *a, **kw):
                pass

            def evaluate(self, *a, **kw):
                return {"preco": preco_texto, "antigo": "R$ 5.868,09",
                        "imagem": "", "imagens": [], "texto": ""}
        return Pagina()

    def _ps5(self):
        return oferta(
            titulo="PlayStation 5 Slim Disk 1TB 1 Controle Branco Sony",
            url="https://www.amazon.com.br/dp/B0PS5SLIM1",
            loja="amazon", preco=4844.05, preco_antigo=5868.09,
            link_afiliado=None)

    def test_amazon_parcela_barra_e_mantem_preco_da_fila(self):
        from kw_ml_native import StopPilot
        o = self._ps5()
        logs = []
        with self.assertRaises(StopPilot) as ctx:
            _preparar_amazon(self._pagina_amazon("R$ 439,00"),
                             SimpleNamespace(amazon_tag="tag-20"),
                             AutoConfig(), o, logs.append)
        self.assertEqual(str(ctx.exception), "preco_revalidado_absurdo")
        self.assertEqual(o.preco, 4844.05)  # nao sobrescreveu
        self.assertTrue(any("menos da metade" in m for m in logs))

    def test_amazon_queda_normal_passa(self):
        o = self._ps5()
        _preparar_amazon(self._pagina_amazon("R$ 3.900,00"),
                         SimpleNamespace(amazon_tag="tag-20"),
                         AutoConfig(), o, lambda *_: None)
        self.assertEqual(o.preco, 3900.0)
        self.assertIn("tag=tag-20", o.link_afiliado)

    def test_amazon_manual_ou_grupo_sem_trava(self):
        # Aprovacao manual/grupo: validar_sanidade=False nao barra.
        o = self._ps5()
        _preparar_amazon(self._pagina_amazon("R$ 439,00"),
                         SimpleNamespace(amazon_tag="tag-20"),
                         AutoConfig(), o, lambda *_: None,
                         validar_sanidade=False)
        self.assertEqual(o.preco, 439.0)

    def test_expirar_varre_fila_inteira_nao_so_ordem_de_saida(self):
        # Duplicados velhos fora da ordem de saida tambem expiram:
        # era assim que o PS5 "expirado" postou no mesmo ciclo.
        import json
        import time
        from dataclasses import asdict
        agora = time.time()
        velho = agora - 48 * 3600
        with tempfile.TemporaryDirectory() as tmp:
            with Fila(Path(tmp) / "kw.db") as fila:
                for i in range(3):
                    o = self._ps5()
                    o.url = f"https://www.amazon.com.br/dp/B0PS5SLIM{i}"
                    o.criada_em = velho
                    fila._con.execute(
                        "INSERT INTO ofertas (url, dados, status, preco,"
                        " criada_em, postada_em) VALUES (?, ?, ?, ?, ?, ?)",
                        (o.url, json.dumps(asdict(o), ensure_ascii=False),
                         "pendente", o.preco, velho, None))
                nova = oferta(titulo="Fone JBL Tune 510BT Bluetooth",
                              url="https://x/p/MLB9", criada_em=agora)
                fila._con.execute(
                    "INSERT INTO ofertas (url, dados, status, preco,"
                    " criada_em, postada_em) VALUES (?, ?, ?, ?, ?, ?)",
                    (nova.url, json.dumps(asdict(nova), ensure_ascii=False),
                     "pendente", nova.preco, agora, None))
                fila._con.commit()
                expiradas = fila.expirar_velhas(12.0, agora=agora)
                self.assertEqual(expiradas, 3)
                self.assertEqual(len(fila._linhas("expirada", 10)), 3)
                pendentes = fila._linhas("pendente", 10)
                self.assertEqual([o.titulo for o in pendentes],
                                 ["Fone JBL Tune 510BT Bluetooth"])


if __name__ == "__main__":
    unittest.main()
