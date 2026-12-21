"""Catalogo KW Promos: o que o dono quer postar, por categoria e marca.

Fonte: lista do proprio Kayan (2026-12-21). A esteira deixa de procurar
palavra-chave generica no Mercado Livre e passa a ser guiada por este
catalogo: deteccao por titulo, bonus de score para marca preferencial da
categoria e buscas derivadas (marca + produto) em rodizio limitado, para
nao pesquisar tudo de uma vez.

Prioridades definitivas (2026-12-21): "alta", "normal",
"otimo_preco" (so publica com score >= 85) e "bloqueado".
A curadoria comercial (score 0-100, filtros eliminatorios e desconto
por categoria) vive em kw_auto.avaliar_curadoria.
"""
from __future__ import annotations

import unicodedata

# (categoria, prioridade, termos de produto no titulo, marcas preferenciais,
#  buscas-base para derivar consultas marca+produto)
CATALOGO = (
    # --- Alta prioridade ---
    ("Áudio", "alta",
     ("fone bluetooth", "fone sem fio", "headset", "caixa de som", "earbuds", "fone de ouvido"),
     ("JBL", "QCY", "KZ", "Edifier", "Soundcore"),
     ("fone bluetooth", "caixa de som bluetooth", "headset")),
    ("Calçados", "alta",
     ("tenis", "sneaker", "chuteira"),
     ("Nike", "Adidas", "Asics", "Puma", "Olympikus", "Mizuno"),
     ("tenis corrida", "tenis casual")),
    ("Beleza", "alta",
     ("perfume", "hidratante", "protetor solar", "serum", "skincare", "agua micelar", "sabonete facial"),
     ("Natura", "O Boticário", "CeraVe", "Principia", "Nivea"),
     ("perfume", "protetor solar", "hidratante facial")),
    ("Academia", "alta",
     ("whey", "creatina", "halter", "anilha", "pre treino", "pasta de amendoim", "barra de proteina", "barras whey", "barra whey"),
     ("Growth", "Soldiers", "Max Titanium", "Integralmedica", "Power One", "Nutrata", "Dark Lab"),
     ("whey protein", "creatina")),
    ("Periféricos", "alta",
     ("mouse gamer", "teclado gamer", "teclado mecanico", "controle", "gamepad", "mouse", "teclado"),
     ("Logitech", "Razer", "HyperX", "Aula", "Redragon"),
     ("mouse gamer", "teclado gamer", "controle")),
    ("Cozinha", "alta",
     ("air fryer", "fritadeira", "liquidificador", "panela", "frigideira"),
     ("Mondial", "Philco", "Britânia", "Tramontina"),
     ("air fryer", "liquidificador", "panela")),
    ("Acessórios mobile", "otimo_preco",
     ("power bank", "carregador portatil", "cabo usb", "cabo tipo c", "carregador"),
     ("Anker", "Baseus", "Ugreen", "Geonav"),
     ("power bank", "carregador turbo", "cabo usb-c")),
    ("Higiene pessoal", "normal",
     ("shampoo", "desodorante", "condicionador", "mascara capilar"),
     ("Dove", "Pantene", "Elseve", "Head & Shoulders"),
     ("shampoo", "desodorante")),
    ("Limpeza doméstica", "normal",
     ("amaciante", "detergente", "sabao liquido", "lava roupas"),
     ("Omo", "Ariel", "Comfort", "Ypê"),
     ("sabao liquido", "amaciante")),
    ("Utilidades", "normal",
     ("garrafa termica", "copo termico", "organizador", "garrafa"),
     ("Stanley", "Thermos", "Invicta", "Ou"),
     ("garrafa termica", "copo termico")),
    # --- Somente otimo preco / normal ---
    ("Smartphones", "otimo_preco",
     ("smartphone", "celular", "iphone", "galaxy", "redmi", "moto g", "poco"),
     ("Samsung", "Apple", "Motorola", "Xiaomi", "POCO"),
     ("smartphone", "celular")),
    ("Informática", "otimo_preco",
     ("notebook", "monitor", "ssd", "memoria ram", "memoria ddr"),
     ("Acer", "ASUS", "Dell", "Lenovo", "Kingston", "LG"),
     ("notebook", "monitor", "ssd")),
    ("Games", "otimo_preco",
     ("playstation", "ps5", "xbox", "nintendo switch", "controle ps5", "dualsense", "jogo ps5", "jogo xbox"),
     ("Sony", "Microsoft", "Nintendo", "GameSir", "8BitDo"),
     ("controle ps5", "jogo ps5", "nintendo switch")),
    ("Ferramentas", "otimo_preco",
     ("furadeira", "parafusadeira", "kit ferramentas", "esmerilhadeira"),
     ("Bosch", "Makita", "DeWalt", "Vonder"),
     ("furadeira", "parafusadeira")),
    ("Automotivo", "normal",
     ("aspirador automotivo", "compressor de ar", "cera automotiva", "shampoo automotivo"),
     ("WAP", "Michelin", "Vonixx", "Vonder"),
     ("aspirador automotivo", "compressor de ar portatil")),
    ("Eletroportáteis", "alta",
     ("aspirador de po", "cafeteira", "ventilador", "robo aspirador"),
     ("WAP", "Mondial", "Arno", "Oster"),
     ("aspirador de po", "cafeteira", "ventilador")),
    ("Smartwatches", "otimo_preco",
     ("smartwatch", "relogio inteligente", "pulseira inteligente", "smartband"),
     ("Amazfit", "Huawei", "Samsung", "Garmin"),
     ("smartwatch", "smartband")),
    ("Pets", "normal",
     ("racao", "fonte para gato", "bebedouro pet", "areia para gato", "cama pet", "caminha pet"),
     ("Premier", "Golden", "Pedigree", "Whiskas", "Ortobom"),
     ("racao cachorro", "racao gato")),
    ("Moda", "alta",
     ("camiseta", "bone", "mochila", "carteira"),
     ("Nike", "Adidas", "Lacoste", "Oakley"),
     ("camiseta", "mochila", "bone")),
    ("Infantil", "normal",
     ("fralda", "brinquedo", "jogo educativo", "lego"),
     ("Pampers", "Huggies", "LEGO", "Fisher-Price"),
     ("fralda", "brinquedo educativo")),
    # --- Demais categorias ---
    ("Hardware gamer", "otimo_preco",
     ("placa de video", "processador", "rtx", "ryzen"),
     ("NVIDIA", "AMD", "Intel"),
     ("placa de video", "processador")),
    ("TVs", "otimo_preco",
     ("smart tv", "tv oled", "tv qled", "televisao"),
     ("Samsung", "LG", "TCL"),
     ("smart tv",)),
    ("Eletrodomésticos grandes", "alta",
     ("geladeira", "lavadora", "lava e seca", "maquina de lavar"),
     ("Electrolux", "Brastemp", "LG", "Samsung"),
     ("geladeira", "lava e seca")),
    ("Climatização", "alta",
     ("ar condicionado", "ar-condicionado", "climatizador"),
     ("LG", "Samsung", "Gree", "Midea"),
     ("ar condicionado split",)),
    ("Casa inteligente", "otimo_preco",
     ("camera de seguranca", "camera wifi", "lampada inteligente", "fechadura digital", "fechadura eletronica"),
     ("Intelbras", "TP-Link", "Xiaomi"),
     ("camera de seguranca wifi", "fechadura digital")),
    ("Móveis", "normal",
     ("cadeira gamer", "cadeira escritorio", "colchao"),
     ("Flexform", "ThunderX3", "Ortobom"),
     ("cadeira gamer", "colchao")),
    ("Mobilidade", "normal",
     ("bicicleta", "bike", "patinete eletrico"),
     ("Caloi", "Sense", "Oggi"),
     ("bicicleta aro 29",)),
)

PESO_PRIORIDADE = {"alta": 15, "normal": 10, "otimo_preco": 7, "bloqueado": 0}
BONUS_MARCA_PREFERENCIAL = 15
PENALIDADE_FORA_CATALOGO = -6


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _contem(texto_norm: str, termo: str) -> bool:
    """Termo como palavra(s) inteira(s), nao substring solta."""
    return f" {normalizar(termo)} " in f" {texto_norm} " or \
        f" {normalizar(termo)}-" in f" {texto_norm} "


def detectar(titulo: str) -> dict | None:
    """Categoria do catalogo pelo titulo, com a marca preferencial se houver.

    'Compativel com JBL' nao conta como JBL (mesma trava do kw_auto).
    Retorna {categoria, prioridade, marca} ou None se fora do catalogo.
    """
    texto = normalizar(titulo)
    if "compativel" in texto:
        marcas_ok = False
    else:
        marcas_ok = True
    melhor = None
    for categoria, prioridade, termos, marcas, _buscas in CATALOGO:
        if not any(_contem(texto, termo) for termo in termos):
            continue
        marca = None
        if marcas_ok:
            for candidata in marcas:
                if _contem(texto, candidata):
                    marca = candidata
                    break
        achado = {"categoria": categoria, "prioridade": prioridade,
                  "marca": marca}
        # Marca preferencial vence; depois, prioridade maior vence.
        chave = (bool(marca), PESO_PRIORIDADE[prioridade])
        if melhor is None or chave > melhor[0]:
            melhor = (chave, achado)
    return melhor[1] if melhor else None


def bonus_catalogo(titulo: str) -> tuple[float, dict | None]:
    """Pontos de score pelo catalogo + o achado (para log/curadoria)."""
    achado = detectar(titulo)
    if not achado:
        return float(PENALIDADE_FORA_CATALOGO), None
    pontos = float(PESO_PRIORIDADE[achado["prioridade"]])
    if achado["marca"]:
        pontos += BONUS_MARCA_PREFERENCIAL
    return pontos, achado


def gerar_buscas_detalhadas(rodada: int = 0, limite: int = 6) -> list[dict]:
    """Buscas derivadas marca+produto, em rodizio limitado por ciclo.

    Nao pesquisa tudo de uma vez: cada ciclo pega `limite` consultas, uma
    por categoria (nunca duas da mesma categoria na mesma rodada),
    comecando pelas de alta prioridade e deslocando a janela a cada
    rodada. Rodada 0 cobre Audio, Calcados, Beleza, Academia, Perifericos
    e Cozinha; a rodada seguinte avanca para as proximas categorias, e
    assim por diante, ate girar o catalogo inteiro e voltar. Retorna
    [{categoria, prioridade, busca}] para o log mostrar a cobertura.
    """
    consultas = []
    for indice, (categoria, prioridade, _termos, marcas, bases) in enumerate(CATALOGO):
        base = bases[rodada % len(bases)]
        marca = marcas[(rodada + indice) % len(marcas)]
        consultas.append((PESO_PRIORIDADE[prioridade], indice, {
            "categoria": categoria, "prioridade": prioridade,
            "busca": f"{base} {marca}"}))
    consultas.sort(key=lambda c: (-c[0], c[1]))
    ordenadas = [c[2] for c in consultas]
    if not ordenadas:
        return []
    limite = max(1, min(limite, len(ordenadas)))
    inicio = (rodada * limite) % len(ordenadas)
    janela = ordenadas[inicio:] + ordenadas[:inicio]
    return janela[:limite]


def gerar_buscas(rodada: int = 0, limite: int = 6) -> list[str]:
    """So os textos das buscas da rodada (ver gerar_buscas_detalhadas)."""
    return [d["busca"] for d in gerar_buscas_detalhadas(rodada, limite)]


def todas_as_buscas() -> list[str]:
    """Todas as consultas derivadas possiveis (para listar/conferir)."""
    vistas, saida = set(), []
    for _categoria, _prioridade, _termos, marcas, bases in CATALOGO:
        for base in bases:
            for marca in marcas:
                consulta = f"{base} {marca}"
                if consulta not in vistas:
                    vistas.add(consulta)
                    saida.append(consulta)
    return saida
