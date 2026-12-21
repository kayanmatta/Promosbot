"""Interpretação local de uma oferta; não resolve links nem grava dados."""
import re
from decimal import Decimal
from urllib.parse import urlsplit, unquote

from .radar import Draft, valid_url
from tools.global_catalog import classify, OUT
from utils import normalize

MARKETS = ('mercadolivre', 'shopee', 'amazon')
URL = re.compile(r'https://[^\s<>]+')
PRICE = r'R\$\s*(\d{1,3}(?:\.\d{3})+,\d{2}|\d{1,9}(?:,\d{2})?)(?![\d.,])'
UNSAFE = re.compile(r'(?i)[<>\\]|javascript:|\bdata:|bearer\s|(?:secret|password|token|signature|api[_-]?key|authorization|senha)\s*[:=]')


def interpret(text: str) -> dict:
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise ValueError('Entrada vazia ou acima de 4000 caracteres.')
    if UNSAFE.search(unquote(text)) or any(not c.isprintable() and c not in '\r\n\t' for c in text):
        raise ValueError('Entrada contém conteúdo não permitido.')
    fields = {'fonte': 'manual'}
    warnings = []
    links = []
    for raw in dict.fromkeys(URL.findall(text)):
        url = raw.rstrip('.,;!)]')
        if len(url) > 1200 or re.search(r'%(?![0-9a-fA-F]{2})', url):
            warnings.append('Link inválido ou longo demais.')
            continue
        market = next((m for m in MARKETS if valid_url(m, 'original', url)), None)
        if not market:
            warnings.append('Link fora das fontes aceitas.')
            continue
        p = urlsplit(url)
        host, path = p.hostname, p.path
        kind, ad = 'desconhecido', ''
        if host in ('meli.la', 'amzn.to', 's.shopee.com.br', 'shope.ee'):
            kind = 'encurtado'
        elif market == 'mercadolivre':
            match = re.search(r'/MLB-(\d{1,20})(?:[-/]|$)', path, re.I)
            if match:
                kind, ad = 'anuncio', 'MLB' + match[1]
            elif re.search(r'/p/MLB\d+(?:/|$)', path, re.I):
                kind = 'catalogo'
            elif '_Container_' in path:
                kind = 'vitrine'
        elif market == 'shopee':
            match = re.search(r'(?:/product/\d+/|[-.]i\.\d+\.)(\d{1,20})(?:/|$)', path)
            if match:
                kind, ad = 'anuncio', match[1]
        elif market == 'amazon':
            match = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})(?:/|$)', path, re.I)
            if match:
                kind, ad = 'anuncio', match[1].upper()
        links.append(dict(market=market, url=url, tipo=kind, anuncio=ad))
    # Mais de um destino pode representar ofertas distintas. Não misturar campos.
    if len(links) != 1 or warnings:
        return dict(campos={}, links=links, avisos=warnings + ['Revise os links individualmente.'], publicavel=False)
    link = links[0]
    fields['market'] = link['market']
    fields['recebido_link'] = link['url']
    if link['tipo'] == 'anuncio':
        fields.update(original=link['url'], anuncio=link['anuncio'])
    elif link['tipo'] == 'catalogo':
        fields['original'] = link['url']
        warnings.append('ID de catálogo não identifica o anúncio.')
    else:
        warnings.append('Destino não confirmado; não atribuir link automaticamente.')
    body = URL.sub('', text)
    amounts = list(re.finditer(PRICE, body, re.I))
    def amount(match):
        return format(Decimal(match[1].replace('.', '').replace(',', '.')), '.2f')
    pair = re.search(r'\bde\s*' + PRICE + r'\s*(?:por|para)\s*' + PRICE, body, re.I)
    if pair and len(amounts) == 2:
        fields.update(referencia=amount(amounts[0]), preco=amount(amounts[1]))
    elif len(amounts) == 1 and re.search(r'\b(?:por|preço|agora)\s*:?\s*' + PRICE, body, re.I):
        fields['preco'] = amount(amounts[0])
    elif amounts:
        warnings.append('Preço ambíguo; confirme o valor e as condições.')
    if 'preco' in fields and Decimal(fields['preco']) <= 0:
        fields.pop('preco')
    if 'referencia' in fields and Decimal(fields['referencia']) <= 0:
        fields.pop('referencia')
    coupons = set(re.findall(r'\bcupom\s*:\s*([A-Za-z0-9_-]{2,40})\b', body, re.I))
    if len(coupons) == 1:
        fields['cupom'] = coupons.pop()
        warnings.append('Cupom declarado; elegibilidade não validada.')
    elif coupons:
        warnings.append('Múltiplos cupons; confirme individualmente.')
    if re.search(r'\bno pix\b', body, re.I):
        fields['pagamento'] = 'Pix'
    for line in body.splitlines():
        title = line.strip().strip('🔥⭐🚨💥🛒* ').strip()
        if title and not re.search(r'(?i)R\$|cupom|https?://|^de\s|^por\s', title):
            if len(title) <= 180:
                fields['nome'] = title
            break
    if 'nome' in fields:
        title = normalize(fields['nome'])
        category, role = classify({'title': fields['nome']}, 'main')
        if category == OUT and re.fullmatch(r'samsung galaxy fit3(?: amoled [\w .,\"-]+)?', title):
            category = 'Smartwatches'
        if category == OUT and re.fullmatch(r'mouse logitech g305(?: lightspeed)?', title):
            category = 'Mouses gamer'
        if category != OUT:
            fields['categoria'] = category
            warnings.append('Categoria sugerida pelo título; confirme o produto vendido.')
        for brand, model in (("Samsung", "Galaxy Fit3"), ("Logitech", "G305")):
            if re.fullmatch(r'(?:mouse )?' + normalize(brand + ' ' + model), title):
                fields.update(marca=brand, modelo=model)
                warnings.append('Marca e modelo declarados no título; não comprovados.')
        # Reutiliza o contrato de segurança do cadastro existente.
        try:
            Draft(**fields)
        except ValueError:
            return dict(campos={}, links=[], avisos=['Campos não passaram na validação do Radar.'], publicavel=False)
    warnings.append('Informações declaradas, sem validação comercial ou de atribuição.')
    return dict(campos=fields, links=links, avisos=warnings, publicavel=False)



def interpret_batch(text: str) -> list[dict]:
    """Separadores explícitos evitam associar preço ao produto errado."""
    if not isinstance(text, str) or not text.strip() or len(text) > 24000:
        raise ValueError('Lote vazio ou acima de 24000 caracteres.')
    blocks = re.split(r'^\s*---[ \t]*$', text, flags=re.M)
    if len(blocks) > 20:
        raise ValueError('Máximo de 20 entradas por lote.')
    seen = set()
    rows = []
    for index, block in enumerate(blocks, 1):
        row = dict(numero=index, campos={}, avisos=[], importavel=False)
        try:
            result = interpret(block.strip())
            fields = result['campos']
            row.update(campos=fields, avisos=result['avisos'])
            if fields.get('nome') and fields.get('market'):
                Draft(**fields)
                link = result['links'][0]
                identity = (fields['market'], fields.get('anuncio') or link['url'])
                if identity in seen:
                    row['avisos'].append('Destino repetido no lote; compare as ofertas.')
                else:
                    seen.add(identity)
                    row['importavel'] = True
            else:
                row['avisos'].append('Título e marketplace necessários para importar.')
        except ValueError:
            row.update(campos={}, avisos=['Entrada inválida; revise separadamente.'])
        rows.append(row)
    return rows
