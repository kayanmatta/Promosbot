"""KW PROMOS automatico: captar -> converter -> postar, sem depender do motor estrito.

Fluxo (adaptado do pacote que ja roda, reaproveitando as pecas do promos):
1. Fonte principal: ofertas dos grupos monitorados (captador, kw_grupo_ofertas).
   Complemento: busca no Mercado Livre (hub/abas/catalogo), Amazon e Shopee,
   com o perfil dedicado do navegador (Brave) do kw_ml_native e a curadoria que ja existe.
2. Filtra desconto/nota/vendidos e guarda numa fila propria (kw_auto.db),
   sem repetir produto: mesmo produto (ID/titulo/imagem, qualquer fonte)
   so volta apos 7 dias ou queda comprovada de 15%+; incerta conta como
   postada ate o operador conferir que nao chegou.
3. Antes de postar, reabre a pagina do produto e confirma o preco anunciado
   (regra anti-fake-news). Preco subiu ou nao deu para confirmar: nao posta.
4. Gera o link no gerador oficial de afiliados, na sessao do proprio operador.
   Link curto meli.la gerado ali e aceito; link completo precisa conferir a
   etiqueta configurada (MERCADOLIVRE_MATT_WORD/TOOL do .env).
5. Posta foto + legenda no WhatsApp pelo worker Baileys que ja existe
   (whatsapp-test/worker.mjs, sessao auth-promo, destinos do .env).

Uso (na pasta promos):
  python -m kw_auto status
  python -m kw_auto login
  python -m kw_auto buscar --authorized
  python -m kw_auto fila
  python -m kw_auto ciclo --authorized --dry-run
  python -m kw_auto ciclo --authorized --enviar
  python -m kw_auto loop --authorized --enviar

Nada aqui contorna captcha, login ou limite do marketplace: se aparecer
verificacao, o ciclo para e avisa. WhatsApp via Baileys nao e oficial:
use numero dedicado e volume baixo (padrao: 1 oferta a cada 15 min, 8h-22h).
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, time as dtime
from decimal import Decimal
import json
import re
from pathlib import Path
import sqlite3
import sys
import time

try:
    import kw_catalogo
    import kw_cupons
    import kw_entrega
except ImportError:  # rodando fora da pasta promos (testes)
    kw_catalogo = kw_cupons = kw_entrega = None

def forcar_utf8() -> None:
    """Windows: stdout/stderr do subprocesso nascem em charmap (cp1252) e
    emoji da mensagem (🚨🛒🎟️) derrubava o ciclo/dry-run. Reconfigura
    para utf-8 com replace; nunca levanta."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def imprimir_seguro(texto: str = "", *, arquivo=None) -> None:
    """print que nunca derruba o ciclo por encoding: se o fluxo ainda
    estiver em charmap, escreve bytes utf-8 direto no buffer."""
    try:
        print(texto, file=arquivo, flush=True)
    except (UnicodeEncodeError, ValueError, OSError):
        fluxo = arquivo or sys.stdout
        try:
            fluxo.buffer.write((str(texto) + "\n").encode("utf-8", "replace"))
            fluxo.buffer.flush()
        except Exception:
            pass


forcar_utf8()

BASE = Path(__file__).parent
DB_PADRAO = BASE / "kw_auto.db"
LOG_PADRAO = BASE / "kw_auto.log"

# Motivos que exigem o operador: nao adianta tentar de novo sozinho.
PARADA_OPERADOR = ("login_manual_necessario", "verificacao_de_seguranca",
                   "acesso_http_401", "acesso_http_403", "acesso_http_429",
                   "perfil_kw_em_uso", "perfil_navegador_em_uso", "playwright_nao_instalado")


def reais(valor) -> str:
    texto = f"{float(valor):,.2f}"
    return "R$ " + texto.replace(",", "§").replace(".", ",").replace("§", ".")


def linha_oferta_log(oferta, destino: str, origem: str | None = None) -> str:
    """Uma linha rastreavel por oferta: titulo + plataforma + precos +
    destino. Sem link (link de terceiro nunca vai ao log/post)."""
    titulo = " ".join(str(getattr(oferta, "titulo", "") or "").split())[:90]
    loja = getattr(oferta, "loja", None) or "loja nao identificada"
    preco = getattr(oferta, "preco", 0) or 0
    antigo = getattr(oferta, "preco_antigo", None)
    precos = (f"de {reais(antigo)} por {reais(preco)}"
              if antigo and antigo > preco else f"por {reais(preco)}")
    prefixo = f"Grupo {origem}: " if origem else "Fila: "
    return f"{prefixo}'{titulo}' [{loja}] {precos} -> {destino}"


def logar_oferta(log, oferta, destino: str, origem: str | None = None) -> None:
    if not log:
        return
    try:
        log(linha_oferta_log(oferta, destino, origem))
    except Exception:
        pass  # log nunca derruba captura/fila


@dataclass
class Oferta:
    titulo: str
    url: str
    kind: str = "catalog"
    preco: float = 0.0
    preco_antigo: float | None = None
    imagem: str | None = None
    categoria: str | None = None
    nota: float | None = None
    vendidos: int | None = None
    parcelamento: str | None = None
    cupom: str | None = None
    cupom_preco_final: float | None = None  # preco com o cupom compativel
    fonte_aba: str | None = None  # aba de /ofertas: relampago|imbativeis|todas
    # Hub de afiliados: filtro de origem + etiqueta Cupom Afiliado +
    # ganhos extras % + loja oficial, como vistos no cartao do hub.
    fonte_hub: str | None = None
    # Grupo monitorado (fonte principal): nome do grupo + chamada da
    # mensagem. Link de terceiro nunca entra: url e a canonica do
    # produto resolvida do redirect, link_afiliado e gerado pelo sistema.
    fonte_grupo: str | None = None
    chamada_grupo: str | None = None
    cupom_afiliado: bool = False
    cupom_afiliado_texto: str | None = None
    ganhos_extras_pct: float | None = None
    loja_oficial: bool = False
    loja: str = "mercadolivre"
    link_afiliado: str | None = None
    status: str = "pendente"  # pendente|postada|recusada|expirada|incerta
    tentativas: int = 0
    ultimo_erro: str | None = None
    criada_em: float = field(default_factory=time.time)
    postada_em: float | None = None
    # Incerta que o operador conferiu no grupo e NAO chegou: pode
    # postar esta linha uma vez; copias novas continuam bloqueadas.
    reativada_conferida: bool = False
    # Curadoria comercial (2026-12-21): score 0-100 + estado.
    # status 'monitorando' = produto bom, preco comum: vigiado, nao
    # posta ate o preco cair e o score passar do minimo da prioridade.
    estado_curadoria: str | None = None  # publicar|monitorar|descartar
    score_curadoria: float | None = None
    criterios_curadoria: dict | None = None
    fontes_confirmacao: int = 0  # fontes extras alem da origem
    # Integracao 2026-12-22 (sistema do Wallaci): Pix e entrega so
    # com evidencia explicita do anuncio; fonte_encomenda marca
    # produto pedido por cliente (busca sob encomenda do admin).
    preco_pix: bool = False
    entrega_texto: str | None = None
    entrega_ate: str | None = None
    chega_antes_natal: bool = False
    entrega_full: bool = False
    fonte_encomenda: str | None = None
    # Cupom de ativacao: so anuncia com link DIRETO de ativacao e
    # sem baixar o preco anunciado (decisao do Wallaci 2026-12-21).
    cupom_ativacao: str | None = None
    cupom_ativacao_url: str | None = None
    id: int | None = None

    @property
    def desconto(self) -> float:
        if not self.preco_antigo or self.preco_antigo <= self.preco:
            return 0.0
        return (1 - self.preco / self.preco_antigo) * 100

    def motivo_recusa(self, cfg: "AutoConfig") -> str | None:
        """Filtro eliminatorio + descarte da curadoria comercial.

        Monitorar nao e recusa: produto bom com preco comum entra como
        'monitorando' e so posta quando o preco cair. Descartar e
        eliminatorio (generico bloqueado, usado, ultrapassado, marca
        nao confiavel sem prova) ou score abaixo de 55.
        """
        avaliacao = avaliar_curadoria(self, cfg)
        if avaliacao["eliminatorios"]:
            return avaliacao["eliminatorios"][0]
        if avaliacao["estado"] == "descartar":
            return avaliacao["motivo_descarte"] or "score_abaixo_de_55"
        return None


# Marcas reconhecidas: a KW Promos quer qualidade, nao generico de marketplace.
MARCAS_QUALIDADE = (
    "samsung", "apple", "iphone", "lg", "sony", "jbl", "bose", "anker",
    "soundcore", "philips", "logitech", "razer", "hyperx", "corsair", "asus",
    "acer", "lenovo", "dell", "hp", "xiaomi", "redmi", "motorola", "intel",
    "amd", "nvidia", "kingston", "sandisk", "seagate", "western digital",
    "tp-link", "intelbras", "ugreen", "baseus", "qcy", "havit", "edifier",
    "mondial", "britania", "oster", "philco", "electrolux", "brastemp",
    "consul", "tramontina", "arno", "cadence", "nike", "adidas", "asics",
    "puma", "new balance", "hering", "growth", "soldiers", "max titanium",
    "integralmedica", "dark lab", "principia", "la roche", "cerave", "nivea",
    "l'oreal", "loreal", "garnier", "dove", "oral-b", "colgate", "gillette",
    "stanley", "fischer", "bosch", "power one", "nutrata", "ortobom",
    "jack daniel", "la roche-posay", "integralmedica", "britania", "makita", "dewalt", "black+decker",
    "aoc", "benq", "viewsonic", "gigabyte", "msi", "steelseries", "akko",
    "keychron", "redragon", "multilaser", "positivo", "vaio", "tcl", "hisense",
    "panasonic", "fuji", "canon", "nikon", "gopro", "dji", "garmin", "amazfit",
    "huawei", "realme", "oppo", "vivo", "oneplus", "google", "amazon", "echo",
    "kindle", "fire tv", "nestle", "ambev", "heineken", "amstel", "brahma",
    "skol", "coca-cola", "pepsi", "fini", "lacta", "garoto", "bauducco",
)
_TERMOS_GENERICOS = ("compativel com", "generico", "replica", "similar",
                     "tipo ", "sem marca", "importado generico")


# Prioridades definidas pelos socios (tools/global_catalog.py + docs/GLOBAL_OFFLINE.md).
CATEGORIAS_PRIORITARIAS = ("Fones sem fio", "Tênis", "Perfumes originais",
                           "Cosméticos e skincare", "Produtos para academia")
CATEGORIAS_ALTAS = ("Teclados gamer", "Notebooks convencionais", "Mouses gamer",
                    "Controles", "Power banks", "Carregadores e cabos",
                    "Cafeteiras e air fryers", "Panelas", "Secadores de cabelo")
CATEGORIAS_BAIXAS = ("Mouses de escritório", "Webcams", "Fones com fio",
                     "Microfones", "Caixas de som Bluetooth", "Facas de cozinha",
                     "Barbeadores elétricos", "Bonés", "Produtos para pets")
CATEGORIAS_OTIMO_PRECO = ("Notebooks gamer", "Monitores", "SSD e RAM",
                          "Placas de vídeo e processadores", "Consoles",
                          "Smartwatches", "Projetores", "Smartphones", "Tablets",
                          "Ferramentas elétricas", "Cadeiras gamer e escritório",
                          "Robôs aspiradores", "Relógios convencionais")


_PRIORIDADE_CATEGORIA_LEGADA = {
    # Alta
    "Fones sem fio": "alta", "Tênis": "alta", "Perfumes originais": "alta",
    "Cosméticos e skincare": "alta", "Produtos para academia": "alta",
    "Teclados gamer": "alta", "Mouses gamer": "alta",
    "Cafeteiras e air fryers": "alta", "Panelas": "alta",
    "Secadores de cabelo": "alta", "Áudio": "alta", "Calçados": "alta",
    "Beleza": "alta", "Academia": "alta", "Periféricos": "alta",
    "Cozinha": "alta", "Eletroportáteis": "alta", "Moda": "alta",
    "Eletrodomésticos grandes": "alta", "Climatização": "alta",
    # Somente otimo preco
    "Smartphones": "otimo_preco", "Informática": "otimo_preco",
    "Games": "otimo_preco", "Ferramentas": "otimo_preco",
    "Acessórios mobile": "otimo_preco", "Smartwatches": "otimo_preco",
    "Hardware gamer": "otimo_preco", "TVs": "otimo_preco",
    "Casa inteligente": "otimo_preco", "Notebooks gamer": "otimo_preco",
    "Notebooks convencionais": "otimo_preco", "Monitores": "otimo_preco",
    "SSD e RAM": "otimo_preco", "Placas de vídeo e processadores": "otimo_preco",
    "Consoles": "otimo_preco", "Projetores": "otimo_preco",
    "Tablets": "otimo_preco", "Ferramentas elétricas": "otimo_preco",
    "Robôs aspiradores": "alta", "Power banks": "otimo_preco",
    "Carregadores e cabos": "otimo_preco", "Controles": "alta",
    # Normal
    "Higiene pessoal": "normal", "Limpeza doméstica": "normal",
    "Pets": "normal", "Produtos para pets": "normal",
    "Utilidades": "normal", "Automotivo": "normal",
    "Infantil": "normal", "Móveis": "normal", "Mobilidade": "normal",
    "Bonés": "alta", "Cadeiras gamer e escritório": "normal",
}


def prioridade_categoria(categoria: str | None) -> str | None:
    """Prioridade comercial definitiva da categoria (2026-12-21)."""
    if categoria in _PRIORIDADE_CATEGORIA_LEGADA:
        return _PRIORIDADE_CATEGORIA_LEGADA[categoria]
    if kw_catalogo:
        for nome, prioridade, _t, _m, _b in kw_catalogo.CATALOGO:
            if nome == categoria:
                return prioridade
    return None


def _normalizar(texto: str) -> str:
    import unicodedata
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def marca_qualidade(titulo: str) -> str | None:
    texto = " " + _normalizar(titulo) + " "
    if "compativel" in texto:
        return None  # "compativel com Samsung" nao e produto Samsung
    for marca in MARCAS_QUALIDADE:
        if f" {marca} " in texto or f" {marca}-" in texto or texto.strip().startswith(marca):
            return marca
    return None


def score_antigo(o: "Oferta", cupons=None) -> float:
    """Ranking ANTIGO (bonus soltos, grupo +200), so para comparar
    curadoria antiga x nova no log. Nao ordena mais a fila.

    Ranking: marca reconhecida pesa mais, depois nota, vendidos e desconto
    (desconto inflado acima de 60% nao ganha ponto extra)."""
    import math
    score = 0.0
    # Esteira ML + Amazon + Shopee, com enfase no Mercado Livre.
    score += {"mercadolivre": 20, "amazon": 8, "shopee": 5}.get(o.loja, 0)
    # Aba de origem em /ofertas: imbatível (menor preco) e relampago
    # (urgencia) valem mais que a listagem geral.
    score += {"imbativeis": 20, "relampago": 15}.get(o.fonte_aba, 0)
    # Hub de afiliados: produto selecionado pelo programa, com etiqueta
    # Cupom Afiliado (beneficio real para o comprador) e ganhos extras
    # para a KW. Cupom Afiliado pesa forte, sem inventar codigo/preco.
    if getattr(o, "fonte_grupo", None):
        # Curadoria humana dos grupos: fonte principal de diversidade.
        # Calibrado acima do topo da busca propria (score ~205 no uso
        # real 2026-12-21): com +50 a oferta de grupo ficava enterrada.
        # A ordem em Fila.pendentes tambem poe grupo na frente (tier),
        # entao nao depende so do numero.
        score += 200
    if getattr(o, "fonte_hub", None):
        score += 10
    if getattr(o, "cupom_afiliado", False):
        score += 35
    if getattr(o, "ganhos_extras_pct", None):
        score += min(float(o.ganhos_extras_pct), 30.0) * 0.8
    if getattr(o, "loja_oficial", False):
        score += 5
    score += {"prioritaria": 25, "alta": 15, "otimo_preco": 10,
              "baixa": 0}.get(prioridade_categoria(o.categoria), 5)
    if kw_catalogo:
        pontos, _achado = kw_catalogo.bonus_catalogo(o.titulo)
        score += pontos
    if cupons and kw_cupons:
        score += kw_cupons.bonus_cupom(
            cupons, o.preco, loja=o.loja, titulo=o.titulo,
            categoria=categoria_diversidade(o), url=o.url)
    elif o.cupom:
        score += 25  # cupom ja capturado no cartao/pagina
    if marca_qualidade(o.titulo):
        score += 40
    if o.nota:
        score += max(0.0, (o.nota - 4.0)) * 30
    if o.vendidos:
        score += min(20.0, math.log10(o.vendidos + 1) * 5)
    score += min(o.desconto, 60.0) * 0.5
    texto = _normalizar(o.titulo)
    if any(termo in texto for termo in _TERMOS_GENERICOS):
        score -= 50
    if len(o.titulo) > 110:  # titulo entupido de palavra-chave
        score -= 10
    return round(score, 1)


# Categorias antigas (pre-catalogo) agrupadas nas do catalogo, para a
# diversidade enxergar a fila ja existente (ex.: 30 "Fones sem fio").
_CATEGORIA_ANTIGA_PARA_CATALOGO = {
    "Fones sem fio": "Áudio", "Fones com fio": "Áudio",
    "Caixas de som Bluetooth": "Áudio", "Tênis": "Calçados",
    "Perfumes originais": "Beleza", "Cosméticos e skincare": "Beleza",
    "Produtos para academia": "Academia", "Teclados gamer": "Periféricos",
    "Mouses gamer": "Periféricos", "Mouses de escritório": "Periféricos",
    "Controles": "Games", "Consoles": "Games",
    "Cafeteiras e air fryers": "Cozinha", "Panelas": "Cozinha",
    "Power banks": "Acessórios mobile",
    "Carregadores e cabos": "Acessórios mobile",
    "Notebooks convencionais": "Informática",
    "Notebooks gamer": "Informática", "Monitores": "Informática",
    "SSD e RAM": "Informática", "Smartphones": "Smartphones",
    "Smartwatches": "Smartwatches", "Produtos para pets": "Pets",
    "Bonés": "Moda", "Ferramentas elétricas": "Ferramentas",
    "Robôs aspiradores": "Eletroportáteis",
    "Cadeiras gamer e escritório": "Móveis",
    "Placas de vídeo e processadores": "Hardware gamer",
}


def categoria_diversidade(o: "Oferta") -> str:
    """Categoria para fins de diversidade: a do catalogo pelo titulo;
    sem deteccao, a gravada na oferta (traduzida se for das antigas)."""
    if kw_catalogo:
        achado = kw_catalogo.detectar(o.titulo)
        if achado:
            return achado["categoria"]
    return _CATEGORIA_ANTIGA_PARA_CATALOGO.get(o.categoria or "",
                                               o.categoria or "Outros")


_TIPOS_PRODUTO = {
    "whey": ("whey", "proteina em po", "proteína"),
    "creatina": ("creatina",),
    "pre-treino": ("pre treino", "pré treino", "pre-treino"),
    "protetor solar": ("protetor solar",),
    "aspirador": ("aspirador",),
    "tenis": ("tenis", "tênis"),
    "perfume": ("perfume", "eau de parfum", "colonia"),
    "fone": ("fone", "headphone", "earbuds", "airpods"),
    "smartwatch": ("smartwatch", "relogio inteligente"),
    "air fryer": ("air fryer", "fritadeira"),
    "shampoo": ("shampoo", "xampu"),
    "hidratante": ("hidratante",),
    "maquiagem": ("batom", "base facial", "mascara de cilios", "rímel"),
    "panela": ("panela",),
    "ventilador": ("ventilador",),
    "ar-condicionado": ("ar-condicionado", "ar condicionado"),
    "tv": ("smart tv", "televisao", "televisão"),
    "notebook": ("notebook", "laptop"),
    "celular": ("smartphone", "iphone", "celular"),
    "cadeira": ("cadeira",),
    "mochila": ("mochila",),
    "oculos": ("oculos de sol", "óculos"),
    "relogio": ("relogio", "relógio"),
    "bicicleta": ("bicicleta",),
    "scooter": ("scooter", "patinete"),
    "caixa de som": ("caixa de som", "boombox", "soundbar"),
    "mouse": ("mouse",),
    "teclado": ("teclado",),
    "monitor": ("monitor",),
    "camera": ("camera inteligente", "câmera", "camera de seguranca"),
    "bolsa": ("bolsa", "carteira feminina"),
    "biquini": ("biquini", "biquíni", "maio", "maiô"),
    "vestido": ("vestido",),
    "bermuda": ("bermuda", "shorts"),
    "camiseta": ("camiseta", "camisa"),
    "calca": ("calca", "calça", "legging"),
    "sandalia": ("sandalia", "sandália", "chinelo"),
    "bone": ("bone", "boné"),
    "garrafa": ("garrafa termica", "garrafa térmica", "copo termico"),
    "panela eletrica": ("panela eletrica", "panela elétrica", "panela de pressao eletrica"),
    "cafeteira": ("cafeteira",),
    "liquidificador": ("liquidificador",),
    "secador": ("secador de cabelo",),
    "chapinha": ("chapinha", "prancha de cabelo", "escova alisadora"),
    "barbeador": ("barbeador", "maquina de cortar cabelo"),
    "escova de dente": ("escova de dente", "escova eletrica"),
    "suplemento": ("suplemento", "vitamina", "colageno", "colágeno", "omega 3"),
    "brinquedo": ("brinquedo", "boneca", "carrinho"),
    "jogo": ("jogo de tabuleiro", "quebra-cabeca", "quebra cabeça"),
    "controle": ("controle sem fio", "controle ps5", "controle xbox", "joystick"),
    "console": ("playstation", "xbox series", "nintendo switch"),
    "carregador": ("carregador", "power bank"),
    "cabo": ("cabo usb", "cabo hdmi"),
    "lampada": ("lampada", "lâmpada", "fita led"),
    "cadeira gamer": ("cadeira gamer",),
    "mesa": ("mesa", "escrivaninha"),
    "sofa": ("sofa", "sofá"),
    "colchao": ("colchao", "colchão"),
    "travesseiro": ("travesseiro",),
    "toalha": ("toalha",),
    "lencol": ("lencol", "lençol", "jogo de cama"),
    "mala": ("mala de viagem", "mala de bordo"),
    "oculos sol": ("oculos de sol", "óculos de sol"),
    "protetor termico": ("protetor termico", "protetor térmico"),
    "oleo capilar": ("oleo capilar", "óleo capilar", "oleo de argan"),
    "mascara capilar": ("mascara capilar", "máscara capilar", "mascara de hidratacao"),
    "esmalte": ("esmalte",),
    "base maquiagem": ("base facial", "base liquida", "base líquida"),
    "racao pet": ("racao", "ração", "sache para gato", "sachê"),
    "fralda": ("fralda",),
    "pote": ("potes", "pote hermetico", "kit potes"),
}


def tipo_produto(titulo: str) -> str | None:
    """Tipo fino do produto (whey, creatina...) para nao postar o
    mesmo tipo em sequencia; None quando nao reconhece."""
    texto = _normalizar(titulo or "")
    for tipo, termos in _TIPOS_PRODUTO.items():
        if any(_normalizar(t) in texto for t in termos):
            return tipo
    return None


def marca_diversidade(o: "Oferta") -> str | None:
    """Marca para fins de diversidade (preferencial do catalogo ou
    reconhecida); None quando nao da para afirmar."""
    if kw_catalogo:
        achado = kw_catalogo.detectar(o.titulo)
        if achado and achado["marca"]:
            return _normalizar(achado["marca"])
    return marca_qualidade(o.titulo)


# --- Curadoria comercial (2026-12-21) -----------------------------------
# Prioridades definitivas, filtros eliminatorios antes do score,
# score 0-100 explicavel, desconto por categoria, estados
# publicar/monitorar/descartar e historico de precos proprio.
# Grupo nao tem mais +200: origem e confirmacao de fonte (ate 5 pts).
# Teste 23/12 (Wallaci): score um pouco menor + reforco moda/beleza.
SCORE_MINIMO_PRIORIDADE = {"alta": 65, "normal": 70, "otimo_preco": 80}
_DESCONTO_MIN_CATEGORIA = {
    "Áudio": 20, "Calçados": 25, "Beleza": 20, "Academia": 20,
    "Periféricos": 20, "Cozinha": 20, "Acessórios mobile": 20,
    "Higiene pessoal": 25, "Limpeza doméstica": 25, "Utilidades": 30,
    "Smartphones": 10, "Informática": 12, "Games": 10,
    "Ferramentas": 25, "Automotivo": 25, "Eletroportáteis": 20,
    "Smartwatches": 15, "Pets": 25, "Moda": 25, "Infantil": 25,
    "Hardware gamer": 15, "TVs": 15, "Eletrodomésticos grandes": 20,
    "Climatização": 20, "Casa inteligente": 20, "Móveis": 25,
    "Mobilidade": 20,
}
_TERMOS_USADO = ("usado", "seminovo", "semi novo", "recondicionado",
                 "segunda mao", "vitrine")
_TERMOS_ULTRAPASSADO = ("ddr3", "windows 7", "tv plasma", "celular 3g",
                        "iphone 6", "iphone 7", "iphone 8",
                        "galaxy a10", "galaxy a20", "socket 775")
# Acessorio generico bloqueado: item de baixo valor sem marca confiavel.
_TERMOS_ACESSORIO_GENERICO = (
    "filtro de linha", "extensao eletrica", "extensao de tomada",
    "adaptador generico", "cabo generico", "carregador generico",
    "fone generico", "mouse generico", "teclado generico",
    "suporte generico", "capa generica", "pelicula generica",
    "acessorio generico", "item generico", "produto generico")


def desconto_minimo_categoria(o: "Oferta") -> float:
    """Desconto inicial exigido por categoria (vs mercado/historico,
    nao so preco riscado). Titulo manda nos casos especiais."""
    texto = _normalizar(o.titulo)
    if any(t in texto for t in ("playstation 5", "ps5", "xbox series",
                                "nintendo switch", "console")):
        return 10.0
    if "notebook" in texto or "laptop" in texto:
        return 12.0
    if any(t in texto for t in ("placa de video", "processador", "rtx",
                                "ryzen")):
        return 15.0
    if any(t in texto for t in ("smartphone", "iphone", "galaxy a",
                                "galaxy s", "redmi", "moto g", "celular")):
        return 10.0
    categoria = categoria_diversidade(o)
    return float(_DESCONTO_MIN_CATEGORIA.get(categoria, 25))


def _fontes_confirmacao(o: "Oferta") -> float:
    """Confirmacao por outras fontes, teto 5: grupo confirma demanda
    (3), aba/hub confirma curadoria do ML (1-3). Nunca aprova sozinha."""
    pontos = 0.0
    if getattr(o, "fonte_grupo", None):
        pontos += 3
    pontos += {"imbativeis": 5, "relampago": 5, "todas": 1}.get(
        getattr(o, "fonte_aba", None), 0)
    if getattr(o, "fonte_hub", None):
        pontos += 2
    pontos += min(2, int(getattr(o, "fontes_confirmacao", 0) or 0))
    return min(5.0, pontos)


def avaliar_curadoria(o: "Oferta", cfg=None, cupons=None,
                      historico: dict | None = None) -> dict:
    """Aprovacao (eliminatorios) separada de classificacao (score).

    Retorna dict com total 0-100, criterios por item, estado
    publicar|monitorar|descartar, faixa, prioridade, minimo da
    prioridade, desconto minimo da categoria, eliminatorios e
    desconto_artificial. Sem historico, o preco riscado sozinho nao
    prova otimo preco (teto nos pontos de preco, menor em
    'somente otimo preco'); com historico, vale a mediana/menor.
    """
    import math
    cfg = cfg or AutoConfig()
    if getattr(o, "fonte_grupo", None):
        # Wallaci 23/12: oferta de grupo monitorado nao passa por
        # curadoria. So transforma o link no nosso, revalida o preco
        # na pagina e reposta no nosso formato. Repetido/dedup e
        # preco conferido continuam valendo fora daqui.
        return {"total": 85.0, "criterios": {"grupo": 85.0},
                "estado": "publicar", "faixa": "grupo",
                "prioridade": "normal", "score_minimo": 0,
                "desconto_minimo": 0, "eliminatorios": [],
                "motivo_descarte": None, "desconto_artificial": False}
    texto = _normalizar(o.titulo)
    achado = kw_catalogo.detectar(o.titulo) if kw_catalogo else None
    categoria = (achado or {}).get("categoria") or categoria_diversidade(o)
    prioridade = (achado or {}).get("prioridade") or \
        prioridade_categoria(categoria) or "normal"
    marca_pref = (achado or {}).get("marca")
    marca = marca_qualidade(o.titulo)
    desconto_min = desconto_minimo_categoria(o)
    efetivo = o.cupom_preco_final or o.preco
    desconto = ((1 - efetivo / o.preco_antigo) * 100
                if o.preco_antigo and o.preco_antigo > efetivo else 0.0)

    # --- Filtros eliminatorios (score nao recupera) ---
    eliminatorios: list[str] = []
    if not o.titulo or o.preco <= 0:
        eliminatorios.append("sem_titulo_ou_preco")
    if any(t in texto for t in _TERMOS_USADO):
        eliminatorios.append("produto_nao_novo")
    if any(t in texto for t in _TERMOS_ULTRAPASSADO):
        eliminatorios.append("tecnologia_ultrapassada")
    # Wallaci (23/12): so mouse/teclado realmente bons. Teclado so
    # mecanico (membrana e ruim, nao recomenda); mouse so gamer de
    # marca reconhecida, nao os que so tem formato e luzes.
    _MARCAS_MOUSE_GAMER = ("logitech", "razer", "hyperx", "corsair",
                           "steelseries", "redragon", "asus", "msi",
                           "alienware", "glorious", "zowie", "pulsar",
                           "lamzu", "attack shark", "mchose", "ajazz")
    if "teclado" in texto and ("mecanico" not in texto or not any(
            m in texto for m in _MARCAS_MOUSE_GAMER)):
        eliminatorios.append("teclado_nao_mecanico_bloqueado")
    if "mouse" in texto and not any(m in texto for m in _MARCAS_MOUSE_GAMER):
        eliminatorios.append("mouse_sem_marca_gamer_bloqueado")
    # Wallaci (23/12): panela eletrica nao precisa -- repetiu demais.
    if "panela eletrica" in texto or "panela de arroz" in texto:
        eliminatorios.append("panela_eletrica_bloqueada")
    generico = any(t in texto for t in _TERMOS_GENERICOS)
    acessorio_generico = any(t in texto for t in _TERMOS_ACESSORIO_GENERICO)
    if acessorio_generico and not marca and not marca_pref:
        eliminatorios.append("acessorio_generico_bloqueado")
    elif generico and not marca and not marca_pref:
        excepcional = (o.nota or 0) >= 4.8 and (o.vendidos or 0) >= 5000
        if not excepcional:
            eliminatorios.append("sem_marca_qualidade")
    if o.nota is not None and o.nota < cfg.nota_min:
        eliminatorios.append("nota_abaixo_da_minima")
    if o.vendidos is not None and o.vendidos < cfg.vendidos_min:
        eliminatorios.append("vendidos_abaixo_do_minimo")
    if desconto > cfg.desconto_max:
        eliminatorios.append("desconto_acima_do_maximo")
    # Relevancia: fora do catalogo e sem marca confiavel nao e produto
    # do KW Promos, venha de grupo, aba ou busca.
    if not achado and not marca and categoria in ("Outros", "", None) \
            and getattr(o, "fonte_aba", None) not in ("relampago", "imbativeis"):
        eliminatorios.append("fora_do_catalogo_sem_marca")

    # --- Score 0-100 ---
    # Preco real (30): desconto vs minimo da categoria, com teto de
    # evidencia sem historico e leitura da mediana com historico.
    hist = historico or {}
    mediana = hist.get("mediana_30d") or hist.get("mediana")
    menor = hist.get("menor_30d") or hist.get("menor")
    observacoes = int(hist.get("observacoes") or 0)
    artificial = bool(
        mediana and o.preco_antigo and observacoes >= 3
        and o.preco_antigo > mediana * 1.35
        and efetivo >= mediana * 0.95)
    if desconto > 0:
        pontos_preco = 30.0 * min(1.0, desconto / (desconto_min * 2.2))
    else:
        pontos_preco = 8.0 if getattr(o, "fonte_aba", None) == "imbativeis" \
            or getattr(o, "fonte_hub", None) else 5.0
    if observacoes >= 3 and mediana:
        desconto_real = (1 - efetivo / mediana) * 100
        if menor and efetivo <= menor * 1.02:
            pontos_preco = 30.0  # menor preco observado: excepcional
        elif desconto_real > 0:
            pontos_preco = max(pontos_preco, 30.0 * min(
                1.0, desconto_real / (desconto_min * 1.5)))
        else:
            pontos_preco = min(pontos_preco, 10.0)  # acima da mediana
        if artificial:
            pontos_preco = min(pontos_preco, 6.0)
    else:
        teto_evidencia = 22.0 if prioridade == "otimo_preco" else 26.0
        pontos_preco = min(pontos_preco, teto_evidencia)

    # Demanda (20): vendidos comprovados; sem numero, a fonte e proxy
    # fraca (hub mais vendidos/grupo/aba), nunca numero inventado.
    if o.vendidos:
        pontos_demanda = min(20.0, 2.0 + math.log10(o.vendidos + 1) * 4.0)
    elif getattr(o, "fonte_hub", None) == "mais_vendidos":
        pontos_demanda = 10.0
    elif getattr(o, "fonte_grupo", None):
        pontos_demanda = 8.0
    elif getattr(o, "fonte_hub", None) or getattr(o, "fonte_aba", None):
        pontos_demanda = 7.0
    else:
        pontos_demanda = 3.0

    if marca_pref:
        pontos_marca = 15.0
    elif marca:
        pontos_marca = 12.0
    elif getattr(o, "loja_oficial", False):
        pontos_marca = 10.0
    elif generico or acessorio_generico:
        pontos_marca = 0.0
    else:
        pontos_marca = 3.0

    pontos_categoria = {"alta": 15.0, "normal": 10.0,
                        "otimo_preco": 7.0, "bloqueado": 0.0}.get(
                            prioridade, 4.0)
    if not achado and categoria in ("Outros", "", None):
        pontos_categoria = 4.0
    # Teste 23/12 (Wallaci): geral, nao so moda/beleza; mas casa
    # "sem graca" (panela eletrica e afins) so passa se excepcional.
    if categoria in ("Moda", "Beleza", "Calçados"):
        pontos_categoria = min(20.0, pontos_categoria + 5.0)
    if categoria in ("Cozinha", "Eletroportáteis",
                     "Eletrodomésticos grandes", "Móveis",
                     "Utilidades", "Limpeza doméstica"):
        pontos_categoria = max(0.0, pontos_categoria - 8.0)

    if o.nota is not None:
        pontos_avaliacao = max(0.0, min(10.0, (o.nota - 3.5) * 6.67))
    else:
        pontos_avaliacao = 4.0  # ausente: neutro baixo, nao inventado

    pontos_cupom = 0.0
    if o.cupom:
        pontos_cupom = 5.0
    elif getattr(o, "cupom_afiliado", False):
        pontos_cupom = 4.0
    if getattr(o, "ganhos_extras_pct", None):
        pontos_cupom = max(pontos_cupom,
                           min(5.0, float(o.ganhos_extras_pct) / 6.0))
    if cupons and kw_cupons and pontos_cupom < 4.0:
        try:
            if kw_cupons.bonus_cupom(cupons, o.preco, loja=o.loja,
                                     titulo=o.titulo,
                                     categoria=categoria, url=o.url) > 0:
                pontos_cupom = 4.0
        except Exception:
            pass

    criterios = {
        "preco": round(pontos_preco, 1),
        "demanda": round(pontos_demanda, 1),
        "marca": round(pontos_marca, 1),
        "categoria": round(pontos_categoria, 1),
        "avaliacoes": round(pontos_avaliacao, 1),
        "cupom": round(pontos_cupom, 1),
        "fontes": round(_fontes_confirmacao(o), 1),
    }
    total = round(min(100.0, sum(criterios.values())), 1)
    minimo = SCORE_MINIMO_PRIORIDADE.get(prioridade, 75)
    faixa = ("excepcional" if total >= 85 else "boa" if total >= 70
             else "monitorar" if total >= 55 else "nao_publicar")
    desconto_real_ok = bool(
        observacoes >= 3 and mediana
        and (1 - efetivo / mediana) * 100 >= desconto_min)
    motivo_descarte = None
    if eliminatorios:
        estado = "descartar"
        motivo_descarte = eliminatorios[0]
    elif total < 55:
        estado = "descartar"
        motivo_descarte = "score_abaixo_de_55"
    elif artificial or desconto < desconto_min and not desconto_real_ok \
            or total < max(65, minimo):
        estado = "monitorar"
    else:
        estado = "publicar"
    return {
        "total": total, "criterios": criterios, "estado": estado,
        "faixa": faixa, "prioridade": prioridade, "categoria": categoria,
        "score_minimo": minimo, "desconto_min_categoria": desconto_min,
        "desconto": round(desconto, 1), "eliminatorios": eliminatorios,
        "motivo_descarte": motivo_descarte,
        "desconto_artificial": artificial,
        "historico_observacoes": observacoes,
    }


def score_qualidade(o: "Oferta", cupons=None, historico=None) -> float:
    """Score comercial 0-100 (curadoria nova). Grupo vale ate 5 pts
    de confirmacao de fonte; o +200 antigo saiu."""
    return avaliar_curadoria(o, cupons=cupons, historico=historico)["total"]


def curadoria_antiga_entra(o: "Oferta", cfg=None) -> bool:
    """A oferta entraria na curadoria antiga? So para comparar no log
    quantas entravam antes/depois, sem postar nada a mais."""
    cfg = cfg or AutoConfig()
    if not o.titulo or o.preco <= 0 or o.desconto < cfg.desconto_min:
        return False
    de_grupo = bool(getattr(o, "fonte_grupo", None))
    de_aba = bool(getattr(o, "fonte_aba", None)
                  or getattr(o, "fonte_hub", None))
    if cfg.exigir_nota_vendidos and not de_grupo and not de_aba:
        if o.nota is None or o.vendidos is None:
            return False
    if o.nota is not None and o.nota < cfg.nota_min:
        return False
    if o.vendidos is not None and o.vendidos < cfg.vendidos_min:
        return False
    return True


@dataclass
class AutoConfig:
    desconto_min: float = 20.0
    desconto_max: float = 80.0
    nota_min: float = 4.3
    vendidos_min: int = 20
    exigir_nota_vendidos: bool = True
    exigir_qualidade: bool = True
    intervalo_minutos: float = 15.0
    hora_inicio: int = 8
    hora_fim: int = 22
    limite_dia: int = 0  # 0 = sem limite
    paginas: int = 7  # ofertas + ate 6 buscas, em rodizio
    limite_scan: int = 240  # candidatos por varredura (ofertas e diversa)
    scrolls_ofertas: int = 3  # aba "Todas as ofertas" carrega mais cartoes
    abas_ofertas: bool = True  # relampago + imbatíveis + todas
    usar_hub: bool = True  # hub de afiliados (Produtos selecionados)
    scrolls_hub: int = 4
    repor_abaixo_de: int = 25
    max_tentativas: int = 2
    validade_horas: float = 12.0
    revalidar_preco: bool = True
    # Teste de cupom no carrinho antes de postar (so o cupom do post, ML).
    testar_cupom: bool = True
    # Interruptor geral de cupom (Wallaci 22/12: pausar cupom sem
    # parar o automatico). Desligado: nao busca por cupom, nao
    # testa no carrinho e nao anuncia codigo nenhum.
    cupons_ativos: bool = False  # Wallaci 24/12: nao postar com cupom
    cupom_teste_cache_horas: float = 6.0
    # Sem validade escrita, cupom vive 48h da ultima vez visto.
    cupom_sem_validade_horas: float = 48.0
    usar_buscas_catalogo: bool = False  # teste 23/12: sem palavras-chave/catalogo
    # Buscas editadas no painel (Configuracoes): lista de termos que
    # SUBSTITUI o SEARCH_QUERIES do .env sem tocar no .env.
    # None = usa o .env; [] = nenhuma busca por termo.
    buscas_editadas: list | None = None
    # Diversidade: teto de pendentes por categoria/marca na fila. Sem isso
    # uma categoria com muita oferta (fones) ocupa a fila inteira.
    max_pendentes_categoria: int = 6
    max_pendentes_marca: int = 4
    usar_amazon: bool = True
    usar_shopee: bool = True
    # Ofertas dos grupos monitorados = fonte principal; busca propria
    # (hub/abas/catalogo/Amazon/Shopee) so complementa quando a fila de
    # grupo esta abaixo da meta. Oferta de grupo envelhece rapido.
    usar_ofertas_grupo: bool = True
    busca_propria_complemento: bool = True
    # Fontes da busca propria: "cinco_abas" (padrao, pedido do operador
    # 2026-12-21) = so hub Ganhos extras + Mais vendidos e as 3 abas de
    # ofertas (Todas/Relampago/Imbativeis), sem buscas de catalogo nem
    # Amazon/Shopee. "completa" = comportamento anterior inteiro.
    # Grupos monitorados nao sao busca: seguem fonte principal nos dois.
    fontes_busca: str = "cinco_abas"
    ofertas_grupo_meta_fila: int = 10
    ofertas_grupo_validade_horas: float = 6.0
    ofertas_grupo_limite_captura: int = 60
    # Filtro "chega antes do Natal" (integracao 2026-12-22):
    # desligado por padrao; ligado, busca corta sem evidencia de
    # entrega ate a data limite e a fila nao posta sem evidencia.
    so_entrega_antes_limite: bool = False
    entrega_limite: str = ""  # AAAA-MM-DD; vazio = 24/12 do ano
    # Modo campanha (integracao 2026-12-22): desligado por padrao.
    campanha_ativa: bool = False
    campanha_nome: str = ""
    campanha_inicio: str = ""  # AAAA-MM-DD, vazio = sem data
    campanha_fim: str = ""
    campanha_intervalo_minutos: float = 5.0  # minimo travado: 3
    campanha_hora_inicio: float | None = None  # janela propria, opcional
    campanha_hora_fim: float | None = None
    campanha_avisos: bool = True
    campanha_aviso_intervalo_minutos: float = 60.0  # no maximo 1 por hora
    campanha_aviso_desconto_min: float = 20.0  # "codigo novo forte"
    campanha_aviso_valor_min: float = 30.0
    db_path: Path = DB_PADRAO


def _modo_cinco_abas(cfg) -> bool:
    return getattr(cfg, "fontes_busca", "cinco_abas") != "completa"


_KIT_UNIDADES = r"(?:unidades?|unid\.?|pares|pe[cç]as|itens|frascos|potes|caixas|pacotes|rolos|sach[eê]s)"
_KIT_NAO_QTD = r"(?:ml|l|kg|g|mg|cm|mm|m|mah|v|w|gb|tb|pol|polegadas|tamanhos?)"


def quantidade_kit(titulo: str) -> int | None:
    """Quantidade do kit lida do titulo, so quando esta clara.

    Aceita "Kit 6 Pares", "kit com 12", "3 unidades", "pack com 12".
    Tamanho/medida nao vira quantidade: "500ml", "39-43", "6L",
    "220v" ficam de fora (sem palavra de unidade nem kit/pack
    colado no numero, e numero seguido de unidade de medida corta).
    Adaptado de kwpromos/mensagem.py (sistema do Wallaci).
    """
    texto = " " + re.sub(r"\s+", " ", (titulo or "").lower()) + " "
    padroes = [
        rf"\b(?:kit|pack|combo|conjunto)\s+(?:com\s+)?(\d{{1,3}})\s*{_KIT_UNIDADES}?\b",
        rf"\b(\d{{1,3}})\s*{_KIT_UNIDADES}\b",
        rf"\b(?:kit|pack|combo|conjunto)\s+de\s+(\d{{1,3}})\b",
    ]
    for padrao in padroes:
        m = re.search(padrao, texto)
        if not m:
            continue
        qtd = int(m.group(1))
        resto = texto[m.end():m.end() + 12]
        if re.match(rf"\s*{_KIT_NAO_QTD}\b", resto):
            continue
        if 2 <= qtd <= 100:
            return qtd
    return None


def preco_por_unidade(titulo: str, preco: float) -> float | None:
    qtd = quantidade_kit(titulo)
    if not qtd or not preco or preco <= 0:
        return None
    return round(preco / qtd, 2)


def titulo_curto(titulo: str, limite: int = 90) -> str:
    """Titulo no mesmo limite para todas as lojas, corte limpo em
    palavra inteira (nunca no meio da palavra)."""
    limpo = re.sub(r"\s+", " ", (titulo or "")).strip(" |,-")
    if len(limpo) <= limite:
        return limpo
    corte = limpo[:limite].rsplit(" ", 1)[0].rstrip(" |,-")
    return corte or limpo[:limite]


def link_curto_loja(o: Oferta) -> str:
    """Link na forma curta oficial da loja. Amazon vira
    /dp/CODIGO?tag=... (sem slug nem parametro extra); ML ja sai
    meli.la do gerador oficial e Shopee ja e o link curto do feed."""
    link = o.link_afiliado or ""
    m = re.search(r"amazon\.com\.br/(?:[^?#]*/)?(?:dp|gp/product)/([A-Z0-9]{10})",
                  link)
    if m:
        tag = re.search(r"[?&]tag=([^&]+)", link)
        curto = f"https://www.amazon.com.br/dp/{m.group(1)}"
        if tag:
            curto += f"?tag={tag.group(1)}"
        return curto
    return link


def normalizar_parcelamento(texto: str | None) -> str | None:
    """Parcelamento no formato aprovado, "sem juros" explicito.
    Adaptado de kwpromos/mensagem.py (sistema do Wallaci)."""
    if not texto:
        return None
    limpo = re.sub(r"\s+", " ", texto).strip().strip(".,;")
    limpo = re.sub(r"^(?:em\s+at[eé]\s+|at[eé]\s+)", "", limpo, flags=re.I)
    m = re.search(
        r"(\d{1,2})\s*x\s*(sem juros)?\s*(?:de\s+)?(R\$\s*[\d.]+(?:\s*,\s*\d{2})?)?"
        r"\s*(sem juros)?", limpo, flags=re.I)
    if m and (m.group(3) or m.group(2) or m.group(4)):
        valor = (" de " + m.group(3).replace(" , ", ",")) if m.group(3) else ""
        juros = " sem juros" if (m.group(2) or m.group(4)
                                 or "sem juros" in limpo.lower()) else ""
        return f"{m.group(1)}x{valor}{juros}"
    return limpo or None


def _url_ativacao_segura(url: str | None) -> str | None:
    """Link direto de ativacao do ML; link geral da aba Cupons nao
    vale (cliente nao tem que procurar cupom)."""
    texto = str(url or "").strip()
    m = re.match(r"https://(?:www\.)?mercadolivre\.com\.br/cupons/[^\s?#]+",
                 texto)
    return texto if m else None


def montar_mensagem(o: Oferta, disclosure: str = "",
                    cfg: AutoConfig | None = None) -> str:
    """Formato aprovado pelo Wallaci, identico para ML/Amazon/Shopee:

    🚨 titulo curto (ate 90, corte em palavra inteira)
    (branco)
    ❌ ~de R$ X~ | 🔥 *por R$ Y[sufixo]* [(R$ Z / unid)] 🔥
    💳 parcelamento (some com preco final de cupom)
    🎟️ cupom provado / ativacao com link direto (um por mensagem)
    selo de entrega so com evidencia
    (branco)
    🔗 link curto oficial

    Sem disclosure, sem #publi, sem linha de loja, sem chamada
    extra. O parametro disclosure fica so por compatibilidade de
    chamada e e ignorado neste caminho (motor legado main.py /
    formatter.py nao e afetado).
    """
    del disclosure
    if not o.link_afiliado:
        raise ValueError("Oferta sem link de afiliado: converter antes de montar a mensagem.")
    titulo = titulo_curto(o.titulo)
    com_cupom = bool(o.cupom and o.cupom_preco_final)
    preco_anunciado = o.cupom_preco_final if com_cupom else o.preco
    sufixo = " com cupom" if com_cupom else (
        " no Pix" if getattr(o, "preco_pix", False) else "")
    por_unidade = preco_por_unidade(o.titulo, preco_anunciado)
    unidade = f" ({reais(por_unidade)} / unid)" if por_unidade else ""
    linhas = [f"🚨 {titulo}", ""]
    if o.preco_antigo and o.desconto > 0:
        linhas.append(
            f"❌ ~de {reais(o.preco_antigo)}~ | "
            f"🔥 *por {reais(preco_anunciado)}{sufixo}*{unidade} 🔥")
    else:
        linhas.append(f"🔥 *por {reais(preco_anunciado)}{sufixo}*{unidade} 🔥")
    parcelamento = normalizar_parcelamento(o.parcelamento)
    if parcelamento and not com_cupom:
        linhas.append(f"💳 {parcelamento}")
    if o.cupom:
        # Um cupom por mensagem; preco so baixa com preco final
        # provado (com_cupom). Sem prova de preco, anuncia o codigo
        # sem baixar o preco.
        linhas.append(f"🎟️ Use o cupom *{o.cupom}* no carrinho (pode esgotar)")
    else:
        nome_ativacao = getattr(o, "cupom_ativacao", None)
        url_ativacao = _url_ativacao_segura(
            getattr(o, "cupom_ativacao_url", None))
        if nome_ativacao and url_ativacao:
            nome = re.sub(r"\s+", " ", str(nome_ativacao)).strip()
            metade = re.match(r"^(.+?)\s+cupom\s+\1$", nome, re.I)
            if metade:
                nome = metade.group(1).strip()
            linhas.append(
                f"🎟️ Cupom *{nome}*: {url_ativacao} "
                "(ative na sua conta e confira no carrinho)")
    if kw_entrega is not None:
        selo = kw_entrega.selo_entrega(o, cfg)
        if selo:
            linhas.append(selo)
    linhas += ["", f"🔗 {link_curto_loja(o)}"]
    return "\n".join(linhas)

# --- Dedup forte: mesmo produto por qualquer fonte -----------------------
JANELA_REPETIDO_DIAS = 7
QUEDA_REPETIDO = 0.15  # so volta antes com queda comprovada de 15%+

_CORES = {"preto", "preta", "branco", "branca", "cinza", "prata", "dourado",
          "dourada", "azul", "vermelho", "vermelha", "verde", "rosa", "roxo",
          "roxa", "amarelo", "amarela", "laranja", "marrom", "bege", "nude",
          "grafite", "chumbo", "vinho", "lilas", "turquesa", "colorido",
          "black", "white", "gray", "grey", "silver", "gold", "blue", "red",
          "green", "pink", "purple", "yellow", "orange", "brown"}
_VARIACAO = {"tamanho", "tam", "cor", "voltagem", "bivolt", "127v", "220v",
             "110v", "127", "220", "110", "volts", "volt", "v", "p", "m",
             "g", "gg", "xg", "pp", "unissex", "masculino", "feminino"}


def id_produto(url: str | None, loja: str | None = None) -> str | None:
    """ID estavel do produto na URL canonica: MLB..., ASIN, Shopee.

    Mesmo produto via grupo/busca/hub chega com URL diferente (slug,
    parametros, /p/ x anuncio), mas o ID e o mesmo."""
    texto = str(url or "")
    m = re.search(r"\bMLB-?(\d{6,})\b", texto, re.I)
    if m:
        return f"mlb{m.group(1)}"
    m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})\b", texto, re.I)
    if m:
        return f"asin{m.group(1).upper()}"
    m = re.search(r"(?:-i\.|/product/)(\d+)\.(\d+)", texto)
    if m:
        return f"shopee{m.group(1)}.{m.group(2)}"
    return None


def titulo_chave(titulo: str | None) -> str:
    """Titulo sem variacao (cor/tamanho/voltagem/numero de grade solto),
    para 'Tenis Nike Court 41 Preto' casar com '... 42 Branco'."""
    tokens = []
    for tok in re.findall(r"[a-z0-9]+", _normalizar(titulo or "")):
        if tok in _CORES or tok in _VARIACAO:
            continue
        if tok.isdigit() and 33 <= int(tok) <= 47 and len(tok) == 2:
            continue  # grade de calcado/roupa solta
        tokens.append(tok)
    return " ".join(tokens)


def imagem_chave(imagem: str | None) -> str | None:
    """Identidade da foto: nome do arquivo sem tamanho/query."""
    texto = str(imagem or "").split("?")[0].rstrip("/")
    nome = texto.rsplit("/", 1)[-1].lower()
    nome = re.sub(r"\.(webp|jpg|jpeg|png)$", "", nome)
    nome = re.sub(r"^(d_q_np_|d_np_|o_|s_)", "", nome)
    nome = re.sub(r"-(ab|f|o|s|v)$", "", nome)
    return nome or None


def _mesmo_produto(a_id, a_titulo, a_imagem, b_id, b_titulo, b_imagem) -> str | None:
    """Motivo do casamento ('id'|'imagem'|'titulo') ou None."""
    if a_id and b_id and a_id == b_id:
        return "id"
    if a_imagem and b_imagem and a_imagem == b_imagem:
        return "imagem"
    ta, tb = set((a_titulo or "").split()), set((b_titulo or "").split())
    # Mesmo modelo (PAF15C, G403...) em anuncios diferentes = mesmo
    # produto, mesmo com titulo bem diferente (23/12, fritadeira 2x).
    def _modelos(tokens):
        # Volume/medida nao e modelo: 100ml casava perfume com
        # protetor solar (23/12). Modelo de verdade mistura
        # letras e numeros sem ser unidade.
        unidades = ("ml", "l", "g", "kg", "cm", "mm", "m", "w",
                    "v", "hz", "fps", "un", "pcs", "pol")
        def _modelo(t):
            if len(t) < 4 or not any(c.isalpha() for c in t) \
                    or not any(c.isdigit() for c in t):
                return False
            if any(t.endswith(u) and t[:-len(u)].isdigit()
                   for u in unidades):
                return False
            if t.startswith("fps") and t[3:].isdigit():
                return False
            return sum(c.isalpha() for c in t) >= 2
        return {t for t in tokens if _modelo(t)}
    if _modelos(ta) & _modelos(tb):
        return "modelo"
    if ta and tb:
        if ta == tb:
            return "titulo"
        if len(ta & tb) / max(1, len(ta | tb)) >= 0.75:
            return "titulo_parecido"
    return None


def _quando(epoch) -> str:
    try:
        return datetime.fromtimestamp(float(epoch)).strftime("%d/%m %H:%M")
    except Exception:
        return "data desconhecida"


class Fila:
    """Fila propria em SQLite: nao mexe no promos.db do motor estrito."""

    def __init__(self, db_path: Path | str = DB_PADRAO):
        self.db_path = Path(db_path)
        self._con = sqlite3.connect(self.db_path)
        self._con.execute(
            """CREATE TABLE IF NOT EXISTS ofertas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL UNIQUE,
                dados TEXT NOT NULL,
                status TEXT NOT NULL,
                preco REAL NOT NULL,
                criada_em REAL NOT NULL,
                postada_em REAL
            )""")
        self._con.execute(
            "CREATE TABLE IF NOT EXISTS meta ("
            " chave TEXT PRIMARY KEY, valor TEXT NOT NULL)")
        # Historico de postagens: sobrevive a linha da fila ser reusada
        # (adicionar zera postada_em) e e a base do dedup de 7 dias.
        # Incerta entra aqui tambem: conta como postada ate o operador
        # conferir que nao chegou (reativar).
        self._con.execute(
            """CREATE TABLE IF NOT EXISTS postagens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                oferta_id INTEGER,
                chave_id TEXT,
                titulo TEXT NOT NULL,
                titulo_chave TEXT NOT NULL,
                imagem_chave TEXT,
                preco REAL NOT NULL,
                status TEXT NOT NULL,
                postada_em REAL NOT NULL
            )""")
        # Historico de precos proprio, desde a primeira coleta: toda
        # observacao (busca, grupo, revalidacao) entra aqui. Uso
        # progressivo: comparacao dia 1, tendencia 7d, mediana/menor
        # 30d, desconto artificial 90d+. Nada e inventado: sem
        # observacao, sem historico.
        self._con.execute(
            """CREATE TABLE IF NOT EXISTS historico_precos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chave_id TEXT,
                titulo_chave TEXT NOT NULL,
                titulo TEXT NOT NULL,
                loja TEXT NOT NULL,
                preco REAL NOT NULL,
                preco_antigo REAL,
                fonte TEXT,
                observado_em REAL NOT NULL
            )""")
        self._con.commit()
        self._backfill_postagens()

    def _backfill_postagens(self) -> None:
        """Postadas/incertas antigas (sem historico) entram no dedup."""
        linhas = self._con.execute(
            "SELECT id, dados, status, preco, criada_em, postada_em"
            " FROM ofertas WHERE status IN ('postada', 'incerta')").fetchall()
        for id_, dados, status, preco, criada_em, postada_em in linhas:
            quando = postada_em or criada_em
            existe = self._con.execute(
                "SELECT 1 FROM postagens WHERE oferta_id = ?"
                " AND ABS(postada_em - ?) < 1", (id_, quando)).fetchone()
            if existe:
                continue
            try:
                o = Oferta(**json.loads(dados))
            except Exception:
                continue
            self._con.execute(
                "INSERT INTO postagens (oferta_id, chave_id, titulo,"
                " titulo_chave, imagem_chave, preco, status, postada_em)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (id_, id_produto(o.url, o.loja), o.titulo,
                 titulo_chave(o.titulo), imagem_chave(o.imagem),
                 preco or o.preco, status, quando))
        self._con.commit()

    def registrar_postagem(self, o: Oferta, status: str,
                           quando: float | None = None) -> None:
        quando = time.time() if quando is None else quando
        self._con.execute(
            "INSERT INTO postagens (oferta_id, chave_id, titulo,"
            " titulo_chave, imagem_chave, preco, status, postada_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (o.id, id_produto(o.url, o.loja), o.titulo,
             titulo_chave(o.titulo), imagem_chave(o.imagem),
             o.preco, status, quando))
        self._con.commit()

    def registrar_observacao(self, o: Oferta, fonte: str | None = None,
                             agora: float | None = None) -> None:
        """Grava o preco observado (historico desde a 1a coleta)."""
        if not o.titulo or not o.preco or o.preco <= 0:
            return
        fonte = fonte or (f"grupo:{o.fonte_grupo}" if o.fonte_grupo
                          else o.fonte_hub and f"hub:{o.fonte_hub}"
                          or o.fonte_aba and f"aba:{o.fonte_aba}"
                          or "busca")
        self._con.execute(
            "INSERT INTO historico_precos (chave_id, titulo_chave, titulo,"
            " loja, preco, preco_antigo, fonte, observado_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (id_produto(o.url, o.loja), titulo_chave(o.titulo), o.titulo,
             o.loja, o.preco, o.preco_antigo, fonte,
             time.time() if agora is None else agora))
        self._con.commit()

    def historico_precos(self, o: Oferta,
                         agora: float | None = None) -> dict:
        """Resumo do historico do produto: observacoes, mediana e
        menor de 30d, mediana de 90d, tendencia de 7d. Confianca
        cresce com observacoes; sem dados, dict vazio honesto."""
        import statistics
        agora = time.time() if agora is None else agora
        meu_id = id_produto(o.url, o.loja)
        minha_chave = titulo_chave(o.titulo)
        linhas = self._con.execute(
            "SELECT chave_id, titulo_chave, preco, observado_em"
            " FROM historico_precos WHERE observado_em >= ?"
            " ORDER BY observado_em", (agora - 180 * 24 * 3600,)).fetchall()
        obs = [(preco, quando) for chave_id, chave, preco, quando in linhas
               if (meu_id and chave_id == meu_id)
               or _mesmo_produto(None, minha_chave, None, None, chave, None)]
        if not obs:
            return {"observacoes": 0}
        def resumo(dias):
            precos = [pr for pr, q in obs if q >= agora - dias * 24 * 3600]
            if not precos:
                return None, None, 0
            return statistics.median(precos), min(precos), len(precos)
        mediana30, menor30, n30 = resumo(30)
        mediana90, _menor90, n90 = resumo(90)
        mediana7, _menor7, n7 = resumo(7)
        return {"observacoes": len(obs), "observacoes_30d": n30,
                "mediana_30d": mediana30, "menor_30d": menor30,
                "mediana_90d": mediana90, "observacoes_90d": n90,
                "mediana_7d": mediana7, "observacoes_7d": n7,
                "ultimo_preco": obs[-1][0]}

    def monitorando(self, limite: int = 200) -> list[Oferta]:
        """Produto bom, preco comum: vigiado, fora da ordem de postagem."""
        ofertas = self._linhas("monitorando", 500)
        ofertas.sort(key=lambda o: score_qualidade(o), reverse=True)
        return ofertas[:limite]

    def reavaliar_monitorando(self, cfg=None, log=None,
                              agora: float | None = None) -> int:
        """Monitorando sobe para pendente quando preco/score passam
        (queda observada no historico ou na propria oferta)."""
        promovidas = 0
        for o in self._linhas("monitorando", 500):
            hist = self.historico_precos(o, agora=agora)
            avaliacao = avaliar_curadoria(o, cfg, historico=hist)
            o.estado_curadoria = avaliacao["estado"]
            o.score_curadoria = avaliacao["total"]
            o.criterios_curadoria = avaliacao["criterios"]
            if avaliacao["estado"] == "publicar":
                o.status = "pendente"
                promovidas += 1
                logar_oferta(
                    log, o,
                    f"saiu do monitoramento: score {avaliacao['total']}/100 "
                    f">= minimo {avaliacao['score_minimo']} "
                    f"({avaliacao['prioridade']}), pronta para postar",
                    getattr(o, "fonte_grupo", None))
            elif avaliacao["estado"] == "descartar":
                o.status = "recusada"
                o.ultimo_erro = avaliacao["motivo_descarte"]
            self.atualizar(o)
        return promovidas

    def repetido(self, o: Oferta, agora: float | None = None,
                 ignorar_oferta_id: int | None = None) -> dict | None:
        """Mesmo produto postado/incerto nos ultimos 7 dias?

        Retorna None se livre; dict com bloqueado=True, ou
        bloqueado=False + liberado_por_queda quando caiu 15%+."""
        if getattr(o, "reativada_conferida", False):
            return None  # operador conferiu: nao chegou, pode esta linha
        agora = time.time() if agora is None else agora
        corte = agora - JANELA_REPETIDO_DIAS * 24 * 3600
        meu_id = id_produto(o.url, o.loja)
        minha_chave = titulo_chave(o.titulo)
        minha_imagem = imagem_chave(o.imagem)
        linhas = self._con.execute(
            "SELECT oferta_id, chave_id, titulo, titulo_chave,"
            " imagem_chave, preco, status, postada_em FROM postagens"
            " WHERE postada_em >= ? ORDER BY postada_em DESC",
            (corte,)).fetchall()
        for oferta_id, chave_id, titulo, chave, img, preco, status, quando in linhas:
            if ignorar_oferta_id is not None and oferta_id == ignorar_oferta_id \
                    and o.id is not None and oferta_id == o.id:
                continue
            motivo = _mesmo_produto(meu_id, minha_chave, minha_imagem,
                                    chave_id, chave, img)
            if not motivo:
                continue
            queda = (1 - o.preco / preco) if preco and o.preco else 0.0
            info = {"titulo_anterior": titulo, "quando": quando,
                    "preco_anterior": preco, "status_anterior": status,
                    "casamento": motivo, "queda": queda}
            if queda >= QUEDA_REPETIDO:
                return {**info, "bloqueado": False,
                        "liberado_por_queda": True}
            return {**info, "bloqueado": True}
        return None

    def duplicado_pendente(self, o: Oferta) -> Oferta | None:
        """Mesmo produto ja pendente (outra fonte/URL/titulo)?"""
        meu_id = id_produto(o.url, o.loja)
        minha_chave = titulo_chave(o.titulo)
        minha_imagem = imagem_chave(o.imagem)
        for outra in self._linhas("pendente", 500):
            if o.id is not None and outra.id == o.id:
                continue
            if outra.url == o.url:
                return outra
            if _mesmo_produto(meu_id, minha_chave, minha_imagem,
                              id_produto(outra.url, outra.loja),
                              titulo_chave(outra.titulo),
                              imagem_chave(outra.imagem)):
                return outra
        return None

    def log_repetido(self, log, o: Oferta, info: dict,
                     origem: str | None = None) -> None:
        if not log or not info:
            return
        if info.get("liberado_por_queda"):
            destino = (f"repetido LIBERADO por queda de "
                       f"{info['queda'] * 100:.0f}% (postado "
                       f"{_quando(info['quando'])} por "
                       f"{reais(info['preco_anterior'])}, agora "
                       f"{reais(o.preco)})")
        else:
            destino = (f"ignorada (repetido: ja postado "
                       f"{_quando(info['quando'])} como "
                       f"'{info['titulo_anterior'][:60]}' por "
                       f"{reais(info['preco_anterior'])}, casamento por "
                       f"{info['casamento']}, janela de "
                       f"{JANELA_REPETIDO_DIAS} dias sem queda de 15%+)")
        logar_oferta(log, o, destino, origem or getattr(o, "fonte_grupo", None))

    def proxima_rodada_busca(self) -> int:
        """Rodada do rodizio de buscas, persistida entre processos.

        Sem isso, cada clique em "Buscar ofertas" (processo novo) comecava
        na rodada 0 e pesquisava sempre as mesmas categorias primeiro.
        """
        linha = self._con.execute(
            "SELECT valor FROM meta WHERE chave = 'rodada_busca'").fetchone()
        rodada = int(linha[0]) if linha else 0
        self._con.execute(
            "INSERT INTO meta (chave, valor) VALUES ('rodada_busca', ?)"
            " ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (str(rodada + 1),))
        self._con.commit()
        return rodada

    def fechar(self):
        self._con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechar()

    def adicionar(self, o: Oferta, agora: float | None = None,
                  log=None) -> bool:
        """Entra se nova; repetido (qualquer fonte) so apos 7 dias ou
        queda comprovada de 15%+. Incerta conta como postada."""
        agora = time.time() if agora is None else agora
        linha = self._con.execute(
            "SELECT id, status, preco, postada_em, criada_em FROM ofertas"
            " WHERE url = ?", (o.url,)).fetchone()
        if linha and linha[1] == "pendente":
            return False
        if linha and linha[1] == "monitorando" and o.status == "monitorando":
            return False  # ja vigiado; preco novo entra pelo historico
        # Dedup forte contra historico (postada/incerta, qualquer URL).
        info = self.repetido(o, agora=agora)
        if info and info["bloqueado"]:
            self.log_repetido(log, o, info)
            return False
        if info and info.get("liberado_por_queda"):
            self.log_repetido(log, o, info)
        if not linha:
            dup = self.duplicado_pendente(o)
            if dup is not None:
                # Melhor promocao entre anuncios do mesmo produto:
                # se a nova e mais barata, ela toma o lugar na fila.
                if o.preco and dup.preco and o.preco < dup.preco:
                    dup.status = "recusada"
                    dup.ultimo_erro = "substituida_por_anuncio_mais_barato"
                    self.atualizar(dup)
                    logar_oferta(
                        log, o,
                        f"mesmo produto ja pendente por {reais(dup.preco)}; "
                        f"esta por {reais(o.preco)} toma o lugar (melhor "
                        f"promocao, posta so uma)",
                        getattr(o, "fonte_grupo", None))
                else:
                    logar_oferta(
                        log, o,
                        f"ignorada (repetido: mesmo produto ja pendente como "
                        f"'{dup.titulo[:60]}' por {reais(dup.preco)})",
                        getattr(o, "fonte_grupo", None))
                    return False
            o.criada_em = agora
            cur = self._con.execute(
                "INSERT INTO ofertas (url, dados, status, preco, criada_em,"
                " postada_em) VALUES (?, ?, ?, ?, ?, ?)",
                (o.url, json.dumps(asdict(o), ensure_ascii=False), o.status,
                 o.preco, o.criada_em, o.postada_em))
            o.id = cur.lastrowid
            self._con.commit()
            return True
        id_, status, preco_antigo_fila, postada_em, criada_em = linha
        if status in ("recusada", "expirada"):
            caiu = o.preco <= preco_antigo_fila * (1 - QUEDA_REPETIDO)
            if not caiu and agora - criada_em < 24 * 3600:
                return False
        # postada/incerta que passou no dedup: janela vencida ou queda.
        o.id = id_
        o.status = o.status if o.status in ("pendente", "monitorando") \
            else "pendente"
        o.tentativas = 0
        o.ultimo_erro = None
        o.criada_em = agora
        o.postada_em = None
        o.link_afiliado = None
        o.reativada_conferida = False
        self.atualizar(o)
        return True

    def _linhas(self, status: str, limite: int) -> list[Oferta]:
        linhas = self._con.execute(
            "SELECT id, dados FROM ofertas WHERE status = ?"
            " ORDER BY id LIMIT ?", (status, limite)).fetchall()
        ofertas = []
        for id_, dados in linhas:
            o = Oferta(**json.loads(dados))
            o.id = id_
            ofertas.append(o)
        return ofertas

    def _cupons_ativos(self) -> list:
        if not kw_cupons:
            return []
        try:
            with kw_cupons.Cupons(self.db_path) as loja_cupons:
                return loja_cupons.ativos()
        except Exception:
            return []

    def pendentes(self, limite: int = 50) -> list[Oferta]:
        """Ordem real de postagem (a mesma exibida na Curadoria/Descoberta).

        Diversidade forte, nao so penalidade: no maximo 2 da mesma
        categoria entre as 10 primeiras, nunca 3 seguidas da mesma
        categoria e nunca 2 seguidas da mesma marca, sempre que houver
        alternativa na fila. Dentro do que as regras permitem, vale o
        score (com penalidade crescente por categoria/marca ja escolhida,
        para intercalar o resto da fila tambem). Se a fila so tiver uma
        categoria/marca, as regras relaxam em camadas em vez de travar.
        """
        ofertas = self._linhas("pendente", 500)
        # Encomenda de cliente fura a ordem: pedido esperando nao
        # fica enterrado atras do score/diversidade.
        encomendas = [o for o in ofertas
                      if getattr(o, "fonte_encomenda", None)]
        if encomendas:
            resto = [o for o in ofertas if o not in encomendas]
            return (encomendas + self._ordenar_pendentes(resto, limite))[:limite]
        return self._ordenar_pendentes(ofertas, limite)

    def _ordenar_pendentes(self, ofertas, limite: int) -> list[Oferta]:
        # Mesmo produto em varios anuncios na fila: so a melhor
        # promocao (menor preco) concorre; as outras esperam fora.
        melhores: dict[str, Oferta] = {}
        sem_chave = []
        for o in ofertas:
            modelos = {t for t in titulo_chave(o.titulo).split()
                       if len(t) >= 4 and any(c.isalpha() for c in t)
                       and any(c.isdigit() for c in t)}
            if not modelos:
                sem_chave.append(o)
                continue
            chave = sorted(modelos)[0]
            atual = melhores.get(chave)
            if atual is None:
                melhores[chave] = o
            elif (o.preco or 9e9) < (atual.preco or 9e9):
                # Descarta o restante (Wallaci, 23/12): so fica o
                # anuncio de menor preco do mesmo produto.
                atual.status = "recusada"
                atual.ultimo_erro = "duplicado_descartado_menor_preco"
                self.atualizar(atual)
                melhores[chave] = o
            else:
                o.status = "recusada"
                o.ultimo_erro = "duplicado_descartado_menor_preco"
                self.atualizar(o)
        ofertas = sem_chave + list(melhores.values())
        # Teclado de membrana ja na fila tambem sai (Wallaci, 23/12).
        limpas = []
        for o in ofertas:
            t = _normalizar(o.titulo or "")
            if ("teclado" in t and ("mecanico" not in t or not any(
                    m in t for m in ("logitech", "razer", "hyperx",
                                     "corsair", "steelseries", "redragon",
                                     "asus", "msi", "alienware", "glorious",
                                     "zowie", "pulsar", "lamzu",
                                     "attack shark", "mchose", "ajazz")))) or (
                    "mouse" in t and not any(
                        m in t for m in ("logitech", "razer", "hyperx",
                                         "corsair", "steelseries",
                                         "redragon", "asus", "msi",
                                         "alienware", "glorious", "zowie",
                                         "pulsar", "lamzu", "attack shark",
                                         "mchose", "ajazz"))):
                o.status = "recusada"
                o.ultimo_erro = "mouse_teclado_sem_qualidade_bloqueado"
                self.atualizar(o)
            else:
                limpas.append(o)
        ofertas = limpas
        cupons = self._cupons_ativos()
        info = {id(o): (score_qualidade(o, cupons), categoria_diversidade(o),
                        marca_diversidade(o)) for o in ofertas}
        # Ideia do Wallaci (23/12): se o ultimo post foi do mesmo tipo
        # (whey, creatina...), segura na fila e posta outro antes.
        tipos_recentes = []
        categorias_recentes = []
        lojas_recentes = []
        try:
            for (dados,) in self._con.execute(
                    "SELECT dados FROM ofertas WHERE status = 'postada'"
                    " ORDER BY postada_em DESC LIMIT 12"):
                _d = json.loads(dados)
                titulo_r = _d.get("titulo", "")
                lojas_recentes.append(_d.get("loja"))
                t = tipo_produto(titulo_r)
                if t:
                    tipos_recentes.append(t)
                categorias_recentes.append(
                    categoria_diversidade(Oferta(titulo=titulo_r, url="")))
        except Exception:
            tipos_recentes = []
            categorias_recentes = []
            lojas_recentes = []
        ordenadas: list[Oferta] = []
        por_categoria, por_marca, por_fonte = Counter(), Counter(), Counter()
        restantes = list(ofertas)

        def elegivel(o: Oferta, nivel: int) -> bool:
            _score, categoria, marca = info[id(o)]
            ultimas = [info[id(x)][1] for x in ordenadas[-2:]]
            if nivel <= 2 and len(ultimas) == 2 and ultimas == [categoria, categoria]:
                return False  # nunca 3 seguidas da mesma categoria
            if nivel == 0 and len(ordenadas) < 10 and por_categoria[categoria] >= 2:
                return False  # teto de 2 por categoria nas 10 primeiras
            if nivel <= 1 and marca and ordenadas \
                    and info[id(ordenadas[-1])][2] == marca:
                return False  # nunca 2 seguidas da mesma marca
            # Sem relaxar (Wallaci, 23/12): fila so com o tipo recem
            # postado = fila errada; segurar tudo faz o ciclo buscar
            # produtos novos em vez de repetir o tipo.
            tipo = tipo_produto(o.titulo)
            if tipo:
                # tipos_recentes vem do mais novo pro mais velho;
                # ordenadas e a fila na ordem de saida.
                if tipo in tipos_recentes[:10] or tipo in [
                        tipo_produto(x.titulo) for x in ordenadas[-9:]]:
                    return False  # mesmo tipo ha pouco: espera/busca
            # Categoria no maximo 2 nos ultimos 8 posts.
            if nivel <= 1 and categorias_recentes.count(categoria) >= 2:
                return False
            if nivel == 0 and marca:
                # Viabilidade: nao gastar os separadores cedo e sobrar um
                # bloco da mesma marca no fim (adjacencia forcada).
                restantes_marcas = Counter(
                    info[id(x)][2] for x in restantes
                    if x is not o and info[id(x)][2])
                if restantes_marcas:
                    total = sum(restantes_marcas.values())
                    marca_max, qtd_max = restantes_marcas.most_common(1)[0]
                    capacidade = total // 2 if marca_max == marca \
                        else (total + 1) // 2
                    if qtd_max > capacidade:
                        return False
            return True

        while restantes and len(ordenadas) < limite:
            # Sem tier de grupo (curadoria 2026-12-21): ordem e score
            # comercial 0-100 com diversidade; grupo vale ate 5 pts de
            # confirmacao de fonte dentro do score, nao o topo da fila.
            pool = restantes
            candidatas = []
            for nivel in (0, 1, 2, 3):
                candidatas = [o for o in pool if elegivel(o, nivel)]
                if candidatas:
                    break
            if not candidatas:
                break  # so sobrou tipo recem-postado: ciclo busca mais
            melhor = max(candidatas, key=lambda o: info[id(o)][0]
                         - 8 * por_categoria[info[id(o)][1]]
                         - 5 * (por_marca[info[id(o)][2]] if info[id(o)][2] else 0)
                         - 2 * por_fonte[o.loja])
            restantes.remove(melhor)
            ordenadas.append(melhor)
            por_categoria[info[id(melhor)][1]] += 1
            if info[id(melhor)][2]:
                por_marca[info[id(melhor)][2]] += 1
            por_fonte[melhor.loja] += 1
        return ordenadas

    def aplicar_teto_categoria(self, maximo: int, log=None) -> int:
        """Poda pendentes acima do teto por categoria, mantendo as de
        maior score. Corrige a fila ja acumulada (ex.: 30 fones) na
        proxima busca, sem esperar expirar. Retorna quantas sairam."""
        if maximo <= 0:
            return 0
        cupons = self._cupons_ativos()
        por_categoria: dict[str, list[Oferta]] = {}
        for o in self._linhas("pendente", 500):
            por_categoria.setdefault(categoria_diversidade(o), []).append(o)
        removidas = 0
        for ofertas in por_categoria.values():
            if len(ofertas) <= maximo:
                continue
            ofertas.sort(key=lambda o: score_qualidade(o, cupons), reverse=True)
            for o in ofertas[maximo:]:
                o.status = "recusada"
                o.ultimo_erro = "teto_categoria_excedente"
                self.atualizar(o)
                removidas += 1
                logar_oferta(log, o, "saiu da fila (poda: teto de "
                             "categoria excedente)",
                             getattr(o, "fonte_grupo", None))
        return removidas

    def atualizar(self, o: Oferta) -> None:
        self._con.execute(
            "UPDATE ofertas SET dados = ?, status = ?, preco = ?,"
            " criada_em = ?, postada_em = ? WHERE id = ?",
            (json.dumps(asdict(o), ensure_ascii=False), o.status, o.preco,
             o.criada_em, o.postada_em, o.id))
        self._con.commit()

    def expirar_velhas(self, validade_horas: float, agora: float | None = None,
                       validade_grupo_horas: float = 6.0, log=None) -> int:
        agora = time.time() if agora is None else agora
        corte = agora - validade_horas * 3600
        corte_grupo = agora - validade_grupo_horas * 3600
        # Varre a fila inteira, nao pendentes(): aquela lista e a
        # ordem de saida com diversidade (trunca e descarta duplicado),
        # entao oferta velha fora dela nao expirava e postava no mesmo
        # ciclo (PS5 25/12: expirou no log e postou 2 min depois).
        velhas = [o for o in self._linhas("pendente", 5000)
                  if o.criada_em < (corte_grupo
                                    if getattr(o, "fonte_grupo", None)
                                    else corte)]
        # Monitorando e vigia de preco: vive 7 dias (era 30; acumulou 300+, Wallaci 23/12).
        velhas += [o for o in self._linhas("monitorando", 500)
                   if o.criada_em < agora - 7 * 24 * 3600]
        for o in velhas:
            o.status = "expirada"
            o.ultimo_erro = "fila_velha_preco_pode_ter_mudado"
            self.atualizar(o)
            logar_oferta(log, o, "expirou na fila (validade vencida)",
                         getattr(o, "fonte_grupo", None))
        return len(velhas)

    def recusar_oferta(self, oferta_id: int) -> bool:
        """Recusa manual do operador no painel (aprovar/recusar na
        hora, como no painel antigo). Sai da fila e nao volta pela
        busca enquanto estiver recusada."""
        for o in self._linhas("pendente", 500) + self._linhas("monitorando", 500):
            if o.id == oferta_id:
                o.status = "recusada"
                o.ultimo_erro = "recusada_manual_painel"
                self.atualizar(o)
                self._con.commit()
                return True
        return False

    def reativar_incertas(self) -> int:
        """Volta incertas para pendente. So usar depois de conferir no grupo
        que a mensagem NAO chegou (senao duplica). A confirmacao do
        operador anula o registro de postagem daquela linha (so ela pode
        postar de novo; copias novas seguem bloqueadas pela pendente)."""
        incertas = self._linhas("incerta", 500)
        for o in incertas:
            self._con.execute(
                "DELETE FROM postagens WHERE oferta_id = ?"
                " AND status = 'incerta'", (o.id,))
            o.status = "pendente"
            o.tentativas = 0
            o.ultimo_erro = None
            o.postada_em = None
            o.reativada_conferida = True
            self.atualizar(o)
        self._con.commit()
        return len(incertas)

    def confirmar_incertas(self) -> int:
        """Marca incertas como postadas. Usar quando conferir no grupo que
        as mensagens CHEGARAM (era so a confirmacao que falhava)."""
        incertas = self._linhas("incerta", 500)
        for o in incertas:
            o.status = "postada"
            # Janela conta de quando a mensagem chegou, nao da conferencia.
            o.postada_em = o.postada_em or o.criada_em or time.time()
            o.ultimo_erro = None
            o.reativada_conferida = False
            self.atualizar(o)
            self._con.execute(
                "UPDATE postagens SET status = 'postada'"
                " WHERE oferta_id = ? AND status = 'incerta'", (o.id,))
            self._con.commit()
        return len(incertas)

    def contagens(self) -> dict:
        linhas = self._con.execute(
            "SELECT status, COUNT(*) FROM ofertas GROUP BY status").fetchall()
        return dict(linhas)

    def limpar_fila(self, log=None) -> dict:
        """Apaga o que a busca achou, para recomecar do zero.

        Remove pendentes, expiradas e recusadas automaticas (teto,
        filtro): a proxima busca reavalia tudo. Mantem postadas,
        incertas, historico anti-repetido (postagens), cupons, meta
        (rodada de buscas) e recusadas manualmente na Curadoria —
        produto que o operador recusou nao volta sozinho.
        """
        removidas = {}
        for status in ("pendente", "monitorando", "expirada"):
            cur = self._con.execute(
                "DELETE FROM ofertas WHERE status = ?", (status,))
            removidas[status] = cur.rowcount
        # Recusada automatica sai; recusada na Curadoria fica.
        ids_curadoria = []
        for id_, dados in self._con.execute(
                "SELECT id, dados FROM ofertas WHERE status = 'recusada'"):
            try:
                erro = json.loads(dados).get("ultimo_erro")
            except Exception:
                erro = None
            if erro == "recusada_na_curadoria":
                ids_curadoria.append(id_)
        if ids_curadoria:
            marcas = ",".join("?" * len(ids_curadoria))
            cur = self._con.execute(
                f"DELETE FROM ofertas WHERE status = 'recusada'"
                f" AND id NOT IN ({marcas})", ids_curadoria)
        else:
            cur = self._con.execute(
                "DELETE FROM ofertas WHERE status = 'recusada'")
        removidas["recusada"] = cur.rowcount
        removidas["recusada_curadoria_mantida"] = len(ids_curadoria)
        self._con.commit()
        total = (removidas["pendente"] + removidas.get("monitorando", 0)
                 + removidas["expirada"] + removidas["recusada"])
        if log:
            log(f"Fila limpa: {removidas['pendente']} pendente(s), "
                f"{removidas.get('monitorando', 0)} monitorando, "
                f"{removidas['expirada']} expirada(s) e "
                f"{removidas['recusada']} recusada(s) removidas "
                f"({total} no total); postadas, incertas, historico "
                f"anti-repetido, historico de precos, cupons e recusadas "
                f"na Curadoria mantidos.")
        return {**removidas, "total": total}

    def postadas_desde(self, desde_epoch: float) -> int:
        linha = self._con.execute(
            "SELECT COUNT(*) FROM ofertas WHERE status = 'postada' AND postada_em >= ?",
            (desde_epoch,)).fetchone()
        return int(linha[0]) if linha else 0


def oferta_do_cartao(card, fonte_aba: str | None = None,
                     fonte_hub: str | None = None) -> Oferta:
    return Oferta(
        titulo=card.title,
        url=card.url,
        kind=card.kind,
        preco=float(card.price) if card.price is not None else 0.0,
        preco_antigo=float(card.previous) if card.previous is not None else None,
        imagem=card.image,
        categoria=card.category,
        nota=getattr(card, "rating", None),
        vendidos=getattr(card, "sold", None),
        parcelamento=getattr(card, "installment", None),
        cupom=getattr(card, "coupon", None),
        fonte_aba=fonte_aba,
        fonte_hub=fonte_hub,
        cupom_afiliado=bool(getattr(card, "affiliate_coupon", False)),
        cupom_afiliado_texto=getattr(card, "affiliate_coupon_text", None),
        ganhos_extras_pct=getattr(card, "extra_earnings_pct", None),
        loja_oficial=bool(getattr(card, "official_store", False)),
        preco_pix=bool(getattr(card, "pix", False)),
        entrega_texto=getattr(card, "entrega_texto", None),
        entrega_ate=getattr(card, "entrega_ate", None),
        entrega_full=bool(getattr(card, "entrega_full", False)),
        chega_antes_natal=bool(getattr(card, "chega_antes_natal", False)),
    )


def cartao_da_oferta(o: Oferta):
    """Reconstrói um Card do kw_ml_native a partir da oferta da fila."""
    from kw_ml_native import Card
    kind = o.kind[:-5] if o.kind.endswith("_hint") else o.kind
    return Card(
        title=o.titulo, url=o.url, kind=kind,
        price=Decimal(str(o.preco)),
        previous=Decimal(str(o.preco_antigo)) if o.preco_antigo else None,
        image=o.imagem, category=o.categoria or "",
        rating=o.nota, sold=o.vendidos, installment=o.parcelamento,
        coupon=o.cupom,
        affiliate_coupon=bool(getattr(o, "cupom_afiliado", False)),
        affiliate_coupon_text=getattr(o, "cupom_afiliado_texto", None),
        extra_earnings_pct=getattr(o, "ganhos_extras_pct", None),
        official_store=bool(getattr(o, "loja_oficial", False)),
        pix=bool(getattr(o, "preco_pix", False)),
        entrega_texto=getattr(o, "entrega_texto", None),
        entrega_ate=getattr(o, "entrega_ate", None),
        chega_antes_natal=bool(getattr(o, "chega_antes_natal", False)),
    )


class Registro:
    def __init__(self, caminho: Path | None = LOG_PADRAO):
        self.caminho = caminho

    def __call__(self, texto: str) -> None:
        linha = f"[{datetime.now():%d/%m %H:%M:%S}] {texto}"
        imprimir_seguro(linha)
        if self.caminho:
            try:
                with open(self.caminho, "a", encoding="utf-8") as arq:
                    arq.write(linha + "\n")
            except OSError:
                pass


def _eh_parada_operador(motivo: str) -> bool:
    return any(motivo.startswith(prefixo) for prefixo in PARADA_OPERADOR)


_CATEGORIA_POR_TERMO = (
    ("Fones sem fio", ("fone bluetooth", "fone sem fio", "earbuds", "airpods", "galaxy buds")),
    ("Tênis", ("tenis", "sneaker")),
    ("Perfumes originais", ("perfume", "eau de parfum", "eau de toilette")),
    ("Cosméticos e skincare", ("skincare", "serum", "hidratante facial", "protetor solar", "shampoo")),
    ("Produtos para academia", ("whey", "creatina", "pre treino", "halter", "anilha")),
    ("Teclados gamer", ("teclado gamer", "teclado mecanico", "teclado magnetico")),
    ("Mouses gamer", ("mouse gamer",)),
    ("Controles", ("controle xbox", "controle ps5", "dualsense", "gamepad", "joystick")),
    ("Power banks", ("power bank", "carregador portatil")),
    ("Carregadores e cabos", ("carregador", "cabo usb", "cabo tipo c")),
    ("Cafeteiras e air fryers", ("air fryer", "fritadeira", "cafeteira")),
    ("Panelas", ("panela", "frigideira")),
    ("Secadores de cabelo", ("secador de cabelo",)),
    ("Monitores", ("monitor",)),
    ("SSD e RAM", ("ssd", "memoria ram", "memoria ddr")),
    ("Consoles", ("playstation 5", "ps5", "xbox series", "nintendo switch")),
    ("Smartwatches", ("smartwatch", "relogio inteligente")),
    ("Smartphones", ("smartphone", "iphone", "galaxy a", "galaxy s", "redmi note", "moto g")),
    ("Notebooks gamer", ("notebook gamer",)),
    ("Notebooks convencionais", ("notebook", "laptop")),
    ("Ferramentas elétricas", ("furadeira", "parafusadeira", "esmerilhadeira")),
    ("Cadeiras gamer e escritório", ("cadeira gamer", "cadeira escritorio")),
    ("Robôs aspiradores", ("robo aspirador",)),
)


def categoria_do_titulo(titulo: str) -> str | None:
    texto = _normalizar(titulo)
    for categoria, termos in _CATEGORIA_POR_TERMO:
        if any(termo in texto for termo in termos):
            return categoria
    return None


def _preco_br(texto) -> float | None:
    if not texto:
        return None
    limpo = str(texto).replace("R$", "").strip().replace(".", "").replace(",", ".")
    try:
        valor = float(re.search(r"[0-9]+(?:\.[0-9]{1,2})?", limpo).group())
    except (AttributeError, ValueError):
        return None
    return valor if valor > 0 else None


# Trava de sanidade da revalidacao (PS5 25/12: fila R$ 4.844,05,
# pagina leu R$ 439,00 e postou). Preco da fila ja e promocional e
# validado; cair mais da metade em horas e assinatura de parcela,
# outra variante ou outro produto na pagina, nao de promocao real.
# Queda ate 50% continua postando pelo preco novo. Quem barra nao
# some da fila: fica pendente e o ciclo tenta a proxima oferta.
QUEDA_ABSURDA_REVALIDACAO = 0.5


def _preco_revalidado_absurdo(preco_fila, preco_lido) -> bool:
    try:
        fila = float(preco_fila or 0)
        lido = float(preco_lido or 0)
    except (TypeError, ValueError):
        return False
    return bool(fila > 0 and lido > 0
                and lido < fila * QUEDA_ABSURDA_REVALIDACAO)


def _aplicar_evidencia_texto(oferta: Oferta, texto: str) -> None:
    """Pix/entrega explicitos no texto (grupo, cartao Amazon, pagina).

    Pix so marca se o valor "no Pix" do texto e o preco da oferta;
    entrega so com prazo legivel. Sem evidencia, nao mexe.
    """
    if not texto:
        return
    try:
        from kw_ml_native import parse_pix_texto
        from decimal import Decimal as _Dec
        if parse_pix_texto(texto, _Dec(str(oferta.preco))):
            oferta.preco_pix = True
    except Exception:
        pass
    if kw_entrega is not None:
        info = kw_entrega.parse_entrega(texto)
        # Amazon: selo generico "antes do Natal" nao vale, e estimativa
        # sem CEP do comprador (ja prometeu Natal com entrega 30/12).
        # So data explicita ate 24/12 conta.
        if getattr(oferta, "loja", "") == "amazon" and \
                info.get("generico_natal"):
            info = {**info, "ate": None, "antes_natal": False}
        if info["ate"] or info.get("depois_natal"):
            oferta.entrega_texto = info["texto"]
            oferta.entrega_ate = info["ate"].isoformat()
            oferta.chega_antes_natal = info["antes_natal"]


def _enfileirar_lote(ofertas, cfg, fila, contagens, titulos_fila,
                     log=None, aplicar_filtro_entrega: bool = True) -> None:
    """Enfileira o lote pela curadoria comercial nova.

    Cada oferta observada grava historico de preco (desde a 1a
    coleta), passa por filtro eliminatorio e score 0-100:
    publicar -> pendente (teto categoria/marca, melhores primeiro);
    monitorar -> status monitorando (vigiado, nao posta);
    descartar -> fora, com motivo nomeado. Grupo nao escapa dos
    filtros nem ganha topo: vale ate 5 pts de confirmacao de fonte.
    Contagens comparam curadoria antiga x nova sem postar a mais.
    """
    if aplicar_filtro_entrega and kw_entrega is not None \
            and kw_entrega.filtro_entrega_ativo(cfg):
        # Filtro de Natal ligado: busca corta quem nao tem evidencia
        # de entrega ate a data limite. Grupo/encomenda nao cortam
        # aqui (a evidencia pode vir na revalidacao; preparar segura).
        passam = []
        for oferta in ofertas:
            if kw_entrega.passa_no_prazo(oferta, cfg):
                passam.append(oferta)
            else:
                contagens["recusada_entrega_sem_evidencia"] += 1
                logar_oferta(
                    log, oferta,
                    "ignorada (entrega_sem_evidencia: filtro de prazo "
                    "ligado e anuncio sem entrega comprovada ate "
                    f"{kw_entrega.data_limite_config(cfg):%d/%m})",
                    getattr(oferta, "fonte_grupo", None))
        ofertas = passam
    for oferta in ofertas:
        if kw_catalogo:
            achado = kw_catalogo.detectar(oferta.titulo)
            if achado:
                oferta.categoria = achado["categoria"]
    # Historico antes de avaliar (mediana nao inclui a observacao
    # atual), gravado logo depois para as proximas coletas.
    avaliadas = []
    for oferta in ofertas:
        hist = fila.historico_precos(oferta)
        avaliacao = avaliar_curadoria(oferta, cfg, historico=hist)
        oferta.estado_curadoria = avaliacao["estado"]
        oferta.score_curadoria = avaliacao["total"]
        oferta.criterios_curadoria = avaliacao["criterios"]
        fila.registrar_observacao(oferta)
        contagens["curadoria_avaliadas"] += 1
        if curadoria_antiga_entra(oferta, cfg):
            contagens["curadoria_antiga_entrariam"] += 1
        contagens[f"curadoria_nova_{avaliacao['estado']}"] += 1
        avaliadas.append((oferta, avaliacao))
    avaliadas.sort(key=lambda item: item[1]["total"], reverse=True)
    pendentes = fila._linhas("pendente", 500)
    for oferta, avaliacao in avaliadas:
        if avaliacao["estado"] == "descartar":
            motivo = avaliacao["motivo_descarte"] or "score_abaixo_de_55"
            contagens[f"recusada_{motivo}"] += 1
            logar_oferta(
                log, oferta,
                f"descartada pela curadoria ({motivo}, score "
                f"{avaliacao['total']}/100, {avaliacao['prioridade']})",
                getattr(oferta, "fonte_grupo", None))
            continue
        info_rep = fila.repetido(oferta)
        if info_rep and info_rep["bloqueado"]:
            contagens["repetido_postado_recente"] += 1
            fila.log_repetido(log, oferta, info_rep)
            continue
        # Mesmo produto ja monitorando: preco novo atualiza a vigia e
        # pode promover para publicar (queda observada).
        monitorada = None
        for outra in fila._linhas("monitorando", 500):
            if outra.url == oferta.url or _mesmo_produto(
                    id_produto(oferta.url, oferta.loja),
                    titulo_chave(oferta.titulo), imagem_chave(oferta.imagem),
                    id_produto(outra.url, outra.loja),
                    titulo_chave(outra.titulo), imagem_chave(outra.imagem)):
                monitorada = outra
                break
        if monitorada is not None:
            for campo in ("titulo", "url", "preco", "preco_antigo",
                          "imagem", "categoria", "nota", "vendidos",
                          "cupom", "fonte_aba", "fonte_hub", "fonte_grupo",
                          "chamada_grupo", "cupom_afiliado",
                          "ganhos_extras_pct", "loja_oficial", "loja",
                          "preco_pix", "entrega_texto", "entrega_ate",
                          "chega_antes_natal"):
                valor = getattr(oferta, campo, None)
                if valor not in (None, "", False):
                    setattr(monitorada, campo, valor)
            monitorada.estado_curadoria = avaliacao["estado"]
            monitorada.score_curadoria = avaliacao["total"]
            monitorada.criterios_curadoria = avaliacao["criterios"]
            if avaliacao["estado"] == "publicar":
                monitorada.status = "pendente"
                contagens["novas_na_fila"] += 1
                contagens[f"novas_{monitorada.loja}"] += 1
                contagens["monitorando_promovidas"] += 1
                pendentes.append(monitorada)
                logar_oferta(
                    log, monitorada,
                    f"saiu do monitoramento e entrou na fila (score "
                    f"{avaliacao['total']}/100)",
                    getattr(monitorada, "fonte_grupo", None))
            else:
                contagens["monitorando_atualizadas"] += 1
                logar_oferta(
                    log, monitorada,
                    f"segue monitorando (score {avaliacao['total']}/100, "
                    f"minimo {avaliacao['score_minimo']} "
                    f"{avaliacao['prioridade']})",
                    getattr(monitorada, "fonte_grupo", None))
            fila.atualizar(monitorada)
            continue
        dup = fila.duplicado_pendente(oferta)
        if dup is not None and dup.url != oferta.url:
            # Confirmacao por outra fonte soma no produto ja na fila.
            dup.fontes_confirmacao = int(
                getattr(dup, "fontes_confirmacao", 0) or 0) + 1
            fila.atualizar(dup)
            contagens["titulo_parecido_ja_na_fila"] += 1
            logar_oferta(
                log, oferta,
                f"ignorada (repetido: mesmo produto ja pendente como "
                f"'{dup.titulo[:60]}'; confirmacao de fonte registrada)",
                getattr(oferta, "fonte_grupo", None))
            continue
        if avaliacao["estado"] == "monitorar":
            oferta.status = "monitorando"
            if fila.adicionar(oferta, agora=(oferta.criada_em
                                             if getattr(oferta, "fonte_grupo", None)
                                             else None), log=log):
                contagens["monitorando_na_fila"] += 1
                logar_oferta(
                    log, oferta,
                    f"monitorando (score {avaliacao['total']}/100, "
                    f"minimo {avaliacao['score_minimo']} "
                    f"{avaliacao['prioridade']}; posta se o preco cair)",
                    getattr(oferta, "fonte_grupo", None))
            else:
                contagens["ja_conhecidas"] += 1
            continue
        categoria = categoria_diversidade(oferta)
        marca = marca_diversidade(oferta)
        score_nova = avaliacao["total"]
        substituida = None
        de_aba = bool(getattr(oferta, "fonte_aba", None)
                      or getattr(oferta, "fonte_hub", None))
        teto_cat = getattr(cfg, "max_pendentes_categoria", 0)
        teto_marca = getattr(cfg, "max_pendentes_marca", 0)
        if de_aba:
            teto_cat = max(teto_cat, 10) if teto_cat else teto_cat
            teto_marca = max(teto_marca, 6) if teto_marca else teto_marca
        for chave, teto, rotulo in (
                (categoria, teto_cat, "categoria"),
                (marca, teto_marca, "marca")):
            if not chave or not teto:
                continue
            grupo = [o for o in pendentes
                     if (categoria_diversidade(o) if rotulo == "categoria"
                         else marca_diversidade(o)) == chave
                     and o.url != oferta.url]
            if len(grupo) < teto:
                continue
            pior = min(grupo, key=lambda o: score_qualidade(o))
            if score_nova <= score_qualidade(pior):
                contagens[f"recusada_teto_{rotulo}"] += 1
                logar_oferta(
                    log, oferta,
                    f"ignorada (recusada_teto_{rotulo}: {chave} cheia, "
                    f"pior pendente '{pior.titulo[:60]}' com score "
                    f"{score_qualidade(pior)}/100 nao foi superada)",
                    getattr(oferta, "fonte_grupo", None))
                substituida = False
                break
            substituida = pior
        if substituida is False:
            continue
        oferta.status = "pendente"
        titulos_fila.append(_normalizar(oferta.titulo))
        if fila.adicionar(oferta, agora=(oferta.criada_em
                                         if getattr(oferta, "fonte_grupo", None)
                                         else None), log=log):
            contagens["novas_na_fila"] += 1
            contagens[f"novas_{oferta.loja}"] += 1
            pendentes = [o for o in pendentes if o.url != oferta.url] + [oferta]
            logar_oferta(
                log, oferta,
                f"nova na fila (score {avaliacao['total']}/100 "
                f"{avaliacao['faixa']}, {avaliacao['prioridade']})",
                getattr(oferta, "fonte_grupo", None))
            if substituida is not None:
                substituida.status = "recusada"
                substituida.ultimo_erro = "teto_categoria_substituida"
                fila.atualizar(substituida)
                pendentes.remove(substituida)
                contagens["substituida_teto_categoria"] += 1
                logar_oferta(
                    log, substituida,
                    f"saiu da fila (substituida por teto, entrou "
                    f"'{oferta.titulo[:60]}')",
                    getattr(substituida, "fonte_grupo", None))
        else:
            contagens["ja_conhecidas"] += 1
            logar_oferta(log, oferta,
                         "ignorada (ja_conhecidas: mesma URL/produto ja na "
                         "fila ou postado nos ultimos 7 dias sem queda "
                         "de 15%+)",
                         getattr(oferta, "fonte_grupo", None))

def enfileirar_ofertas_grupo(mensagens, fila, cfg, log=None, resolver=None,
                             agora=None) -> dict:
    """Ofertas dos grupos monitorados -> mesma fila, fonte principal.

    mensagens: [{text, fonte_grupo|nome, captured_at, imagem?}].
    Parseia, filtra loja fora da esteira e desconto sem prova ANTES de
    resolver o link (rede so para oferta plausivel), resolve o redirect
    so para identificar o produto e enfileira com a URL canonica --
    link de afiliado de terceiro nunca e guardado nem postado. Mesmos
    filtros da esteira: catalogo (penaliza fora), desconto minimo,
    tetos categoria/marca, dedup titulo/URL. Expiracao curta (6h) na
    fila. Retorna stats por grupo para o log do captador.
    """
    import kw_grupo_ofertas as grupo_mod
    agora = time.time() if agora is None else agora
    resolver = resolver or grupo_mod.resolver_link
    validade = getattr(cfg, "ofertas_grupo_validade_horas", 6.0)
    limite = getattr(cfg, "ofertas_grupo_limite_captura", 60)
    stats: dict[str, dict] = {}
    candidatas = []
    for msg in mensagens or []:
        nome = msg.get("fonte_grupo") or msg.get("nome") or "grupo"
        st = stats.setdefault(nome, {"nome": nome, "ofertas": 0, "novas": 0,
                                     "ignoradas": 0, "motivos": Counter()})
        oferta_g = grupo_mod.parse_oferta_grupo(msg.get("text") or "")
        if oferta_g is None:
            continue  # mensagem comum do grupo, nao e oferta
        st["ofertas"] += 1
        capturado = msg.get("captured_at") or agora
        if oferta_g.loja and oferta_g.loja not in grupo_mod.LOJAS_ESTEIRA:
            st["motivos"]["loja_fora_da_esteira"] += 1
            logar_oferta(log, oferta_g, "ignorada (loja_fora_da_esteira)",
                         nome)
            continue
        if agora - capturado > validade * 3600:
            st["motivos"]["oferta_velha"] += 1
            logar_oferta(log, oferta_g,
                         f"ignorada (oferta_velha: mais de {validade:g}h)",
                         nome)
            continue
        # Wallaci 22/12: captura afrouxada. Grupo costuma postar so
        # o preco final, sem preco antigo: nao mata na entrada. Quem
        # decide e a revalidacao na pagina + curadoria antes de
        # postar; desconto falso nao sai. So barra preco invalido.
        if not oferta_g.preco or oferta_g.preco <= 0:
            st["motivos"]["sem_preco"] += 1
            logar_oferta(log, oferta_g, "ignorada (sem_preco)", nome)
            continue
        candidatas.append((capturado, nome, oferta_g, msg))
    # Mais recentes primeiro no limite de resolucoes por captura.
    candidatas.sort(key=lambda item: item[0], reverse=True)
    if len(candidatas) > limite:
        for _cap, nome, _og, _msg in candidatas[limite:]:
            stats[nome]["motivos"]["limite_captura"] += 1
            logar_oferta(log, _og, "ignorada (limite_captura)", nome)
        candidatas = candidatas[:limite]
    titulos_fila = [_normalizar(o.titulo) for o in fila.pendentes(500)]
    por_grupo_ofertas: dict[str, list] = {}
    for capturado, nome, oferta_g, msg in candidatas:
        sonda = Oferta(titulo=oferta_g.titulo, url="",
                       preco=oferta_g.preco,
                       preco_antigo=oferta_g.preco_antigo,
                       loja=oferta_g.loja or "mercadolivre",
                       fonte_grupo=nome)
        info_rep = fila.repetido(sonda, agora=agora)
        if info_rep and info_rep["bloqueado"]:
            stats[nome]["motivos"]["repetido_postado_recente"] += 1
            fila.log_repetido(log, sonda, info_rep, origem=nome)
            continue
        if fila.duplicado_pendente(sonda) is not None:
            stats[nome]["motivos"]["titulo_parecido_ja_na_fila"] += 1
            logar_oferta(log, oferta_g,
                         "ignorada (repetido: mesmo produto ja pendente)",
                         nome)
            continue
        try:
            resolvido = resolver(oferta_g.link_terceiro)
        except Exception:
            resolvido = None
        if not resolvido:
            stats[nome]["motivos"]["link_nao_resolvido"] += 1
            logar_oferta(log, oferta_g, "ignorada (link_nao_resolvido)",
                         nome)
            continue
        loja, url_canonica, kind = resolvido
        if loja not in grupo_mod.LOJAS_ESTEIRA:
            stats[nome]["motivos"]["loja_fora_da_esteira"] += 1
            oferta_g.loja = loja
            logar_oferta(log, oferta_g, "ignorada (loja_fora_da_esteira)",
                         nome)
            continue
        if loja == "shopee":
            # Sem gerador de afiliado Shopee proprio, nao ha link nosso
            # para postar; o link do grupo nunca vai ao post.
            stats[nome]["motivos"]["shopee_sem_link_afiliado_proprio"] += 1
            oferta_g.loja = loja
            logar_oferta(log, oferta_g,
                         "ignorada (shopee_sem_link_afiliado_proprio)", nome)
            continue
        oferta = Oferta(
            titulo=oferta_g.titulo, url=url_canonica, kind=kind, loja=loja,
            preco=oferta_g.preco, preco_antigo=oferta_g.preco_antigo,
            imagem=msg.get("imagem") or None,
            categoria=categoria_do_titulo(oferta_g.titulo),
            parcelamento=oferta_g.parcelamento, cupom=oferta_g.cupom,
            loja_oficial=oferta_g.loja_oficial,
            fonte_grupo=nome, chamada_grupo=oferta_g.chamada,
            criada_em=float(capturado))
        _aplicar_evidencia_texto(oferta, msg.get("text") or "")
        por_grupo_ofertas.setdefault(nome, []).append(oferta)
    for nome, ofertas in por_grupo_ofertas.items():
        contagens = Counter()
        _enfileirar_lote(ofertas, cfg, fila, contagens, titulos_fila,
                        log=log, aplicar_filtro_entrega=False)
        stats[nome]["novas"] += (contagens["novas_na_fila"]
                                 + contagens["monitorando_na_fila"])
        for chave, valor in contagens.items():
            if chave in ("novas_na_fila", "monitorando_na_fila") \
                    or chave.startswith("novas_"):
                continue
            stats[nome]["motivos"][chave] += valor
    for st in stats.values():
        st["ignoradas"] = st["ofertas"] - st["novas"]
        st["motivos"] = dict(st["motivos"])
        if log and st["ofertas"]:
            motivos = ", ".join(f"{k}={v}" for k, v in
                                sorted(st["motivos"].items())) or "-"
            log(f"Grupo {st['nome']}: {st['ofertas']} ofertas, "
                f"{st['novas']} novas na fila, {st['ignoradas']} "
                f"ignoradas ({motivos}).")
    return {"por_grupo": list(stats.values()),
            "ofertas": sum(st["ofertas"] for st in stats.values()),
            "novas": sum(st["novas"] for st in stats.values()),
            "ignoradas": sum(st["ignoradas"] for st in stats.values())}


def _settings_com_buscas(settings, buscas):
    """Copia rasa das settings trocando so as buscas (sem tocar no .env)."""
    import copy
    copia = copy.copy(settings)
    copia.search_queries = list(buscas)
    return copia



def _log_funil_fonte(log, rotulo, bruto, leitura, cartoes, antes,
                     contagens, novas, extra=""):
    """Funil por fonte: lidos -> preco comprovado -> candidatos ->
    novas, com top motivos de recusa do lote. Para o operador ver
    onde a busca corta, sem despejar o dict inteiro."""
    recusas = Counter()
    for chave, valor in contagens.items():
        delta = valor - antes.get(chave, 0)
        if delta > 0 and (chave.startswith("recusada_")
                          or chave in ("repetido_postado_recente",
                                       "titulo_parecido_ja_na_fila",
                                       "ja_conhecidas")):
            recusas[chave.replace("recusada_", "")] += delta
    top = ", ".join(f"{motivo}={qtd}"
                    for motivo, qtd in recusas.most_common(5))
    log(f"{rotulo}: funil {len(bruto)} cartoes lidos -> "
        f"{leitura.get('com_preco_comprovado', 0)} com preco comprovado "
        f"-> {len(cartoes)} candidatos -> {novas} novas na fila"
        f"{extra}; recusas: {top or 'nenhuma'}.")
    if leitura.get("preco_sem_elemento_inequivoco"):
        # Diagnostico: amostra do texto de preco dos cartoes sem
        # preco lido, para ajustar o leitor sem adivinhar layout.
        try:
            from kw_ml_native import amostra_sem_preco
            for amostra in amostra_sem_preco(bruto):
                log(f"{rotulo}: cartao sem preco lido: {amostra}")
        except Exception:
            pass


def _buscar_hub(page, settings, cfg, fila, rodada, log, contagens,
                titulos_fila):
    """Hub de afiliados como fonte ML prioritaria.

    Filtros em rodizio (Mais vendidos / Ganhos extras / recomendados) +
    busca do hub com o termo de categoria da rodada do catalogo. Tudo
    passa por catalogo/score/diversidade/teto como as outras fontes.
    """
    from kw_ml_native import cards_from_rows, parse_affiliate_coupon, scan_hub
    cinco = _modo_cinco_abas(cfg)
    termo = None
    if not cinco and kw_catalogo and getattr(cfg, "usar_buscas_catalogo", True):
        detalhes = kw_catalogo.gerar_buscas_detalhadas(rodada, limite=1)
        if detalhes:
            termo = detalhes[0]["busca"]
    # 5 abas: Ganhos extras + Mais vendidos sempre os dois (sem
    # rodizio, sem busca por categoria), scroll maior p/ compensar.
    brutos_por_filtro, erros = scan_hub(
        page, rodada=rodada, termo_categoria=termo,
        scrolls=(max(getattr(cfg, "scrolls_hub", 4), 10) if cinco
                 else getattr(cfg, "scrolls_hub", 4)),
        filtros=(["ganhos_extras", "mais_vendidos"] if cinco else None))
    for filtro, erro in erros.items():
        contagens[f"hub_{filtro}_erro"] += 1
        log(f"Hub {filtro}: {erro} (layout do hub pode ter mudado); "
            "seguindo.")
    rotulos = {"mais_vendidos": "Mais vendidos",
               "ganhos_extras": "Ganhos extras",
               "recomendados": "Produtos selecionados"}
    for filtro, bruto in brutos_por_filtro.items():
        cartoes_hub, leitura = cards_from_rows(
            bruto, settings, limit=max(cfg.limite_scan, 400),
            fonte_curada=True)
        for chave, valor in leitura.items():
            contagens[chave] += valor
        com_cupom = sum(1 for c in cartoes_hub
                        if getattr(c, "affiliate_coupon", False))
        com_cupom_lidos = sum(1 for row in bruto if isinstance(row, dict)
                             and parse_affiliate_coupon(row.get("coupon_text"),
                                                        row.get("badge_text"),
                                                        row.get("card_text"))[0])
        chave_contagem = filtro.replace(":", "_").replace(" ", "_")
        contagens[f"hub_{chave_contagem}_cartoes"] = len(cartoes_hub)
        contagens[f"hub_{chave_contagem}_com_cupom"] = com_cupom
        contagens[f"hub_{chave_contagem}_com_cupom_lidos"] = com_cupom_lidos
        antes = Counter(contagens)
        _enfileirar_lote(
            [oferta_do_cartao(c, fonte_hub=filtro) for c in cartoes_hub],
            cfg, fila, contagens, titulos_fila, log=log,
            aplicar_filtro_entrega=False)
        novas = contagens["novas_na_fila"] - antes["novas_na_fila"]
        contagens[f"hub_{chave_contagem}_novas"] = novas
        _log_funil_fonte(
            log, f"Hub {rotulos.get(filtro, filtro)}", bruto, leitura,
            cartoes_hub, antes, contagens, novas,
            extra=f" ({com_cupom_lidos} com Cupom Afiliado na leitura; "
                  f"{com_cupom} entre candidatos)")


def _buscar_ml(page, settings, cfg, fila, rodada, log, contagens, titulos_fila):
    """Pagina de ofertas como base diversa + buscas do catalogo de complemento.

    Antes era 1 pagina de ofertas contra 6 buscas por termo (e a rodada
    era sempre 0), entao a fila enchia do que a busca repetia: fones.
    Agora: (1) varre /ofertas com mais scroll e enfileira passando pelo
    catalogo/score/teto de diversidade; (2) as buscas derivadas da rodada
    so entram para categorias fracas na fila (abaixo do teto), na ordem
    do rodizio, ate completar as paginas do ciclo.
    """
    from kw_ml_native import StopPilot, cards_from_rows, scan, scan_abas_ofertas
    # 0) Hub de afiliados (prioritaria): Produtos selecionados com
    #    etiqueta Cupom Afiliado e ganhos extras, filtros em rodizio.
    #    Erros de layout permitem seguir; verificacao/login para a rodada.
    if getattr(cfg, "usar_hub", True):
        try:
            _buscar_hub(page, settings, cfg, fila, rodada, log,
                        contagens, titulos_fila)
        except StopPilot:
            raise
        except Exception as exc:
            contagens["hub_erro"] += 1
            log(f"Hub de afiliados: nao varreu ({type(exc).__name__}: "
                f"{exc}); seguindo nas outras fontes. Se for "
                "verificacao/login, resolva pelo Diagnostico.")
    # 1) Base diversa: as 3 abas da pagina de ofertas (relampago,
    #    imbatíveis, todas), cada cartao com a aba de origem registrada.
    cinco = _modo_cinco_abas(cfg)
    if getattr(cfg, "abas_ofertas", True):
        # 5 abas: scroll maior em cada aba (mais cartoes por fonte,
        # ja que nao ha buscas de catalogo complementando).
        brutos_por_aba = scan_abas_ofertas(page, scrolls_por_aba=(
            {"relampago": 12, "imbativeis": 12, "todas": 14} if cinco else
            # Completa com enfase nas abas que giram (pedido 22/12):
            # relampago/imbativeis com scroll cheio igual ao 5 abas.
            {"relampago": 12, "imbativeis": 12,
             "todas": getattr(cfg, "scrolls_ofertas", 6)}))
    else:
        bruto, _ok = scan(page, _settings_com_buscas(settings, []),
                          pages=1, scrolls=getattr(cfg, "scrolls_ofertas", 6))
        brutos_por_aba = {"todas": bruto}
    cartoes = []
    paginas_ok = 0
    rotulos = {"relampago": "Ofertas relâmpago",
               "imbativeis": "Preços Imbatíveis", "todas": "Todas as ofertas"}
    for aba, bruto in brutos_por_aba.items():
        cartoes_aba, leitura = cards_from_rows(
            bruto, settings, limit=max(cfg.limite_scan, 400),
            fonte_curada=True)
        for chave, valor in leitura.items():
            contagens[chave] += valor
        paginas_ok += 1
        contagens[f"aba_{aba}_cartoes"] = len(cartoes_aba)
        antes = Counter(contagens)
        _enfileirar_lote(
            [oferta_do_cartao(c, fonte_aba=aba) for c in cartoes_aba],
            cfg, fila, contagens, titulos_fila, log=log,
            aplicar_filtro_entrega=False)
        novas_aba = contagens["novas_na_fila"] - antes["novas_na_fila"]
        contagens[f"aba_{aba}_novas"] = novas_aba
        categorias_aba = Counter(
            categoria_diversidade(oferta_do_cartao(c)) for c in cartoes_aba)
        _log_funil_fonte(
            log, f"Aba {rotulos.get(aba, aba)}", bruto, leitura,
            cartoes_aba, antes, contagens, novas_aba,
            extra=f"; categorias: {dict(categorias_aba.most_common(6))}")
        cartoes.extend(cartoes_aba)
    contagens["paginas_ok"] = paginas_ok
    contagens["ofertas_cartoes"] = len(cartoes)
    for aba in ("relampago", "imbativeis", "todas"):
        if aba not in brutos_por_aba:
            contagens[f"aba_{aba}_ausente"] += 1
            log(f"Aba {rotulos[aba]}: nao encontrada na pagina de "
                "ofertas nesta varredura (link da aba ausente).")

    if cinco:
        log("Fontes da busca: so as 5 abas (hub Ganhos extras + Mais "
            "vendidos; Todas/Relampago/Imbativeis). Sem buscas de "
            "catalogo nesta busca.")
        log(f"Mercado Livre: {paginas_ok} abas, {len(cartoes)} cartoes.")
        return
    # 2) Complemento: buscas do catalogo para categorias fracas na fila.
    if not (kw_catalogo and getattr(cfg, "usar_buscas_catalogo", True)):
        log(f"Mercado Livre: {paginas_ok} paginas, {len(cartoes)} cartoes.")
        return
    teto = getattr(cfg, "max_pendentes_categoria", 0) or 999
    na_fila = Counter(categoria_diversidade(o)
                      for o in fila._linhas("pendente", 500))
    pool = kw_catalogo.gerar_buscas_detalhadas(rodada, limite=27)
    fracas = [d for d in pool if na_fila[d["categoria"]] < teto]
    escolhidas = fracas[:max(1, cfg.paginas - 1)]
    if not escolhidas:
        log("Buscas do catalogo puladas: todas as categorias da rodada "
            "ja estao no teto da fila.")
        log(f"Mercado Livre: {paginas_ok} paginas, {len(cartoes)} cartoes.")
        return
    log(f"Rodada {rodada} do catalogo - categorias fracas complementadas: "
        f"{[d['categoria'] for d in escolhidas]}")
    log(f"Buscas do catalogo nesta rodada: {[d['busca'] for d in escolhidas]}")
    settings_buscas = _settings_com_buscas(
        settings, [d["busca"] for d in escolhidas])
    bruto, paginas_buscas = scan(page, settings_buscas,
                                 pages=len(escolhidas), incluir_ofertas=False)
    cartoes_buscas, leitura_buscas = cards_from_rows(
        bruto, settings, limit=cfg.limite_scan)
    for chave, valor in leitura_buscas.items():
        contagens[chave] += valor
    contagens["paginas_ok"] += paginas_buscas
    contagens["buscas_cartoes"] = len(cartoes_buscas)
    _enfileirar_lote([oferta_do_cartao(c) for c in cartoes_buscas], cfg, fila,
                     contagens, titulos_fila, aplicar_filtro_entrega=False)
    log(f"Mercado Livre: {contagens['paginas_ok']} paginas "
        f"(ofertas + {paginas_buscas} buscas), "
        f"{len(cartoes) + len(cartoes_buscas)} cartoes.")


_AMAZON_JS = """() => {
  const itens = [];
  const vistos = new Set();
  const cartoes = document.querySelectorAll(
    '[data-component-type="s-search-result"], [data-testid="deal-card"], .DealCard-module__card_1uFdd');
  for (const c of cartoes) {
    const a = c.querySelector('a[href*="/dp/"]');
    if (!a) continue;
    const url = a.href.split('?')[0];
    if (vistos.has(url)) continue;
    vistos.add(url);
    const titulo = (c.querySelector('h2 span, h2, [data-testid="deal-title"]')?.textContent || a.textContent || '').trim();
    const preco = c.querySelector('.a-price .a-offscreen, [data-testid="deal-price"]')?.textContent || '';
    const antigo = c.querySelector('.a-text-price .a-offscreen, [data-testid="deal-list-price"]')?.textContent || '';
    const notaTxt = c.querySelector('.a-icon-alt')?.textContent || '';
    const aval = c.querySelector('a[href*="customerReviews"] span, .a-size-base.s-underline-text')?.textContent || '';
    const img = c.querySelector('img')?.src || '';
    const texto = c.textContent || '';
    const cupom = (texto.match(/cupom[^A-Z0-9]{0,20}([A-Z0-9]{4,20})/) || [])[1] || '';
    if (titulo && preco) itens.push({titulo, url, preco, antigo, notaTxt, aval, img, cupom, texto: texto.replace(/\\s+/g,' ').slice(0,600)});
  }
  return itens.slice(0, 80);
}"""


def _coletar_amazon(page, settings, urls, log) -> list[Oferta]:
    """Coleta ofertas Amazon das URLs (deals/busca por termo)."""
    ofertas = []
    for url in urls:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            itens = page.evaluate(_AMAZON_JS)
        except Exception as exc:
            log(f"Amazon: falha lendo {url[:60]} ({type(exc).__name__}).")
            continue
        for item in itens:
            preco = _preco_br(item.get("preco"))
            antigo = _preco_br(item.get("antigo"))
            if not preco:
                continue
            nota = None
            m = re.search(r"([0-9],[0-9])", item.get("notaTxt") or "")
            if m:
                nota = float(m.group(1).replace(",", "."))
            vendidos = None
            aval = re.sub(r"[^0-9]", "", item.get("aval") or "")
            if aval:
                vendidos = int(aval)  # avaliacoes como proxy de demanda
            oferta_amz = Oferta(
                titulo=item["titulo"][:200], url=item["url"], loja="amazon",
                preco=preco, preco_antigo=antigo if antigo and antigo > preco else None,
                imagem=item.get("img") or None, nota=nota, vendidos=vendidos,
                categoria=categoria_do_titulo(item["titulo"]),
                cupom=item.get("cupom") or None)
            _aplicar_evidencia_texto(oferta_amz, item.get("texto") or "")
            ofertas.append(oferta_amz)
    return ofertas


def _buscar_amazon(page, settings, cfg, fila, rodada, log, contagens, titulos_fila):
    tag = getattr(settings, "amazon_tag", "") or ""
    if not tag:
        log("Amazon: tag nao configurada no .env (AMAZON_TAG); pulando.")
        contagens["amazon_sem_tag"] += 1
        return
    urls = ["https://www.amazon.com.br/deals"]
    termo = None
    if kw_catalogo and getattr(cfg, "usar_buscas_catalogo", True):
        detalhadas = kw_catalogo.gerar_buscas_detalhadas(rodada + 3, limite=1)
        if detalhadas:
            termo = detalhadas[0]["busca"]
            log(f"Amazon: busca do catalogo '{termo}' "
                f"({detalhadas[0]['categoria']}).")
    if termo is None:
        buscas = list(getattr(settings, "search_queries", []) or [])
        if buscas:
            termo = buscas[rodada % len(buscas)]
    if termo:
        urls.append("https://www.amazon.com.br/s?k=" + termo.replace(" ", "+"))
    ofertas = _coletar_amazon(page, settings, urls, log)
    _enfileirar_lote(ofertas, cfg, fila, contagens, titulos_fila,
                     aplicar_filtro_entrega=False)
    log(f"Amazon: {len(ofertas)} ofertas lidas.")

def _buscar_shopee(settings, cfg, fila, log, contagens, titulos_fila):
    import csv as _csv
    import gzip as _gzip
    import io as _io
    import urllib.request
    urls = []
    fontes = getattr(settings, "shopee_sources", None)
    if fontes is not None and getattr(fontes, "parts", None):
        urls = [parte.url for parte in fontes.parts[:2]]
    elif getattr(settings, "shopee_feed_url", ""):
        urls = [settings.shopee_feed_url]
    if not urls:
        log("Shopee: feed de afiliados nao configurado (SHOPEE_FEED_URL/SHOPEE_FEEDS); pulando.")
        contagens["shopee_sem_feed"] += 1
        return
    ofertas = []
    for url in urls:
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "KW-Promos/1.0"})
            with urllib.request.urlopen(pedido, timeout=60) as resposta:
                bruto = resposta.read(64 * 1024 * 1024)
            if bruto[:2] == b"\x1f\x8b":
                bruto = _gzip.decompress(bruto)
            texto = bruto.decode("utf-8-sig", errors="replace")
            leitor = _csv.DictReader(_io.StringIO(texto))
            if not leitor.fieldnames or "title" not in leitor.fieldnames:
                log(f"Shopee: feed em formato inesperado "
                    f"(colunas: {list(leitor.fieldnames or [])[:8]}).")
                contagens["shopee_formato"] += 1
                continue
            for linha in leitor:
                titulo = (linha.get("title") or "").strip()
                link = (linha.get("product_short_link") or "").strip()
                pagina = (linha.get("product_link") or "").strip()
                preco = _preco_br(linha.get("sale_price")) or _preco_br(linha.get("price"))
                antigo = _preco_br(linha.get("price"))
                if not titulo or not link or not preco:
                    continue
                nota = None
                try:
                    nota = float(linha.get("item_rating") or 0) or None
                except ValueError:
                    nota = None
                vendidos = None
                for campo in ("sales", "sold", "historical_sold", "item_sold"):
                    valor = re.sub(r"[^0-9]", "", linha.get(campo) or "")
                    if valor:
                        vendidos = int(valor)
                        break
                ofertas.append(Oferta(
                    titulo=titulo[:200], url=pagina or link, loja="shopee",
                    preco=preco,
                    preco_antigo=antigo if antigo and antigo > preco else None,
                    imagem=(linha.get("image_link") or "").strip() or None,
                    nota=nota, vendidos=vendidos,
                    categoria=categoria_do_titulo(titulo),
                    link_afiliado=link))
                if len(ofertas) >= 400:
                    break
        except Exception as exc:
            log(f"Shopee: falha lendo feed ({type(exc).__name__}).")
            contagens["shopee_erro"] += 1
    # Feed da Shopee nem sempre traz vendidos: nao barrar por isso.
    cfg_shopee = AutoConfig(**{**cfg.__dict__, "exigir_nota_vendidos": False})
    _enfileirar_lote(ofertas, cfg_shopee, fila, contagens, titulos_fila,
                     aplicar_filtro_entrega=False)
    log(f"Shopee: {len(ofertas)} ofertas lidas do feed.")


def _buscar_por_cupons(page, settings, cfg, fila, log, contagens) -> None:
    """Wallaci 22/12: procurar DENTRO dos cupons ativos produtos
    compativeis e mandar direto com o cupom. Para cada cupom ML
    vigente com escopo buscavel (categoria/marca/loja/produto),
    busca o termo do escopo, filtra minima/nota/vendidos/desconto
    e compatibilidade, e enfileira ja pareado com o codigo. O
    cupom so e anunciado depois do teste no carrinho (aplicar_cupom),
    como sempre: sem prova, posta sem cupom ou nao anuncia."""
    if not kw_cupons or not getattr(cfg, "cupons_ativos", True):
        return
    try:
        cupons = fila._cupons_ativos()
    except Exception:
        return
    buscaveis = []
    for c in cupons:
        if c.loja not in (None, "mercadolivre") or not c.vigente(
                ttl_horas=cfg.cupom_sem_validade_horas):
            continue
        termo = None
        if c.escopo_tipo in ("categoria", "marca", "loja_oficial"):
            termo = c.escopo_valor
        elif c.escopo_tipo == "produto":
            termo = c.produto_titulo
        # Wallaci (23/12): so cupom que realmente vale a pena --
        # 6%+ ou R$ 30+ (Wallaci: cupom de mercado 6% tem produto bom).
        vale = (c.percentual or 0) >= 6 or (c.valor or 0) >= 30
        if termo and vale and len(str(termo).split()) >= 1:
            buscaveis.append((c, " ".join(str(termo).split())[:60]))
    if not buscaveis:
        log("Cupons: nenhum cupom ativo com escopo buscavel "
            "(categoria/marca/loja/produto) para procurar produto.")
        return
    from kw_ml_native import cards_from_rows, scan, scan_aba_cupons
    # Wallaci (23/12): tentar a aba Cupons do ML primeiro -- produtos
    # de dentro dela ja sao participantes; busca por termo e reserva.
    try:
        bruto_aba, resumo_aba = scan_aba_cupons(page)
        cartoes_aba, _ = cards_from_rows(
            bruto_aba, settings, limit=80, fonte_curada=True)
        log(f"Cupons: aba do ML leu {len(bruto_aba)} cartoes, "
            f"{len(cartoes_aba)} produtos aproveitaveis "
            f"(cupons conferidos: {resumo_aba}).")
    except Exception as exc:
        if type(exc).__name__ == "StopPilot":
            raise
        cartoes_aba = []
        log(f"Cupons: aba do ML nao leu ({type(exc).__name__}); "
            "seguindo pela busca por termo.")
    for cupom, termo in buscaveis[:5]:
        try:
            if cartoes_aba:
                cartoes = cartoes_aba
            else:
                bruto, _ = scan(page, _settings_com_buscas(settings, [termo]),
                                pages=1, incluir_ofertas=False)
                cartoes, _leitura = cards_from_rows(
                    bruto, settings, limit=40, fonte_curada=True)
        except Exception as exc:
            log(f"Cupom {cupom.codigo}: busca '{termo}' falhou "
                f"({type(exc).__name__}); seguindo.")
            continue
        novas = 0
        # Wallaci (23/12): cupom com preferencia para eletronicos,
        # supermercado, beleza, saude e casa; casa so desconto
        # muito bom. Ordena preferidos primeiro.
        _pref = ("eletron", "informatica", "smartphone", "perifer",
                 "mercado", "supermercado", "beleza", "saude",
                 "cuidado", "casa", "moveis", "cozinha")
        cartoes = sorted(cartoes, key=lambda c: 0 if any(
            k in _normalizar(str(getattr(c, "titulo", ""))) for k in _pref)
            else 1)
        for cartao in cartoes:
            if novas >= 3:
                break
            oferta = oferta_do_cartao(cartao)
            # Rigor do cupom (Wallaci 22/12): cupom nao e desculpa
            # para produto fraco. Marca com nome, nota comprovada,
            # vendidos de verdade e score fora do "Descartar".
            if not oferta.preco or oferta.desconto < 5:
                continue
            if oferta.nota is None or oferta.nota < 4.0:
                continue
            if oferta.vendidos is None or oferta.vendidos < 20:
                continue
            # Marca com nome saiu do rigor (Wallaci 22/12): era o
            # corte que zerava a busca por cupom. Nota, vendidos,
            # score e desconto total continuam segurando a qualidade.
            avaliacao = avaliar_curadoria(oferta, cfg)
            _elim = avaliacao.get("eliminatorios") or []
            if avaliacao["total"] < 35 and not (
                    _elim == ["panela_eletrica_bloqueada"]):
                continue
            desconto_cupom = cupom.desconto_para(oferta.preco)
            total_pct = oferta.desconto + (
                desconto_cupom / oferta.preco * 100 if desconto_cupom else 0)
            if total_pct < 20:
                continue
            _cat = categoria_diversidade(oferta)
            _tit = _normalizar(oferta.titulo)
            _casa = _cat in ("Cozinha", "Eletroportáteis",
                             "Eletrodomésticos grandes", "Móveis",
                             "Utilidades", "Limpeza doméstica") or \
                any(k in _tit for k in ("panela eletrica",
                    "panela de arroz", "air fryer", "airfryer",
                    "fritadeira"))
            _panela_air = any(k in _tit for k in (
                "panela eletrica", "panela de arroz", "air fryer",
                "airfryer", "fritadeira"))
            if _panela_air and total_pct < 50:
                continue
            if _casa and total_pct < 35:
                continue
            if not cupom.compativel(
                    oferta.preco, ttl_horas=cfg.cupom_sem_validade_horas,
                    titulo=oferta.titulo,
                    categoria=categoria_diversidade(oferta),
                    url=oferta.url, loja=oferta.loja):
                continue
            oferta.cupom = cupom.codigo
            oferta.fonte_encomenda = f"cupom {cupom.codigo}"
            if fila.adicionar(oferta, log=log):
                novas += 1
                contagens["cupom_produtos_novos"] += 1
                log(f"Cupom {cupom.codigo}: produto compativel na fila: "
                    f"'{oferta.titulo[:60]}' por {reais(oferta.preco)} "
                    f"(minima {reais(cupom.compra_minima) if cupom.compra_minima else '-'}).")
        log(f"Cupom {cupom.codigo} ('{termo}'): {len(cartoes)} cartoes, "
            f"{novas} produto(s) compativel(is) novo(s) na fila.")

def buscar_e_enfileirar(page, settings, cfg: AutoConfig, fila: Fila,
                        rodada: int | None, log) -> Counter:
    """Esteira: Mercado Livre (enfase) + Amazon + Shopee numa fila so.

    rodada=None usa (e avanca) a rodada persistida na fila, para cada
    busca pesquisar categorias diferentes da anterior mesmo em processo
    novo (clique no admin, CLI). Antes de buscar, poda o excedente por
    categoria da fila ja acumulada.
    """
    if rodada is None:
        rodada = fila.proxima_rodada_busca()
    if getattr(cfg, "buscas_editadas", None) is not None:
        _buscas = [str(b).strip() for b in cfg.buscas_editadas
                   if str(b).strip()]
        # Wallaci (23/12): categorias amplas em rotacao, 6 por
        # busca, para nao repetir nem pesar.
        if len(_buscas) > 3:
            _ini = (rodada * 3) % len(_buscas)
            _buscas = (_buscas + _buscas)[_ini:_ini + 3]
            log(f"Categorias da rodada: {', '.join(_buscas)}.")
        settings = _settings_com_buscas(settings, _buscas)
    teto_poda = getattr(cfg, "max_pendentes_categoria", 0)
    if _modo_cinco_abas(cfg) and teto_poda:
        teto_poda = max(teto_poda, 10)
    removidas = fila.aplicar_teto_categoria(teto_poda, log=log)
    if removidas:
        log(f"Diversidade: {removidas} pendente(s) acima do teto por "
            f"categoria sairam da fila (mantidas as de maior score).")
    contagens = Counter()
    promovidas = fila.reavaliar_monitorando(cfg, log=log)
    if promovidas:
        contagens["monitorando_promovidas"] += promovidas
    _buscar_por_cupons(page, settings, cfg, fila, log, contagens)
    pendentes = fila.pendentes(500)
    titulos_fila = [_normalizar(o.titulo) for o in pendentes]
    de_grupo = sum(1 for o in pendentes if getattr(o, "fonte_grupo", None))
    meta = getattr(cfg, "ofertas_grupo_meta_fila", 10)
    if getattr(cfg, "usar_ofertas_grupo", True) and \
            getattr(cfg, "busca_propria_complemento", True) and de_grupo >= meta:
        # Grupos sao a fonte principal: com a fila de grupo cheia, a
        # busca propria (que pegava coisa demais e repetida) nem roda.
        log(f"Busca propria pulada: {de_grupo} oferta(s) dos grupos na "
            f"fila (meta {meta}); hub/abas/catalogo sao complemento.")
        contagens["busca_propria_pulada_grupo"] = de_grupo
        return contagens
    if de_grupo:
        log(f"Fila com {de_grupo} oferta(s) dos grupos (fonte principal); "
            "busca propria entra como complemento.")
        if de_grupo >= max(1, meta // 2):
            cfg = replace(cfg, paginas=min(cfg.paginas, 3))
    if _modo_cinco_abas(cfg):
        log("Busca so nas 5 abas: hub (Ganhos extras, Mais vendidos) + "
            "ofertas (Todas, Relampago, Imbativeis). Amazon/Shopee e "
            "buscas de catalogo fora; grupos seguem fonte principal. "
            "Para voltar ao anterior: Fontes da busca = Completa.")
    _buscar_ml(page, settings, cfg, fila, rodada, log, contagens, titulos_fila)
    if cfg.usar_amazon and not _modo_cinco_abas(cfg):
        try:
            _buscar_amazon(page, settings, cfg, fila, rodada, log, contagens, titulos_fila)
        except Exception as exc:
            log(f"Amazon: erro inesperado ({type(exc).__name__}); seguindo.")
            contagens["amazon_erro"] += 1
    if cfg.usar_shopee and not _modo_cinco_abas(cfg):
        try:
            _buscar_shopee(settings, cfg, fila, log, contagens, titulos_fila)
        except Exception as exc:
            log(f"Shopee: erro inesperado ({type(exc).__name__}); seguindo.")
            contagens["shopee_erro"] += 1
    log(f"Curadoria comercial: {contagens['curadoria_avaliadas']} "
        f"avaliadas; antiga deixaria entrar "
        f"{contagens['curadoria_antiga_entrariam']}, nova publicou "
        f"{contagens['curadoria_nova_publicar']}, monitorando "
        f"{contagens['curadoria_nova_monitorar']}, descartou "
        f"{contagens['curadoria_nova_descartar']} "
        f"(score 0-100, minimo alta 70/normal 75/otimo preco 85).")
    log(f"Esteira: {contagens['novas_na_fila']} novas na fila "
        f"(ML {contagens['novas_mercadolivre']}, Amazon {contagens['novas_amazon']}, "
        f"Shopee {contagens['novas_shopee']}). Detalhe: {dict(contagens)}")
    return contagens



def _url_foto_grande(url: str) -> str:
    """Miniatura da galeria -> copia grande da mesma foto.

    ML: D_Q_NP_2X_<id>-AB.webp (miniatura quadrada) vira
    D_NQ_NP_<id>-F.jpg (forma real, ate 1200px). Amazon: token de
    tamanho vira _SL1500_. Sem padrao reconhecido, devolve igual.
    """
    if "mlstatic.com" in url:
        m = re.match(
            r"(https://http2\.mlstatic\.com/)D_[A-Z]+_NP(?:_2X)?_"
            r"(\d+-[A-Z]{3}\d+_\d+)(?:-[A-Za-z]+(?:-[^.]*)?)?"
            r"\.(?:webp|jpe?g|png)$", url, re.I)
        if m:
            return f"{m.group(1)}D_NQ_NP_{m.group(2)}-F.jpg"
        return url
    if "amazon" in url:
        return re.sub(r"\._[A-Z0-9_,]+_\.", "._SL1500_.", url)
    return url

def _aplicar_foto_real(oferta: Oferta, urls, log) -> bool:
    """Foto de cenario da galeria: DESLIGADA.

    Wallaci+Kayan testaram em 22/12 e nao gostaram do resultado
    (banner de apresentacao, painel de texto do vendedor). Voltou
    o padrao anterior: foto principal, quadrada, fundo branco,
    produto inteiro. Codigo mantido dormente para reativar se um
    dia pedirem; nao religar sem decisao dos dois.
    """
    return False
    try:
        from kw_imagem import escolher_foto_real
        from utils import fetch_bytes
    except Exception:
        return False
    _normalizar = _url_foto_grande
    def _baixar(url):
        from urllib.parse import urlsplit
        host = urlsplit(url).hostname or ""
        if not (host == "mlstatic.com" or host.endswith(".mlstatic.com")
                or host.endswith(".media-amazon.com")
                or host.endswith(".ssl-images-amazon.com")):
            raise ValueError("host_fora_da_galeria")
        try:
            return fetch_bytes(_normalizar(url), max_bytes=3_000_000,
                               timeout=12, retries=1)
        except Exception:
            return fetch_bytes(url, max_bytes=3_000_000,
                               timeout=12, retries=1)
    diagnostico = []
    try:
        escolhida = escolher_foto_real(urls, _baixar,
                                       diagnostico=diagnostico)
    except Exception:
        return False
    if not escolhida:
        log(f"Foto real: nenhuma candidata de cena em "
            f"'{oferta.titulo[:50]}' ({len(urls or [])} na galeria: "
            f"{', '.join(diagnostico) or 'galeria vazia'}); "
            f"mantive a foto principal.")
    if escolhida and _url_foto_grande(escolhida) != oferta.imagem:
        oferta.imagem = _url_foto_grande(escolhida)
        log(f"Foto real da galeria do anuncio para "
            f"'{oferta.titulo[:60]}' (cenario/uso, quadrada cheia).")
        return True
    return bool(escolhida)

def _preparar_amazon(page, settings, cfg, oferta: Oferta, log,
                     _fila_hist=None, validar_sanidade: bool = True) -> None:
    """Revalida preco na pagina da Amazon e monta o link com a tag."""
    from kw_ml_native import StopPilot
    tag = getattr(settings, "amazon_tag", "") or ""
    if not tag:
        raise StopPilot("amazon_sem_tag")
    if cfg.revalidar_preco:
        page.goto(oferta.url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        dados = page.evaluate("""() => ({
          preco: document.querySelector('#corePriceDisplay_desktop_feature_div .a-price:not(.a-text-price) .a-offscreen, #corePrice_feature_div .a-price:not(.a-text-price) .a-offscreen, #apex_desktop .a-price:not(.a-text-price) .a-offscreen, #priceblock_ourprice, #priceblock_dealprice')?.textContent || '',
          antigo: document.querySelector('.basisPrice .a-offscreen, #corePrice_feature_div .a-text-price .a-offscreen, .a-price.a-text-price .a-offscreen, [data-a-strike="true"] .a-offscreen, #listPrice, .priceBlockStrikePriceString, #corePriceDisplay_desktop_feature_div .a-text-price .a-offscreen, #apex_desktop .a-text-price .a-offscreen')?.textContent || ((document.body?.innerText || '').match(/De:\s*(R\$\s*[\d.]+,\d{2})/)?.[1] || ''),
          imagem: document.querySelector('#landingImage')?.getAttribute('data-old-hires') || document.querySelector('#landingImage')?.src || document.querySelector('meta[property="og:image"]')?.content || '',
          imagens: [...document.querySelectorAll('#altImages img, #imageBlock img, #landingImage')].map(e => e.getAttribute('data-old-hires') || e.src || '').filter(u => u.includes('amazon')),
          texto: [document.querySelector('#mir-layout-DELIVERY_BLOCK')?.innerText || '',
                  document.querySelector('#deliveryBlockMessage')?.innerText || '',
                  document.querySelector('#dynamicDeliveryMessage')?.innerText || '',
                  document.body ? document.body.innerText.slice(0, 12000) : ''].join(' ')
        })""")
        if dados.get("imagem") and not oferta.imagem:
            oferta.imagem = dados["imagem"]
        preco = _preco_br(dados.get("preco"))
        if not preco:
            raise StopPilot("preco_nao_confirmado_amazon")
        # Seletor acima so le o bloco de preco principal: o generico
        # '.a-price .a-offscreen' pegava parcela/outro produto da
        # pagina (PS5 25/12). E mesmo assim a trava abaixo barra
        # queda absurda antes de sobrescrever o preco da fila.
        if validar_sanidade and _preco_revalidado_absurdo(
                oferta.preco, preco):
            log(f"Pulando '{oferta.titulo[:60]}': preco relido na "
                f"Amazon {reais(preco)} e menos da metade do preco "
                f"da fila {reais(oferta.preco)} (parece parcela ou "
                "outra variante). Nao postei; oferta fica na fila "
                "e tento a proxima.")
            raise StopPilot("preco_revalidado_absurdo")
        if preco > oferta.preco * 1.02:
            if not getattr(oferta, "fonte_grupo", None):
                raise StopPilot("preco_subiu")
            # Preco do grupo e dica (Pix/cupom pareado): quem manda e
            # o preco verificado na pagina. Posta por ele se o desconto
            # continuar de pe; a conferencia final e em preparar().
            log(f"Grupo {oferta.fonte_grupo}: '{oferta.titulo[:60]}' "
                f"anunciado por {reais(oferta.preco)}, pagina Amazon "
                f"confirma {reais(preco)}; uso o preco verificado "
                "(anuncio do grupo pode ser Pix/cupom).")
        if preco != oferta.preco:
            oferta.preco_pix = False  # Pix era do preco antigo
        oferta.preco = preco
        # Pagina manda no prazo: evidencia do cartao de busca nao
        # sobrevive se a pagina nao confirmar (selo generico da
        # Amazon ja prometeu Natal com entrega em 30/12).
        oferta.entrega_texto = None
        oferta.entrega_ate = None
        oferta.chega_antes_natal = False
        _aplicar_evidencia_texto(oferta, dados.get("texto") or "")
        # Historico tambem na revalidacao Amazon (preco verificado).
        try:
            _fila_hist.registrar_observacao(oferta, fonte="revalidacao")
        except Exception:
            pass
        antigo = _preco_br(dados.get("antigo"))
        if antigo and antigo > preco:
            oferta.preco_antigo = antigo
        elif oferta.preco_antigo and oferta.preco_antigo <= preco:
            oferta.preco_antigo = None
        _aplicar_foto_real(oferta, dados.get("imagens") or [], log)
        from kw_ml_native import parse_coupon
        cupom = parse_coupon(dados.get("texto") or "")
        if cupom and not oferta.cupom:
            oferta.cupom = cupom
    m_asin = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", oferta.url)
    if m_asin:
        oferta.link_afiliado = (
            f"https://www.amazon.com.br/dp/{m_asin.group(1)}?tag={tag}")
    else:
        separador = "&" if "?" in oferta.url else "?"
        oferta.link_afiliado = f"{oferta.url}{separador}tag={tag}"


def _testador_padrao(page, url, codigo, log=None):
    from kw_ml_native import testar_cupom_carrinho
    import inspect
    if "log" in inspect.signature(testar_cupom_carrinho).parameters:
        return testar_cupom_carrinho(page, url, codigo, log=log)
    return testar_cupom_carrinho(page, url, codigo)  # fake/versao antiga


def aplicar_cupom(oferta: Oferta, fila: Fila, log, *, page=None,
                  cfg: AutoConfig | None = None, testador=None) -> None:
    """Cruzamento cupom x oferta: cupom ativo compativel entra no post.

    ML com pagina disponivel e cfg.testar_cupom: testa SO o cupom escolhido
    para este post no carrinho (decisao do operador), com cache por
    (cupom, produto). Pegou: preco final provado pelo desconto lido.
    Nao pegou: cupom marcado esgotado e tenta o proximo compativel no
    maximo 1 vez; sem outro, posta sem cupom. Nao testavel (verificacao,
    erro, pagina mudou): anuncia so o codigo, sem preco final prometido
    (opcao honesta: nao matar cupom bom por falha de leitura, nem prometer
    preco sem prova). Sem teste (Amazon/Shopee, flag desligada): regra
    calculada como antes. Cupom esgotado nunca entra nem e testado.
    """
    cfg = cfg or AutoConfig()
    if getattr(oferta, "fonte_grupo", None) and oferta.cupom:
        # Wallaci 23/12: cupom que veio na mensagem do grupo vai ao
        # post como esta, sem teste no carrinho -- se passou no grupo
        # deles, funciona. Excecao ao cupom pausado, so para grupo.
        # Preco anunciado e o verificado na pagina; codigo na linha.
        oferta.cupom_preco_final = None
        log(f"Cupom {oferta.cupom} do grupo {oferta.fonte_grupo} "
            f"anunciado sem teste (decisao do operador).")
        return
    if not kw_cupons:
        return
    if not getattr(cfg, "cupons_ativos", True):
        oferta.cupom = None
        oferta.cupom_preco_final = None
        return
    try:
        with kw_cupons.Cupons(fila.db_path) as loja_cupons:
            loja_cupons.expirar_vencidos(
                ttl_horas=cfg.cupom_sem_validade_horas)
            ativos = loja_cupons.ativos(
                ttl_horas=cfg.cupom_sem_validade_horas)
            candidatos = kw_cupons.cupons_compativeis(
                ativos, oferta.preco, loja=oferta.loja,
                ttl_horas=cfg.cupom_sem_validade_horas,
                titulo=oferta.titulo,
                categoria=categoria_diversidade(oferta), url=oferta.url)
            pareado = oferta.cupom if (getattr(oferta, "fonte_grupo", None) or str(getattr(oferta, "fonte_encomenda", "") or "").startswith("cupom ")) else None
            if pareado:
                # Cupom escrito na MESMA mensagem da oferta e evidencia
                # de escopo deste produto, mesmo que a tabela o tenha
                # guardado como desconhecido (ou nem tenha guardado,
                # se o captador leu a oferta antes do cupom). Sem isso
                # ele nunca anunciava sem teste perfeito no carrinho.
                # Esgotado/expirado/outra loja na tabela continua morto:
                # pareado nao ressuscita cupom.
                from dataclasses import replace as _replace_cupom
                achado = next((c for c in candidatos
                               if c.codigo == pareado), None)
                if achado is not None and not achado.escopo_conhecido:
                    candidatos[candidatos.index(achado)] = _replace_cupom(
                        achado, escopo_tipo="produto",
                        produto_titulo=oferta.titulo)
                    log(f"Cupom pareado {pareado} veio na mesma mensagem "
                        f"de '{oferta.titulo[:50]}': escopo deste produto.")
                elif achado is None:
                    registrado = loja_cupons.por_codigo(pareado)
                    if registrado is None:
                        candidatos.insert(0, kw_cupons.Cupom(
                            codigo=pareado, loja=oferta.loja,
                            escopo_tipo="produto",
                            produto_titulo=oferta.titulo,
                            fonte=getattr(oferta, "fonte_grupo", "") or ""))
                        log(f"Cupom pareado {pareado} da mensagem do grupo "
                            "ainda nao estava na tabela: entra como "
                            "candidato deste produto (teste no carrinho "
                            "no ML decide o preco final).")
                    elif (registrado.vigente(
                            ttl_horas=cfg.cupom_sem_validade_horas)
                            and registrado.utilizavel
                            and (not registrado.loja
                                 or registrado.loja == oferta.loja)):
                        # Vigente mas fora dos compativeis (minima/escopo
                        # da tabela): pareado da mensagem manda no
                        # escopo; minima continua valendo no calculo.
                        candidatos.insert(0, _replace_cupom(
                            registrado, escopo_tipo="produto",
                            produto_titulo=oferta.titulo))
                candidatos.sort(key=lambda c: c.codigo != pareado)
            if not candidatos:
                oferta.cupom_preco_final = None
                if pareado:
                    # Cupom pareado do grupo so vai ao post provado
                    # (candidato compativel + teste no carrinho no ML).
                    log(f"Cupom pareado {pareado} de '{oferta.titulo[:50]}' "
                        "nao esta compativel/vigente: nao anuncio.")
                    oferta.cupom = None
                if not oferta.cupom and getattr(oferta, "cupom_afiliado", False):
                    log(f"'{oferta.titulo[:50]}' tem etiqueta Cupom "
                        "Afiliado do hub, mas nenhum codigo foi descoberto "
                        "na pagina/tabela: post anuncia o beneficio sem "
                        "codigo nem preco final inventado.")
                if not oferta.cupom:
                    log(f"Sem cupom para '{oferta.titulo[:50]}': "
                        f"{len(ativos)} ativo(s) na tabela, nenhum "
                        f"compativel com {oferta.loja} a "
                        f"{reais(oferta.preco)} (loja/minima/validade). "
                        "Capture cupons na aba Cupons ou cole um cupom.")
                return
            testar = (page is not None and cfg.testar_cupom
                      and oferta.loja == "mercadolivre")
            # Escopo desconhecido/selecionados sem teste no carrinho nao
            # anuncia: nao da para afirmar que vale neste produto.
            # Com teste: no maximo 2 candidatos (o escolhido + 1 proximo).
            tentativas = 0
            for cupom in candidatos:
                if tentativas >= (2 if testar else 1):
                    break
                desconto = cupom.desconto_para(oferta.preco)
                if not testar:
                    if not cupom.escopo_conhecido:
                        log(f"Cupom {cupom.codigo} com escopo "
                            f"{cupom.escopo_tipo} sem teste no carrinho "
                            f"({oferta.loja}): nao anuncio sem prova.")
                        continue
                    tentativas += 1
                    oferta.cupom = cupom.codigo
                    oferta.cupom_preco_final = (
                        round(oferta.preco - desconto, 2) if desconto > 0 else None)
                    log(f"Cupom {cupom.codigo} compativel com '{oferta.titulo[:50]}'"
                        + (f": preco final {reais(oferta.cupom_preco_final)}."
                           if desconto > 0 else
                           " (sem percentual conhecido; anuncia so o codigo)."))
                    return
                tentativas += 1
                resultado = loja_cupons.teste_cache(
                    cupom.codigo, oferta.url,
                    validade_horas=cfg.cupom_teste_cache_horas)
                if resultado is None:
                    resultado = testador(page, oferta.url, cupom.codigo) \
                        if testador else _testador_padrao(
                            page, oferta.url, cupom.codigo, log=log)
                    # nao_testavel e falha transitoria do teste
                    # (variacao, botao): cachear 6h impedia retestar
                    # depois do conserto (kit shorts 22/12).
                    if resultado.get("estado") != "nao_testavel":
                        loja_cupons.registrar_teste_cache(
                            cupom.codigo, oferta.url, resultado)
                loja_cupons.registrar_teste(
                    cupom.codigo, resultado.get("estado", ""),
                    resultado.get("desconto"))
                estado = resultado.get("estado")
                if estado == "pegou":
                    desconto_lido = resultado.get("desconto") or desconto
                    # Preco da variacao escolhida no teste (voltagem etc.)
                    # e a base do preco final provado, nao o do cartao.
                    base = resultado.get("preco_variacao") or oferta.preco
                    if resultado.get("preco_variacao") and \
                            abs(base - oferta.preco) > 0.01:
                        log(f"Preco final do cupom calculado sobre a "
                            f"variacao testada ({reais(base)}), nao sobre "
                            f"o preco do cartao ({reais(oferta.preco)}).")
                    oferta.cupom = cupom.codigo
                    oferta.cupom_preco_final = (
                        round(base - desconto_lido, 2)
                        if desconto_lido else None)
                    log(f"Cupom {cupom.codigo} TESTADO no carrinho e pegou em "
                        f"'{oferta.titulo[:50]}'"
                        + (f": preco final {reais(oferta.cupom_preco_final)}."
                           if oferta.cupom_preco_final else "."))
                    return
                if estado == "nao_pegou":
                    # So cupom geral morto mata o codigo. Restrito ou
                    # desconhecido pode valer em outro produto/categoria:
                    # resultado fica no cache por produto, sem matar.
                    if cupom.escopo_tipo == "geral":
                        loja_cupons.marcar_esgotado(cupom.codigo)
                        log(f"Cupom {cupom.codigo} nao pegou no carrinho "
                            f"({resultado.get('motivo', '')}): marcado esgotado.")
                    else:
                        log(f"Cupom {cupom.codigo} nao pegou neste produto "
                            f"({resultado.get('motivo', '')}); escopo "
                            f"{cupom.escopo_tipo}, nao mato o codigo.")
                    continue
                # nao_testavel: NAO anuncia. Sem prova no carrinho o
                # post sairia com preco cheio + linha de cupom, que
                # le como "esse preco e com cupom" (Wallaci 22/12,
                # FORTUNAVERAO20). Posta sem cupom; o codigo nao e
                # morto, so nao foi provado neste produto agora.
                log(f"Cupom {cupom.codigo} nao testavel agora "
                    f"({resultado.get('motivo', '')}): nao anuncio "
                    "sem prova no carrinho.")
                continue
            oferta.cupom = None
            oferta.cupom_preco_final = None
            log(f"Sem cupom para '{oferta.titulo[:50]}': candidato(s) "
                "nao pegaram no carrinho.")
    except Exception as exc:
        log(f"Cruzamento de cupom falhou ({type(exc).__name__}: {exc}); "
            "post segue sem cupom da tabela.")
        return


def _urls_geraveis_ml(oferta: Oferta, page=None) -> list[tuple[str, str]]:
    """URLs do MESMO produto para tentar no gerador oficial, em ordem.

    A URL canonica resolvida do redirect do grupo pode ser /up/MLBU...
    (produto de usuario) ou slug, que o gerador as vezes recusa; a
    pagina revalidada ja redirecionou para a URL real do anuncio/
    catalogo. Nunca deriva anuncio de ID de catalogo (ou vice-versa):
    sao espacos de ID diferentes e trocaria o produto.
    """
    candidatas: list[tuple[str, str]] = []

    def _juntar(url, kind):
        if url and all(url != u for u, _k in candidatas):
            candidatas.append((url, kind or oferta.kind))

    url_pagina = getattr(page, "url", None) if page is not None else None
    if isinstance(url_pagina, str) and url_pagina.startswith("http"):
        try:
            import kw_grupo_ofertas as _grupo_mod
            canonica = _grupo_mod.canonizar_url(url_pagina)
        except Exception:
            canonica = None
        if canonica and canonica[0] == "mercadolivre":
            _loja, url_canonica, kind = canonica
            id_pagina = id_produto(url_canonica, "mercadolivre")
            id_oferta = id_produto(oferta.url, "mercadolivre")
            # Pagina do mesmo produto (ou oferta sem ID legivel, ex.
            # /up/MLBU): a URL final e a geravel.
            if not id_oferta or not id_pagina or id_pagina == id_oferta:
                _juntar(url_canonica, kind)
    _juntar(oferta.url, oferta.kind)
    return candidatas


def _gerar_link_proprio(page, settings, oferta: Oferta, card, log,
                        generate_candidate, StopPilot) -> str:
    """Link curto oficial, tentando as URLs geraveis do mesmo produto.

    Falha do gerador numa forma de URL nao mata a oferta de grupo:
    tenta a proxima forma e loga o motivo exato de cada recusa.
    Parada do operador (captcha/login/HTTP) sobe na hora.
    """
    tentativas = _urls_geraveis_ml(oferta, page)
    ultimo_motivo = "gerador_sem_link"
    for url, kind in tentativas:
        # Card do kw_ml_native e frozen: copia com replace(), nunca muta.
        cartao = cartao_da_oferta(oferta)
        try:
            cartao = replace(cartao, url=url, kind=kind)
        except TypeError:  # cartao nao-dataclass (fakes): muta a copia
            cartao.url, cartao.kind = url, kind
        try:
            resultado = generate_candidate(page, cartao, settings)
        except StopPilot as exc:
            motivo = str(exc)
            if _eh_parada_operador(motivo):
                raise
            ultimo_motivo = motivo
            log(f"Gerador recusou '{oferta.titulo[:60]}' "
                f"({motivo}) na URL {url}; "
                + ("tentando outra forma do mesmo produto."
                   if url != tentativas[-1][0] else
                   "sem outra forma para tentar."))
            continue
        link = resultado.get("link_candidato")
        if not link:
            ultimo_motivo = "gerador_sem_link"
            continue
        if url != oferta.url:
            log(f"URL geravel de '{oferta.titulo[:60]}': {url} "
                f"(antes {oferta.url}).")
            oferta.url, oferta.kind = url, kind
        if not resultado.get("etiqueta_conferida"):
            log("Link curto do gerador oficial aceito (etiqueta nao "
                "conferivel no link curto; sessao e do operador).")
        return link
    raise StopPilot(ultimo_motivo)


def _grupo_desconto_de_pe(oferta: Oferta, cfg: AutoConfig,
                          preco_anunciado: float | None) -> bool:
    """Oferta de grupo posta pelo preco VERIFICADO, nao pelo anunciado.

    De pe quando o preco efetivo (com cupom provado, se houver) mantem
    o desconto minimo contra o preco antigo, ou volta ao preco que o
    grupo anunciou (Pix/cupom). Sem preco antigo comprovado, o preco
    verificado igual/menor que o anunciado basta.
    """
    if getattr(oferta, "fonte_grupo", None) and oferta.cupom:
        return True  # cupom do grupo: preco final e no carrinho deles
    efetivo = oferta.cupom_preco_final or oferta.preco
    if preco_anunciado and efetivo <= preco_anunciado * 1.02:
        return True
    if oferta.preco_antigo and oferta.preco_antigo > efetivo:
        return (1 - efetivo / oferta.preco_antigo) * 100 >= \
            desconto_minimo_categoria(oferta)
    return False


def _segura_por_entrega(oferta: Oferta, cfg: AutoConfig, log) -> bool:
    """Filtro de prazo ligado e oferta sem evidencia ate a data:
    segura na fila (nao recusa, nao posta)."""
    if kw_entrega is None or not kw_entrega.filtro_entrega_ativo(cfg):
        return False
    if kw_entrega.passa_no_prazo(oferta, cfg):
        return False
    oferta.ultimo_erro = "entrega_sem_prazo_comprovado"
    log(f"Segurando '{oferta.titulo[:60]}': filtro de entrega ligado "
        f"e sem prazo comprovado ate "
        f"{kw_entrega.data_limite_config(cfg):%d/%m} "
        "(continua na fila, nao postei).")
    return True


def preparar(page, settings, cfg: AutoConfig, fila: Fila,
             quantas: int, log, somente_id: int | None = None) -> list[Oferta]:
    """Revalida preco + gera link das proximas ofertas. Nao envia nada.
    somente_id prepara uma oferta especifica (encomenda)."""
    from kw_ml_native import StopPilot, generate_candidate, revalidate_card
    prontas: list[Oferta] = []
    tentadas = 0
    candidatas = fila.pendentes(200)
    if somente_id is None:
        # Wallaci (23/12): produto com cupom nao posta no
        # automatico por enquanto, so observar na esteira.
        # Aprovacao manual (somente_id) continua postando.
        candidatas = [o for o in candidatas if not (
            getattr(o, "cupom", None) or str(
                getattr(o, "fonte_encomenda", "") or ""
            ).startswith("cupom"))]
    if somente_id is None and kw_entrega is not None \
            and kw_entrega.filtro_entrega_ativo(cfg):
        # Prioridade de postagem: prazo ja comprovado primeiro; quem
        # ja foi segurado sem prazo vai pro fim, senao todo ciclo
        # revalida os mesmos itens e demora minutos pra postar.
        candidatas.sort(key=lambda o: (
            0 if kw_entrega.passa_no_prazo(o, cfg) else
            2 if o.ultimo_erro == "entrega_sem_prazo_comprovado" else 1))
    if somente_id is not None:
        # Aprovacao manual/encomenda: acha tambem em monitorando
        # (curadoria tinha segurado) e a escolha do operador manda.
        candidatas = [o for o in candidatas + fila._linhas("monitorando", 500)
                      if o.id == somente_id]
    for oferta in candidatas:
        # Falha numa oferta (grupo ou nao) nao trava o ciclo: tenta a
        # proxima, com teto generoso de tentativas por ciclo.
        if len(prontas) >= quantas or tentadas >= quantas + 40:
            break
        # Repetido ja na fila (outra fonte entrou antes de postar, ou
        # postou neste ciclo): sai sem consumir a tentativa e o ciclo
        # pega a proxima oferta diferente.
        if any(_mesmo_produto(id_produto(oferta.url, oferta.loja),
                              titulo_chave(oferta.titulo),
                              imagem_chave(oferta.imagem),
                              id_produto(pronta.url, pronta.loja),
                              titulo_chave(pronta.titulo),
                              imagem_chave(pronta.imagem))
               for pronta in prontas):
            oferta.status = "recusada"
            oferta.ultimo_erro = "repetido_mesmo_ciclo"
            fila.atualizar(oferta)
            log(f"Pulando '{oferta.titulo[:60]}': repetido do mesmo "
                "produto ja preparado neste ciclo.")
            continue
        info_rep = fila.repetido(oferta)
        if info_rep and info_rep["bloqueado"]:
            oferta.status = "recusada"
            oferta.ultimo_erro = "repetido_postado_recente"
            fila.atualizar(oferta)
            fila.log_repetido(log, oferta, info_rep)
            continue
        if info_rep and info_rep.get("liberado_por_queda"):
            fila.log_repetido(log, oferta, info_rep)
        avaliacao = avaliar_curadoria(
            oferta, cfg, historico=fila.historico_precos(oferta))
        oferta.estado_curadoria = avaliacao["estado"]
        oferta.score_curadoria = avaliacao["total"]
        oferta.criterios_curadoria = avaliacao["criterios"]
        if avaliacao["estado"] != "publicar" \
                and somente_id is None \
                and not getattr(oferta, "fonte_encomenda", None):
            # Fila antiga nao escapa da curadoria nova: bom com preco
            # comum volta a monitorar; ruim e descartado. Nao consome
            # tentativa de postagem.
            oferta.status = ("monitorando"
                             if avaliacao["estado"] == "monitorar"
                             else "recusada")
            oferta.ultimo_erro = (avaliacao["motivo_descarte"]
                                  or "curadoria_monitorar")
            fila.atualizar(oferta)
            log(f"Pulando '{oferta.titulo[:60]}': curadoria "
                f"{avaliacao['estado']} (score {avaliacao['total']}/100, "
                f"minimo {avaliacao['score_minimo']} "
                f"{avaliacao['prioridade']}). Nao postei.")
            continue
        tentadas += 1
        if oferta.loja == "mercadolivre" and oferta.link_afiliado \
                and "meli.la/" not in oferta.link_afiliado \
                and "/sec/" not in oferta.link_afiliado:
            oferta.link_afiliado = None  # regenera como link curto
        card = cartao_da_oferta(oferta)
        de_grupo = bool(getattr(oferta, "fonte_grupo", None))
        preco_anunciado_grupo = oferta.preco if de_grupo else None
        if de_grupo:
            log(f"Preparando oferta do grupo {oferta.fonte_grupo}: "
                f"'{oferta.titulo[:60]}' [{oferta.loja}] anunciado por "
                f"{reais(oferta.preco)}"
                + (f" com cupom pareado {oferta.cupom}" if oferta.cupom
                   else "")
                + "; revalidando preco e gerando link proprio "
                  "(link do grupo nunca e postado).")
        try:
            if oferta.loja == "amazon":
                _preparar_amazon(
                    page, settings, cfg, oferta, log, fila,
                    validar_sanidade=somente_id is None and not de_grupo)
                oferta.ultimo_erro = None
                if _segura_por_entrega(oferta, cfg, log):
                    fila.atualizar(oferta)
                    continue
                fila.atualizar(oferta)
                aplicar_cupom(oferta, fila, log, cfg=cfg)
                if de_grupo and not _grupo_desconto_de_pe(
                        oferta, cfg, preco_anunciado_grupo):
                    oferta.status = "recusada"
                    oferta.ultimo_erro = "desconto_caiu_na_revalidacao"
                    fila.atualizar(oferta)
                    log(f"Pulando oferta do grupo '{oferta.titulo[:60]}': "
                        f"preco verificado {reais(oferta.preco)} nao "
                        f"mantem o desconto da categoria nem "
                        f"volta ao anunciado "
                        f"{reais(preco_anunciado_grupo)}. Nao postei.")
                    continue
                fila.atualizar(oferta)
                if de_grupo:
                    log(f"Oferta do grupo pronta: '{oferta.titulo[:60]}' "
                        f"por {reais(oferta.cupom_preco_final or oferta.preco)}"
                        + (f" com cupom {oferta.cupom}" if oferta.cupom
                           else "")
                        + f", link proprio com tag: {oferta.link_afiliado}")
                prontas.append(oferta)
                continue
            if oferta.loja == "shopee":
                if not oferta.link_afiliado:
                    raise StopPilot("shopee_sem_link_curto")
                oferta.ultimo_erro = None
                if _segura_por_entrega(oferta, cfg, log):
                    fila.atualizar(oferta)
                    continue
                fila.atualizar(oferta)
                aplicar_cupom(oferta, fila, log, cfg=cfg)
                fila.atualizar(oferta)
                prontas.append(oferta)
                continue
            if cfg.revalidar_preco:
                conf = revalidate_card(page, card)
                if not conf["ok"] and de_grupo \
                        and conf["reason"] == "preco_subiu" \
                        and conf.get("price") is not None:
                    # Grupo anuncia preco final (Pix/cupom pareado); a
                    # pagina mostra o preco cheio e a revalidacao
                    # recusava SEMPRE antes de testar o cupom. Regra:
                    # vale o preco verificado; cupom pareado e testado
                    # e a conferencia de desconto e no fim, com o preco
                    # efetivo. Anunciar preco nao verificado, nunca.
                    log(f"Grupo {oferta.fonte_grupo}: "
                        f"'{oferta.titulo[:60]}' anunciado por "
                        f"{reais(preco_anunciado_grupo)}, pagina confirma "
                        f"{reais(float(conf['price']))}; sigo pelo preco "
                        "verificado e testo o cupom pareado antes de "
                        "decidir.")
                    conf = {**conf, "ok": True}
                if not conf["ok"]:
                    oferta.tentativas += 1
                    oferta.ultimo_erro = conf["reason"]
                    if conf["reason"] == "preco_subiu" or oferta.tentativas >= cfg.max_tentativas:
                        oferta.status = "recusada"
                    fila.atualizar(oferta)
                    log(f"Pulando '{oferta.titulo[:60]}': {conf['reason']} "
                        f"(anunciado {reais(oferta.preco)}). Nao postei.")
                    continue
                # Mesma trava da Amazon (PS5 25/12): busca propria com
                # preco relido menor que a metade do da fila nao posta
                # (parcela/outra variante). Grupo e aprovacao manual
                # ficam fora, pelas regras do Wallaci. Oferta nao some:
                # fica pendente e o ciclo tenta a proxima.
                if not de_grupo and somente_id is None \
                        and _preco_revalidado_absurdo(
                            preco_anunciado_grupo, conf.get("price")):
                    oferta.tentativas += 1
                    oferta.ultimo_erro = "preco_revalidado_absurdo"
                    if oferta.tentativas >= cfg.max_tentativas:
                        oferta.status = "recusada"
                    fila.atualizar(oferta)
                    log(f"Pulando '{oferta.titulo[:60]}': preco relido "
                        f"{reais(float(conf['price']))} e menos da "
                        f"metade do preco da fila "
                        f"{reais(preco_anunciado_grupo)} (parece "
                        "parcela ou outra variante). Nao postei; "
                        "oferta fica na fila e tento a proxima.")
                    continue
                # Nota/vendidos lidos na pagina: preenchem o que o
                # cartao da aba nao mostrava; comprovado abaixo do
                # minimo nao posta (ausente continua nao inventado).
                if conf.get("rating") is not None:
                    oferta.nota = conf["rating"]
                if conf.get("sold") is not None:
                    oferta.vendidos = conf["sold"]
                if ((oferta.nota is not None and oferta.nota < cfg.nota_min)
                        or (oferta.vendidos is not None
                            and oferta.vendidos < cfg.vendidos_min)):
                    # Grupo nao escapa dos filtros (curadoria nova).
                    oferta.status = "recusada"
                    oferta.ultimo_erro = "nota_vendidos_abaixo_do_minimo_pagina"
                    fila.atualizar(oferta)
                    log(f"Pulando '{oferta.titulo[:60]}': nota/vendidos "
                        f"comprovados na pagina abaixo do minimo "
                        f"(nota {oferta.nota}, vendidos {oferta.vendidos}).")
                    continue
                if conf.get("coupon") and not oferta.cupom:
                    oferta.cupom = conf["coupon"]
                if conf.get("pix"):
                    oferta.preco_pix = True
                elif float(conf["price"]) != oferta.preco:
                    oferta.preco_pix = False
                if conf.get("entrega_ate"):
                    oferta.entrega_texto = conf.get("entrega_texto")
                    oferta.entrega_ate = conf["entrega_ate"]
                    oferta.chega_antes_natal = bool(
                        conf.get("chega_antes_natal"))
                else:
                    oferta.entrega_texto = None
                    oferta.entrega_ate = None
                    oferta.chega_antes_natal = False
                if conf.get("image") and not oferta.imagem:
                    oferta.imagem = conf["image"]
                _aplicar_foto_real(oferta, conf.get("images") or [], log)
                oferta.preco = float(conf["price"])
                fila.registrar_observacao(oferta, fonte="revalidacao")
                antigo_pagina = (float(conf["previous"])
                                 if conf["previous"] is not None else None)
                # Sem "de" na pagina, o "de" anunciado no grupo segue
                # como referencia do desconto (preco final continua
                # sendo o verificado).
                # "De" do cartao so vale se for plausivel: desconto
                # acima de 60% vindo de cartao costuma ser preco de
                # outra variacao/vendedor (creatina 22/12: cartao
                # dizia de 71,82, pagina nao confirmava nenhum dos
                # dois). Sem confirmacao na pagina, nao anuncia "de"
                # inflado; posta so o preco verificado.
                antigo_cartao = (
                    oferta.preco_antigo
                    if oferta.preco_antigo
                    and oferta.preco_antigo > oferta.preco
                    and (1 - oferta.preco / oferta.preco_antigo) <= 0.60
                    else None)
                oferta.preco_antigo = antigo_pagina or antigo_cartao
                if oferta.desconto < desconto_minimo_categoria(oferta) \
                        and oferta.preco_antigo \
                        and not (de_grupo and oferta.cupom):
                    # Com cupom pareado, a conferencia espera o teste
                    # no carrinho (preco efetivo), no fim de preparar().
                    oferta.status = "recusada"
                    oferta.ultimo_erro = "desconto_caiu_na_revalidacao"
                    fila.atualizar(oferta)
                    log(f"Pulando '{oferta.titulo[:60]}': desconto caiu na revalidacao.")
                    continue
                card = cartao_da_oferta(oferta)
            if not oferta.link_afiliado:
                oferta.link_afiliado = _gerar_link_proprio(
                    page, settings, oferta, card, log,
                    generate_candidate, StopPilot)
            oferta.ultimo_erro = None
            # Prazo antes do cupom: item segurado pelo filtro de
            # entrega nao entra no carrinho a toa (22/12: cada ciclo
            # testava o mesmo cupom em item que nao ia postar).
            if _segura_por_entrega(oferta, cfg, log):
                fila.atualizar(oferta)
                continue
            aplicar_cupom(oferta, fila, log, page=page, cfg=cfg)
            if de_grupo and not _grupo_desconto_de_pe(
                    oferta, cfg, preco_anunciado_grupo):
                oferta.status = "recusada"
                oferta.ultimo_erro = "desconto_caiu_na_revalidacao"
                fila.atualizar(oferta)
                log(f"Pulando oferta do grupo '{oferta.titulo[:60]}': "
                    f"preco verificado {reais(oferta.preco)}"
                    + (f", com cupom {reais(oferta.cupom_preco_final)}"
                       if oferta.cupom_preco_final else "")
                    + f" nao mantem o desconto da categoria "
                      f"nem volta ao anunciado "
                      f"{reais(preco_anunciado_grupo)}. Nao postei; "
                      "tentando a proxima.")
                continue
            if not oferta.imagem:
                # Wallaci (23/12): post sem imagem nao sai.
                oferta.status = "recusada"
                oferta.ultimo_erro = "sem_imagem"
                fila.atualizar(oferta)
                log(f"Pulando '{oferta.titulo[:60]}': sem imagem "
                    "do produto. Nao postei; tentando a proxima.")
                continue
            fila.atualizar(oferta)  # link guardado antes de enviar
            if de_grupo:
                log(f"Oferta do grupo pronta: '{oferta.titulo[:60]}' "
                    f"por {reais(oferta.cupom_preco_final or oferta.preco)}"
                    + (f" com cupom {oferta.cupom}" if oferta.cupom else "")
                    + f", link proprio gerado: {oferta.link_afiliado}")
            prontas.append(oferta)
        except StopPilot as exc:
            motivo = str(exc)
            oferta.tentativas += 1
            oferta.ultimo_erro = motivo
            if oferta.tentativas >= cfg.max_tentativas and not _eh_parada_operador(motivo):
                oferta.status = "recusada"
            fila.atualizar(oferta)
            origem = (f" do grupo {oferta.fonte_grupo}"
                      if getattr(oferta, "fonte_grupo", None) else "")
            log(f"Falha em oferta{origem} '{oferta.titulo[:60]}': {motivo}"
                + ("" if _eh_parada_operador(motivo)
                   else "; tentando a proxima."))
            if _eh_parada_operador(motivo):
                raise
        except Exception as exc:  # erro inesperado numa oferta nao derruba o ciclo
            oferta.tentativas += 1
            oferta.ultimo_erro = type(exc).__name__
            if oferta.tentativas >= cfg.max_tentativas:
                oferta.status = "recusada"
            fila.atualizar(oferta)
            import traceback as _tb
            resumo = " | ".join(
                linha.strip() for linha in
                _tb.format_exception_only(type(exc), exc) if linha.strip())
            quadros = _tb.extract_tb(exc.__traceback__)[-3:]
            onde = "; ".join(
                f"{Path(q.filename).name}:{q.lineno} {q.name}"
                for q in quadros)
            log(f"Erro inesperado em '{oferta.titulo[:60]}': {resumo} "
                f"[{onde}]")
    return prontas


def enviar(settings, cfg: AutoConfig, fila: Fila, prontas: list[Oferta],
           *, dry_run: bool, log) -> int:
    """Posta no WhatsApp (canais do .env). Dry-run so mostra a mensagem."""
    from main import build_channels
    canais, worker = build_channels(settings, dry_run=dry_run)
    canais = [c for c in canais if c.name.startswith("whatsapp:")]
    if not canais and not dry_run:
        raise RuntimeError(
            "WhatsApp nao configurado no .env (WHATSAPP_ENABLED/WHATSAPP_TARGETS). "
            "Nada foi enviado.")
    postadas = 0
    try:
        for oferta in prontas:
            texto = montar_mensagem(oferta, cfg=cfg)
            if dry_run:
                # Testar sem enviar nao consome a oferta nem libera
                # repeticao: status/postada_em/historico intactos.
                imprimir_seguro(f"\n[DRY-RUN WhatsApp - nada enviado]\n{texto}\n"
                                f"[imagem] {oferta.imagem or '(sem imagem)'}\n")
                # Aba Teste mensagem do painel mostra esta previa.
                try:
                    import json as _json
                    (BASE / "ultima-mensagem-teste.json").write_text(
                        _json.dumps({"texto": texto,
                                     "imagem": oferta.imagem,
                                     "quando": time.time()},
                                    ensure_ascii=False),
                        encoding="utf-8")
                except Exception:
                    pass
                log(f"Dry-run de '{oferta.titulo[:60]}': nada enviado, "
                    "oferta continua pendente (nao conta como postada).")
                continue
            resultados = [canal.send(texto, oferta.imagem) for canal in canais]
            if all(r.ok for r in resultados):
                oferta.status = "postada"
                oferta.postada_em = time.time()
                oferta.reativada_conferida = False
                fila.registrar_postagem(oferta, "postada",
                                        oferta.postada_em)
                postadas += 1
                log(f"Postada no WhatsApp: {oferta.titulo[:70]} por {reais(oferta.preco)}")
            elif any(getattr(r, "uncertain", False) for r in resultados):
                # Sem ACK, mas na pratica chegou (todas as incertas
                # conferidas estavam no grupo). Conta como postada
                # para dedup e nunca reenvia: sem marcacao manual.
                oferta.status = "postada"
                oferta.postada_em = time.time()
                oferta.reativada_conferida = False
                # Incerta conta como postada para dedup ate conferir.
                fila.registrar_postagem(oferta, "postada",
                                        oferta.postada_em)
                oferta.ultimo_erro = "envio_sem_confirmacao"
                postadas += 1
                log(f"Envio sem ACK de '{oferta.titulo[:60]}': "
                    "contando como postada, sem reenvio nem marcacao manual.")
            else:
                oferta.tentativas += 1
                oferta.ultimo_erro = "; ".join(r.error or "falha" for r in resultados)
                if oferta.tentativas >= cfg.max_tentativas or any(
                        getattr(r, "permanent", False) for r in resultados):
                    oferta.status = "recusada"
                log(f"WhatsApp recusou '{oferta.titulo[:60]}': {oferta.ultimo_erro}")
            fila.atualizar(oferta)
    finally:
        if worker is not None:
            worker.close()
    return postadas



def buscar_encomenda(page, settings, cfg: AutoConfig, fila: Fila,
                     termo: str, *, relaxar: bool = True, log=None,
                     carrossel: bool = False, preco_max=None) -> dict:
    """Busca sob encomenda: ML por termo + Amazon por termo.

    Nao corta pelo filtro de entrega nem pela curadoria: resultados
    fora do filtro vem marcados com o motivo (relaxar) ou somem
    (sem relaxar). Ordena por preco final estimado (cupom de regra
    conhecida) ou preco. Persiste para o admin exibir.
    """
    import kw_encomenda
    from kw_ml_native import cards_from_rows, scan
    log = log or Registro()
    termo = " ".join(str(termo or "").split())[:80]
    if len(termo) < 2:
        raise ValueError("termo de encomenda muito curto")
    ofertas: list[Oferta] = []
    bruto, _paginas = scan(page, _settings_com_buscas(settings, [termo]),
                           pages=1, incluir_ofertas=False)
    cartoes, leitura = cards_from_rows(bruto, settings, limit=60,
                                       fonte_curada=True)
    ofertas += [oferta_do_cartao(c) for c in cartoes]
    log(f"Encomenda '{termo}': ML {len(cartoes)} cartoes "
        f"({leitura.get('com_preco_comprovado', 0)} com preco).")
    if cfg.usar_amazon and getattr(settings, "amazon_tag", ""):
        url = "https://www.amazon.com.br/s?k=" + termo.replace(" ", "+")
        amazon = _coletar_amazon(page, settings, [url], log)
        ofertas += amazon
        log(f"Encomenda '{termo}': Amazon {len(amazon)} ofertas.")
    cupons = fila._cupons_ativos()
    resultados = []
    vistos = set()
    for oferta in ofertas:
        if not oferta.preco or oferta.url in vistos:
            continue
        vistos.add(oferta.url)
        oferta.fonte_encomenda = termo
        if carrossel:
            score, motivos = kw_encomenda.gatilho_vendas(
                oferta, preco_max,
                desconto_min=float(getattr(cfg, "desconto_min", 20) or 20),
                nota_min=float(getattr(cfg, "nota_min", 4.3) or 4.3))
            if score is None:
                continue
            oferta.score_curadoria = score
            motivos = [f"gatilho de vendas {score:g}"]
        else:
            motivos = kw_encomenda.motivos_fora_do_filtro(oferta, cfg)
            if motivos and not relaxar:
                continue
        preco_final, cupom = kw_encomenda.preco_final_estimado(oferta, cupons)
        resultados.append((oferta, motivos, preco_final, cupom))
    if carrossel:
        resultados.sort(key=lambda item: -(item[0].score_curadoria or 0))
    else:
        resultados.sort(key=lambda item: item[2])
    resultados = resultados[:30]
    with kw_encomenda.Encomendas(cfg.db_path) as loja:
        encomenda_id = loja.registrar_busca(termo, relaxar, resultados)
    log(f"Encomenda '{termo}': {len(resultados)} resultado(s) "
        f"ordenados por preco final"
        + (" (fora do filtro marcados)." if relaxar else "."))
    return {"encomenda_id": encomenda_id, "termo": termo,
            "resultados": len(resultados)}


def enfileirar_encomenda(cfg: AutoConfig, resultado_id: int,
                         log=None) -> dict:
    """Coloca o resultado escolhido na fila (pedido de cliente fura
    a curadoria; revalidacao/link/cupom no preparar continuam)."""
    import kw_encomenda
    log = log or Registro()
    with kw_encomenda.Encomendas(cfg.db_path) as loja:
        resultado = loja.resultado(resultado_id)
    if not resultado:
        return {"ok": False, "erro": "resultado de encomenda nao encontrado"}
    dados = {k: v for k, v in resultado["oferta"].items()
             if k in Oferta.__dataclass_fields__ and k != "id"}
    oferta = Oferta(**dados)
    oferta.status = "pendente"
    oferta.link_afiliado = None
    oferta.postada_em = None
    oferta.tentativas = 0
    with Fila(cfg.db_path) as fila:
        entrou = fila.adicionar(oferta, log=log)
        if not entrou:
            # Ja pendente/repetido: acha a linha existente pelo URL.
            for existente in fila._linhas("pendente", 500):
                if existente.url == oferta.url:
                    oferta = existente
                    entrou = True
                    break
    if not entrou:
        return {"ok": False,
                "erro": "produto repetido/postado recente; nao entrou na fila"}
    log(f"Encomenda: '{oferta.titulo[:60]}' na fila (id {oferta.id}), "
        "prioridade de pedido.")
    return {"ok": True, "oferta_id": oferta.id}


def preparar_encomenda(settings, cfg: AutoConfig, resultado_id: int,
                       *, enviar_de_verdade: bool = False,
                       log=None) -> dict:
    """Enfileira + prepara (revalida, link proprio, cupom) o resultado
    e grava a mensagem pronta para copiar. Com enviar_de_verdade,
    posta essa oferta. Nunca mensagem com link sem etiqueta."""
    import kw_encomenda
    from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
    log = log or Registro()
    # Encomenda e escolha manual do operador: filtro de entrega nao
    # segura (selo so entra com prazo comprovado, como sempre).
    cfg = AutoConfig(**{**cfg.__dict__, "so_entrega_antes_limite": False})
    enfileirada = enfileirar_encomenda(cfg, resultado_id, log=log)
    if not enfileirada.get("ok"):
        return enfileirada
    oferta_id = enfileirada["oferta_id"]
    with Fila(cfg.db_path) as fila:
        from playwright.sync_api import sync_playwright
        with profile_lock(), sync_playwright() as p:
            ctx = launch_context(p)
            try:
                prontas = preparar(pagina_unica(ctx), settings, cfg, fila,
                                   1, log, somente_id=oferta_id)
            finally:
                fechar_contexto(ctx)
        if not prontas:
            return {"ok": False, "oferta_id": oferta_id,
                    "erro": "oferta nao passou na revalidacao; veja o log"}
        oferta = prontas[0]
        mensagem = montar_mensagem(oferta, cfg=cfg)
        with kw_encomenda.Encomendas(cfg.db_path) as loja:
            loja.gravar_mensagem(resultado_id, mensagem, oferta.id)
        postadas = 0
        if enviar_de_verdade:
            postadas = enviar(settings, cfg, fila, prontas,
                              dry_run=False, log=log)
        return {"ok": True, "oferta_id": oferta.id,
                "mensagem": mensagem, "postadas": postadas}


def aprovar_oferta(settings, cfg: AutoConfig, oferta_id: int,
                   *, log=None) -> dict:
    """Aprovacao manual no painel: revalida e posta ESSA oferta
    agora no grupo, sem esperar o ciclo automatico."""
    from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
    log = log or Registro()
    cfg = AutoConfig(**{**cfg.__dict__, "so_entrega_antes_limite": False})
    with Fila(cfg.db_path) as fila:
        from playwright.sync_api import sync_playwright
        with profile_lock(), sync_playwright() as p:
            ctx = launch_context(p)
            try:
                prontas = preparar(pagina_unica(ctx), settings, cfg, fila,
                                   1, log, somente_id=oferta_id)
            finally:
                fechar_contexto(ctx)
        if not prontas:
            return {"ok": False, "oferta_id": oferta_id,
                    "erro": "oferta nao passou na revalidacao; veja o log"}
        postadas = enviar(settings, cfg, fila, prontas,
                          dry_run=False, log=log)
        return {"ok": postadas > 0, "oferta_id": oferta_id,
                "postadas": postadas}


def testar_oferta(settings, cfg: AutoConfig, oferta_id: int,
                  *, log=None) -> dict:
    """Teste manual de UMA oferta da esteira (Wallaci 22/12): igual
    aprovar (revalida, gera link, testa cupom no carrinho), mas a
    mensagem pronta vai para a aba Teste mensagem, nao para o grupo.
    A oferta continua na fila, nao conta como postada."""
    from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
    log = log or Registro()
    cfg = AutoConfig(**{**cfg.__dict__, "so_entrega_antes_limite": False})
    with Fila(cfg.db_path) as fila:
        from playwright.sync_api import sync_playwright
        with profile_lock(), sync_playwright() as p:
            ctx = launch_context(p)
            try:
                prontas = preparar(pagina_unica(ctx), settings, cfg, fila,
                                   1, log, somente_id=oferta_id)
            finally:
                fechar_contexto(ctx)
        if not prontas:
            return {"ok": False, "oferta_id": oferta_id,
                    "erro": "oferta nao passou na revalidacao; veja o log"}
        enviar(settings, cfg, fila, prontas, dry_run=True, log=log)
        log("Teste da oferta pronto: veja a aba Teste mensagem.")
        return {"ok": True, "oferta_id": oferta_id, "postadas": 0}


def enviar_texto_whatsapp(settings, texto: str, *, dry_run: bool = False,
                          log=None) -> dict:
    """Mensagem avulsa de texto (aviso de campanha) pelos mesmos
    canais/servico unico. Incerto nunca e reenviado sozinho."""
    from main import build_channels
    log = log or Registro()
    if dry_run:
        imprimir_seguro(f"\n[DRY-RUN WhatsApp - nada enviado]\n{texto}\n")
        return {"ok": True, "dry_run": True}
    canais, worker = build_channels(settings, dry_run=False)
    canais = [c for c in canais if c.name.startswith("whatsapp:")]
    if not canais:
        if worker is not None:
            worker.close()
        return {"ok": False, "erro": "WhatsApp nao configurado"}
    try:
        resultados = [canal.send(texto, None) for canal in canais]
    finally:
        if worker is not None:
            worker.close()
    if all(r.ok for r in resultados):
        return {"ok": True}
    if any(getattr(r, "uncertain", False) for r in resultados):
        log("Aviso de campanha sem confirmacao de envio: marcado "
            "incerto, nao vou reenviar. Confira o grupo.")
        return {"ok": False, "incerto": True}
    return {"ok": False,
            "erro": "; ".join(r.error or "falha" for r in resultados)}


def aviso_campanha(settings, cfg: AutoConfig, *, manual: bool = False,
                   dry_run: bool = False, log=None) -> dict:
    """Planeja e (se devido) manda o aviso de cupom da campanha."""
    import kw_campanha
    log = log or Registro()
    ativos, esgotados = [], []
    if kw_cupons:
        with kw_cupons.Cupons(cfg.db_path) as loja:
            ativos = loja.ativos()
            # Sinal forte de esgotado: marcado na tabela (aviso do
            # grupo ou teste no carrinho que nao pegou).
            linhas = loja._con.execute(
                "SELECT codigo FROM cupons WHERE esgotado = 1").fetchall()
            esgotados = [type("C", (), {"codigo": linha[0]})()
                         for linha in linhas]
    with kw_campanha.EstadoCampanha(cfg.db_path) as loja_estado:
        estado = loja_estado.ler()
        texto, novo_estado = kw_campanha.planejar_aviso(
            cfg, ativos, esgotados, estado, manual=manual)
        if not texto:
            loja_estado.gravar(novo_estado)
            return {"ok": True, "enviado": False,
                    "motivo": "nenhum aviso devido"}
        resultado = enviar_texto_whatsapp(settings, texto,
                                          dry_run=dry_run, log=log)
        if resultado.get("ok") and not dry_run:
            loja_estado.gravar(kw_campanha.registrar_envio(novo_estado))
            log("Aviso de campanha enviado ao grupo.")
            return {"ok": True, "enviado": True, "texto": texto}
        if resultado.get("incerto"):
            # Pode ter chegado: grava como anunciado para nunca repetir.
            novo_estado = kw_campanha.registrar_envio(novo_estado)
            novo_estado["incertos"] = list(
                novo_estado.get("incertos") or []) + [texto[:80]]
            loja_estado.gravar(novo_estado)
            return {"ok": False, "incerto": True, "texto": texto}
        if dry_run:
            return {"ok": True, "enviado": False, "dry_run": True,
                    "texto": texto}
        return {"ok": False, "enviado": False,
                "erro": resultado.get("erro", "falha no envio"),
                "texto": texto}


_busca_bg = {"rodando": False}

def _buscar_em_paralelo(settings, cfg, rodada, log):
    """Busca no perfil proprio, sem travar a postagem (24/12)."""
    if _busca_bg["rodando"]:
        return
    _busca_bg["rodando"] = True
    def _rodar():
        try:
            from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
            from playwright.sync_api import sync_playwright
            with Fila(cfg.db_path) as fila_bg, profile_lock("busca"), sync_playwright() as pw:
                ctx = launch_context(pw, perfil="busca")
                try:
                    buscar_e_enfileirar(pagina_unica(ctx), settings, cfg, fila_bg, rodada, log)
                finally:
                    fechar_contexto(ctx)
        except Exception as exc:
            log(f"Busca em paralelo falhou: {exc}")
        finally:
            _busca_bg["rodando"] = False
    import threading
    threading.Thread(target=_rodar, daemon=True, name="kw-busca").start()


def ciclo(settings, cfg: AutoConfig, *, enviar_de_verdade: bool,
          quantas: int = 1, rodada: int | None = None, forcar_busca: bool = False,
          log=None) -> dict:
    """Um ciclo completo: busca se a fila estiver baixa, prepara e posta."""
    from kw_ml_native import StopPilot, fechar_contexto, launch_context, pagina_unica, profile_lock
    log = log or Registro()
    if enviar_de_verdade and not settings.whatsapp_configured:
        raise RuntimeError("WhatsApp nao configurado no .env. Rode: python -m kw_auto status")
    if not getattr(settings, "ml_matt_word", "") or not getattr(settings, "ml_matt_tool", ""):
        raise RuntimeError(
            "Etiqueta do Mercado Livre nao configurada no .env "
            "(MERCADOLIVRE_MATT_WORD e MERCADOLIVRE_MATT_TOOL, os mesmos do "
            "painel de afiliados). Sem isso o gerador nao confere a etiqueta. "
            "Rode: python -m kw_auto status")
    resumo = {"buscou": False, "preparadas": 0, "postadas": 0}
    with Fila(cfg.db_path) as fila:
        expiradas = fila.expirar_velhas(cfg.validade_horas, validade_grupo_horas=getattr(cfg, 'ofertas_grupo_validade_horas', 6.0), log=log)
        if expiradas:
            log(f"{expiradas} ofertas velhas expiradas da fila (preco pode ter mudado).")
        precisa_buscar = forcar_busca or len(fila.pendentes(50)) < cfg.repor_abaixo_de
        prontas: list[Oferta] = []
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise StopPilot("playwright_nao_instalado") from None
        with profile_lock(), sync_playwright() as p:
            ctx = launch_context(p)
            try:
                page = pagina_unica(ctx)
                # Posta primeiro com o que ja tem na fila; busca so
                # se nada ficar pronto. Buscar antes atrasava a
                # postagem em minutos com a fila baixa (22/12).
                prontas = preparar(page, settings, cfg, fila, quantas, log)
                # Nada pronto busca de novo mesmo com a fila cheia:
                # fila cheia de item segurado (ex.: filtro de entrega)
                # nao pode travar a reposicao pra sempre (22/12, bot
                # ativo sem postar desde as 09:45). No teste sem
                # enviar, so busca se a fila estiver baixa/forcar.
                if not prontas and enviar_de_verdade:
                    buscar_e_enfileirar(page, settings, cfg, fila, rodada, log)
                    prontas = preparar(page, settings, cfg, fila, quantas, log)
            finally:
                fechar_contexto(ctx)
        resumo["preparadas"] = len(prontas)
        if not prontas:
            log("Nenhuma oferta pronta neste ciclo (fila vazia ou todas recusadas).")
            return resumo
        resumo["postadas"] = enviar(settings, cfg, fila, prontas,
                                    dry_run=not enviar_de_verdade, log=log)
        return resumo



def diagnostico(settings, cfg: AutoConfig, *, pausar: bool = False, log=None) -> dict:
    """Abre a pagina de ofertas, salva um print e reporta o que esta na tela.

    Nao contorna verificacao nenhuma: se houver captcha visivel, com
    --pausar o operador resolve manualmente na janela e pressiona ENTER.
    """
    from kw_ml_native import (OFFERS, cards_from_rows, challenge_info,
                              fechar_contexto, launch_context, pagina_unica, profile_lock)
    from playwright.sync_api import sync_playwright
    log = log or Registro()
    print_path = BASE / "kw_auto_diagnostico.png"
    with profile_lock(), sync_playwright() as p:
        ctx = launch_context(p, visivel=pausar)
        try:
            page = pagina_unica(ctx)
            resposta = page.goto(OFFERS, wait_until="domcontentloaded", timeout=25_000)
            page.wait_for_timeout(3500)
            info = challenge_info(page)
            verificacao_resolvida = None
            if pausar and (info.get("captcha_visivel") or info.get("frase_verificacao")
                           or info.get("senha_visivel") or "captcha" in page.url):
                # Sem ENTER: pelo admin nao ha terminal para confirmar.
                # Janela fica aberta e a gente espera o captcha sumir.
                log("VERIFICACAO: resolva o captcha/login na janela do navegador "
                    "dedicado que abriu. Ela fica aberta por ate 10 min; "
                    "quando a pagina de ofertas voltar, o diagnostico "
                    "confirma sozinho. Nao feche a janela antes de resolver.")
                limite = time.time() + 600
                verificacao_resolvida = False
                while time.time() < limite:
                    try:
                        page.wait_for_timeout(2000)
                    except Exception:
                        log("VERIFICACAO: janela do navegador foi fechada antes "
                            "de confirmar; se resolveu, clique Postar/Buscar "
                            "de novo para provar.")
                        break
                    info = challenge_info(page)
                    if (not info.get("captcha_visivel")
                            and not info.get("frase_verificacao")
                            and not info.get("senha_visivel")
                            and "captcha" not in page.url
                            and not info.get("leitura_falhou")):
                        verificacao_resolvida = True
                        page.wait_for_timeout(2000)
                        info = challenge_info(page)
                        break
                if verificacao_resolvida:
                    log("VERIFICACAO RESOLVIDA: captcha sumiu. Clique "
                        "Postar 1 agora ou Buscar ofertas quando quiser; "
                        "nada roda sozinho.")
                elif verificacao_resolvida is False:
                    log("VERIFICACAO AINDA PRESENTE: captcha/login continua "
                        "na tela ou a janela fechou. Tente Resolver "
                        "verificacao de novo.")
            try:
                page.screenshot(path=str(print_path))
            except Exception:
                print_path = None
            from kw_ml_native import CARD_JS
            try:
                cartoes = page.evaluate(CARD_JS)
            except Exception:
                cartoes = []
            lidos, contagens = cards_from_rows(
                cartoes if isinstance(cartoes, list) else [], settings, limit=5)
            resultado = {
                "url": page.url,
                "titulo_pagina": page.title(),
                "http": getattr(resposta, "status", None),
                **info,
                "cartoes_na_pagina": len(cartoes) if isinstance(cartoes, list) else 0,
                "cartoes_legiveis": len(lidos),
                "verificacao_resolvida": verificacao_resolvida,
                "contagens": dict(contagens),
                "print": str(print_path) if print_path else None,
            }
            log(f"Diagnostico: {json.dumps(resultado, ensure_ascii=False)}")
            return resultado
        finally:
            fechar_contexto(ctx)


def _inicio_do_dia() -> float:
    hoje = datetime.now().date()
    return datetime.combine(hoje, dtime.min).timestamp()


def loop(settings, cfg: AutoConfig, *, enviar_de_verdade: bool, log=None) -> int:
    from kw_ml_native import StopPilot
    log = log or Registro()
    log(f"KW PROMOS automatico ligado: 1 oferta a cada {cfg.intervalo_minutos:g} min, "
        f"das {cfg.hora_inicio}h as {cfg.hora_fim}h. Ctrl+C para parar.")
    rodada = None  # persistida na fila: cada busca gira as categorias
    while True:
        agora = datetime.now()
        if not (cfg.hora_inicio <= agora.hour < cfg.hora_fim):
            log(f"Fora do horario ({cfg.hora_inicio}h-{cfg.hora_fim}h). Dormindo 15 min.")
            time.sleep(15 * 60)
            continue
        if cfg.limite_dia:
            with Fila(cfg.db_path) as fila:
                hoje = fila.postadas_desde(_inicio_do_dia())
            if hoje >= cfg.limite_dia:
                log(f"Limite de {cfg.limite_dia} ofertas hoje atingido. Dormindo 30 min.")
                time.sleep(30 * 60)
                continue
        try:
            ciclo(settings, cfg, enviar_de_verdade=enviar_de_verdade,
                  rodada=rodada, log=log)
        except StopPilot as exc:
            motivo = str(exc)
            log(f"Parada que precisa de voce: {motivo}. "
                "Resolva (login/captcha/perfil) e ligue de novo. Nao vou insistir sozinho.")
            return 2
        except Exception as exc:
            log(f"Erro no ciclo ({type(exc).__name__}: {exc}). "
                f"Nova tentativa no proximo intervalo.")
        log(f"Proxima oferta em {cfg.intervalo_minutos:g} min.")
        time.sleep(cfg.intervalo_minutos * 60)


def status(settings, cfg: AutoConfig) -> dict:
    with Fila(cfg.db_path) as fila:
        contagens = fila.contagens()
        pendentes = len(fila.pendentes(500))
    return {
        "fila": contagens,
        "pendentes": pendentes,
        "whatsapp_configurado": bool(settings.whatsapp_configured),
        "whatsapp_enabled": bool(getattr(settings, "whatsapp_enabled", False)),
        "whatsapp_modo": getattr(settings, "whatsapp_mode", None),
        "destinos_whatsapp": len(getattr(settings, "whatsapp_targets", []) or []),
        "etiqueta_ml_configurada": bool(getattr(settings, "ml_matt_word", "")),
        "matt_tool_configurado": bool(getattr(settings, "ml_matt_tool", "")),
        "buscas_configuradas": len(getattr(settings, "search_queries", []) or []),
        "tag_amazon_configurada": bool(getattr(settings, "amazon_tag", "")),
        "shopee_feed_configurado": bool(
            getattr(settings, "shopee_feed_url", "")
            or getattr(getattr(settings, "shopee_sources", None), "parts", None)),
        "filtro": {"desconto_min": cfg.desconto_min, "nota_min": cfg.nota_min,
                   "vendidos_min": cfg.vendidos_min,
                   "exigir_nota_vendidos": cfg.exigir_nota_vendidos},
    }


def _config_dos_args(args) -> AutoConfig:
    cfg = AutoConfig()
    for campo in ("desconto_min", "nota_min", "vendidos_min", "intervalo_minutos",
                  "hora_inicio", "hora_fim", "limite_dia", "paginas"):
        valor = getattr(args, campo, None)
        if valor is not None:
            setattr(cfg, campo, valor)
    if getattr(args, "aceitar_genericos", False):
        cfg.exigir_qualidade = False
    if getattr(args, "aceitar_sem_nota_vendidos", False):
        cfg.exigir_nota_vendidos = False
    if getattr(args, "sem_revalidar", False):
        cfg.revalidar_preco = False
    if getattr(args, "sem_testar_cupom", False):
        cfg.testar_cupom = False
    if getattr(args, "sem_cupons", False):
        cfg.cupons_ativos = False
    if getattr(args, "sem_catalogo", False):
        cfg.usar_buscas_catalogo = False
    if getattr(args, "sem_hub", False):
        cfg.usar_hub = False
    if getattr(args, "sem_amazon", False):
        cfg.usar_amazon = False
    if getattr(args, "sem_shopee", False):
        cfg.usar_shopee = False
    if getattr(args, "sem_ofertas_grupo", False):
        cfg.usar_ofertas_grupo = False
    if getattr(args, "busca_propria_sempre", False):
        cfg.busca_propria_complemento = False
    if getattr(args, "entrega_antes_limite", False):
        cfg.so_entrega_antes_limite = True
    if getattr(args, "entrega_limite", None):
        cfg.entrega_limite = args.entrega_limite
    for campo in ("campanha_nome", "campanha_inicio", "campanha_fim",
                  "campanha_intervalo_minutos", "campanha_hora_inicio",
                  "campanha_hora_fim", "campanha_aviso_intervalo_minutos",
                  "campanha_aviso_desconto_min", "campanha_aviso_valor_min"):
        valor = getattr(args, campo, None)
        if valor is not None:
            setattr(cfg, campo, valor)
    if getattr(args, "campanha_ativa", False):
        cfg.campanha_ativa = True
    if getattr(args, "campanha_sem_avisos", False):
        cfg.campanha_avisos = False
    fontes = getattr(args, "fontes_busca", None)
    if fontes in ("cinco_abas", "completa"):
        cfg.fontes_busca = fontes
    if getattr(args, "busca_completa", False):
        cfg.fontes_busca = "completa"
    return cfg


def main(argv=None) -> int:
    forcar_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="comando", required=True)

    def comuns(p, *, navegador=False):
        if navegador:
            p.add_argument("--authorized", action="store_true",
                           help="Confirma autorizacao para automacao pelo navegador")
        p.add_argument("--desconto-min", type=float, dest="desconto_min")
        p.add_argument("--nota-min", type=float, dest="nota_min")
        p.add_argument("--vendidos-min", type=int, dest="vendidos_min")
        p.add_argument("--paginas", type=int)
        p.add_argument("--aceitar-genericos", action="store_true",
                       help="Aceita produto sem marca reconhecida")
        p.add_argument("--aceitar-sem-nota-vendidos", action="store_true",
                       help="Aceita oferta sem nota/vendidos comprovados no cartao")
        p.add_argument("--sem-hub", action="store_true",
                       help="Nao captar o hub de afiliados do ML")
        p.add_argument("--sem-amazon", action="store_true", help="Nao captar Amazon")
        p.add_argument("--sem-catalogo", action="store_true",
                       help="Usa SEARCH_QUERIES do .env em vez das buscas do catalogo")
        p.add_argument("--sem-shopee", action="store_true", help="Nao captar Shopee")
        p.add_argument("--sem-ofertas-grupo", action="store_true",
                       help="Ignora ofertas dos grupos monitorados na fila")
        p.add_argument("--fontes-busca", choices=("cinco_abas", "completa"),
                       default=None,
                       help="cinco_abas (padrao): so hub Ganhos extras/Mais "
                            "vendidos + 3 abas de ofertas; completa: anterior")
        p.add_argument("--busca-completa", action="store_true",
                       help="Atalho para --fontes-busca completa")
        p.add_argument("--busca-propria-sempre", action="store_true",
                       help="Busca propria roda mesmo com fila de grupo cheia")
        p.add_argument("--sem-revalidar", action="store_true",
                       help="NAO recomendado: posta sem reconfirmar o preco na pagina")
        p.add_argument("--sem-testar-cupom", action="store_true",
                       help="Nao testar o cupom do post no carrinho (ML)")
        p.add_argument("--sem-cupons", action="store_true",
                       help="Cupom pausado: nao busca, nao testa, nao anuncia")
        p.add_argument("--entrega-antes-limite", action="store_true",
                       help="So produtos com entrega comprovada ate a data limite")
        p.add_argument("--entrega-limite", default=None,
                       help="Data limite AAAA-MM-DD (padrao 24/12)")
        p.add_argument("--campanha-ativa", action="store_true")
        p.add_argument("--campanha-nome", default=None)
        p.add_argument("--campanha-inicio", default=None)
        p.add_argument("--campanha-fim", default=None)
        p.add_argument("--campanha-intervalo-minutos", type=float, default=None)
        p.add_argument("--campanha-hora-inicio", type=float, default=None)
        p.add_argument("--campanha-hora-fim", type=float, default=None)
        p.add_argument("--campanha-sem-avisos", action="store_true")
        p.add_argument("--campanha-aviso-intervalo-minutos", type=float,
                       default=None)
        p.add_argument("--campanha-aviso-desconto-min", type=float, default=None)
        p.add_argument("--campanha-aviso-valor-min", type=float, default=None)

    sub.add_parser("status", help="Configuracao e fila, sem rede e sem enviar")
    sub.add_parser("login", help="Abre o perfil dedicado do navegador para login manual no ML")
    sub.add_parser("fila", help="Lista as ofertas pendentes")
    sub.add_parser("buscas", help="Lista as buscas configuradas (SEARCH_QUERIES)")
    p_bc = sub.add_parser("buscas-catalogo",
                          help="Lista as buscas derivadas do catalogo (sem executar)")
    p_bc.add_argument("--rodada", type=int, default=0)
    p_bc.add_argument("--todas", action="store_true")
    sub.add_parser("cupons", help="Lista os cupons ativos da tabela")
    sub.add_parser("reativar-incertas",
                   help="Volta ofertas incertas para a fila (conferir antes no grupo)")
    p_diag = sub.add_parser("diagnostico",
                            help="Abre ofertas, salva print e mostra se ha verificacao visivel")
    p_diag.add_argument("--authorized", action="store_true",
                        help="Confirma autorizacao para automacao pelo navegador")
    p_diag.add_argument("--pausar", action="store_true",
                        help="Pausa para resolver verificacao/login manualmente na janela")
    p_buscar = sub.add_parser("buscar", help="So busca e enfileira, sem converter/postar")
    comuns(p_buscar, navegador=True)
    p_ciclo = sub.add_parser("ciclo", help="Um ciclo: busca se precisar, converte e posta 1")
    comuns(p_ciclo, navegador=True)
    modo = p_ciclo.add_mutually_exclusive_group(required=True)
    modo.add_argument("--dry-run", action="store_true", help="Mostra a mensagem, nao envia")
    modo.add_argument("--enviar", action="store_true", help="Posta de verdade no WhatsApp")
    p_loop = sub.add_parser("loop", help="Roda sozinho no intervalo configurado")
    comuns(p_loop, navegador=True)
    p_loop.add_argument("--enviar", action="store_true", required=True,
                        help="Posta de verdade no WhatsApp")
    p_loop.add_argument("--intervalo-minutos", type=float, dest="intervalo_minutos")
    p_loop.add_argument("--hora-inicio", type=int, dest="hora_inicio")
    p_loop.add_argument("--hora-fim", type=int, dest="hora_fim")
    p_loop.add_argument("--limite-dia", type=int, dest="limite_dia")
    p_enc = sub.add_parser("encomenda",
                           help="Busca sob encomenda por termo (ML + Amazon)")
    comuns(p_enc, navegador=True)
    p_enc.add_argument("--termo", required=True)
    p_enc.add_argument("--sem-relaxar", action="store_true",
                       help="Esconder resultados fora do filtro")
    p_enc.add_argument("--carrossel", action="store_true",
                       help="Gatilho de vendas: muitos vendidos + "
                            "desconto alto + entrega Full")
    p_enc.add_argument("--preco-max", type=float, dest="preco_max",
                       help="Preco maximo no modo carrossel")
    p_encp = sub.add_parser(
        "encomenda-preparar",
        help="Enfileira/prepara um resultado e grava a mensagem pronta")
    comuns(p_encp, navegador=True)
    p_encp.add_argument("--id", type=int, required=True, dest="resultado_id")
    p_encp.add_argument("--enviar", action="store_true",
                        help="Postar essa oferta no grupo")
    for nome_cmd, ajuda in (("oferta-aprovar", "Aprova e posta uma oferta da fila agora"),
                            ("oferta-testar", "Testa uma oferta sem postar (aba Teste mensagem)"),
                            ("oferta-recusar", "Recusa uma oferta da fila")):
        p_of = sub.add_parser(nome_cmd, help=ajuda)
        comuns(p_of, navegador=True)
        p_of.add_argument("--id", type=int, required=True, dest="oferta_id")
    p_camp = sub.add_parser("campanha-aviso",
                            help="Aviso de cupom da campanha, se devido")
    comuns(p_camp, navegador=True)
    p_camp.add_argument("--manual", action="store_true",
                        help="Avisar agora, sem esperar o limite")
    p_camp.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    from config import Settings
    settings = Settings.from_env(read_only=True)
    cfg = _config_dos_args(args)
    log = Registro()

    try:
        if args.comando == "status":
            print(json.dumps(status(settings, cfg), ensure_ascii=False, indent=2))
            return 0
        if args.comando == "fila":
            with Fila(cfg.db_path) as fila:
                pendentes = fila.pendentes(100)
            if not pendentes:
                print("Fila vazia. Rode: python -m kw_auto buscar --authorized")
            for o in pendentes:
                etiqueta = " | Cupom Afiliado" if getattr(o, "cupom_afiliado", False) else ""
                print(f"{o.id} | -{o.desconto:.0f}% | {reais(o.preco)}{etiqueta} | "
                      f"nota {o.nota or '-'} | {o.vendidos or '-'} vendidos | {o.titulo[:80]}")
            return 0
        if args.comando == "buscas-catalogo":
            if args.todas:
                for i, busca in enumerate(kw_catalogo.todas_as_buscas(), 1):
                    print(f"{i}. {busca}")
            else:
                for i, busca in enumerate(
                        kw_catalogo.gerar_buscas(args.rodada, limite=6), 1):
                    print(f"{i}. {busca}")
            return 0
        if args.comando == "cupons":
            with kw_cupons.Cupons(cfg.db_path) as loja_cupons:
                ativos = loja_cupons.ativos()
            if not ativos:
                print("Nenhum cupom ativo. Cole um na aba Cupons do admin.")
            for c in ativos:
                regra = f"{c.percentual:g}% OFF" if c.percentual else (
                    f"{reais(c.valor)} OFF" if c.valor else "regra nao informada")
                expira = datetime.fromtimestamp(c.expira_em()).strftime("%d/%m %H:%M")
                prazo = (f"valido ate {expira}" if c.validade is not None
                         else f"sem validade informada; expira em {expira} se nao reaparecer")
                print(f"{c.codigo} | {regra} | minima {reais(c.compra_minima) if c.compra_minima else '-'}"
                      f" | teto {reais(c.desconto_maximo) if c.desconto_maximo else '-'}"
                      f" | {prazo} | fonte {c.fonte or '-'}")
            return 0
        if args.comando == "buscas":
            for i, busca in enumerate(settings.search_queries, 1):
                print(f"{i}. {busca}")
            return 0
        if args.comando == "reativar-incertas":
            with Fila(cfg.db_path) as fila:
                quantas = fila.reativar_incertas()
            print(f"{quantas} oferta(s) incerta(s) voltaram para a fila. "
                  "So faca isso depois de conferir que nao chegou no grupo.")
            return 0
        if args.comando == "login":
            from kw_ml_native import run
            resultado = run(settings, login=True)
            print(json.dumps(resultado, ensure_ascii=False))
            return 0
        if not args.authorized:
            print("Confirme a automacao pelo navegador com --authorized.")
            return 2
        if args.comando == "diagnostico":
            resultado = diagnostico(settings, cfg, pausar=args.pausar, log=log)
            print(json.dumps(resultado, ensure_ascii=False, indent=2))
            return 0
        if args.comando == "buscar":
            from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
            from playwright.sync_api import sync_playwright
            with Fila(cfg.db_path) as fila, profile_lock(), sync_playwright() as p:
                ctx = launch_context(p)
                try:
                    buscar_e_enfileirar(pagina_unica(ctx), settings, cfg, fila, None, log)
                finally:
                    fechar_contexto(ctx)
            return 0
        if args.comando == "encomenda":
            from kw_ml_native import fechar_contexto, launch_context, pagina_unica, profile_lock
            from playwright.sync_api import sync_playwright
            with Fila(cfg.db_path) as fila, profile_lock(), sync_playwright() as p:
                ctx = launch_context(p)
                try:
                    resultado = buscar_encomenda(
                        pagina_unica(ctx), settings, cfg, fila, args.termo,
                        relaxar=not args.sem_relaxar, log=log,
                        carrossel=args.carrossel,
                        preco_max=args.preco_max)
                finally:
                    fechar_contexto(ctx)
            print(json.dumps(resultado, ensure_ascii=False))
            return 0
        if args.comando == "encomenda-preparar":
            resultado = preparar_encomenda(
                settings, cfg, args.resultado_id,
                enviar_de_verdade=args.enviar, log=log)
            print(json.dumps({k: v for k, v in resultado.items()
                              if k != "mensagem"}, ensure_ascii=False))
            return 0 if resultado.get("ok") else 2
        if args.comando == "oferta-aprovar":
            resultado = aprovar_oferta(settings, cfg, args.oferta_id, log=log)
            print(json.dumps(resultado, ensure_ascii=False))
            return 0 if resultado.get("ok") else 2
        if args.comando == "oferta-testar":
            resultado = testar_oferta(settings, cfg, args.oferta_id, log=log)
            print(json.dumps(resultado, ensure_ascii=False))
            return 0 if resultado.get("ok") else 2
        if args.comando == "oferta-recusar":
            with Fila(cfg.db_path) as fila:
                recusou = fila.recusar_oferta(args.oferta_id)
            print(json.dumps({"ok": recusou, "oferta_id": args.oferta_id},
                             ensure_ascii=False))
            return 0 if recusou else 2
        if args.comando == "campanha-aviso":
            resultado = aviso_campanha(settings, cfg, manual=args.manual,
                                       dry_run=args.dry_run, log=log)
            print(json.dumps({k: v for k, v in resultado.items()
                              if k != "texto"}, ensure_ascii=False))
            return 0
        if args.comando == "ciclo":
            resumo = ciclo(settings, cfg, enviar_de_verdade=args.enviar,
                           forcar_busca=False, log=log)
            print(json.dumps(resumo, ensure_ascii=False))
            return 0
        if args.comando == "loop":
            return loop(settings, cfg, enviar_de_verdade=True, log=log)
    except KeyboardInterrupt:
        print("\nKW PROMOS automatico desligado.")
        return 130
    except Exception as exc:
        motivo = str(exc)
        print(f"Operacao interrompida: {motivo}", file=sys.stderr)
        if "verificacao_de_seguranca" in motivo or "login_manual" in motivo:
            print("Proximo passo: python -m kw_auto diagnostico --authorized --pausar"
                  "  (resolve manualmente na janela do navegador, sem contornar nada)",
                  file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
