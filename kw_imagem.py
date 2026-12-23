"""Imagem dos posts: foto real do anuncio, quadrada 1080x1080.

Decisao Wallaci+Kayan 22/12: foto real (produto em uso/cenario, da
galeria do proprio anuncio) chama mais atencao que produto sozinho
no fundo branco. Regras:
- candidata de galeria so entra se parecer foto de cena: borda e
  fundo nao predominantemente brancos (infografico/texto do vendedor
  costuma ser fundo branco, entao cai fora junto);
- foto de cena sai quadrada cheia (corte central, sem borda branca);
- sem foto de cena, usa a principal como antes: quadrada com fundo
  branco, produto inteiro sem corte;
- falhou qualquer etapa, devolve None/original: imagem nunca derruba
  a postagem.
"""
import io

LADO_PADRAO = 1080
_MAX_PIXELS = 40_000_000


def _abrir(dados: bytes):
    from PIL import Image, ImageOps
    img = Image.open(io.BytesIO(dados))
    if img.width * img.height > _MAX_PIXELS:
        return None
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        fundo = Image.new("RGBA", img.size, (255, 255, 255, 255))
        fundo.alpha_composite(img)
        img = fundo.convert("RGB")
    else:
        img = img.convert("RGB")
    return img


def _fracao_branco(img) -> tuple[float, float]:
    """(branco na borda, branco total) numa amostra reduzida."""
    amostra = img.copy()
    amostra.thumbnail((160, 160))
    px = amostra.load()
    w, h = amostra.size
    def branco(p):
        return p[0] > 242 and p[1] > 242 and p[2] > 242
    total = sum(1 for y in range(h) for x in range(w) if branco(px[x, y]))
    borda = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)] \
        + [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    na_borda = sum(1 for x, y in borda if branco(px[x, y]))
    return na_borda / max(len(borda), 1), total / max(w * h, 1)


def pontuar_cena(dados: bytes) -> float | None:
    """Nota da foto de cenario, ou None se nao serve.

    Barra fundo branco/infografico e foto muito alta/larga (banner
    de apresentacao com produto pequeno, ex. P31i 22/12). Entre as
    que servem, prefere quadrada, colorida e com detalhe no centro
    (produto em destaque), nao a primeira da galeria.
    """
    try:
        import math
        img = _abrir(dados)
        if img is None or min(img.size) < 200:
            return None
        proporcao = img.width / img.height
        if not 0.7 <= proporcao <= 1.5:
            return None
        borda, total = _fracao_branco(img)
        if borda >= 0.35 or total >= 0.55:
            return None
        amostra = img.copy()
        amostra.thumbnail((160, 160))
        # Painel de texto do vendedor: faixa larga quase toda branca
        # (topo ou rodape) com texto dentro, ex. Tramontina 22/12.
        cinza_amostra = amostra.convert("L")
        px = cinza_amostra.load()
        maior_faixa = faixa = 0
        for y in range(amostra.height):
            brancos = sum(1 for x in range(amostra.width)
                          if px[x, y] >= 242)
            if brancos >= 0.8 * amostra.width:
                faixa += 1
                maior_faixa = max(maior_faixa, faixa)
            else:
                faixa = 0
        if maior_faixa >= 0.12 * amostra.height:
            return None
        hsv = amostra.convert("HSV")
        saturacao = sum(p[1] for p in hsv.getdata()) / (amostra.width * amostra.height * 255)
        centro = amostra.crop((amostra.width // 4, amostra.height // 4,
                               3 * amostra.width // 4, 3 * amostra.height // 4))
        cinza = list(centro.convert("L").getdata())
        media = sum(cinza) / len(cinza)
        detalhe = (sum((v - media) ** 2 for v in cinza) / len(cinza)) ** 0.5 / 128
        return (2.0 - abs(math.log(proporcao)) + saturacao
                + min(detalhe, 1.0) - total)
    except Exception:
        return None


def eh_foto_cena(dados: bytes) -> bool:
    return pontuar_cena(dados) is not None


def escolher_foto_real(urls, baixar, *, max_candidatas=8, diagnostico=None):
    """Primeira candidata de cena da galeria, ou None.

    `baixar(url) -> bytes` e injetado (politica HTTP de quem chama).
    A principal (indice 0) tambem pode ser cena; a ordem da galeria
    manda, sem inventar foto de fora do anuncio.
    """
    vistas = []
    for url in urls or []:
        if isinstance(url, str) and url and url not in vistas:
            vistas.append(url)
    melhor, melhor_nota = None, None
    for i, url in enumerate(vistas[:max_candidatas]):
        try:
            dados = baixar(url)
        except Exception as exc:
            if diagnostico is not None:
                diagnostico.append(f"{i}:erro_{type(exc).__name__}")
            continue
        nota = pontuar_cena(dados) if dados else None
        if diagnostico is not None:
            diagnostico.append(
                f"{i}:{'cena' + format(nota, '.2f') if nota is not None else 'nao_cena'}"
                f"({len(dados or b'')}b)")
        if nota is not None and (melhor_nota is None or nota > melhor_nota):
            melhor, melhor_nota = url, nota
    return melhor


def _selo_kw(tela, lado: int) -> None:
    """Selo KW PROMOS no canto inferior esquerdo (decisao 22/12).

    Assinatura discreta: se a foto for encaminhada para outro grupo,
    a marca vai junto. Nunca cobre o centro do produto e nunca
    derruba a postagem se algo falhar.
    """
    try:
        from PIL import ImageDraw, ImageFont
        desenho = ImageDraw.Draw(tela, "RGBA")
        fontes = (
            "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        def fonte(tamanho):
            for caminho in fontes:
                try:
                    return ImageFont.truetype(caminho, tamanho)
                except Exception:
                    continue
            return ImageFont.load_default()
        titulo, sub = "KW PROMOS", "linktr.ee/kwpromos"
        f_titulo = fonte(round(lado * 0.042))
        f_sub = fonte(round(lado * 0.027))
        largura_t = desenho.textlength(titulo, font=f_titulo)
        largura_s = desenho.textlength(sub, font=f_sub)
        coroa_w = round(lado * 0.055)
        selo_w = round(lado * 0.034)
        pad_x, pad_y = round(lado * 0.026), round(lado * 0.020)
        alt_titulo = round(lado * 0.050)
        alt_sub = round(lado * 0.034)
        caixa_w = round(max(coroa_w + 10 + largura_t + selo_w, largura_s)) + 2 * pad_x
        caixa_h = alt_titulo + alt_sub + 2 * pad_y
        margem = round(lado * 0.028)
        x0, y1 = margem, lado - margem
        y0 = y1 - caixa_h
        # Fundo com degradê roxo->preto e borda roxa (v2, 23/12:
        # mais presença que o selo do concorrente, sem copiar).
        from PIL import Image as _Img
        grad = _Img.new("RGBA", (caixa_w, caixa_h))
        gd = ImageDraw.Draw(grad)
        for i in range(caixa_w):
            t = i / max(1, caixa_w)
            gd.line([(i, 0), (i, caixa_h)],
                    fill=(round(88 - 64 * t), round(28 - 12 * t),
                          round(135 - 95 * t), 235))
        mascara = _Img.new("L", (caixa_w, caixa_h), 0)
        ImageDraw.Draw(mascara).rounded_rectangle(
            (0, 0, caixa_w - 1, caixa_h - 1), radius=round(lado * 0.022),
            fill=255)
        tela.paste(grad, (x0, y0), mascara)
        desenho.rounded_rectangle(
            (x0, y0, x0 + caixa_w, y1), radius=round(lado * 0.022),
            outline=(168, 120, 255, 255), width=max(2, round(lado * 0.003)))
        # Coroa dourada desenhada (sem depender de emoji da fonte).
        cx, cy = x0 + pad_x, y0 + pad_y + round(lado * 0.006)
        cw, ch = coroa_w, round(lado * 0.036)
        desenho.polygon(
            [(cx, cy + ch), (cx, cy + ch * 0.35), (cx + cw * 0.28, cy + ch * 0.62),
             (cx + cw * 0.5, cy), (cx + cw * 0.72, cy + ch * 0.62),
             (cx + cw, cy + ch * 0.35), (cx + cw, cy + ch)],
            fill=(255, 197, 66, 255))
        desenho.rectangle((cx, cy + ch + 3, cx + cw, cy + ch + 8),
                          fill=(255, 197, 66, 255))
        tx = cx + cw + 10
        desenho.text((tx, y0 + pad_y), titulo,
                     font=f_titulo, fill=(255, 255, 255, 255))
        # Selo de verificado roxo com check branco.
        sx, sy = tx + largura_t + 8, y0 + pad_y + round(lado * 0.008)
        r = selo_w // 2
        desenho.ellipse((sx, sy, sx + 2 * r, sy + 2 * r),
                        fill=(124, 58, 237, 255))
        desenho.line([(sx + r * 0.45, sy + r), (sx + r * 0.85, sy + r * 1.45),
                      (sx + r * 1.6, sy + r * 0.55)],
                     fill=(255, 255, 255, 255), width=max(2, r // 3))
        desenho.text((x0 + pad_x, y0 + pad_y + alt_titulo), sub,
                     font=f_sub, fill=(216, 196, 255, 255))
    except Exception:
        pass


def quadrada_bytes(dados: bytes, lado: int = LADO_PADRAO) -> bytes | None:
    """JPEG quadrado lado x lado a partir dos bytes da foto, ou None."""
    if not dados:
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        img = _abrir(dados)
        if img is None:
            return None
        borda, total = _fracao_branco(img)
        if borda < 0.35 and total < 0.55:
            # Foto de cena: quadrada cheia, corte central.
            escala = max(lado / img.width, lado / img.height)
            img = img.resize(
                (round(img.width * escala), round(img.height * escala)),
                Image.LANCZOS)
            x = (img.width - lado) // 2
            y = (img.height - lado) // 2
            tela = img.crop((x, y, x + lado, y + lado))
        else:
            # Fundo branco: apara a margem branca da foto original
            # (produto pequeno no meio, ex. liquidificador 22/12) e
            # amplia o produto ate quase encher o quadrado, inteiro
            # e sem corte, como era antes.
            mascara = img.convert("L").point(
                lambda v: 255 if v < 242 else 0)
            caixa = mascara.getbbox()
            if caixa:
                margem = round(0.02 * max(img.size))
                caixa = (max(caixa[0] - margem, 0),
                         max(caixa[1] - margem, 0),
                         min(caixa[2] + margem, img.width),
                         min(caixa[3] + margem, img.height))
                img = img.crop(caixa)
            alvo = round(lado * 0.92)
            escala = min(alvo / img.width, alvo / img.height)
            img = img.resize(
                (max(round(img.width * escala), 1),
                 max(round(img.height * escala), 1)), Image.LANCZOS)
            tela = Image.new("RGB", (lado, lado), (255, 255, 255))
            tela.paste(img, ((lado - img.width) // 2,
                             (lado - img.height) // 2))
        _selo_kw(tela, lado)
        # Teto do servico de envio e 1 MB: baixa a qualidade em
        # degraus ate caber, mantendo o quadrado.
        for qualidade in (88, 78, 68, 58):
            saida = io.BytesIO()
            tela.save(saida, "JPEG", quality=qualidade, optimize=True)
            dados_saida = saida.getvalue()
            if len(dados_saida) <= 950_000:
                return dados_saida
        return dados_saida
    except Exception:
        return None
