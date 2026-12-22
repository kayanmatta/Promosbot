"""Ofertas dos grupos monitorados como fonte principal de diversidade.

Mensagens reais dos prints do xet (2026-12-21): Mizuno Centauro,
Pasta Power One ML, Cama Pet Ortobom ML, Jack Daniel's Amazon,
Barras Nutrata Amazon. Link de terceiro nunca guardado/postado;
preco subiu na revalidacao nao posta; cupom pareado testado.
"""
import sys
import tempfile
import types
import unittest
from decimal import Decimal
from pathlib import Path

for nome in ("config", "notifiers"):
    if nome not in sys.modules:
        sys.modules[nome] = types.ModuleType(nome)
if not hasattr(sys.modules["notifiers"], "BaileysWorker"):
    sys.modules["notifiers"].BaileysWorker = object

import kw_auto
import kw_coupon_groups
import kw_grupo_ofertas as grupo_mod
from kw_auto import AutoConfig, Fila, Oferta, enfileirar_ofertas_grupo

AGORA = 1_800_000_000
GRUPO = "120363000000000000@g.us"
NOME = "xet das promoções | 101"

MIZUNO = ("O QUERIDINHO DA MIZUNO\n\nTênis Mizuno Goya (4 Cores)\n\n"
          "De R$ 359 por R$ 188 no Pix\n\nLoja Oficial Centauro\n"
          "https://tidd.ly/4u1kefk")
POWER_ONE = ("PRA QUEM NÃO VIVE SEM PASTA DE AMENDOIM\n\n"
             "Pasta De Amendoim Power One 1kg\n\nDe R$ 57 por R$ 29\n\n"
             "Vendido por Loja Oficial no ML\nhttps://meli.la/261Hqiu")
CAMA_PET = ("CAMINHA DE LUXO PRO CARAMELO\n\n"
            "Cama Pet Ortobom – tamanho grande\n\n"
            "De R$ 199 por R$ 59 em 2x\n\nVendido por Loja Oficial no ML\n"
            "https://meli.la/1rP1Npc")
JACK = ("AQUECENDO PRO RÉVEILLON\n\nJack Daniel's Tennessee Fire 700mL\n\n"
        "De R$ 144 por R$ 79 no Pix\nhttps://link.amazon/B0bRh0otG")
NUTRATA = ("ESSA BARRINHA É BOA DEMAIS\n\n"
           "Caixa com 12 Barras Nutrata Whey Grego 40g "
           "Morango com Chantilly\n\nDe R$ 104 por R$ 56 no Pix\n"
           "https://link.amazon/B0ir7jbwQ")
COM_CUPOM = ("CORRE QUE ACABA\n\nTênis Adidas Runfalcon 3.0\n\n"
             "De R$ 399 por R$ 199\nUse o Cupom: ICMELI\n"
             "https://meli.la/cupom123")

RESOLVIDOS = {
    "https://meli.la/261Hqiu": ("mercadolivre",
                                "https://www.mercadolivre.com.br/p/MLB11111111",
                                "catalog"),
    "https://meli.la/1rP1Npc": ("mercadolivre",
                                "https://www.mercadolivre.com.br/p/MLB22222222",
                                "catalog"),
    "https://link.amazon/B0bRh0otG": ("amazon",
                                      "https://www.amazon.com.br/dp/B0JACK1234",
                                      "item"),
    "https://link.amazon/B0ir7jbwQ": ("amazon",
                                      "https://www.amazon.com.br/dp/B0NUTR1234",
                                      "item"),
    "https://meli.la/cupom123": ("mercadolivre",
                                 "https://www.mercadolivre.com.br/p/MLB33333333",
                                 "catalog"),
}


def resolver_fake(link):
    return RESOLVIDOS.get(link)


def msg(texto, quando=AGORA - 300):
    return {"text": texto, "fonte_grupo": NOME, "captured_at": quando}


class ParserTests(unittest.TestCase):
    def test_prints_do_xet(self):
        casos = [
            (MIZUNO, "centauro", 188, 359, "Tênis Mizuno Goya (4 Cores)"),
            (POWER_ONE, "mercadolivre", 29, 57,
             "Pasta De Amendoim Power One 1kg"),
            (CAMA_PET, "mercadolivre", 59, 199,
             "Cama Pet Ortobom – tamanho grande"),
            (JACK, "amazon", 79, 144, "Jack Daniel's Tennessee Fire 700mL"),
            (NUTRATA, "amazon", 56, 104,
             "Caixa com 12 Barras Nutrata Whey Grego 40g Morango com Chantilly"),
        ]
        for texto, loja, preco, antigo, titulo in casos:
            oferta = grupo_mod.parse_oferta_grupo(texto)
            self.assertIsNotNone(oferta, texto)
            self.assertEqual(oferta.loja, loja)
            self.assertEqual(oferta.preco, preco)
            self.assertEqual(oferta.preco_antigo, antigo)
            self.assertEqual(oferta.titulo, titulo)
            self.assertTrue(oferta.chamada)
        self.assertEqual(grupo_mod.parse_oferta_grupo(CAMA_PET).parcelamento,
                         "em 2x")
        self.assertEqual(grupo_mod.parse_oferta_grupo(JACK).parcelamento,
                         "preço no Pix")
        self.assertTrue(grupo_mod.parse_oferta_grupo(POWER_ONE).loja_oficial)

    def test_cupom_pareado_e_mensagem_comum(self):
        self.assertEqual(grupo_mod.parse_oferta_grupo(COM_CUPOM).cupom,
                         "ICMELI")
        self.assertIsNone(grupo_mod.parse_oferta_grupo("bom dia grupo"))
        self.assertIsNone(grupo_mod.parse_oferta_grupo(
            "Use o Cupom: ICMELI no Mercado Livre"))  # sem preco/link produto

    def test_canonizar_remove_afiliado_de_terceiro(self):
        self.assertEqual(
            grupo_mod.canonizar_url(
                "https://www.mercadolivre.com.br/pasta/p/MLB12345678"
                "?matt_word=outro&matt_tool=999"),
            ("mercadolivre", "https://www.mercadolivre.com.br/p/MLB12345678",
             "catalog"))
        self.assertEqual(
            grupo_mod.canonizar_url(
                "https://www.amazon.com.br/dp/B0ABC12345?tag=outro-20"),
            ("amazon", "https://www.amazon.com.br/dp/B0ABC12345", "item"))
        self.assertIsNone(grupo_mod.canonizar_url("https://tidd.ly/abc"))


class FilaGrupoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self.cfg = AutoConfig(db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def enfileirar(self, mensagens, **kw):
        with Fila(self.db) as fila:
            stats = enfileirar_ofertas_grupo(
                mensagens, fila, self.cfg, resolver=resolver_fake,
                agora=AGORA, **kw)
            pendentes = fila.pendentes(50) + fila.monitorando(50)
        return stats, pendentes

    def test_centauro_ignorada_ml_e_amazon_entram(self):
        logs = []
        stats, pendentes = self.enfileirar(
            [msg(MIZUNO), msg(POWER_ONE), msg(CAMA_PET), msg(JACK),
             msg(NUTRATA)], log=logs.append)
        self.assertEqual(stats["ofertas"], 5)
        self.assertEqual(stats["novas"], 4)
        self.assertEqual(stats["ignoradas"], 1)
        motivos = stats["por_grupo"][0]["motivos"]
        self.assertEqual(motivos.get("loja_fora_da_esteira"), 1)
        titulos = [o.titulo for o in pendentes]
        self.assertNotIn("Tênis Mizuno Goya (4 Cores)", titulos)
        self.assertIn("Pasta De Amendoim Power One 1kg", titulos)
        self.assertIn("Jack Daniel's Tennessee Fire 700mL", titulos)
        self.assertTrue(any("Grupo xet" in l and "4 novas" in l
                            for l in logs))
        for oferta in pendentes:
            self.assertEqual(oferta.fonte_grupo, NOME)
            self.assertIsNone(oferta.link_afiliado)
            # Link de terceiro nunca guardado como utilizavel.
            self.assertNotIn("meli.la", oferta.url)
            self.assertNotIn("link.amazon", oferta.url)
            self.assertNotIn("tidd.ly", oferta.url)

    def test_grupo_vale_confirmacao_de_fonte_sem_bonus_200(self):
        _stats, pendentes = self.enfileirar([msg(POWER_ONE)])
        oferta = pendentes[0]
        self.assertIsNone(oferta.motivo_recusa(self.cfg))
        comum = Oferta(titulo=oferta.titulo, url="https://exemplo",
                       preco=oferta.preco, preco_antigo=oferta.preco_antigo)
        diferenca = (kw_auto.score_qualidade(oferta)
                     - kw_auto.score_qualidade(comum))
        self.assertGreater(diferenca, 0)
        self.assertLessEqual(diferenca, 12.0)  # fonte+demanda, sem +200

    def test_oferta_velha_e_sem_desconto_ignoradas(self):
        velha = msg(POWER_ONE, quando=AGORA - 7 * 3600)
        sem_desconto = msg("Fone Bluetooth JBL\nDe R$ 100 por R$ 95\n"
                           "https://meli.la/261Hqiu")
        stats, pendentes = self.enfileirar([velha, sem_desconto])
        self.assertEqual(stats["novas"], 0)
        motivos = stats["por_grupo"][0]["motivos"]
        self.assertEqual(motivos.get("oferta_velha"), 1)
        self.assertEqual(motivos.get("sem_desconto_comprovado"), 1)
        self.assertEqual(pendentes, [])

    def test_expira_em_6h(self):
        self.enfileirar([msg(POWER_ONE, quando=AGORA - 3600)])
        with Fila(self.db) as fila:
            self.assertEqual(fila.expirar_velhas(
                12, agora=AGORA + 6 * 3600), 1)
            self.assertEqual(fila.pendentes(10), [])

    def test_cupom_pareado_entra_na_oferta(self):
        _stats, pendentes = self.enfileirar([msg(COM_CUPOM)])
        self.assertEqual(pendentes[0].cupom, "ICMELI")
        self.assertEqual(pendentes[0].chamada_grupo, "CORRE QUE ACABA")

    def test_mensagem_postada_usa_link_proprio_sem_chamada(self):
        _stats, pendentes = self.enfileirar([msg(POWER_ONE)])
        oferta = pendentes[0]
        oferta.link_afiliado = "https://meli.la/LinkDoKayan"
        texto = kw_auto.montar_mensagem(oferta, "disclosure")
        # Formato aprovado: sem chamada extra nem disclosure.
        self.assertNotIn("PRA QUEM NÃO VIVE SEM PASTA DE AMENDOIM", texto)
        self.assertNotIn("disclosure", texto)
        self.assertIn("https://meli.la/LinkDoKayan", texto)
        self.assertNotIn("261Hqiu", texto)

    def test_busca_propria_pulada_com_fila_de_grupo_cheia(self):
        produtos = [
            "Creatina Integralmedica 300g", "Whey Protein Growth 1kg",
            "Air Fryer Britânia 5L", "Fone Bluetooth JBL Tune",
            "Tênis Nike Revolution 7", "Perfume Natura Kaiak 100ml",
            "Hidratante CeraVe 473ml", "Mouse Gamer Logitech G203",
            "Teclado Gamer Redragon Kumara", "Panela Tramontina 24cm"]
        mensagens = []
        for i, produto in enumerate(produtos):
            texto = (f"CHAMADA {i}\n{produto}\n"
                     f"De R$ 200 por R$ 100\nhttps://meli.la/item{i}")
            RESOLVIDOS[f"https://meli.la/item{i}"] = (
                "mercadolivre",
                f"https://www.mercadolivre.com.br/p/MLB4444444{i}",
                "catalog")
            mensagens.append(msg(texto, quando=AGORA - 60 - i))
        # Tetos de categoria/marca nao podem barrar a meta neste teste.
        self.cfg.max_pendentes_categoria = 0
        self.cfg.max_pendentes_marca = 0
        stats, pendentes = self.enfileirar(mensagens)
        self.assertEqual(stats["novas"], 10)
        with Fila(self.db) as fila:
            contagens = kw_auto.buscar_e_enfileirar(
                page=None, settings=None, cfg=self.cfg, fila=fila,
                rodada=0, log=lambda _t: None)
        self.assertEqual(contagens["busca_propria_pulada_grupo"], 10)


class PrepararGrupoTests(unittest.TestCase):
    """Revalidacao obrigatoria: preco subiu nao posta; cupom pareado
    testado no carrinho antes de ir ao post."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self.cfg = AutoConfig(db_path=self.db)
        self._native_original = sys.modules.get("kw_ml_native")

    def tearDown(self):
        if self._native_original is not None:
            sys.modules["kw_ml_native"] = self._native_original
        else:
            sys.modules.pop("kw_ml_native", None)
        self.tmp.cleanup()

    def _instalar_native_fake(self, revalidacao):
        native = types.ModuleType("kw_ml_native")

        class StopPilot(Exception):
            pass

        class Card:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        native.StopPilot = StopPilot
        native.Card = Card
        native.revalidate_card = lambda page, card: revalidacao
        native.generate_candidate = lambda page, card, settings: {
            "link_candidato": "https://meli.la/LinkDoKayan",
            "etiqueta_conferida": False}
        native.testar_cupom_carrinho = lambda page, url, codigo: {
            "estado": "pegou", "desconto": 20.0, "motivo": ""}
        native.parse_coupon = lambda texto: None
        sys.modules["kw_ml_native"] = native
        return native

    def _oferta_na_fila(self, texto=COM_CUPOM):
        with Fila(self.db) as fila:
            enfileirar_ofertas_grupo([msg(texto)], fila, self.cfg,
                                     resolver=resolver_fake, agora=AGORA)
        # Cupom pareado tambem gravado na tabela pelo captador.
        import kw_cupons
        with kw_cupons.Cupons(self.db) as loja:
            loja.registrar_texto(texto, fonte=NOME, capturado_em=AGORA - 300)

    def test_preco_subiu_mas_desconto_de_pe_posta_pelo_verificado(self):
        # Grupo anuncia preco final (Pix/cupom); pagina confirma preco
        # maior, mas desconto continua >= minimo: posta pelo preco
        # VERIFICADO, nunca pelo anunciado sem prova. Era a recusa
        # sistematica que impedia oferta de grupo de postar.
        self._instalar_native_fake(
            {"ok": False, "reason": "preco_subiu",
             "price": Decimal("299"), "previous": Decimal("399")})
        self._oferta_na_fila()
        logs = []
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(None, object(), self.cfg, fila, 1,
                                       logs.append)
        self.assertEqual(len(prontas), 1)
        self.assertEqual(prontas[0].preco, 299.0)
        self.assertEqual(prontas[0].link_afiliado,
                         "https://meli.la/LinkDoKayan")
        self.assertTrue(any("Oferta do grupo pronta" in l for l in logs))

    def test_preco_subiu_e_desconto_caiu_nao_posta(self):
        self._instalar_native_fake(
            {"ok": False, "reason": "preco_subiu",
             "price": Decimal("350"), "previous": Decimal("399")})
        self._oferta_na_fila()
        with Fila(self.db) as fila:
            # page presente: cupom pareado testado (desconto fake 20)
            # nao salva o desconto minimo nem volta ao anunciado.
            prontas = kw_auto.preparar(object(), object(), self.cfg, fila, 1,
                                       lambda _t: None)
            self.assertEqual(prontas, [])
            recusadas = fila._linhas("recusada", 10)
            self.assertEqual(len(recusadas), 1)
            self.assertEqual(recusadas[0].ultimo_erro,
                             "desconto_caiu_na_revalidacao")

    def test_preco_confirmado_cupom_testado_link_proprio(self):
        self._instalar_native_fake(
            {"ok": True, "reason": "preco_confirmado",
             "price": Decimal("199"), "previous": Decimal("399"),
             "coupon": None, "image": "https://img.exemplo/foto.jpg"})
        self._oferta_na_fila()
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(object(), object(), self.cfg, fila, 1,
                                       lambda _t: None)
        self.assertEqual(len(prontas), 1)
        oferta = prontas[0]
        self.assertEqual(oferta.link_afiliado, "https://meli.la/LinkDoKayan")
        self.assertEqual(oferta.cupom, "ICMELI")
        self.assertEqual(oferta.cupom_preco_final, 179.0)
        self.assertEqual(oferta.imagem, "https://img.exemplo/foto.jpg")
        texto = kw_auto.montar_mensagem(oferta)
        self.assertNotIn("cupom123", texto)

    def test_preparar_publicar_card_frozen_sem_frozen_instance_error(self):
        # Regressao 2026-12-21 20:47: Card real do kw_ml_native e
        # @dataclass(frozen=True) e _gerar_link_proprio mutava
        # cartao.url/kind -> FrozenInstanceError em toda oferta do
        # automatico. O fake mutavel dos outros testes mascarava.
        from dataclasses import dataclass
        native = self._instalar_native_fake(
            {"ok": True, "reason": "preco_confirmado",
             "price": Decimal("35.54"), "previous": Decimal("79.90"),
             "coupon": None, "image": "https://img.exemplo/creatina.jpg",
             "rating": 4.9, "sold": 10000})

        @dataclass(frozen=True)
        class CardFrozen:
            title: str
            url: str
            kind: str
            price: object
            previous: object
            image: object
            category: str
            rating: object = None
            sold: object = None
            installment: object = None
            coupon: object = None
            affiliate_coupon: bool = False
            affiliate_coupon_text: object = None
            extra_earnings_pct: object = None
            official_store: bool = False
            pix: bool = False
            entrega_texto: object = None
            entrega_ate: object = None
            chega_antes_natal: bool = False

        native.Card = CardFrozen
        vistos = []

        def gerar(page, card, settings):
            vistos.append((card.url, card.kind))
            return {"link_candidato": "https://meli.la/LinkDoKayan",
                    "etiqueta_conferida": False}

        native.generate_candidate = gerar
        with Fila(self.db) as fila:
            fila.adicionar(Oferta(
                titulo="Creatina Integralmedica 300g PURA",
                url="https://www.mercadolivre.com.br/p/MLB44444444",
                kind="catalog", preco=35.54, preco_antigo=79.90,
                nota=4.9, vendidos=10000, categoria="Academia",
                criada_em=AGORA - 300), agora=AGORA - 300)
        logs = []
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(object(), object(), self.cfg, fila, 1,
                                       logs.append)
        self.assertEqual(len(prontas), 1, logs)
        self.assertEqual(prontas[0].link_afiliado,
                         "https://meli.la/LinkDoKayan")
        self.assertEqual(vistos, [(
            "https://www.mercadolivre.com.br/p/MLB44444444", "catalog")])
        self.assertFalse(any("FrozenInstanceError" in l for l in logs))
        texto = kw_auto.montar_mensagem(prontas[0])
        self.assertIn("https://meli.la/LinkDoKayan", texto)

    def test_gerador_usa_url_final_da_pagina_no_lugar_do_up(self):
        native = self._instalar_native_fake(
            {"ok": False, "reason": "preco_subiu",
             "price": Decimal("199"), "previous": Decimal("399"),
             "coupon": None, "image": None})
        tentadas = []

        def gerar(page, card, settings):
            tentadas.append(card.url)
            if "/up/" in card.url:
                raise native.StopPilot("gerador_sem_resultado_novo")
            return {"link_candidato": "https://meli.la/LinkDoKayan",
                    "etiqueta_conferida": False}

        native.generate_candidate = gerar
        with Fila(self.db) as fila:
            fila.adicionar(Oferta(
                titulo="Creatina Integralmedica 300g",
                url="https://www.mercadolivre.com.br/up/MLBU12345678",
                kind="catalog", preco=21.0, preco_antigo=59.0,
                cupom="MEGADESCONTO", fonte_grupo=NOME,
                criada_em=AGORA - 300), agora=AGORA - 300)

        class Pagina:
            url = ("https://www.mercadolivre.com.br/filtro-de-linha"
                   "/p/MLB55555555?matt_word=terceiro")

        logs = []
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(Pagina(), object(), self.cfg, fila, 1,
                                       logs.append)
        self.assertEqual(len(prontas), 1)
        self.assertEqual(prontas[0].url,
                         "https://www.mercadolivre.com.br/p/MLB55555555")
        self.assertEqual(prontas[0].link_afiliado,
                         "https://meli.la/LinkDoKayan")
        # Cupom pareado fora da tabela: testado e anunciado com preco.
        self.assertEqual(prontas[0].cupom, "MEGADESCONTO")
        self.assertEqual(prontas[0].cupom_preco_final, 179.0)
        self.assertEqual(tentadas,
                         ["https://www.mercadolivre.com.br/p/MLB55555555"])
        self.assertTrue(any("Oferta do grupo pronta" in l for l in logs))

    def test_gerador_recusa_tudo_e_tenta_proxima(self):
        native = self._instalar_native_fake(
            {"ok": True, "reason": "preco_confirmado",
             "price": Decimal("100"), "previous": Decimal("200"),
             "coupon": None, "image": None})

        def gerar(page, card, settings):
            if "MLB11111111" in card.url:
                raise native.StopPilot("gerador_sem_resultado_novo")
            return {"link_candidato": "https://meli.la/LinkDoKayan",
                    "etiqueta_conferida": False}

        native.generate_candidate = gerar
        with Fila(self.db) as fila:
            for titulo, url in (
                    ("Creatina Integralmedica 300g",
                     "https://www.mercadolivre.com.br/p/MLB11111111"),
                    ("Whey Protein Growth 1kg",
                     "https://www.mercadolivre.com.br/p/MLB22222222")):
                fila.adicionar(Oferta(
                    titulo=titulo, url=url, kind="catalog", preco=100.0,
                    preco_antigo=200.0, fonte_grupo=NOME,
                    criada_em=AGORA - 300), agora=AGORA - 300)
        logs = []
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(object(), object(), self.cfg, fila, 1,
                                       logs.append)
        self.assertEqual([o.titulo for o in prontas],
                         ["Whey Protein Growth 1kg"])
        self.assertTrue(any("tentando a proxima" in l for l in logs))

    def test_amazon_grupo_tag_propria_e_cupom_pareado(self):
        self._instalar_native_fake(
            {"ok": True, "reason": "preco_confirmado",
             "price": Decimal("79"), "previous": Decimal("144")})
        with Fila(self.db) as fila:
            fila.adicionar(Oferta(
                titulo="Caixa com 12 Barras Nutrata Whey Grego 40g",
                url="https://www.amazon.com.br/dp/B0JACK1234",
                kind="item", loja="amazon", preco=79.0,
                preco_antigo=144.0, cupom="MEGADESCONTO",
                fonte_grupo=NOME, criada_em=AGORA - 300),
                agora=AGORA - 300)

        class PaginaAmazon:
            url = "https://www.amazon.com.br/dp/B0JACK1234"

            def goto(self, *a, **kw):
                pass

            def wait_for_timeout(self, _ms):
                pass

            def evaluate(self, _js):
                # Pagina confirma preco maior que o anunciado no grupo
                # (Pix); desconto continua de pe.
                return {"preco": "R$ 89,00", "antigo": "R$ 144,00",
                        "imagem": "", "texto": ""}

        settings = types.SimpleNamespace(amazon_tag="kwpromos-20")
        logs = []
        with Fila(self.db) as fila:
            prontas = kw_auto.preparar(PaginaAmazon(), settings, self.cfg,
                                       fila, 1, logs.append)
        self.assertEqual(len(prontas), 1)
        oferta = prontas[0]
        self.assertEqual(oferta.preco, 89.0)
        self.assertEqual(
            oferta.link_afiliado,
            "https://www.amazon.com.br/dp/B0JACK1234?tag=kwpromos-20")
        self.assertEqual(oferta.cupom, "MEGADESCONTO")
        texto = kw_auto.montar_mensagem(oferta)
        self.assertIn("MEGADESCONTO", texto)
        self.assertNotIn("link.amazon", texto)


class CaptadorGrupoTests(unittest.TestCase):
    def test_capture_groups_enfileira_oferta_e_cupom(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "kw_auto.db"
        with kw_coupon_groups._database(db) as con:
            con.execute(
                "INSERT INTO coupon_groups(token, group_id, name, selected)"
                " VALUES (?, ?, ?, 1)", ("a" * 24, GRUPO, NOME))

        class FakeWorker:
            def request(self, payload):
                return {"ok": True, "messages": [
                    {"group": GRUPO, "message_id": "1", "text": POWER_ONE,
                     "captured_at": AGORA - 300, "source": "live"},
                    {"group": GRUPO, "message_id": "2", "text": MIZUNO,
                     "captured_at": AGORA - 200, "source": "live"},
                ]}

            def close(self):
                pass

        resultado = kw_coupon_groups.capture_groups(
            db, agora=AGORA, worker_factory=lambda **_kw: FakeWorker(),
            resolver_ofertas=resolver_fake)
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["ofertas_lidas"], 2)
        self.assertEqual(resultado["ofertas_novas"], 1)
        self.assertEqual(resultado["ofertas_ignoradas"], 1)
        with Fila(db) as fila:
            pendentes = fila.pendentes(10)
        self.assertEqual(len(pendentes), 1)
        self.assertEqual(pendentes[0].fonte_grupo, NOME)



class LogNomeadoETopoTests(unittest.TestCase):
    """2026-12-21: oferta de grupo entrou sem titulo no log e ficou
    enterrada abaixo do score ~205 da busca propria."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self.cfg = AutoConfig(db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_log_com_titulo_plataforma_precos_e_destino(self):
        logs = []
        with Fila(self.db) as fila:
            enfileirar_ofertas_grupo(
                [msg(MIZUNO), msg(POWER_ONE)], fila, self.cfg,
                resolver=resolver_fake, agora=AGORA, log=logs.append)
        texto = "\n".join(logs)
        self.assertIn("Tênis Mizuno Goya", texto)
        self.assertIn("[centauro]", texto)
        self.assertIn("de R$ 359,00 por R$ 188,00", texto)
        self.assertIn("ignorada (loja_fora_da_esteira)", texto)
        self.assertIn("Pasta De Amendoim Power One 1kg", texto)
        self.assertIn("[mercadolivre]", texto)
        self.assertIn("de R$ 57,00 por R$ 29,00", texto)
        self.assertIn("nova na fila", texto)
        self.assertNotIn("tidd.ly", texto)
        self.assertNotIn("meli.la", texto)

    def test_grupo_sem_tier_ordem_e_score_comercial(self):
        with Fila(self.db) as fila:
            # Topo real da busca propria: marca+catalogo+nota+vendidos.
            for i in range(5):
                fila.adicionar(Oferta(
                    titulo=f"Air Fryer Britânia Modelo {i} 5L",
                    url=f"https://www.mercadolivre.com.br/p/MLB9000000{i}",
                    preco=287.10, preco_antigo=456.18, nota=4.9,
                    vendidos=10000, categoria="Cozinha",
                    criada_em=AGORA - 600), agora=AGORA - 600)
            enfileirar_ofertas_grupo(
                [msg(POWER_ONE)], fila, self.cfg,
                resolver=resolver_fake, agora=AGORA)
            ordem = fila.pendentes(10)
        # Sem +200/tier: air fryer com nota/vendidos comprovados
        # pontua mais que a oferta de grupo sem esses dados.
        self.assertTrue(ordem[0].titulo.startswith("Air Fryer"))
        self.assertGreaterEqual(kw_auto.score_qualidade(ordem[0]),
                           kw_auto.score_qualidade(ordem[-1]))
        self.assertIn("Pasta De Amendoim Power One 1kg",
                      [o.titulo for o in ordem])

    def test_poda_e_expiracao_logam_quem_saiu(self):
        logs = []
        with Fila(self.db) as fila:
            enfileirar_ofertas_grupo(
                [msg(POWER_ONE, quando=AGORA - 3600)], fila, self.cfg,
                resolver=resolver_fake, agora=AGORA)
            fila.expirar_velhas(12, agora=AGORA + 6 * 3600,
                                log=logs.append)
        self.assertTrue(any("Power One" in l and "expirou" in l
                            for l in logs))

if __name__ == "__main__":
    unittest.main()
