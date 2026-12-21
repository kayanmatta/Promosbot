"""Hipóteses de classificação offline. As prioridades são as do Global."""
import re
from utils import normalize

GROUPS = {
    "prioritaria": ("Fones sem fio", "Tênis", "Perfumes originais", "Cosméticos e skincare", "Produtos para academia"),
    "alta": ("Teclados gamer", "Notebooks convencionais", "Mouses gamer", "Controles", "Power banks",
             "Carregadores e cabos", "Cafeteiras e air fryers", "Panelas", "Secadores de cabelo"),
    "baixa": ("Mouses de escritório", "Webcams", "Fones com fio", "Microfones", "Caixas de som Bluetooth",
              "Facas de cozinha", "Barbeadores elétricos", "Bonés", "Produtos para pets"),
    "otimo_preco": ("Notebooks gamer", "Monitores", "SSD e RAM", "Placas de vídeo e processadores",
                    "Consoles", "Smartwatches", "Projetores", "Smartphones", "Tablets", "Ferramentas elétricas",
                    "Cadeiras gamer e escritório", "Robôs aspiradores", "Relógios convencionais"),
}
PRIORITY = {name: group for group, names in GROUPS.items() for name in names}
NAMES = tuple(PRIORITY)
OUT = "Fora do catálogo"


def classify(row, role):
    """Retorna uma única categoria candidata. Nomes de aparelhos em acessórios exigem cuidado."""
    top, sub, leaf = (normalize(row.get(f"global_category{i}", "").strip()) for i in (1, 2, 3))
    text = " ".join(normalize(row.get("title", "")[:512]).split())

    def has(expr):
        return bool(re.search(r"\b(?:" + expr + r")\b", text))

    def result(number, kind="main"):
        return NAMES[number - 1], kind

    # Identificar o objeto vendido antes dos aparelhos citados por compatibilidade.
    if has("kit de reparo|placa de reposicao|carcaca para|tela (?:lcd |oled )?para|dobradica para|"
           "bateria (?:para|compativel com)|par de almofadas|borracha de vedacao"):
        return OUT, "part"
    if has("estojo para|case para|pelicula para|capa para|bolsa para|adesivo para|suporte para|"
           "organizador de cabos|capa de silicone|ponteiras? para|protetor para|tapete para mouse"):
        return OUT, "accessory"
    if has("air[ -]?fryers?|fritadeira|cafeteira") and has(
            "motores|motor|termo[ -]?fusivel|fusiveis|fusivel|puxador|ventoinha|resistencia|pecas?|helice"):
        return OUT, "part"
    if has("compressor|bomba de ar|calibrador") and has("power ?bank|carregador portatil"):
        return OUT, role
    if top == "pets" or not top and has("racao|comedouro|bebedouro|coleira|brinquedo") and has("pets?|gatos?|cachorros?|caes"):
        return result(23, role if role in ("accessory", "part") else "main")
    if top in {"spare parts and accessories for vehicles", "automobiles", "motorcycles"}:
        return OUT, role
    if role == "part" or has("reposicao|peca para|refil para|reparo para"):
        return OUT, "part"
    if has("mouse feet|mouse ?pad|pezinhos para mouse|forma(?: de silicone)? para air ?fryer|"
           "capa(?: protetora)? para|pelicula|capinha|suporte para|pulseira para|protetor de tela"):
        return OUT, "accessory"
    if has("fone[s]?|headphones?|headsets?") and has("com carregador|com cabo usb") and not has("carregador para|cabo para"):
        if has("sem fios?|bluetooth|wireless|tws") and not has("com fio|wired"):
            return result(1)
    if top in {"mobile & gadgets", "computers & accessories", "audio", ""}:
        if has("power ?banks?|carregador portatil") and not has("capa|estojo"):
            return result(10, "accessory")
        if (leaf == "cables, chargers & converters" or has("carregador|cabo (?:usb|tipo c|de carregamento|hdmi|lightning)")) and has("cabos?|carregador|carregadores"):
            return result(11, "accessory")
    if has("fones?|head ?sets?|head ?phones?|earbuds?|earphones?"):
        if role == "accessory" or has("almofadas?|ponteiras?|espumas?|case para|estojo para|adaptador para"):
            return OUT, "accessory"
        wireless = has("sem fios?|bluetooth|wireless|tws|bt")
        wired = has("com fios?|wired|p2|3[.,]5mm")
        if wireless != wired:
            return result(1 if wireless else 17)
        return OUT, role
    if top in {"beauty", ""}:
        if leaf == "perfumes & fragrances" or has("perfumes?|eau de parfum|eau de toilette"):
            return result(3)
        if has("secador(?: de| para)? cabelo"):
            return result(14)
        if has("barbeador|maquina de barbear") and has("eletrico|recarregavel|usb|sem fio"):
            return result(21)
        if (sub in {"skincare", "skin care", "makeup", "make up"} and not has("pincel|esponja|aplicador|necessaire")
                or leaf in {"facial moisturizer", "facial serum & essence", "face sunscreen", "facial cleanser",
                            "body cream, lotion & butter", "face mask & packs", "makeup removers", "toner"}
                or has("skincare|hidratante facial|batom|protetor solar|serum facial|maquiagem|base facial")):
            return result(4)
    if top in {"men shoes", "women shoes", "sports & outdoors", "baby & kids fashion", ""}:
        if leaf in {"sneakers", "running shoes", "training shoes"} or has("tenis|sneakers?") and not has("raquete|bola|meia|cadarco|palmilha|mesa"):
            return result(2)
    if top in {"sports & outdoors", "health", "women clothes", "men clothes", ""} and (
            leaf in {"fitness equipment", "yoga & pilates"} or has("academia|musculacao|halteres?|anilhas?|kettlebell|whey protein|creatina")):
        return result(5)
    if top in {"fashion accessories", "sports & outdoors", "men clothes", "women clothes", ""} and has("bones?|baseball cap") and not has("boneco"):
        return result(22)
    if role == "accessory" and not has("com (?:cabo|carregador|estojo|suporte)"):
        return OUT, role
    if top in {"home appliances", "home & living", ""}:
        if has("cafeteiras?|air ?fryers?|fritadeira sem oleo") and not has("filtro|forma|cesto|papel|forro|borracha"):
            return result(12)
        if has("panelas?|frigideiras?|cac(arola|arolas)") and not has("tampa para|cabo de panela|valvula"):
            return result(13)
        if has("secador(?: de| para)? cabelo"):
            return result(14)
        if has("facas?") and has("cozinha|chef|churrasco|legumes|carne") and not has("afiador"):
            return result(20)
        if has("barbeador|maquina de barbear") and has("eletrico|usb|recarregavel|sem fio"):
            return result(21)
        if has("furadeira|parafusadeira|esmerilhadeira|lixadeira|serra circular|martelete") and not has("brocas?|disco para|bateria para|mandril"):
            return result(33)
        if has("cadeiras?") and has("gamer|escritorio|presidente|executiva|ergonomica") and not has("rodizio|rodinha|pistao"):
            return result(34)
        if has("robo aspirador|aspirador(?: de po)? robo"):
            return result(35)
    if (top == "watches" or not top and has("relogio de pulso|relogio analogico")) and not has("smart ?watch|inteligente|pulseira|bateria|reparo"):
        return result(36) if has("relogio|watch") else (OUT, role)
    if top not in {"computers & accessories", "mobile & gadgets", "audio", "gaming & consoles",
                   "cameras & drones", "home appliances", "watches", ""}:
        return OUT, role
    gamer = has("gamer|gaming|para jogos")
    if has("teclados?|keyboard") and gamer and not has("fidget|keycaps?"):
        return result(6)
    if (leaf == "laptops" or has("notebook|laptop")) and not has("para notebook|bateria|teclado|fonte|dobradica|tela de reposicao|carcaca|cooler|sleeve"):
        return result(24 if gamer else 7)
    if has("mouse") and not has("teclado"):
        if gamer:
            return result(8)
        if has("escritorio|office|corporativo"):
            return result(15)
    if has("joysticks?|game ?pads?|controle") and has("xbox|ps[345]|game ?pad|joystick|playstation|switch|videogame|gamer"):
        return result(9)
    if has("web ?cams?"):
        return result(16)
    if has("microfones?|microphones?") and not has("com microfone"):
        return result(18)
    if has("caixa(?: de som)?|speaker") and has("bluetooth"):
        return result(19)
    if (leaf == "monitors" or has("monitor")) and not has("luminaria|barra de luz|braco|para monitor|monitor de bebe"):
        return result(25)
    if has("ssd|memoria ram|memoria ddr[345]") and not has("pc gamer|computador|desktop|mini pc|smartphone|tablet|gabinete|adaptador"):
        return result(26)
    if has("placa de video|processador|cpu") and not has("pasta termica|cooler|placa mae|pc gamer|computador|desktop|smartphone"):
        return result(27)
    if has("videogame|console|playstation [45]|xbox series|nintendo switch") and not has("jogo|para|midia|game card|controle"):
        return result(28)
    if has("smart ?watch|relogio inteligente"):
        return result(29)
    if has("projetor") and not has("tela|lampada para"):
        return result(30)
    if leaf == "mobile phones" or sub == "mobile phones" or has("smartphone"):
        return result(31)
    if leaf == "tablets" or sub == "tablets" or has("tablet") and not has("para tablet|caneta"):
        return result(32)
    return OUT, role
