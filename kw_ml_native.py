"""Native ML discovery, linkbuilder UI and price revalidation.
Adapted from the working busca_ml/ml_link flow: scan offer cards, generate the
affiliate link in the official panel with the operator session, and re-check
the price on the product page before anything is published (kw_auto.py).
No API guessing, no price-history writes, no login automation, no stealth:
captcha, login walls and HTTP 401/403/429 stop the run.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit
from dataclasses import dataclass

from formatter import money
from kw_ml_bridge import account_check, affiliate_check, original_identity, HOSTS
from kw_pega import strip_tracking
from shopee_curation import policy
from tools.global_catalog import classify, OUT, PRIORITY
from utils import redact

OFFERS = "https://www.mercadolivre.com.br/ofertas"
# Abas da pagina de ofertas que a KW Promos pesquisa. Os container_id das
# abas mudam por campanha, entao a URL de cada aba e descoberta nos links
# da propria pagina (como um usuario clicando), nunca chutada. Fallback
# conhecido: relampago = promotion_type=lightning.
ABAS_OFERTAS = (
    ("relampago", "Ofertas relâmpago"),
    ("imbativeis", "Preços Imbatíveis"),
    ("todas", "Todas as ofertas"),
)
ABAS_JS = r"""() => [...document.querySelectorAll(
    'a[href], button, [role="tab"], [role="button"], li')]
  .map(a => ({texto: (a.innerText || a.textContent || '')
                .replace(/\s+/g, ' ').trim().slice(0, 80),
              href: a.href || ''}))
  .filter(x => x.texto && x.texto.length <= 80 &&
    /ofertas|imbat|rel[aâ]mpago/i.test(x.texto))"""


def _normalizar_aba(texto):
    import unicodedata
    texto = unicodedata.normalize("NFKD", (texto or "").lower())
    return " ".join("".join(c for c in texto
                            if not unicodedata.combining(c)).split())


def extrair_abas_ofertas(links):
    """Mapeia chave da aba -> URL a partir dos links da pagina de ofertas.

    Puro/testavel: recebe [{texto, href}] como o ABAS_JS devolve. Aba nao
    encontrada fica de fora, exceto relampago/todas com fallback conhecido.
    """
    achadas = {}
    for chave, rotulo in ABAS_OFERTAS:
        alvo = _normalizar_aba(rotulo)
        candidatos = []
        for link in links or []:
            if not isinstance(link, dict):
                continue
            texto = _normalizar_aba(link.get("texto"))
            href = link.get("href") or ""
            if not (href.startswith("https://") and "/ofertas" in href):
                continue
            if texto == alvo:
                candidatos.append((0, len(texto), href))
            elif alvo in texto and len(texto) <= len(alvo) + 30:
                # Icone + rotulo / rotulo com sufixo curto na mesma aba.
                candidatos.append((1, len(texto), href))
        if candidatos:
            achadas[chave] = sorted(candidatos)[0][2]
    achadas.setdefault("todas", OFFERS)
    achadas.setdefault("relampago", OFFERS + "?promotion_type=lightning")
    return achadas


def _varrer_url(page, url, scrolls):
    visit(page, url)
    page.wait_for_timeout(1800)
    guard(page)
    for _ in range(scrolls):
        page.mouse.wheel(0, 1300)
        page.wait_for_timeout(700)
        guard(page)
    rows = page.evaluate(CARD_JS)
    return rows[:400] if isinstance(rows, list) else []


def scan_aba_cupons(page, *, scrolls=6, max_cupons=5):
    """Aba Cupons do ML (Wallaci 23/12): clica em Conferir dos
    cupons que valem a pena (6%+, Wallaci: cupom de mercado) e le os produtos de dentro.
    Aplicar pode clicar (Wallaci 23/12: conferir so aparece depois).
    Retorna (linhas_brutas, [(rotulo, qtd)])."""
    # Cupons Liquida (campanha, Wallaci 24/12): tenta a pagina da
    # campanha primeiro; se nao tiver cupom, cai na aba comum.
    visit(page, "https://www.mercadolivre.com.br/cupons/liquida")
    page.wait_for_timeout(2000)
    if "liquida" not in (page.url or "").lower():
        visit(page, "https://www.mercadolivre.com.br/cupons")
        page.wait_for_timeout(2000)
    guard(page)
    for _ in range(3):
        page.mouse.wheel(0, 1300)
        page.wait_for_timeout(600)
        guard(page)
    alvos = page.evaluate("""() => {
      const out = [];
      const els = [...document.querySelectorAll('a, button')];
      for (const el of els) {
        const rot = (el.textContent || '').trim();
        if (rot !== 'Conferir' && rot !== 'Aplicar') continue;
        let card = el;
        for (let i = 0; i < 6 && card; i++) {
          card = card.parentElement;
          if (card && /% OFF/.test(card.textContent || '')) break;
        }
        const texto = (card?.textContent || '').replace(/\s+/g, ' ');
        const m = texto.match(/(\d+)% OFF/);
        out.push({pct: m ? parseInt(m[1]) : 0,
                  rotulo: texto.slice(0, 60),
                  href: el.href || '', botao: rot});
      }
      return out;
    }""")
    alvos = [a for a in (alvos or []) if a.get("pct", 0) >= 6]
    linhas, resumo = [], []
    for alvo in alvos[:max_cupons]:
        try:
            if alvo.get("href"):
                rows = _varrer_url(page, alvo["href"], 3)
            else:
                visit(page, "https://www.mercadolivre.com.br/cupons")
                page.wait_for_timeout(1500)
                guard(page)
                botoes = page.get_by_text(
                    alvo.get("botao") or "Conferir", exact=True)
                clicou = False
                for i in range(min(botoes.count(), 30)):
                    try:
                        botoes.nth(i).click(timeout=4000)
                        clicou = True
                        break
                    except Exception:
                        continue
                if not clicou:
                    continue
                page.wait_for_timeout(2000)
                guard(page)
                if alvo.get("botao") == "Aplicar":
                    # Conferir so aparece depois de aplicar.
                    conferir = page.get_by_text("Conferir", exact=True)
                    for i in range(min(conferir.count(), 30)):
                        try:
                            conferir.nth(i).click(timeout=4000)
                            page.wait_for_timeout(2000)
                            guard(page)
                            break
                        except StopPilot:
                            raise
                        except Exception:
                            continue
                rows = page.evaluate(CARD_JS)
                rows = rows[:400] if isinstance(rows, list) else []
            linhas.extend(rows)
            resumo.append((alvo.get("rotulo", ""), len(rows)))
        except StopPilot:
            raise
        except Exception:
            continue
    return linhas, resumo


def scan_abas_ofertas(page, *, scrolls_por_aba=None):
    """Varre as 3 abas de /ofertas na sessao existente, como usuario.

    Retorna {aba: linhas_brutas} na ordem relampago, imbatíveis, todas.
    Verificacao/login para tudo via guard(), sem contornar nada.
    """
    scrolls_por_aba = scrolls_por_aba or {}
    visit(page, OFFERS)
    page.wait_for_timeout(1800)
    guard(page)
    links = page.evaluate(ABAS_JS)
    links = links if isinstance(links, list) else []
    urls = extrair_abas_ofertas(links)
    resultado = {}
    for chave, rotulo in ABAS_OFERTAS:
        if chave in urls:
            resultado[chave] = _varrer_url(
                page, urls[chave], scrolls_por_aba.get(chave, 4))
            continue
        # Sem link da aba (log real: Imbativeis ausente): clica no
        # rotulo visivel na propria pagina de ofertas, como usuario.
        # URL nunca e chutada; se o clique nao existir, diagnostico
        # com os textos de aba visiveis vai para o log.
        visit(page, OFFERS)
        page.wait_for_timeout(1800)
        guard(page)
        if _clicar_aba(page, rotulo):
            for _ in range(scrolls_por_aba.get(chave, 4)):
                page.mouse.wheel(0, 1300)
                page.wait_for_timeout(700)
                guard(page)
            rows = page.evaluate(CARD_JS)
            resultado[chave] = rows[:400] if isinstance(rows, list) else []
            print(f"Aba {rotulo}: encontrada por clique no texto da "
                  f"pagina de ofertas ({len(resultado[chave])} cartoes).",
                  flush=True)
        else:
            visiveis = sorted({(link.get("texto") or "").strip()
                               for link in links
                               if isinstance(link, dict)
                               and (link.get("texto") or "").strip()})
            print(f"Aba {rotulo}: sem link e sem clique; abas visiveis "
                  f"na pagina: {visiveis[:12]}", flush=True)
    return resultado


def _clicar_aba(page, rotulo):
    """Clica na aba pelo rotulo visivel (exato, depois parcial curto).
    False se nao achar: quem chama loga diagnostico, sem chutar URL."""
    if _clicar_texto_exato(page, rotulo):
        return True
    try:
        alvo = page.get_by_text(rotulo, exact=False)
        for i in range(min(alvo.count(), 8)):
            item = alvo.nth(i)
            texto = " ".join((item.inner_text(timeout=2000) or "").split())
            if item.is_visible() and len(texto) <= len(rotulo) + 30:
                guard(page)
                item.click(timeout=5000)
                page.wait_for_timeout(1800)
                guard(page)
                return True
    except StopPilot:
        raise
    except Exception:
        return False
    return False
# Hub de afiliados: "Produtos selecionados para voce". A secao Cupons e
# so no app (ajuda ML /ajuda/57100); no hub web o produto com cupom vem
# com a etiqueta "Cupom Afiliado" abaixo do preco. Filtros clicados como
# usuario, em rodizio por rodada; busca do hub com termo do catalogo
# cobre a categoria da rodada. Nada de URL de filtro chutada.
HUB = "https://www.mercadolivre.com.br/afiliados/hub"
FILTROS_HUB = (
    ("mais_vendidos", "Mais vendidos"),
    ("ganhos_extras", "Ganhos extras"),
    ("recomendados", None),  # sem filtro: listagem padrao do hub
)


def filtros_hub_da_rodada(rodada, quantos=2):
    """Rodizio de filtros do hub: cada rodada avanca a janela, para nao
    varrer sempre a mesma listagem. Puro/testavel."""
    total = len(FILTROS_HUB)
    inicio = rodada % total
    janela = list(FILTROS_HUB[inicio:]) + list(FILTROS_HUB[:inicio])
    return janela[:max(1, min(quantos, total))]


def filtros_hub_selecionados(chaves):
    """Filtros do hub na ordem pedida (modo so as 5 abas: Ganhos extras
    e Mais vendidos, os dois, sem rodizio). Chave desconhecida fora."""
    por_chave = dict(FILTROS_HUB)
    return [(c, por_chave[c]) for c in (chaves or []) if c in por_chave]


def _clicar_texto_exato(page, rotulo):
    """Clica no filtro visivel com esse texto exato. False se nao achar
    (layout mudou): quem chama registra e segue, sem chutar seletor."""
    try:
        alvo = page.get_by_text(rotulo, exact=True)
        for i in range(alvo.count()):
            item = alvo.nth(i)
            if item.is_visible():
                guard(page)
                item.click(timeout=5000)
                page.wait_for_timeout(1800)
                guard(page)
                return True
    except StopPilot:
        raise
    except Exception:
        return False
    return False



# O hub usa li.poly-card dentro de .recommendations-polycards.
# A leitura generica abaixo e alternativa para outros formatos visiveis.
# Leitura generica: links de produto (/p/MLB, /MLB-, /up/) sobem ate o
# ancestral com preco R$ + imagem; titulo/preco/etiqueta saem do cartao.
# Sem link de produto comprovado, nenhum cartao e inventado.
HUB_CARD_JS = r'''() => {
  const out = [];
  const vistos = new Set();
  function amount(node) {
    if (!node) return null;
    const fractions = node.querySelectorAll('.andes-money-amount__fraction');
    const cents = node.querySelectorAll('.andes-money-amount__cents');
    const symbols = node.querySelectorAll('.andes-money-amount__currency-symbol');
    if (fractions.length === 1 && cents.length <= 1 && symbols.length <= 1 &&
        (!symbols.length || symbols[0].textContent.trim() === 'R$')) {
      return {fraction: fractions[0].textContent.trim(), cents: cents[0]?.textContent.trim() || ''};
    }
    // Hub/aba as vezes expoe o preco so no aria-label do bloco.
    const aria = (node.getAttribute && node.getAttribute('aria-label')) || '';
    let m = aria.match(/R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?|[0-9]+(?:,[0-9]{2})?)/);
    if (m) { const [f, c = ''] = m[1].split(',');
      return {fraction: f.replace(/\./g, ''), cents: c}; }
    m = aria.match(/([0-9]{1,3}(?:\.[0-9]{3})*|[0-9]+)\s+reais(?:\s+e\s+([0-9]{1,2})\s+centavos)?/i);
    if (m) return {fraction: m[1].replace(/\./g, ''),
                   cents: (m[2] || '').padStart(2, '0')};
    return null;
  }
  function contextoPreco(e) {
    // Contexto SO do rotulo imediato/classe: subir nos pais pegava o
    // texto da parcela vizinha e marcava o preco principal como
    // parcela (funil hub 28 -> 4 com preco comprovado).
    const classes = []; let n = e;
    for (let i = 0; i < 4 && n; i++) { classes.push(String(n.className || '')); n = n.parentElement; }
    const cls = classes.join(' ');
    let antes = '';
    const pai = e.parentElement;
    if (pai) {
      const t = (pai.innerText || '').replace(/\s+/g, ' ');
      const proprio = (e.innerText || '').replace(/\s+/g, ' ').trim();
      const idx = proprio ? t.indexOf(proprio) : -1;
      if (idx > 0) antes = t.slice(Math.max(0, idx - 40), idx);
    }
    const irmao = e.previousElementSibling ? (e.previousElementSibling.innerText || '') : '';
    const rotulo = (antes + ' ' + irmao + ' ' +
      ((e.getAttribute && e.getAttribute('aria-label')) || '')).toLowerCase();
    return {
      previous: !!e.closest('s, del, .andes-money-amount--previous') ||
        /previous|original-value/i.test(cls),
      pix: /pix/.test(rotulo),
      installment: /installment|parcela/i.test(cls) ||
        /\d+\s*x\s*(de\s*)?$/.test(rotulo.trim()),
      desconto: /coupon|cupom/i.test(cls) ||
        /(cupom|desconto)\D{0,14}$/.test(rotulo.trim())};
  }
  function valor(a) { return a ? parseFloat(a.fraction.replace(/\./g, '') + '.' + (a.cents || '0')) : 0; }
  const links = [...document.querySelectorAll('a[href]')].filter(a =>
    /\/p\/MLB|\/MLB-|\/up\/MLB|produto\.mercadolivre/i.test(a.href));
  for (const a of links) {
    const url = a.href.split('#')[0];
    if (vistos.has(url)) continue;
    let card = a;
    for (let i = 0; i < 8 && card.parentElement; i++) {
      card = card.parentElement;
      const txt = card.innerText || '';
      if (/R\$/.test(txt) && card.querySelector('img') && txt.length < 2500) break;
    }
    const texto = (card.innerText || '').replace(/\s+/g, ' ').trim();
    if (!/R\$/.test(texto)) continue;
    const img = card.querySelector('img');
    const tituloEl = card.querySelector('h1, h2, h3, h4, [class*="title" i], [class*="titulo" i]');
    let title = ((tituloEl && tituloEl.innerText) || a.getAttribute('aria-label') ||
                 a.innerText || (img && img.alt) || '').replace(/\s+/g, ' ').trim();
    if (!title || title.length < 8) continue;
    const atuais = [...card.querySelectorAll('.andes-money-amount')]
      .filter(e => !e.closest('s, del, .andes-money-amount--previous'))
      .map(amount).filter(Boolean);
    const anteriores = [...card.querySelectorAll(
      '.andes-money-amount--previous, s.andes-money-amount, del.andes-money-amount')]
      .map(amount).filter(Boolean);
    let current = atuais.length ? atuais.reduce((m, x) => valor(x) > valor(m) ? x : m) : null;
    let previous = anteriores.length ? anteriores[0] : null;
    if (!current) {
      const valores = [...texto.matchAll(/R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?)/g)]
        .map(m => m[1]).map(v => {
          const [f, c = ''] = v.split(',');
          return {fraction: f.replace(/\./g, ''), cents: c};
        }).filter(v => valor(v) > 0);
      if (!valores.length) continue;
      const maior = valores.reduce((m, x) => valor(x) > valor(m) ? x : m);
      const menores = valores.filter(v => valor(v) < valor(maior));
      if (menores.length && !previous) {
        previous = maior;
        current = menores.reduce((m, x) => valor(x) > valor(m) ? x : m);
      } else {
        current = maior;
      }
    }
    vistos.add(url);
    const priceValues = [...card.querySelectorAll(
      '.andes-money-amount, [aria-label*="R$"], [aria-label*="reais"]')].map(e => {
      const v = amount(e); if (!v) return null;
      return {...v, ...contextoPreco(e)};
    }).filter(Boolean);
    const priceAria = [...card.querySelectorAll('[aria-label*="R$"], [aria-label*="reais"]')]
      .map(e => (e.getAttribute('aria-label') || '').slice(0, 120))
      .filter(Boolean).slice(0, 6);
    out.push({url, title: title.slice(0, 200), current, previous, price_values: priceValues,
      image: img ? (img.currentSrc || img.src || '') : '',
      rating_text: texto, sold_text: texto, coupon_text: texto,
      badge_text: texto.slice(0, 400), price_aria: priceAria,
      card_text: texto.slice(0, 600)});
    if (out.length >= 400) break;
  }
  return out;
}'''

HUB_DIAG_JS = r'''() => ({
  titulo: (document.title || '').slice(0, 80),
  url: location.href.split('?')[0].slice(0, 120),
  links_produto: [...document.querySelectorAll('a[href]')].filter(a =>
    /\/p\/MLB|\/MLB-|\/up\/MLB/i.test(a.href)).length,
  links_total: document.querySelectorAll('a[href]').length,
  inputs: [...document.querySelectorAll('input')].slice(0, 6)
    .map(i => (i.placeholder || i.getAttribute('aria-label') || i.type || '').slice(0, 40)),
  tem_selecionados: /produtos selecionados/i.test(document.body.innerText || ''),
})'''


def _ler_cartoes_hub(page):
    """poly-card + generica mescladas por URL: no hub o poly-card le o
    cartao mas nem sempre o preco (funil 28 -> 4); a generica por link
    de produto completa preco/etiqueta do mesmo produto. Retorna
    (linhas, diagnostico_ou_None)."""
    poly = page.evaluate(CARD_JS)
    poly = poly[:400] if isinstance(poly, list) else []
    generica = page.evaluate(HUB_CARD_JS)
    generica = generica[:400] if isinstance(generica, list) else []
    if poly or generica:
        por_url = {}
        for row in poly + generica:
            if not isinstance(row, dict) or not row.get("url"):
                continue
            atual = por_url.get(row["url"])
            if atual is None:
                por_url[row["url"]] = row
                continue
            # Fica a leitura com preco; completa campos vazios da outra.
            def _tem_preco(r):
                return bool(r.get("current") or r.get("price_values")
                            or r.get("price_aria"))
            base, outra = (atual, row) if _tem_preco(atual) else (row, atual)
            mesclada = dict(outra)
            mesclada.update({k: v for k, v in base.items() if v})
            por_url[row["url"]] = mesclada
        return list(por_url.values())[:400], None
    try:
        diag = page.evaluate(HUB_DIAG_JS)
    except Exception:
        diag = None
    return [], diag if isinstance(diag, dict) else None

def _buscar_no_hub(page, termo):
    """Busca do hub ("Busque produtos") com termo do catalogo."""
    try:
        campo = page.locator(
            'input[placeholder="Busque produtos" i]:visible, '
            'input[placeholder="Buscar produtos" i]:visible')
        if campo.count() != 1:
            return False
        guard(page)
        campo.fill(termo, timeout=5000)
        campo.press("Enter", timeout=5000)
        page.wait_for_timeout(2000)
        guard(page)
        return True
    except StopPilot:
        raise
    except Exception:
        return False


def scan_hub(page, *, rodada=0, termo_categoria=None, scrolls=4,
             filtros=None):
    """Varre Produtos selecionados do hub na sessao existente.

    Retorna (dict filtro -> linhas_brutas, dict filtro -> erro). Filtro
    que nao clica/busca vira erro registrado, nao derruba os outros;
    verificacao/login via guard() interrompe a rodada com StopPilot.
    """
    resultado, erros = {}, {}
    selecionados = (filtros_hub_selecionados(filtros) if filtros
                    else filtros_hub_da_rodada(rodada))
    for chave, rotulo in selecionados:
        visit(page, HUB)
        page.wait_for_timeout(1800)
        guard(page)
        if rotulo and not _clicar_texto_exato(page, rotulo):
            erros[chave] = "filtro_nao_encontrado"
            continue
        for _ in range(scrolls):
            page.mouse.wheel(0, 1300)
            page.wait_for_timeout(700)
            guard(page)
        rows, diag = _ler_cartoes_hub(page)
        resultado[chave] = rows
        if not rows and diag:
            erros[chave] = (
                f"hub_sem_cartoes titulo={diag.get('titulo')!r} "
                f"url={diag.get('url')} "
                f"links_produto={diag.get('links_produto')} "
                f"links_total={diag.get('links_total')} "
                f"selecionados={diag.get('tem_selecionados')} "
                f"inputs={diag.get('inputs')}")
    if termo_categoria:
        chave = f"categoria:{termo_categoria}"
        visit(page, HUB)
        page.wait_for_timeout(1800)
        guard(page)
        if not _buscar_no_hub(page, termo_categoria):
            erros[chave] = "busca_hub_nao_encontrada"
        else:
            for _ in range(scrolls):
                page.mouse.wheel(0, 1300)
                page.wait_for_timeout(700)
                guard(page)
            rows, diag = _ler_cartoes_hub(page)
            resultado[chave] = rows
            if not rows and diag:
                erros[chave] = (
                    f"hub_sem_cartoes titulo={diag.get('titulo')!r} "
                    f"links_produto={diag.get('links_produto')} "
                    f"inputs={diag.get('inputs')}")
    return resultado, erros


GENERATOR = "https://www.mercadolivre.com.br/afiliados/linkbuilder#hub"
PANEL = "https://www.mercadolivre.com.br/afiliados/hub"
SEARCH_HOST = "lista.mercadolivre.com.br"
PAGE_HOSTS = HOSTS | {SEARCH_HOST}
# Scope extraction to the product card. Never take the first two R$ amounts
# from arbitrary surrounding text (parcelas, frete, cupom, etc.).
CARD_JS = r'''() => {
  const out = [];
  const cards = [...document.querySelectorAll('article.poly-card, div.poly-card, li.ui-search-layout__item, .recommendations-polycards li.poly-card')];
  function amount(node) {
    if (!node) return null;
    const fractions = node.querySelectorAll('.andes-money-amount__fraction');
    const cents = node.querySelectorAll('.andes-money-amount__cents');
    const symbols = node.querySelectorAll('.andes-money-amount__currency-symbol');
    if (fractions.length === 1 && cents.length <= 1 && symbols.length <= 1 &&
        (!symbols.length || symbols[0].textContent.trim() === 'R$')) {
      return {fraction: fractions[0].textContent.trim(), cents: cents[0]?.textContent.trim() || ''};
    }
    // Hub/aba as vezes expoe o preco so no aria-label do bloco.
    const aria = (node.getAttribute && node.getAttribute('aria-label')) || '';
    let m = aria.match(/R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?|[0-9]+(?:,[0-9]{2})?)/);
    if (m) { const [f, c = ''] = m[1].split(',');
      return {fraction: f.replace(/\./g, ''), cents: c}; }
    m = aria.match(/([0-9]{1,3}(?:\.[0-9]{3})*|[0-9]+)\s+reais(?:\s+e\s+([0-9]{1,2})\s+centavos)?/i);
    if (m) return {fraction: m[1].replace(/\./g, ''),
                   cents: (m[2] || '').padStart(2, '0')};
    return null;
  }
  function contextoPreco(e) {
    // Contexto SO do rotulo imediato/classe: subir nos pais pegava o
    // texto da parcela vizinha e marcava o preco principal como
    // parcela (funil hub 28 -> 4 com preco comprovado).
    const classes = []; let n = e;
    for (let i = 0; i < 4 && n; i++) { classes.push(String(n.className || '')); n = n.parentElement; }
    const cls = classes.join(' ');
    let antes = '';
    const pai = e.parentElement;
    if (pai) {
      const t = (pai.innerText || '').replace(/\s+/g, ' ');
      const proprio = (e.innerText || '').replace(/\s+/g, ' ').trim();
      const idx = proprio ? t.indexOf(proprio) : -1;
      if (idx > 0) antes = t.slice(Math.max(0, idx - 40), idx);
    }
    const irmao = e.previousElementSibling ? (e.previousElementSibling.innerText || '') : '';
    const rotulo = (antes + ' ' + irmao + ' ' +
      ((e.getAttribute && e.getAttribute('aria-label')) || '')).toLowerCase();
    return {
      previous: !!e.closest('s, del, .andes-money-amount--previous') ||
        /previous|original-value/i.test(cls),
      pix: /pix/.test(rotulo),
      installment: /installment|parcela/i.test(cls) ||
        /\d+\s*x\s*(de\s*)?$/.test(rotulo.trim()),
      desconto: /coupon|cupom/i.test(cls) ||
        /(cupom|desconto)\D{0,14}$/.test(rotulo.trim())};
  }
  for (const card of cards.slice(0, 400)) {
    const a = card.querySelector('a.poly-component__title, a.ui-search-link, h2 a, h3 a');
    if (!a || !a.href) continue;
    const title = a.innerText.trim();
    const current = [...card.querySelectorAll('.poly-price__current .andes-money-amount, .ui-search-price__second-line .andes-money-amount, [class*="price__current"] .andes-money-amount, [class*="current-price"] .andes-money-amount')].filter(e => !contextoPreco(e).previous);
    const previous = [...card.querySelectorAll('.andes-money-amount--previous, s.andes-money-amount, del.andes-money-amount, [class*="previous"] .andes-money-amount, [class*="original"] .andes-money-amount')];
    const img = card.querySelector('img');
    const ratingEls = [...card.querySelectorAll('.poly-reviews__rating, .ui-search-reviews__rating-number, [class*="reviews__rating"], [class*="poly-reviews"], [aria-label*="Avalia"], [aria-label*="avalia"], [aria-label*="rating"]')];
    const ratingText = ratingEls.map(e => (e.getAttribute && e.getAttribute('aria-label')) || e.textContent || '').join(' | ').trim();
    const soldEl = card.querySelector('.poly-component__sold, .ui-search-item__group__element--sold, [class*="__sold"]');
    const couponEls = [...card.querySelectorAll('[class*="coupon"], [class*="cupom"]')];
    const couponText = couponEls.map(e => e.textContent || '').join(' | ').trim();
    const priceValues = [...card.querySelectorAll(
      '.andes-money-amount, [aria-label*="R$"], [aria-label*="reais"]')].map(e => {
      const v = amount(e); if (!v) return null;
      return {...v, ...contextoPreco(e)};
    }).filter(Boolean);
    const priceAria = [...card.querySelectorAll('[aria-label*="R$"], [aria-label*="reais"]')]
      .map(e => (e.getAttribute('aria-label') || '').slice(0, 120))
      .filter(Boolean).slice(0, 6);
    out.push({url:a.href, title, current:current.length === 1 ? amount(current[0]) : null,
      previous:previous.length === 1 ? amount(previous[0]) : null,
      image:img ? (img.currentSrc || img.src || '') : '',
      rating_text: ratingText,
      sold_text: soldEl ? soldEl.textContent.trim() : '',
      coupon_text: couponText, price_values: priceValues, price_aria: priceAria,
      badge_text: [...card.querySelectorAll('span, div, p, li')]
        .map(e => (e.childElementCount === 0 ? (e.textContent || '').trim() : ''))
        .filter(t => t && t.length <= 80 &&
          /cupom afiliado|ganhos|loja oficial/i.test(t))
        .join(' | ').slice(0, 400),
      card_text: (card.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 600)});
  }
  return out;
}'''

# Price shown on the product/catalog page itself. Distinct amounts only:
# the same price repeated (sticky bar) is fine, two different prices is not.
PRODUCT_PRICE_JS = r'''() => {
  function amount(node) {
    if (!node) return null;
    const fractions = node.querySelectorAll('.andes-money-amount__fraction');
    const cents = node.querySelectorAll('.andes-money-amount__cents');
    const symbols = node.querySelectorAll('.andes-money-amount__currency-symbol');
    if (fractions.length !== 1 || cents.length > 1 || symbols.length !== 1) return null;
    if (symbols[0].textContent.trim() !== 'R$') return null;
    return {fraction: fractions[0].textContent.trim(), cents: cents[0]?.textContent.trim() || ''};
  }
  function distinct(nodes) {
    const seen = new Map();
    for (const node of nodes) {
      const value = amount(node);
      if (value) seen.set(value.fraction + '|' + value.cents, value);
    }
    return [...seen.values()];
  }
  const current = distinct([...document.querySelectorAll(
    '.ui-pdp-price__second-line .andes-money-amount, ' +
    '.ui-pdp-price__main-container .andes-money-amount, ' +
    '[data-testid="price-part"] .andes-money-amount, ' +
    '.ui-pdp-price__second-line span.andes-money-amount, ' +
    '#price .andes-money-amount'
  )].filter(e => !e.closest('s, del, .andes-money-amount--previous, .ui-pdp-price__original-value')));
  const previous = distinct([...document.querySelectorAll(
    '.ui-pdp-price__original-value .andes-money-amount, ' +
    '.ui-pdp-price .andes-money-amount--previous, ' +
    '.andes-money-amount--previous, ' +
    '[class*="original-value"] .andes-money-amount, ' +
    '.ui-pdp-price s.andes-money-amount, .ui-pdp-price del.andes-money-amount, ' +
    's .andes-money-amount, del .andes-money-amount'
  )]);
  function fromText(raw) {
    if (!raw) return null;
    let t = String(raw).trim().replace(/[^0-9.,]/g, '');
    if (!t) return null;
    if (t.includes(',') && t.includes('.')) t = t.replace(/\./g, '').replace(',', '.');
    else if (t.includes(',')) t = t.replace(',', '.');
    const v = parseFloat(t);
    if (!isFinite(v) || v <= 0) return null;
    const [f, c = ''] = v.toFixed(2).split('.');
    return {fraction: f, cents: c};
  }
  let chosen = current.length === 1 ? current[0] : null;
  if (!chosen) {
    // Fallback estruturado da própria página: meta price / JSON-LD offers.
    const meta = document.querySelector('meta[itemprop="price"], meta[property="product:price:amount"]');
    chosen = fromText(meta && meta.getAttribute('content'));
  }
  if (!chosen) {
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const data = JSON.parse(script.textContent || '{}');
        const items = Array.isArray(data) ? data : [data];
        for (const item of items) {
          const offers = item && item.offers;
          const offer = Array.isArray(offers) ? offers[0] : offers;
          chosen = fromText(offer && (offer.price ?? offer.lowPrice));
          if (chosen) break;
        }
      } catch (e) { /* JSON-LD inválido: ignora */ }
      if (chosen) break;
    }
  }
  const img = document.querySelector('meta[property="og:image"]')?.content
    || document.querySelector('.ui-pdp-gallery__figure img, .ui-pdp-image')?.src || '';
  // Galeria do anuncio (foto real de cenario costuma ser a 2a/3a).
  const galeria = [];
  const vistos = new Set();
  for (const el of document.querySelectorAll(
      '.ui-pdp-gallery img, .ui-pdp-thumbnail img, .ui-pdp-image, ' +
      '[class*="gallery"] img')) {
    let url = el.getAttribute('data-zoom')
      || el.getAttribute('data-src') || '';
    if (!url && el.srcset) {
      const partes = el.srcset.split(',').map(x => x.trim().split(/\s+/));
      partes.sort((a, b) => (parseInt(b[1]) || 0) - (parseInt(a[1]) || 0));
      url = (partes[0] || [])[0] || '';
    }
    url = url || el.currentSrc || el.src || '';
    const m = url.match(/(\d{6,}-[A-Z]{3}\d+)/);
    const chave = m ? m[1] : url;
    if (url.includes('mlstatic.com') && !vistos.has(chave)) {
      vistos.add(chave); galeria.push(url);
    }
    if (galeria.length >= 8) break;
  }
  // Pagina de catalogo mostra "de" de VARIAS ofertas do mesmo
  // produto (ex.: creatina de R$ 30,13 na oferta principal e
  // R$ 71,82 na caixa de outro vendedor). O "de" honesto e o
  // MENOR acima do preco atual; pegar o maior infla o desconto
  // (Wallaci 22/12: postou de 71,82 por 21,90, real era 27% OFF).
  const num = v => v ? parseFloat(
    String(v.fraction).replace(/\./g, '') + '.' + (v.cents || '0')) : null;
  const atual = num(chosen);
  const candidatos = previous
    .map(v => ({v, n: num(v)}))
    .filter(x => x.n && (!atual || x.n > atual))
    .sort((a, b) => a.n - b.n);
  return {current: chosen,
          previous: candidatos.length ? candidatos[0].v : null,
          image: img || null,
          images: galeria,
          current_count: current.length, previous_count: previous.length};
}'''

# Only candidate values from visible elements. Compare pre-click and post-click sets.
LINK_JS = r'''() => {
 const visible = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
 const values = [...document.querySelectorAll('a[href], input, textarea')].filter(visible).map(e => e.href || e.value || '');
 values.push(document.body?.innerText || '');
 return values;
}'''
LINK_RE = re.compile(r"https://(?:meli\.la|(?:www\.)?mercadolivre\.com(?:\.br)?)/(?:[^\s<>\"'\\]+)")
SHORT_RE = re.compile(r"https://(?:meli\.la/[A-Za-z0-9_-]+/?|(?:www\.)?mercadolivre\.com(?:\.br)?/sec/[A-Za-z0-9_-]+/?)")


class StopPilot(Exception):
    """Controlled local stop, not a reason to bypass authentication/limits."""


@dataclass(frozen=True)
class Card:
    title: str
    url: str
    kind: str
    price: Decimal | None
    previous: Decimal | None
    image: str | None
    category: str
    rating: float | None = None
    sold: int | None = None
    installment: str | None = None
    coupon: str | None = None
    # Hub de afiliados: etiqueta "Cupom Afiliado" abaixo do preco (ajuda
    # ML /ajuda/57100), ganhos extras % e loja oficial, quando visiveis.
    affiliate_coupon: bool = False
    affiliate_coupon_text: str | None = None
    extra_earnings_pct: float | None = None
    official_store: bool = False
    # Evidencia explicita do anuncio (integracao 2026-12-22): preco
    # anunciado "no Pix" e prazo de entrega lido do cartao/pagina.
    # Sem evidencia, False/None: nunca inventar Pix nem prazo.
    pix: bool = False
    entrega_texto: str | None = None
    entrega_ate: str | None = None
    chega_antes_natal: bool = False
    entrega_full: bool = False


def price(value):
    if not isinstance(value, dict):
        return None
    frac, cents = value.get("fraction"), value.get("cents")
    if not isinstance(frac, str) or not re.fullmatch(r"(?:\d{1,9}|\d{1,3}(?:\.\d{3}){1,2})", frac):
        return None
    if not isinstance(cents, str) or not re.fullmatch(r"(?:\d{2})?", cents):
        return None
    number = Decimal(frac.replace(".", "") + "." + (cents or "00"))
    return number if 0 < number <= 1_000_000 else None



def parse_rating(*texts):
    """Nota do cartão. Em texto longo (card_text) só aceita com contexto
    (avaliação / "de 5" / nota seguida de total de opiniões entre parênteses),
    para não confundir preço, parcela ou desconto com nota."""
    context_patterns = (
        r"avalia\w*[^0-9]{0,20}([0-5][.,]\d)",
        r"([0-5][.,]\d)\s*de\s*5\b",
        r"([0-5][.,]\d)\s*\(\s*[\d.]+\s*\)",
        r"([0-5][.,]\d)\s*\|\s*\+?[\d.,]+\s*(?:mil\s*)?vendidos",
    )
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            continue
        for pattern in context_patterns:
            match = re.search(pattern, text, re.I)
            if match:
                value = float(match.group(1).replace(",", "."))
                if 0 < value <= 5:
                    return value
    for text in texts:
        if not isinstance(text, str):
            continue
        cleaned = text.strip()
        # Elemento dedicado de nota: texto curto, só o número (ex.: "4,8").
        if len(cleaned) <= 12:
            match = re.search(r"([0-5][.,]\d)", cleaned)
            if match:
                value = float(match.group(1).replace(",", "."))
                if 0 < value <= 5:
                    return value
    return None


def parse_sold(*texts):
    for text in texts:
        if not isinstance(text, str):
            continue
        match = re.search(r"(?:mais de\s*)?\+?\s*([\d.,]+)\s*(mil|M)?\s*vendidos", text, re.I)
        if not match:
            continue
        try:
            base = float(match.group(1).replace(".", "").replace(",", "."))
        except ValueError:
            continue
        multiplier = {"mil": 1000, "m": 1_000_000}.get((match.group(2) or "").lower(), 1)
        return int(base * multiplier)
    return None


def parse_coupon(*texts):
    """Codigo de cupom explicito no texto (ex.: 'use o cupom BOASFESTAS').
    Sem codigo explicito, retorna None: nao inventa cupom."""
    for text in texts:
        if not isinstance(text, str) or "cupom" not in text.lower():
            continue
        matches = re.finditer(
            r"cupom\s*(?:de desconto\s*)?(?:[:\-]|use|utilize|aplique)?\s*"
            r"([A-Za-z0-9][A-Za-z0-9_\-]{3,19})\b", text, re.I)
        for match in matches:
            code = match.group(1).strip("_-")
            if code.lower() not in {"desconto", "off", "de", "para", "no", "na",
                                    "aplicado", "disponivel", "ativo", "afiliado", "afiliados",
                                    "exclusivo", "especial", "abaixo", "acima", "codigo",
                                    "ganhos", "extras", "selecione", "compartilhar"} \
                    and code == code.upper() \
                    and any(ch.isalpha() for ch in code):
                return code
    return None


def _sem_acento(texto):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", (texto or "").lower())
                   if not unicodedata.combining(c))


def parse_affiliate_coupon(*texts):
    """Etiqueta "Cupom Afiliado" do hub. Retorna (bool, texto da etiqueta).

    So a etiqueta prova o beneficio; codigo/regra nao vem nela e nunca e
    inventado aqui. "cupom" generico sem "afiliado" nao conta.
    """
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            continue
        if "cupom afiliado" in " ".join(_sem_acento(text).split()):
            return True, "Cupom Afiliado"
    return False, None


def parse_extra_earnings(*texts):
    """Ganhos extras % do cartao do hub (ex.: "Ganhos extras 12%",
    "+16% de ganhos", "21% extras"). Sem contexto de ganho, None:
    desconto do produto nao e ganho do afiliado."""
    patterns = (
        r"ganhos?\s*extras?\s*(?:de\s*)?\+?\s*(\d{1,2}(?:[.,]\d)?)\s*%",
        r"\+\s*(\d{1,2}(?:[.,]\d)?)\s*%\s*(?:de\s*)?ganhos?",
        r"(\d{1,2}(?:[.,]\d)?)\s*%\s*extras?\b",
        r"comiss[aã]o\s*extra\s*(?:de\s*)?\+?\s*(\d{1,2}(?:[.,]\d)?)\s*%",
    )
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            continue
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                value = float(match.group(1).replace(",", "."))
                if 0 < value <= 100:
                    return value
    return None


def parse_official_store(*texts):
    for text in texts:
        if isinstance(text, str) and "loja oficial" in _sem_acento(text):
            return True
    return False


def parse_installment(text):
    if not isinstance(text, str):
        return None
    match = re.search(
        r"(\d{1,2})x\s*(?:de\s*)?R\$\s*([\d.]+(?:\s*,\s*\d{2})?)(\s*sem juros)?",
        text, re.I)
    if not match:
        return None
    value = match.group(2).replace(" ", "")
    suffix = " sem juros" if match.group(3) else ""
    return f"{match.group(1)}x de R$ {value}{suffix}"

def native_url(value):
    if not isinstance(value, str) or len(value) > 1200:
        raise ValueError("invalid_url")
    p = urlsplit(value)
    # Drop explicitly identifiable recommendation-only fragment. Do NOT erase
    # arbitrary fragments containing a seller/product selector.
    if p.fragment:
        pairs = parse_qsl(p.fragment, keep_blank_values=True, max_num_fields=40)
        if not pairs or any(not (k.startswith(("reco_", "c_", "da_", "utm_", "polycard_"))
                                 or k in {"id_origin", "tracking_id", "position", "search_layout", "type"})
                            for k, _ in pairs):
            raise ValueError("ambiguous_fragment")
        value = urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))
    clean = strip_tracking(value)
    try:
        _, kind = original_identity(clean)
    except ValueError:
        parsed = urlsplit(clean)
        if parsed.hostname not in HOSTS or parsed.query or re.search(r"%(?![0-9a-fA-F]{2})", clean) or not re.fullmatch(r"(?:/[^/]+)?/up/MLBU\d{1,20}/?", parsed.path):
            raise
        kind = "user_product"
    return clean, kind


def card_url(value):
    """Preserve strict conversion rules; ambiguous links yield reference-only hints."""
    try:
        return native_url(value)
    except ValueError as exc:
        if str(exc) != "ambiguous_fragment":
            raise
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("referencia_invalida")
    base = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    clean, kind = native_url(base)
    return clean, kind + "_hint"


def image_url(value):
    if not isinstance(value, str):
        return None
    try:
        p = urlsplit(value)
        if p.scheme == "https" and p.hostname and (p.hostname == "mlstatic.com" or p.hostname.endswith(".mlstatic.com")) and p.netloc == p.hostname and not p.query and not p.fragment:
            return value[:1000]
    except ValueError:
        pass
    return None



def _valores_texto_cartao(texto):
    """Valores R$ do texto do cartao com contexto, sem parcela/frete/cupom.

    Retorna [(Decimal, pix_bool)]. Parcela (Nx de R$), frete e valor de
    desconto/cupom nao sao preco do produto e ficam fora."""
    valores = []
    if not isinstance(texto, str):
        return valores
    for m in re.finditer(r"R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{1,2})?|[0-9]+(?:,[0-9]{1,2})?)", texto):
        antes = texto[max(0, m.start() - 28):m.start()].lower()
        depois = texto[m.end():m.end() + 28].lower()
        if re.search(r"\d+\s*x\s*(de\s*)?$", antes):
            continue  # parcela
        if "frete" in antes or re.match(r"\s*(de\s+)?frete", depois):
            continue
        if re.search(r"(cupom|desconto|off)\D{0,14}$", antes) or depois.lstrip().startswith("off"):
            continue
        bruto = m.group(1)
        if "," in bruto:
            inteiro, cents = bruto.rsplit(",", 1)
            cents = (cents + "0")[:2]
        else:
            inteiro, cents = bruto, "00"
        valor = price({"fraction": inteiro, "cents": cents})
        if valor is not None:
            valores.append((valor, "pix" in depois[:18] or "pix" in antes[-14:]))
    # aria-label por extenso: "1.299 reais e 90 centavos".
    for m in re.finditer(
            r"([0-9]{1,3}(?:\.[0-9]{3})*|[0-9]+)\s+reais"
            r"(?:\s+e\s+([0-9]{1,2})\s+centavos)?", texto, re.I):
        valor = price({"fraction": m.group(1),
                       "cents": (m.group(2) or "").rjust(2, "0")
                       if m.group(2) else ""})
        if valor is not None and all(valor != v for v, _ in valores):
            depois = texto[m.end():m.end() + 18].lower()
            valores.append((valor, "pix" in depois))
    return valores


def amostra_sem_preco(rows, limite=3):
    """Amostra p/ log de cartao com link mas preco nao lido: titulo
    curto + trechos com R$/reais do cartao. Sem dado pessoal: so o
    texto publico do cartao de produto."""
    amostras = []
    for row in rows or []:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        atual, _antigo, _rec = precos_cartao(row)
        if atual is not None:
            continue
        titulo = " ".join(str(row.get("title") or "").split())[:60]
        textos = [row.get("card_text") or ""] + [
            a for a in (row.get("price_aria") or [])
            if isinstance(a, str)]
        trechos = []
        for texto in textos:
            for m in re.finditer(r".{0,25}(?:R\$|reais).{0,25}", texto):
                trechos.append(" ".join(m.group(0).split()))
                if len(trechos) >= 3:
                    break
        amostras.append(f"{titulo!r} precos_no_cartao={trechos or 'nenhum'}")
        if len(amostras) >= limite:
            break
    return amostras


def precos_cartao(row):
    """(atual, anterior, recuperado) do cartao, sem inventar preco.

    Estruturado (andes-money) primeiro; depois price_values do JS
    (classificados: anterior/pix/parcela/desconto); por fim texto do
    cartao, onde de/por so vale com par coerente (maior = anterior,
    menor = atual, desconto % do texto conferindo quando presente, ou
    preco Pix explicito). Sem par coerente, anterior fica None e o
    desconto nao e afirmado."""
    current, old = price(row.get("current")), price(row.get("previous"))
    recuperado = False
    valores = []
    for item in row.get("price_values") or []:
        if not isinstance(item, dict) or item.get("installment") or item.get("desconto"):
            continue
        valor = price(item)
        if valor is not None:
            valores.append((valor, bool(item.get("previous")), bool(item.get("pix"))))
    if current is None and valores:
        atuais = [(v, pix) for v, ant, pix in valores if not ant]
        if atuais:
            pix = [v for v, eh_pix in atuais if eh_pix]
            # Pix explicito e o preco pagavel; sem Pix, o maior valor
            # nao-parcela do bloco de preco e o preco principal.
            current = min(pix) if pix else max(v for v, _ in atuais)
            recuperado = True
    if old is None and valores and current is not None:
        anteriores = [v for v, ant, _ in valores if ant and v > current]
        if anteriores:
            old = min(anteriores)
            recuperado = True
    if current is None or old is None:
        aria = row.get("price_aria") or []
        texto = " ".join([row.get("card_text") or ""]
                         + [a for a in aria if isinstance(a, str)])
        do_texto = _valores_texto_cartao(texto)
        distintos = sorted({v for v, _ in do_texto}, reverse=True)
        pix_texto = [v for v, eh_pix in do_texto if eh_pix]
        if current is None and pix_texto:
            current = min(pix_texto)
            recuperado = True
        if current is None and len(distintos) >= 2:
            maior, menor = distintos[0], distintos[1]
            pct = re.search(r"(\d{1,2})\s*%\s*(?:off|de desconto)", texto, re.I)
            coerente = (pct is None or abs(
                (1 - float(menor) / float(maior)) * 100 - int(pct.group(1))) <= 3)
            if coerente and menor < maior:
                current, old = menor, maior
                recuperado = True
        elif current is None and len(distintos) == 1:
            current = distintos[0]
            recuperado = True
        if old is None and current is not None:
            maiores = [v for v in distintos if v > current]
            # Anterior pelo texto so com Pix atual explicito ou % OFF
            # coerente: dois valores soltos podem ser variacoes.
            pct = re.search(r"(\d{1,2})\s*%\s*(?:off|de desconto)", texto, re.I)
            for candidato in sorted(maiores):
                if pix_texto or (pct and abs(
                        (1 - float(current) / float(candidato)) * 100
                        - int(pct.group(1))) <= 3):
                    old = candidato
                    recuperado = True
                    break
    if old is not None and (current is None or old <= current):
        old = None
    return current, old, recuperado


def parse_pix(row, current) -> bool:
    """True so com evidencia explicita de que o preco atual e no Pix.

    Vale: price_values marcado pix com valor == preco atual, ou texto
    do cartao com "R$ <atual> no Pix" / "no Pix" colado nesse valor.
    Pix solto no texto (meio de pagamento aceito) nao marca nada.
    """
    if current is None:
        return False
    if isinstance(row, dict):
        for item in row.get("price_values") or []:
            if isinstance(item, dict) and item.get("pix") \
                    and not item.get("previous") \
                    and price(item) == current:
                return True
        texto = " ".join([row.get("card_text") or ""] + [
            a for a in (row.get("price_aria") or [])
            if isinstance(a, str)])
    else:
        texto = str(row or "")
    return any(valor == current and eh_pix
               for valor, eh_pix in _valores_texto_cartao(texto))


def parse_pix_texto(texto, current) -> bool:
    """Pix explicito na pagina do produto para o preco verificado."""
    return parse_pix(texto, current)


_PROIBIDO_TITULO = re.compile(
    r"\b(arma de fogo|muni[cç][aã]o|pistola calibre|rev[oó]lver calibre|"
    r"fuzil|espingarda|coca[ií]na|metanfetamina)\b", re.I)
_PROIBIDO_POLICY = ("proibid", "bloquead", "banned", "prohibited",
                    "ilegal", "illegal")


def _proibido_de_verdade(resultado_policy, title):
    """True so para proibido explicito: marcador na policy ou item
    proibido no titulo. Policy de curadoria (categoria fora da lista
    antiga) nao barra cartao de aba/hub."""
    if resultado_policy:
        texto = _sem_acento(str(resultado_policy))
        if any(marcador in texto for marcador in _PROIBIDO_POLICY):
            return True
    return bool(_PROIBIDO_TITULO.search(title or ""))


def cards_from_rows(rows, settings, *, limit=20, fonte_curada=False):
    counts = Counter()
    found = {}
    for row in rows:
        counts["cards_lidos"] += 1
        try:
            if not isinstance(row, dict):
                raise ValueError()
            title = row.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError()
            title = redact(" ".join(title.split())[:240], settings.secrets())
            url, kind = card_url(row["url"])
            if kind.endswith("_hint"):
                counts["referencia_sem_variante_confirmada"] += 1
            if any(secret and secret in url for secret in settings.secrets()):
                raise ValueError()
            category, _ = classify({"title": title}, "main")
            resultado_policy = policy("shopee", category, title)
            if fonte_curada:
                # Aba/hub ja e curadoria do ML. A policy antiga e de
                # curadoria Shopee e cortava 109/163 cartoes das abas
                # (funil hub 28 -> 4): aqui so barra proibido de
                # verdade, nao categoria fora da curadoria antiga.
                if _proibido_de_verdade(resultado_policy, title):
                    counts["proibido_barrado_aba"] += 1
                    continue
                if resultado_policy:
                    counts["policy_curadoria_ignorada_aba"] += 1
            elif resultado_policy:
                counts["fora_curadoria"] += 1
                continue
            fora = (category in OUT if isinstance(OUT, (set, list, tuple))
                    else category == OUT)
            if fora:
                if not fonte_curada:
                    counts["fora_curadoria"] += 1
                    continue
                # Aba/hub ja e curadoria do ML: categoria fora do
                # catalogo antigo nao descarta; diversidade/score
                # decidem depois, revalidacao confirma o preco.
                category = "Outros"
                counts["fora_curadoria_aceita_aba"] += 1
            current, old, recuperado = precos_cartao(row)
            import kw_entrega as _entrega
            _info_entrega = _entrega.parse_entrega(row.get("card_text") or "")
            if recuperado:
                counts["preco_recuperado_cartao"] += 1
            if current is None:
                counts["preco_sem_elemento_inequivoco"] += 1
            else:
                counts["com_preco_comprovado"] += 1
            # A card does not prove product condition, seller, stock or historical price.
            card = Card(title, url, kind, current, old, image_url(row.get("image")), category,
                        rating=parse_rating(row.get("rating_text"), row.get("card_text")),
                        sold=parse_sold(row.get("sold_text"), row.get("card_text")),
                        installment=parse_installment(row.get("card_text")),
                        coupon=parse_coupon(row.get("coupon_text"), row.get("card_text")),
                        affiliate_coupon=parse_affiliate_coupon(
                            row.get("coupon_text"), row.get("badge_text"), row.get("card_text"))[0],
                        affiliate_coupon_text=parse_affiliate_coupon(
                            row.get("coupon_text"), row.get("badge_text"), row.get("card_text"))[1],
                        extra_earnings_pct=parse_extra_earnings(
                            row.get("badge_text"), row.get("card_text")),
                        official_store=parse_official_store(
                            row.get("badge_text"), row.get("card_text")),
                        pix=parse_pix(row, current),
                        entrega_texto=_info_entrega["texto"],
                        entrega_ate=(_info_entrega["ate"].isoformat()
                                     if _info_entrega["ate"] else None),
                        chega_antes_natal=_info_entrega["antes_natal"],
                        entrega_full=bool(re.search(
                            r"(?i)\bFULL\b",
                            (row.get("badge_text") or "") + " " +
                            (row.get("card_text") or ""))))
            if url in found and found[url] != card:
                # Mesmo produto repetido no scroll com preco/leitura
                # diferente nao some: fica a leitura mais completa
                # (preco comprovado, menor preco, nota/vendidos).
                counts["conflitos"] += 1
                anterior = found[url]
                def _qualidade(c):
                    return (c.price is not None, c.previous is not None,
                            c.rating is not None, c.sold is not None,
                            -float(c.price) if c.price else 0)
                if _qualidade(card) > _qualidade(anterior):
                    found[url] = card
            else:
                found[url] = card
        except (ValueError, KeyError, TypeError, ArithmeticError):
            counts["cartao_invalido"] += 1
    candidates = list(found.values())
    counts["candidatos"] = len(candidates)
    priority = {"prioritaria": 3, "alta": 2, "otimo_preco": 1, "baixa": 0}
    candidates.sort(key=lambda c: (c.price is not None,
                                   priority.get(PRIORITY.get(c.category, "baixa"), 0),
                                   (c.previous-c.price)/c.previous if c.previous and c.price else 0),
                    reverse=True)
    return candidates[:limit], counts


def preview_card(card):
    lines = ["PRÉVIA — não publicar sem revalidação", card.title]
    if card.price is not None:
        lines.append("Preço exibido no cartão: " + money(float(card.price)))
    else:
        lines.append("Preço não identificado com segurança.")
    if card.previous is not None:
        lines.append("Preço anterior exibido: " + money(float(card.previous)))
    hint = card.kind.endswith("_hint")
    lines.extend(("Mercado Livre",
                  ("Referência, não confirma anúncio/variante: " if hint else "") + card.url,
                  "Link de afiliado oficial ainda não confirmado."))
    return {"titulo":card.title,"url_original":None if hint else card.url,"url_referencia":card.url if hint else None,"tipo":card.kind,"categoria":card.category,
            "preco_exibido":str(card.price) if card.price is not None else None,
            "preco_anterior_exibido":str(card.previous) if card.previous is not None else None,
            "imagem":card.image,"nota":card.rating,"vendidos":card.sold,
            "parcelamento":card.installment,
            "estado":"referencia_sem_variante_confirmada" if hint else "cartao_nao_revalidado","texto_previa":"\n".join(lines)}


def candidates_in(values):
    links = set()
    for value in values:
        if not isinstance(value, str):
            continue
        for match in LINK_RE.findall(value[:100_000]):
            url = match.rstrip(".,;!)]")
            try:
                p = urlsplit(url)
            except ValueError:
                continue
            if p.fragment or len(url) > 1200:
                continue
            if SHORT_RE.fullmatch(url):
                links.add(url)
            elif p.netloc in {"www.mercadolivre.com.br","mercadolivre.com.br"} and p.path.startswith("/social/") and p.query:
                links.add(url)
    return links


def select_new_link(before, after, account, tool):
    """Prefere o link curto meli.la. Se o completo tambem estiver visivel,
    confere a etiqueta nele e mesmo assim entrega o curto."""
    new = candidates_in(after) - candidates_in(before)
    if not new or len(new) > 2:
        return None
    short = {url for url in new if SHORT_RE.fullmatch(url)}
    full = new - short
    if len(short) > 1 or len(full) > 1:
        return None
    etiqueta_ok = False
    if full:
        try:
            affiliate_check(next(iter(full)), account, tool)
            etiqueta_ok = True
        except ValueError:
            return None
    if short:
        return {"link_candidato": next(iter(short)),
                "etiqueta_conferida": etiqueta_ok,
                "estado": "curto_conferido" if etiqueta_ok else "curto_nao_conferido"}
    return {"link_candidato": next(iter(full)), "etiqueta_conferida": True,
            "estado": "social_sintaticamente_compativel"}


def navegador_brave():
    """Brave ja instalado do operador, se existir; senao None (usa Edge)."""
    forcado = os.environ.get("KW_NAVEGADOR")
    candidatos = [Path(forcado)] if forcado else []
    for base in (os.environ.get("ProgramFiles"),
                 os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            candidatos.append(Path(base) / "BraveSoftware" / "Brave-Browser"
                              / "Application" / "brave.exe")
    for candidato in candidatos:
        if candidato.is_file():
            return candidato
    return None


def profile_path(perfil: str = ""):
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    nome = "native-ml-brave" if navegador_brave() else "native-ml-edge"
    if perfil:
        nome = f"{nome}-{perfil}"
    return base / "KW-PROMOS" / nome


# A pagina normal do ML carrega elementos de captcha ocultos (recaptcha
# invisivel, modal de login fechado). So e verificacao de verdade quando o
# desafio esta VISIVEL na tela; elemento escondido nao pode travar a busca.
CHALLENGE_JS = r'''() => {
  const visivel = (e) => {
    if (!e) return false;
    const r = e.getBoundingClientRect();
    const estilo = getComputedStyle(e);
    return r.width > 40 && r.height > 24 && estilo.display !== 'none'
      && estilo.visibility !== 'hidden' && Number(estilo.opacity || 1) > 0;
  };
  const captcha = [...document.querySelectorAll(
    'iframe[src*="captcha"], iframe[src*="recaptcha"], input[name*="captcha"], #captcha, .g-recaptcha'
  )].some(visivel);
  const senha = [...document.querySelectorAll('input[type="password"]')].some(visivel);
  const texto = (document.body?.innerText || '').slice(0, 4000);
  const frase = /verifica[cç][aã]o de seguran[cç]a|confirme que voc[eê] n[aã]o [eé] um rob[oô]|complete o captcha|digite o c[oó]digo de seguran[cç]a/i.test(texto);
  return {captcha_visivel: captcha, senha_visivel: senha, frase_verificacao: frase};
}'''


def challenge_info(page):
    """Estado visivel de verificacao/login na pagina (sem contornar nada)."""
    try:
        info = page.evaluate(CHALLENGE_JS)
    except Exception:
        return {"captcha_visivel": False, "senha_visivel": False,
                "frase_verificacao": False, "leitura_falhou": True}
    if not isinstance(info, dict):
        return {"captcha_visivel": False, "senha_visivel": False,
                "frase_verificacao": False, "leitura_falhou": True}
    return info


def guard(page, response=None, *, allow_login=False):
    if response is not None and response.status in {401,403,429}:
        raise StopPilot(f"acesso_http_{response.status}")
    parsed = urlsplit(page.url)
    if parsed.scheme != "https" or parsed.hostname not in PAGE_HOSTS:
        raise StopPilot("redirecionamento_ou_login_externo")
    path = parsed.path.lower()
    if "captcha" in path or "challenge" in path:
        raise StopPilot("verificacao_de_seguranca_rota")
    info = challenge_info(page)
    if info.get("captcha_visivel") or info.get("frase_verificacao"):
        raise StopPilot("verificacao_de_seguranca_visivel")
    if not allow_login and (("login" in path or "autenticacao" in path)
                            or info.get("senha_visivel")):
        raise StopPilot("login_manual_necessario")


def visit(page, url):
    response = page.goto(url, wait_until="domcontentloaded", timeout=25_000)
    guard(page, response)


def scan(page, settings, *, pages=3, round_index=0, incluir_ofertas=True,
         scrolls=2):
    queries = [q.strip() for q in settings.search_queries if isinstance(q,str) and q.strip()][:100]
    if queries:
        offset = round_index % len(queries)
        queries = queries[offset:] + queries[:offset]
    buscas = ["https://"+SEARCH_HOST+"/"+quote(q.replace(" ","-"), safe="-")
              for q in queries]
    # Pagina de ofertas e a base diversa; buscas complementam. Quem chama
    # pode varrer so ofertas (scrolls maior, carrega mais cartoes dela) e
    # depois so buscas, sem repetir a pagina de ofertas.
    urls = ([OFFERS] + buscas[:pages-1]) if incluir_ofertas else buscas[:pages]
    raw = []
    pages_ok = 0
    for url in urls:
        raw.extend(_varrer_url(page, url, scrolls if url == OFFERS else 2))
        pages_ok += 1
    return raw, pages_ok


def prefer_short_link(page, before, full_result, settings):
    """Troca o resultado para a visao de link curto do gerador oficial."""
    for label in ("Link curto", "Link encurtado", "Encurtar link"):
        radio = page.get_by_role("radio", name=label, exact=True)
        if radio.count() != 1 or not radio.is_visible():
            continue
        guard(page)
        radio.check(timeout=5000)
        for _ in range(8):
            page.wait_for_timeout(500)
            guard(page)
            new = candidates_in(page.evaluate(LINK_JS)) - candidates_in(before)
            short = {url for url in new if SHORT_RE.fullmatch(url)}
            if len(short) > 1:
                raise StopPilot("resultado_curto_ambiguo")
            if short:
                return {"link_candidato": next(iter(short)),
                        "etiqueta_conferida": True, "estado": "curto_conferido"}
        return full_result
    return full_result


def revalidate_card(page, card):
    """Re-open the product page and confirm the announced price still holds.

    Returns a dict: ok, price/previous as Decimal when confirmed, reason.
    Fail-closed: an unreadable or higher price is not ok. A lower verified
    price replaces the announced one (never announce more than the page).
    """
    if card.price is None:
        return {"ok": False, "reason": "sem_preco_no_cartao", "price": None, "previous": None}
    visit(page, card.url)
    page.wait_for_timeout(1800)
    guard(page)
    data = page.evaluate(PRODUCT_PRICE_JS)
    try:
        texto_pagina = page.evaluate(
            "() => (document.body?.innerText || '').slice(0, 8000)")
    except Exception:
        texto_pagina = ""
    cupom_pagina = parse_coupon(texto_pagina)
    if not isinstance(data, dict):
        return {"ok": False, "reason": "preco_nao_confirmado", "price": None, "previous": None}
    verified = price(data.get("current"))
    verified_previous = price(data.get("previous"))
    if verified is None:
        detalhe = data.get("current_count")
        reason = f"preco_nao_confirmado_{detalhe}_precos" if detalhe else "preco_nao_confirmado"
        return {"ok": False, "reason": reason, "price": None, "previous": None}
    if verified > card.price * Decimal("1.02"):
        return {"ok": False, "reason": "preco_subiu", "price": verified,
                "previous": verified_previous}
    previous = verified_previous
    if previous is None and card.previous is not None and card.previous > verified:
        previous = card.previous
    if previous is not None and previous <= verified:
        previous = None
    import kw_entrega as _entrega
    _info_entrega = _entrega.parse_entrega(texto_pagina)
    return {"ok": True, "reason": "preco_confirmado", "price": verified,
            "previous": previous, "coupon": cupom_pagina,
            "image": data.get("image"),
            "images": [u for u in (image_url(x) for x in
                                   (data.get("images") or [])) if u],
            "rating": parse_rating(texto_pagina),
            "sold": parse_sold(texto_pagina),
            "pix": parse_pix_texto(texto_pagina, verified),
            "entrega_texto": _info_entrega["texto"],
            "entrega_ate": (_info_entrega["ate"].isoformat()
                            if _info_entrega["ate"] else None),
            "chega_antes_natal": _info_entrega["antes_natal"],
            "entrega_full": bool(re.search(r"(?i)\bFULL\b", texto_pagina))}


def generate_candidate(page, card, settings):
    if card.kind.endswith("_hint"):
        raise StopPilot("referencia_nao_conversivel")
    account_check(settings.ml_matt_word, settings.ml_matt_tool)
    visit(page, GENERATOR)
    page.wait_for_timeout(2000)
    guard(page)
    fields = page.locator("textarea:visible")
    if fields.count() != 1:
        for label in ("Gerador de links","Gerador de link","Gerador de produtos recomendados"):
            menu = page.get_by_text(label, exact=True)
            if menu.count() == 1 and menu.is_visible():
                menu.click(timeout=5000)
                page.wait_for_timeout(1200)
                guard(page)
                break
        fields = page.locator("textarea:visible")
    if fields.count() != 1:
        raise StopPilot("campo_gerador_nao_inequivoco")
    fields.fill(card.url)
    # The operator's selected tag in the official panel is not silently replaced.
    before = page.evaluate(LINK_JS)
    button = page.get_by_role("button", name=re.compile(r"^Gerar(?: link(?:s)?)?$", re.I))
    if button.count() != 1 or not button.is_visible():
        raise StopPilot("botao_gerador_nao_inequivoco")
    button.click(timeout=8000)
    for _ in range(15):
        page.wait_for_timeout(1000)
        guard(page)
        after = page.evaluate(LINK_JS)
        links = candidates_in(after) - candidates_in(before)
        if links:
            result = select_new_link(before, after, settings.ml_matt_word, settings.ml_matt_tool)
            if not result:
                raise StopPilot("resultado_ambiguo_ou_etiqueta_divergente")
            if not SHORT_RE.fullmatch(result["link_candidato"]):
                result = prefer_short_link(page, before, result, settings)
            # Do not automatically follow/click our own affiliate link.
            # The generator's output alone does not demonstrate destination/commission.
            return {"url_original":card.url, **result, "atribuicao_confirmada":False, "publicacao":False}
    raise StopPilot("gerador_sem_resultado_novo")


def generate_catalog_reference(page, card, settings):
    """Test the official generator for a family URL, never an offer or price."""
    if card.kind != "catalog_hint":
        raise StopPilot("referencia_catalogo_necessaria")
    _, kind = original_identity(card.url)
    if kind != "catalog" or urlsplit(card.url).query:
        raise StopPilot("referencia_catalogo_invalida")
    # Strip all commercial fields before invoking the generator. This cannot
    # make the input an offer-level identity or establish commission.
    reference = replace(card, kind="catalog", price=None, previous=None, image=None)
    result = generate_candidate(page, reference, settings)
    result.pop("url_original", None)
    result.update(url_referencia=card.url, escopo="somente_catalogo",
                  oferta_confirmada=False, preco_vinculado=False,
                  atribuicao_confirmada=False, publicacao=False)
    return result


@contextmanager
def profile_lock(perfil: str = ""):
    """Serialize KW's own use, without deleting another process's profile."""
    from main import InstanceLock
    lock = InstanceLock(profile_path(perfil).with_suffix(".lock"))
    if not lock.acquire():
        raise StopPilot("perfil_kw_em_uso")
    try:
        yield
    finally:
        lock.release()


def opcoes_janela(visivel: bool = False) -> dict:
    """Automacao normal fora da tela (nao rouba foco do jogo);
    login/captcha visivel e centrado, porque o operador interage.

    Headless puro nao: no sistema do Wallaci a janela invisivel
    fazia o gerador de links nao aparecer; fora da tela funcionou.
    """
    # Anti-restauracao: sem isso o Brave reabre as abas/janelas da
    # rodada anterior e acumula janela a cada busca/link.
    comuns = ["--window-size=1280,900", "--no-first-run",
              "--disable-session-crashed-bubble",
              "--hide-crash-restore-bubble",
              "--disable-restore-session-state", "--noerrdialogs"]
    if visivel:
        return {"args": ["--window-position=100,100", *comuns],
                "viewport": None}
    return {"args": ["--window-position=-32000,-32000", *comuns],
            "viewport": {"width": 1280, "height": 900}}


def fechar_contexto(ctx) -> None:
    """Fecha TODAS as abas e o navegador ao terminar busca/link.

    So ctx.close() deixava janela do Brave acumulando no PC do
    Wallaci; fechar pagina por pagina antes encerra o processo.
    """
    for pagina in list(getattr(ctx, "pages", []) or []):
        try:
            pagina.close()
        except Exception:
            pass
    try:
        ctx.close()
    except Exception:
        pass
    _encerrar_navegador_do_perfil()


def _encerrar_navegador_do_perfil() -> None:
    """Windows: mata o que sobrar do Brave/Edge do perfil dedicado.

    O Brave mantem processo em segundo plano mesmo apos fechar as
    abas; sem isso sobram janelas invisiveis acumuladas. So mira a
    linha de comando com a pasta do perfil do bot, nunca o navegador
    pessoal. Chamado com profile_lock segurado, sem outra rodada ativa.
    """
    import subprocess
    import sys
    if sys.platform != "win32":
        return
    marca = profile_path().name
    comando = (
        "Get-CimInstance Win32_Process -Filter \"Name='brave.exe' OR "
        "Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*"
        + marca + "*' } | ForEach-Object { Stop-Process -Id "
        "$_.ProcessId -Force -ErrorAction SilentlyContinue }")
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", comando],
            timeout=20, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def _sem_restaurar_abas() -> None:
    """Perfil dedicado nunca reabre abas da rodada anterior."""
    prefs = profile_path() / "Default" / "Preferences"
    try:
        dados = json.loads(prefs.read_text(encoding="utf-8"))
    except Exception:
        return
    sessao = dados.setdefault("session", {})
    sessao["restore_on_startup"] = 4  # abrir pagina inicial, nao sessao
    sessao.pop("startup_urls", None)
    dados.setdefault("profile", {})["exit_type"] = "Normal"
    try:
        prefs.write_text(json.dumps(dados), encoding="utf-8")
    except Exception:
        pass


def pagina_unica(ctx):
    """A aba unica da rodada: reaproveita a existente, sem abrir outra."""
    paginas = list(getattr(ctx, "pages", []) or [])
    return paginas[0] if paginas else ctx.new_page()


def launch_context(playwright, visivel: bool = False, perfil: str = ""):
    _sem_restaurar_abas()
    brave = navegador_brave()
    opcoes = ({"executable_path": str(brave)} if brave
              else {"channel": "msedge"})
    try:
        ctx = playwright.chromium.launch_persistent_context(
            str(profile_path(perfil)), headless=False,
            chromium_sandbox=True, **opcoes_janela(visivel), **opcoes)
        # Fecha abas restauradas extras e fica com UMA aba limpa.
        # Fechar todas mata a janela e o new_page seguinte falha.
        paginas = list(ctx.pages)
        for pagina in paginas[1:]:
            try:
                pagina.close()
            except Exception:
                pass
        if paginas:
            try:
                paginas[0].goto("about:blank")
            except Exception:
                pass
        return ctx
    except Exception as exc:
        if type(exc).__name__ == "TargetClosedError":
            msg = str(exc).lower()
            if "existente do navegador" in msg or "existing browser session" in msg:
                raise StopPilot("perfil_navegador_em_uso_feche_a_janela_e_processos") from None
        raise


def run(settings, *, authorized=False, convert_one=False, login=False, limit=20, pages=3):
    if not login and not authorized:
        raise StopPilot("confirme_autorizacao_para_automacao_com_--authorized")
    if not 1 <= limit <= 50 or not 1 <= pages <= 5:
        raise StopPilot("limites_invalidos")
    if convert_one:
        account_check(settings.ml_matt_word, settings.ml_matt_tool)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise StopPilot("playwright_nao_instalado") from None
    # Persistent profile belongs only to this pilot. No stealth flags, no copying
    # personal browser cookies, no password handling or session exports.
    with profile_lock(), sync_playwright() as p:
        ctx = launch_context(p, visivel=login)
        try:
            page = pagina_unica(ctx)
            if login:
                page.goto(PANEL, wait_until="domcontentloaded", timeout=25_000)
                # Pelo painel nao ha terminal: input() dava EOF e a
                # janela fechava na hora (23/12). Espera o operador
                # fechar a janela (ou teto de 10 min) sem stdin.
                import time as _time
                limite = _time.time() + 600
                while _time.time() < limite:
                    try:
                        if page.is_closed() or not ctx.pages:
                            break
                        # Janela fechada pelo operador: a pagina para
                        # de responder (is_closed nem sempre vira).
                        page.evaluate("1")
                    except Exception:
                        break
                    _time.sleep(1)
                return {"estado":"login_encerrado_pelo_operador","publicacao":False}
            raw, pages_ok = scan(page, settings, pages=pages)
            cards, counts = cards_from_rows(raw, settings, limit=limit)
            result = {"estado":"piloto_nativo","paginas":pages_ok,"contagens":dict(counts),
                      "at":datetime.now(timezone.utc).isoformat(),"publicacao":False,
                      "historico_persistido":False,"previas":[preview_card(card) for card in cards],
                      "conversao":{"estado":"nao_solicitada"}}
            if convert_one:
                candidate = next((card for card in cards if card.price is not None and not card.kind.endswith("_hint")), None)
                catalog = next((card for card in cards if card.kind == "catalog_hint"), None)
                try:
                    if candidate:
                        result["conversao"] = generate_candidate(page, candidate, settings)
                    elif catalog:
                        result["conversao"] = generate_catalog_reference(page, catalog, settings)
                    else:
                        result["conversao"] = {"estado":"sem_cartao_com_link_inequivoco_ou_catalogo"}
                except StopPilot as exc:
                    result["conversao"] = {"estado":str(exc),"publicacao":False}
                except Exception as exc:
                    result["conversao"] = {"estado":"erro_"+type(exc).__name__,"publicacao":False}
            return result
        finally:
            fechar_contexto(ctx)


def cli(settings, args):
    try:
        result = run(settings, authorized=args.authorized, convert_one=args.convert_one,
                     login=args.login, limit=args.limit, pages=args.pages)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except StopPilot as exc:
        print(json.dumps({"estado":str(exc),"publicacao":False},ensure_ascii=False))
        return 2
    except Exception as exc:
        print(json.dumps({"estado":"erro_"+type(exc).__name__,"publicacao":False},ensure_ascii=False))
        return 2


# ---------------------------------------------------------------------------
# Teste de cupom no carrinho (decisao do operador, 2026-12-21): testar SO o
# cupom que vai pro post, uma vez, na sessao Edge dedicada. Abre o produto,
# adiciona ao carrinho, aplica o codigo, le o desconto, REMOVE o item e nao
# compra. Verificacao/login/erro = nao_testavel, sem retry e sem contornar.
#
# ATENCAO Codex/operador: os seletores/textos abaixo sao ASSUMIDOS do fluxo
# padrao do ML (botao "Adicionar ao carrinho", pagina /gz/cart, campo de
# cupom, botao "Aplicar", "Excluir" no item). Validar num dry-run
# supervisionado no PC antes de confiar: se a pagina mudou, o resultado e
# nao_testavel (nunca anuncia preco final sem prova).
CARRINHO_URL = "https://www.mercadolivre.com.br/gz/cart"

# JS com marcadores KW:* para os testes com fake identificarem o passo.
_ADICIONAR_CARRINHO_JS = r'''/*KW:adicionar*/ () => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const visivel = e => !!(e.offsetParent !== null ||
    e.getClientRects().length);
  // So botao VISIVEL e habilitado: a pagina do ML tem duplicatas
  // escondidas (barra fixa/mobile) e clicar numa delas nao adiciona
  // nada -- era a maior causa de "botao nao encontrado"/item que nao
  // entrava (194 testes mortos em 22/12 sem digitar o cupom).
  const candidatos = [...document.querySelectorAll(
      'button, a, [role=button]')]
    .filter(e => visivel(e) && !e.disabled &&
      e.getAttribute('aria-disabled') !== 'true' &&
      /adicionar ao carrinho/i.test(
        norm(e.innerText || e.getAttribute('aria-label') || e.title)));
  if (!candidatos.length)
    return {ok: false, motivo: 'botao_adicionar_nao_encontrado',
            candidatos: 0};
  // Texto exato primeiro (evita "Adicionar ao carrinho e comprar" e
  // afins); entre iguais, o primeiro visivel na pagina.
  const alvo = candidatos.find(e =>
    /^adicionar ao carrinho$/i.test(norm(e.innerText))) || candidatos[0];
  alvo.scrollIntoView({block: 'center'});
  alvo.click();
  return {ok: true, candidatos: candidatos.length};
}'''

_ROLAR_PAGINA_JS = r'''/*KW:rolar*/ () => {
  // Rola em passos para disparar o carregamento preguiçoso do ML
  // (botao de compra/variacoes podem so existir depois da rolagem)
  // e volta ao topo, onde fica a caixa de compra.
  const altura = Math.max(document.body?.scrollHeight || 0,
                          window.innerHeight * 3);
  for (let y = 0; y < altura; y += window.innerHeight)
    window.scrollTo(0, y);
  window.scrollTo(0, 0);
  return {ok: true};
}'''

_APLICAR_CUPOM_JS = r'''/*KW:aplicar*/ (codigo) => {
  const visivel = e => e.offsetParent !== null || e.getClientRects().length;
  const acharCampo = () => [...document.querySelectorAll('input')].find(e =>
    visivel(e) && /cupom|coupon|c[oó]digo( de desconto| promocional)?|desconto/i.test(
      [e.placeholder, e.name, e.id, e.getAttribute('aria-label'),
       e.closest('label')?.innerText,
       e.parentElement?.innerText?.slice(0, 80)].join(' ')));
  let campo = acharCampo();
  if (!campo) {
    // Campo pode estar atras de um expansor ("Inserir cupom",
    // "Tenho um cupom", "Adicionar codigo"): abre e procura de novo.
    const expansor = [...document.querySelectorAll('button, a, [role=button]')]
      .find(e => visivel(e) && /cupom|coupon|c[oó]digo promocional/i.test(e.innerText || ''));
    if (expansor) { expansor.click(); campo = acharCampo(); }
  }
  if (!campo) return {ok: false, motivo: 'campo_cupom_nao_encontrado'};
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype, 'value').set;
  setter.call(campo, codigo);
  campo.dispatchEvent(new Event('input', {bubbles: true}));
  campo.dispatchEvent(new Event('change', {bubbles: true}));
  const botoes = [...document.querySelectorAll('button, a')];
  const aplicar = botoes.find(e => /^\s*(aplicar|usar|confirmar|ok)\s*$/i.test(e.innerText || ''));
  if (!aplicar) return {ok: false, motivo: 'botao_aplicar_nao_encontrado'};
  aplicar.click();
  return {ok: true};
}'''

_LER_CARRINHO_JS = r'''/*KW:ler*/ () => ({
  texto: (document.body?.innerText || '').slice(0, 8000),
  url: location.href,
})'''

_CUPOM_RECUSADO_RE = re.compile(
    r"cupom[^.]{0,60}(inv[aá]lid|esgotad|n[aã]o (?:eé |foi )?(?:aplic[aá]vel|aceito|v[aá]lid)|expirad|n[aã]o encontrado)"
    r"|(inv[aá]lid|esgotad)[^.]{0,40}cupom", re.IGNORECASE)


def _reais_do_texto(trecho):
    m = re.search(r"R\$\s*([\d.]+,\d{2})", trecho or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def interpretar_carrinho(texto, codigo):
    """Texto da pagina do carrinho -> resultado do teste.

    pegou: linha de desconto do cupom com valor (ex.: "Cupom MELITD -R$ 20,00"
    ou "Desconto do cupom R$ 20,00"). nao_pegou: recusa explicita.
    nao_testavel: nada conclusivo na pagina (layout mudou etc.)."""
    texto = texto or ""
    if _CUPOM_RECUSADO_RE.search(texto):
        return {"estado": "nao_pegou", "desconto": None, "preco_final": None,
                "motivo": "cupom_recusado_no_carrinho"}
    linhas = texto.splitlines()
    for i, linha in enumerate(linhas):
        # Linha do desconto DO CUPOM (outro desconto qualquer nao prova);
        # o valor pode vir na linha seguinte ("Cupom X" / "-R$ 20,00").
        if re.search(r"cupom", linha, re.IGNORECASE):
            valor = _reais_do_texto(linha)
            if not valor and i + 1 < len(linhas):
                valor = _reais_do_texto(linhas[i + 1])
            if valor and valor > 0:
                return {"estado": "pegou", "desconto": valor,
                        "preco_final": None, "motivo": "desconto_lido_no_carrinho"}
    if codigo and codigo.upper() in texto.upper() and re.search(
            r"aplicad|desconto", texto, re.IGNORECASE):
        return {"estado": "nao_testavel", "desconto": None,
                "preco_final": None, "motivo": "cupom_na_pagina_sem_valor_legivel"}
    return {"estado": "nao_testavel", "desconto": None, "preco_final": None,
            "motivo": "sem_evidencia_no_carrinho"}



# --- Variacao obrigatoria (voltagem/tamanho/cor/...): sem escolher, o ML
# nao deixa adicionar ao carrinho e o teste de cupom morre antes do campo
# de cupom. Le os grupos/opcoes da pagina, o Python escolhe (Bivolt >
# 127V > 220V; grade de calcado 41 > 40 > 42 > mais perto do meio;
# demais grupos: primeira disponivel) e clica DENTRO do grupo marcado.
# Grade de tenis no ML aparece como botoes/li/picker, dropdown que abre
# modal ou <select>; os tres formatos sao lidos. Clique que nao registra
# tenta outra opcao; sem opcao clicavel = nao_testavel com diagnostico.
_VARIACAO_OPCOES_JS = r"""/*KW:variacao_opcoes*/ () => {
  const visivel = e => !!(e.offsetParent !== null || e.getClientRects().length);
  const norm = t => (t || '').replace(/\s+/g, ' ').trim();
  const ROTULOS = ['voltagem', 'numeracao', 'numeração', 'tamanho',
    'talle', 'medida', 'cor', 'modelo', 'capacidade', 'memoria',
    'armazenamento', 'sabor', 'quantidade', 'versao'];
  const NUMERICO = /^(3[3-9]|4[0-7])([.,]5)?$/;
  const indisponivel = (e, texto, classe) => {
    let riscado = false;
    try { riscado = /line-through/.test(
      getComputedStyle(e).textDecorationLine || ''); } catch (_) {}
    return !!(e.disabled || e.getAttribute('aria-disabled') === 'true' ||
      /disabled|unavailable|esgotad|sem-estoque|out-of-stock/i.test(classe) ||
      /sem estoque|esgotad/i.test(texto) || riscado);
  };
  const selecionadaDe = (e, classe) => e.checked === true ||
    e.getAttribute('aria-checked') === 'true' ||
    e.getAttribute('aria-selected') === 'true' ||
    e.getAttribute('aria-pressed') === 'true' ||
    /(^|\s)(selected|active|checked|is-selected)(\s|$)/i.test(classe) ||
    /--selected|__selected/i.test(classe) ||
    /selected/i.test(String(e.closest('li')?.className || ''));
  const prioridade = e => {
    const tag = e.tagName.toLowerCase();
    if (tag === 'button' || tag === 'a' || tag === 'label') return 0;
    if (e.getAttribute('role')) return 1;
    if (tag === 'li') return 2;
    return 3;
  };
  const opcoesDe = raiz => {
    const porTexto = new Map();
    [...raiz.querySelectorAll(
        'button, a, label, li, [role=radio], [role=option], ' +
        '[role=button], input[type=radio], [class*="picker"], ' +
        'span, div')]
      .filter(visivel)
      // span/div so folha (sem filhos-elemento): tamanho P/M/G em
      // grade de spans nao era lido e so sobrava o Guia (22/12).
      .filter(e => !/^(SPAN|DIV)$/.test(e.tagName) ||
        e.children.length === 0)
      .forEach(e => {
        const texto = norm(e.innerText || e.value ||
          e.getAttribute('aria-label'));
        if (!texto || texto.length > 40 ||
            /adicionar ao carrinho|comprar agora|adicionar|comprar/i
              .test(texto)) return;
        const classe = String(e.className || '');
        const opcao = {texto,
          selecionada: selecionadaDe(e, classe),
          disponivel: !indisponivel(e, texto, classe),
          _prio: prioridade(e)};
        const atual = porTexto.get(texto.toLowerCase());
        if (!atual || opcao._prio < atual._prio)
          porTexto.set(texto.toLowerCase(), opcao);
      });
    return [...porTexto.values()].map(({_prio, ...o}) => o);
  };
  const rotuloDe = (raiz, opcoes) => {
    const cab = raiz.querySelector(
      '[class*="label"], [class*="title"], h2, h3, h4, legend, p');
    const textoCab = norm(cab?.innerText).toLowerCase();
    const inicio = norm(raiz.innerText).toLowerCase().slice(0, 80);
    const achado = ROTULOS.find(r => textoCab.includes(r) ||
      inicio.includes(r));
    if (achado) return achado === 'numeração' ? 'numeracao' : achado;
    if (opcoes.filter(o => NUMERICO.test(o.texto)).length >= 3)
      return 'tamanho';
    if (opcoes.some(o => /^(bivolt|127\s?v|110\s?v|220\s?v)$/i.test(o.texto)))
      return 'voltagem';
    return textoCab.split(':')[0].slice(0, 30) || 'variacao';
  };
  let raizes = [...document.querySelectorAll(
    '.ui-pdp-variations, .ui-pdp-variation, ' +
    '[class*="ui-pdp-variation"], [data-testid*="variation"], ' +
    '[class*="variation-selector"], [class*="size-picker"]')]
    .filter(visivel);
  raizes = raizes.filter(r => opcoesDe(r).length &&
    !raizes.some(outra => outra !== r && r.contains(outra) &&
      opcoesDe(outra).length));
  const grupos = [];
  raizes.forEach((r, i) => {
    const opcoes = opcoesDe(r);
    if (!opcoes.length) return;
    r.setAttribute('data-kw-variacao-grupo', String(i));
    grupos.push({rotulo: rotuloDe(r, opcoes), grupo_id: i,
      selecionada: (opcoes.find(o => o.selecionada) || {}).texto || null,
      opcoes});
  });
  // <select> de tamanho/variacao (dropdown nativo).
  [...document.querySelectorAll('select')].filter(visivel).forEach(sel => {
    const opcoes = [...sel.options]
      .map(o => ({texto: norm(o.textContent),
        disponivel: !o.disabled,
        selecionada: o.selected && !!norm(o.textContent) &&
          !/selecione|selecionar|escolha/i.test(o.textContent)}))
      .filter(o => o.texto && !/selecione|selecionar|escolha/i
        .test(o.texto));
    if (opcoes.length < 2) return;
    const rotulo = opcoes.filter(o => NUMERICO.test(o.texto)).length >= 3
      ? 'tamanho' : 'variacao';
    if (grupos.some(g => g.rotulo === rotulo)) return;
    sel.setAttribute('data-kw-variacao-select', rotulo);
    grupos.push({rotulo, grupo_id: null, tipo: 'select',
      selecionada: (opcoes.find(o => o.selecionada) || {}).texto || null,
      opcoes});
  });
  if (!grupos.some(g => g.rotulo === 'tamanho' ||
        g.rotulo === 'numeracao')) {
    // Grade solta fora de container conhecido: cluster de numeros.
    const grade = opcoesDe(document.body)
      .filter(o => NUMERICO.test(o.texto));
    if (new Set(grade.map(o => o.texto)).size >= 3) {
      grupos.push({rotulo: 'tamanho', grupo_id: null,
        selecionada: (grade.find(o => o.selecionada) || {}).texto || null,
        opcoes: grade});
    } else {
      // Botao que abre a grade (modal/dropdown fechado).
      const abrir = [...document.querySelectorAll(
          'button, a, [role=button]')].filter(visivel).find(e =>
        /selecione.*(tamanho|numeracao|numeração|talle)|(tamanho|numeracao|numeração|talle).*selecione/i
          .test(norm(e.innerText || e.getAttribute('aria-label'))));
      if (abrir) grupos.push({rotulo: 'tamanho', grupo_id: null,
        selecionada: null, opcoes: [], abrir: true});
    }
  }
  if (!grupos.length) {
    const soltas = opcoesDe(document.body).filter(o =>
      /^(bivolt|127\s?v|110\s?v|220\s?v)$/i.test(o.texto));
    if (soltas.length) grupos.push({rotulo: 'voltagem', grupo_id: null,
      selecionada: (soltas.find(o => o.selecionada) || {}).texto || null,
      opcoes: soltas});
  }
  return {grupos};
}"""

_VARIACAO_ABRIR_JS = r"""/*KW:variacao_abrir*/ () => {
  const visivel = e => !!(e.offsetParent !== null || e.getClientRects().length);
  const norm = t => (t || '').replace(/\s+/g, ' ').trim();
  const alvo = [...document.querySelectorAll('button, a, [role=button]')]
    .filter(visivel).find(e =>
      /selecione.*(tamanho|numeracao|numeração|talle)|(tamanho|numeracao|numeração|talle).*selecione/i
        .test(norm(e.innerText || e.getAttribute('aria-label'))));
  if (!alvo) return {ok: false, motivo: 'botao_tamanho_nao_encontrado'};
  alvo.scrollIntoView({block: 'center'});
  alvo.click();
  return {ok: true};
}"""

_VARIACAO_CLICAR_JS = r"""/*KW:variacao_clicar*/ ({rotulo, texto, grupo_id, tipo}) => {
  const visivel = e => !!(e.offsetParent !== null || e.getClientRects().length);
  const norm = t => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
  if (tipo === 'select') {
    const sel = document.querySelector(
      'select[data-kw-variacao-select="' + rotulo + '"]') ||
      [...document.querySelectorAll('select')].filter(visivel)[0];
    if (!sel) return {ok: false, motivo: 'select_variacao_nao_encontrado'};
    const opcao = [...sel.options].find(o =>
      norm(o.textContent) === norm(texto) && !o.disabled);
    if (!opcao) return {ok: false, motivo: 'opcao_variacao_nao_encontrada'};
    sel.value = opcao.value;
    sel.dispatchEvent(new Event('input', {bubbles: true}));
    sel.dispatchEvent(new Event('change', {bubbles: true}));
    return {ok: true, rotulo, texto};
  }
  const raiz = (grupo_id !== null && grupo_id !== undefined &&
    document.querySelector(
      '[data-kw-variacao-grupo="' + grupo_id + '"]')) || document;
  const prioridade = e => {
    const tag = e.tagName.toLowerCase();
    if (tag === 'button' || tag === 'a' || tag === 'label') return 0;
    if (e.getAttribute('role')) return 1;
    if (tag === 'li') return 2;
    return 3;
  };
  const candidatos = [...raiz.querySelectorAll(
      'button, a, label, li, [role=radio], [role=option], ' +
      '[role=button], input[type=radio], [class*="picker"], span, div')]
    .filter(visivel)
    .filter(e => norm(e.innerText || e.value ||
        e.getAttribute('aria-label')) === norm(texto) &&
      !e.disabled && e.getAttribute('aria-disabled') !== 'true' &&
      !/disabled|unavailable|esgotad/i.test(String(e.className || '')))
    .sort((a, b) => prioridade(a) - prioridade(b));
  let alvo = candidatos[0];
  if (!alvo) return {ok: false, motivo: 'opcao_variacao_nao_encontrada'};
  alvo = alvo.closest('button, a, label, li, [role=radio], ' +
    '[role=option], [role=button]') || alvo;
  alvo.scrollIntoView({block: 'center'});
  alvo.click();
  return {ok: true, rotulo, texto};
}"""


def _numero_tamanho(texto):
    m = re.fullmatch(r"(3[3-9]|4[0-7])(?:[.,](5))?",
                     str(texto).strip())
    if not m:
        return None
    return int(m.group(1)) + (0.5 if m.group(2) else 0.0)


def _preferencia_variacao(opcoes, rotulo=""):
    """Opcao escolhida: Bivolt > 127V/110V > 220V; grade numerica de
    calcado 41 > 40 > 42 > mais perto do meio (41); resto: primeira
    disponivel. Opcao esgotada/desabilitada nunca e escolhida."""
    # "Guia de tamanhos"/"Tabela de medidas" sao links de ajuda que
    # a leitura mistura nas opcoes; clicar neles nao escolhe nada e
    # o teste morria em variacao_nao_escolhida (kit shorts 22/12).
    _NAO_OPCAO = ("guia de tamanhos", "guia de tamanho",
                  "tabela de medidas", "tabela de tamanho",
                  "ver guia", "como medir", "escolha", "selecione")
    disponiveis = [o for o in opcoes if o.get("disponivel", True)
                   and not any(t in str(o.get("texto", "")).lower()
                               for t in _NAO_OPCAO)]
    if not disponiveis:
        return None
    numericas = [(o, _numero_tamanho(o.get("texto", "")))
                 for o in disponiveis]
    numericas = [(o, n) for o, n in numericas if n is not None]
    if len(numericas) >= 2 or (numericas and
                               rotulo in ("tamanho", "numeracao")):
        for preferido in (41.0, 40.0, 42.0):
            for opcao, numero in numericas:
                if numero == preferido:
                    return opcao
        return min(numericas,
                   key=lambda par: (abs(par[1] - 41.0), par[1]))[0]
    def peso(item):
        indice, opcao = item
        texto = re.sub(r"\s+", "", str(opcao.get("texto", "")).lower())
        if "bivolt" in texto:
            return (0, indice)
        if texto in ("127v", "110v"):
            return (1, indice)
        if texto == "220v":
            return (2, indice)
        return (3, indice)
    return min(enumerate(disponiveis), key=peso)[1]


def _diagnostico_variacao(grupo):
    opcoes = grupo.get("opcoes") or []
    lidas = [str(o.get("texto")) for o in opcoes]
    desabilitadas = [str(o.get("texto")) for o in opcoes
                     if not o.get("disponivel", True)]
    return (f"grupo '{grupo.get('rotulo') or 'variacao'}': "
            f"opcoes lidas {lidas or 'nenhuma'}, "
            f"desabilitadas {desabilitadas or 'nenhuma'}, "
            f"selecionada {grupo.get('selecionada') or 'nenhuma'}.")


def escolher_variacoes(page, *, log=None, espera_ms=700):
    """Escolhe variacao obrigatoria pendente, grupo a grupo.

    Retorna {ok, escolhidas: [{rotulo, texto}], motivo}. Grupo ja
    selecionado nao e mexido; dropdown fechado e aberto uma vez;
    clique que nao registra tenta outra opcao do grupo (max. 3);
    grupo sem opcao disponivel/clicavel falha com
    variacao_nao_escolhida + diagnostico no log."""
    escolhidas = []
    tentativas = {}  # rotulo -> textos ja clicados sem registrar
    aberturas = 0
    for _ in range(10):  # re-le apos cada clique: opcoes/preco mudam
        dados = page.evaluate(_VARIACAO_OPCOES_JS)
        grupos = dados.get("grupos") if isinstance(dados, dict) else None
        pendentes = [g for g in (grupos or [])
                     if isinstance(g, dict) and not g.get("selecionada")]
        if not pendentes:
            return {"ok": True, "escolhidas": escolhidas, "motivo": ""}
        grupo = pendentes[0]
        rotulo = str(grupo.get("rotulo") or "variacao")
        if grupo.get("abrir") and not grupo.get("opcoes"):
            if aberturas >= 1:
                if log:
                    log("Variacao nao escolhida: grade de tamanho nao "
                        "abriu. " + _diagnostico_variacao(grupo))
                return {"ok": False, "escolhidas": escolhidas,
                        "motivo": "variacao_nao_escolhida"}
            aberturas += 1
            passo = page.evaluate(_VARIACAO_ABRIR_JS)
            if not isinstance(passo, dict) or not passo.get("ok"):
                if log:
                    log("Variacao nao escolhida: nao consegui abrir a "
                        "grade. " + _diagnostico_variacao(grupo))
                return {"ok": False, "escolhidas": escolhidas,
                        "motivo": "variacao_nao_escolhida"}
            page.wait_for_timeout(espera_ms)
            guard(page)
            continue
        ja_tentadas = tentativas.setdefault(rotulo, [])
        restantes = [o for o in (grupo.get("opcoes") or [])
                     if str(o.get("texto")) not in ja_tentadas]
        opcao = _preferencia_variacao(restantes, rotulo)
        if opcao is None or len(ja_tentadas) >= 3:
            if log:
                log("Variacao nao escolhida: nenhuma opcao clicavel "
                    "registrou. " + _diagnostico_variacao(grupo) +
                    (f" Tentadas: {ja_tentadas}." if ja_tentadas else ""))
            # sem_opcoes_reais: so leu link de ajuda (Guia) ou nada;
            # o seletor de verdade pode abrir ao clicar Adicionar.
            reais = [o for o in restantes
                     if not any(t in str(o.get("texto", "")).lower()
                                for t in ("guia de tamanho",
                                          "tabela de medidas",
                                          "ver guia", "como medir"))]
            return {"ok": False, "escolhidas": escolhidas,
                    "motivo": "variacao_nao_escolhida",
                    "sem_opcoes_reais": not reais}
        passo = page.evaluate(_VARIACAO_CLICAR_JS,
                              {"rotulo": rotulo, "texto": opcao["texto"],
                               "grupo_id": grupo.get("grupo_id"),
                               "tipo": grupo.get("tipo")})
        if not isinstance(passo, dict) or not passo.get("ok"):
            ja_tentadas.append(str(opcao["texto"]))
            if log:
                log(f"Variacao: opcao '{opcao['texto']}' do grupo "
                    f"'{rotulo}' nao foi encontrada para clicar; "
                    "tentando outra.")
            continue
        ja_tentadas.append(str(opcao["texto"]))
        escolhidas.append({"rotulo": rotulo, "texto": opcao["texto"]})
        if log:
            log(f"Variacao escolhida para testar o cupom: "
                f"{rotulo} = {opcao['texto']}.")
        page.wait_for_timeout(espera_ms)
        guard(page)
        # Confere se registrou: se o grupo segue pendente, a proxima
        # volta tenta outra opcao (ja_tentadas) em vez de repetir.
        dados = page.evaluate(_VARIACAO_OPCOES_JS)
        grupos = dados.get("grupos") if isinstance(dados, dict) else None
        segue = [g for g in (grupos or []) if isinstance(g, dict)
                 and str(g.get("rotulo") or "") == rotulo
                 and not g.get("selecionada")]
        if segue and escolhidas and escolhidas[-1]["texto"] == opcao["texto"]:
            escolhidas.pop()
            if log:
                log(f"Variacao: clique em '{opcao['texto']}' nao "
                    f"registrou no grupo '{rotulo}'; tentando outra "
                    "opcao.")
    return {"ok": False, "escolhidas": escolhidas,
            "motivo": "variacao_nao_escolhida"}


def _preco_pagina(page):
    try:
        dados = page.evaluate(PRODUCT_PRICE_JS)
    except Exception:
        return None
    if not isinstance(dados, dict):
        return None
    valor = price(dados.get("current"))
    return float(valor) if valor is not None else None

# --- Carrinho limpo (2026-12-21): item acumulado de teste anterior
# contaminava o desconto lido (cupom testado em todos os produtos, nao
# so no item do teste). Regra: so testa com carrinho vazio; item que o
# proprio teste colocou e registrado localmente e removido; item
# desconhecido pre-existente BLOQUEIA o teste (nunca apaga compra do
# operador). Versao 2 invalida cache de teste sem essa garantia.
VERSAO_TESTE_CARRINHO = 2

_ITENS_CARRINHO_JS = r'''/*KW:itens*/ () => {
  const norm = t => (t || '').replace(/\s+/g, ' ').trim();
  const botoes = [...document.querySelectorAll('button, a')]
    .filter(e => /^\s*(excluir|remover)\s*$/i.test(e.innerText || ''));
  const itens = botoes.map(botao => {
    let caixa = botao;
    for (let i = 0; i < 8 && caixa.parentElement; i++) {
      caixa = caixa.parentElement;
      if (caixa.querySelector('a[href*="MLB"], a[href*="/p/"]')) break;
    }
    const link = caixa.querySelector('a[href*="MLB"], a[href*="/p/"], a');
    const titulo = norm(link?.innerText) ||
      norm(caixa.querySelector('h2, h3, [class*="title"]')?.innerText) ||
      norm(caixa.innerText).slice(0, 80);
    const campoQtd = caixa.querySelector('input[type=number], select');
    const qtdTexto = norm(caixa.innerText).match(/quantidade:?\s*(\d+)/i);
    const precos = [...norm(caixa.innerText).matchAll(/R\$\s*([\d.]+,\d{2})/g)]
      .map(m => parseFloat(m[1].replace(/\./g, '').replace(',', '.')));
    return {titulo, qtd: parseInt(campoQtd?.value || qtdTexto?.[1] || '1', 10) || 1,
            preco: precos.length ? Math.min(...precos) : null};
  }).filter(i => i.titulo);
  return {itens, vazio: itens.length === 0};
}'''

_REMOVER_ITEM_JS = r'''/*KW:remover*/ (titulo) => {
  const norm = t => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const botoes = [...document.querySelectorAll('button, a')]
    .filter(e => /^\s*(excluir|remover)\s*$/i.test(e.innerText || ''));
  let alvo = botoes[0];
  if (titulo) {
    alvo = botoes.find(botao => {
      let caixa = botao;
      for (let i = 0; i < 8 && caixa.parentElement; i++) {
        caixa = caixa.parentElement;
        if (norm(caixa.innerText).includes(norm(titulo).slice(0, 40)))
          return true;
      }
      return false;
    });
  }
  if (!alvo) return {ok: false, motivo: 'botao_remover_nao_encontrado'};
  alvo.click();
  return {ok: true};
}'''


def _registro_carrinho_path(registro_path=None):
    if registro_path:
        return Path(registro_path)
    return Path(__file__).with_name("kw_carrinho_teste.json")


def _ler_registro_carrinho(registro_path=None):
    try:
        dados = json.loads(
            _registro_carrinho_path(registro_path).read_text(encoding="utf-8"))
        itens = dados.get("itens") if isinstance(dados, dict) else None
        return [i for i in (itens or []) if isinstance(i, dict)]
    except Exception:
        return []


def _salvar_registro_carrinho(itens, registro_path=None):
    try:
        _registro_carrinho_path(registro_path).write_text(
            json.dumps({"itens": itens}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _titulo_casa(a, b):
    na = re.sub(r"\W+", " ", (a or "").lower()).strip()
    nb = re.sub(r"\W+", " ", (b or "").lower()).strip()
    if not na or not nb:
        return False
    return na[:40] in nb or nb[:40] in na


def _itens_carrinho(page):
    dados = page.evaluate(_ITENS_CARRINHO_JS)
    if not isinstance(dados, dict):
        return []
    return [i for i in (dados.get("itens") or []) if isinstance(i, dict)]


def _remover_item_confirmando(page, titulo, espera_ms):
    """Remove UM item pelo titulo e confirma na pagina. True se sumiu."""
    for _ in range(2):
        passo = page.evaluate(_REMOVER_ITEM_JS, titulo)
        if not isinstance(passo, dict) or not passo.get("ok"):
            return False
        page.wait_for_timeout(min(espera_ms, 1200))
        # Modal de confirmacao ("Excluir este produto?") pode pedir 2o clique.
        if any(_titulo_casa(i.get("titulo"), titulo)
               for i in _itens_carrinho(page)):
            continue
        return True
    return not any(_titulo_casa(i.get("titulo"), titulo)
                   for i in _itens_carrinho(page))


def _adicionar_ao_carrinho(page, *, log=None, espera_ms=1800,
                           tentativas=4):
    """Clica em "Adicionar ao carrinho" com insistencia curta.

    Uma tentativa so morria em pagina ainda carregando, botao fora da
    tela (carregamento preguicoso) ou variacao que so aparece depois
    do primeiro clique. Entre tentativas: espera, rola a pagina e
    escolhe variacao pendente. Retorna (passo, escolhidas, variacao_ok);
    passo ok=False so depois de esgotar as tentativas."""
    escolhidas = []
    passo = {"ok": False, "motivo": "botao_adicionar_nao_encontrado"}
    for tentativa in range(1, tentativas + 1):
        passo = page.evaluate(_ADICIONAR_CARRINHO_JS)
        if isinstance(passo, dict) and passo.get("ok"):
            if tentativa > 1 and log:
                log(f"Botao de adicionar achado na tentativa "
                    f"{tentativa}/{tentativas}.")
            return passo, escolhidas, True
        if tentativa == tentativas:
            break
        page.wait_for_timeout(espera_ms)
        guard(page)
        try:
            page.evaluate(_ROLAR_PAGINA_JS)
        except Exception:
            pass
        page.wait_for_timeout(min(espera_ms, 900))
        guard(page)
        variacao = escolher_variacoes(page, log=log)
        escolhidas += variacao["escolhidas"]
        if not variacao["ok"]:
            return passo, escolhidas, False
    return passo, escolhidas, True


def testar_cupom_carrinho(page, url_produto, codigo, *, espera_ms=1800,
                          log=None, registro_path=None):
    """Testa UM cupom neste produto, com o carrinho LIMPO. Nunca compra.

    Antes: abre o carrinho; remove so itens registrados como de teste
    anterior; item desconhecido pre-existente bloqueia
    (nao_testavel/carrinho_com_itens_previos) sem apagar nada do
    operador. Adiciona o item, confere que e o unico no carrinho,
    aplica o cupom uma vez, le o desconto e REMOVE o item confirmando
    na pagina (finally). Falha de remocao fica registrada para a
    proxima limpeza e logada."""
    resultado = {"estado": "nao_testavel", "desconto": None,
                 "preco_final": None, "motivo": "nao_executado",
                 "variacoes": [], "preco_variacao": None,
                 "versao_teste": VERSAO_TESTE_CARRINHO,
                 "itens_previos": 0, "limpeza": "nao_precisou"}
    adicionou = False
    titulo_teste = None
    try:
        # 1. Carrinho limpo antes de qualquer coisa.
        visit(page, CARRINHO_URL)
        page.wait_for_timeout(espera_ms)
        guard(page)
        itens = _itens_carrinho(page)
        resultado["itens_previos"] = len(itens)
        if itens:
            registrados = _ler_registro_carrinho(registro_path)
            restantes = []
            for item in itens:
                do_teste = any(_titulo_casa(item.get("titulo"),
                                            r.get("titulo"))
                               for r in registrados)
                if do_teste and _remover_item_confirmando(
                        page, item.get("titulo"), espera_ms):
                    if log:
                        log(f"Carrinho: removi item de teste anterior "
                            f"'{str(item.get('titulo'))[:60]}'.")
                    registrados = [r for r in registrados
                                   if not _titulo_casa(item.get("titulo"),
                                                       r.get("titulo"))]
                else:
                    restantes.append(item)
            _salvar_registro_carrinho(registrados, registro_path)
            if restantes:
                resultado["motivo"] = "carrinho_com_itens_previos"
                if log:
                    nomes = "; ".join(str(i.get("titulo"))[:50]
                                      for i in restantes[:3])
                    log(f"Cupom {codigo} nao testado: carrinho ja tinha "
                        f"{len(restantes)} item(ns) que nao sao do teste "
                        f"({nomes}). Nao apaguei nada seu; esvazie o "
                        "carrinho uma vez para o teste valer so no "
                        "produto do post.")
                return resultado
        # 2. Produto + variacao obrigatoria.
        visit(page, url_produto)
        page.wait_for_timeout(espera_ms)
        guard(page)
        preco_antes = _preco_pagina(page)
        variacao = escolher_variacoes(page, log=log)
        resultado["variacoes"] = variacao["escolhidas"]
        if not variacao["ok"] and not variacao.get("sem_opcoes_reais"):
            resultado["motivo"] = variacao["motivo"]
            return resultado
        if not variacao["ok"]:
            # Nao desiste ainda: clicar em Adicionar costuma abrir o
            # seletor de tamanho (modal/grade) que a leitura inicial
            # nao enxerga; _adicionar_ao_carrinho re-escolhe variacao
            # entre tentativas (kit shorts 22/12: so lia o Guia).
            if log:
                log("Variacao nao escolhida de primeira; clicando em "
                    "Adicionar para abrir o seletor e tentar de novo.")
        if variacao["escolhidas"]:
            preco_depois = _preco_pagina(page)
            resultado["preco_variacao"] = preco_depois
            if log and preco_depois and preco_antes and \
                    abs(preco_depois - preco_antes) > 0.01:
                log(f"Preco da variacao escolhida: R$ {preco_depois:.2f} "
                    f"(pagina mostrava R$ {preco_antes:.2f} antes); "
                    "teste do cupom usa o preco da variacao.")
        passo, escolhidas, variacao_ok = _adicionar_ao_carrinho(
            page, log=log, espera_ms=espera_ms)
        resultado["variacoes"] += escolhidas
        if escolhidas and resultado["preco_variacao"] is None:
            resultado["preco_variacao"] = _preco_pagina(page)
        if not isinstance(passo, dict) or not passo.get("ok"):
            resultado["motivo"] = (
                "variacao_nao_escolhida" if not variacao_ok
                else (passo or {}).get(
                    "motivo", "botao_adicionar_nao_encontrado"))
            return resultado
        adicionou = True
        page.wait_for_timeout(espera_ms)
        guard(page)
        # 3. Confere: so o item do teste no carrinho; registra o titulo
        # real para remover este item (e so este) no fim.
        visit(page, CARRINHO_URL)
        page.wait_for_timeout(espera_ms)
        guard(page)
        itens = _itens_carrinho(page)
        if not itens:
            # Clique registrou mas nada entrou (modal de variacao ou
            # clique perdido): carrinho conferido VAZIO, entao uma
            # segunda ida ao produto nao duplica quantidade.
            if log:
                log(f"Cupom {codigo}: item nao entrou no carrinho na "
                    "primeira ida; tentando de novo no produto.")
            visit(page, url_produto)
            page.wait_for_timeout(espera_ms)
            guard(page)
            variacao = escolher_variacoes(page, log=log)
            resultado["variacoes"] += variacao["escolhidas"]
            if variacao["ok"]:
                passo, escolhidas, variacao_ok = _adicionar_ao_carrinho(
                    page, log=log, espera_ms=espera_ms)
                resultado["variacoes"] += escolhidas
                if isinstance(passo, dict) and passo.get("ok"):
                    page.wait_for_timeout(espera_ms)
                    guard(page)
                    visit(page, CARRINHO_URL)
                    page.wait_for_timeout(espera_ms)
                    guard(page)
                    itens = _itens_carrinho(page)
        if len(itens) == 1 and (itens[0].get("qtd") or 1) != 1:
            resultado["motivo"] = "quantidade_inesperada_no_carrinho"
            titulo_teste = itens[0].get("titulo")
            if log:
                log(f"Cupom {codigo} nao testado: item entrou com "
                    f"quantidade {itens[0].get('qtd')}; desconto de "
                    "mais de uma unidade nao prova o preco do post.")
            return resultado
        if len(itens) != 1:
            resultado["motivo"] = ("item_nao_entrou_no_carrinho"
                                   if not itens else
                                   "carrinho_com_itens_previos")
            if log:
                log(f"Cupom {codigo} nao testado: esperava 1 item no "
                    f"carrinho, achei {len(itens)}; desconto de carrinho "
                    "misturado nao prova nada.")
            if itens:
                titulo_teste = itens[-1].get("titulo")
            return resultado
        titulo_teste = itens[0].get("titulo")
        preco_item = itens[0].get("preco") or resultado["preco_variacao"] \
            or preco_antes
        _salvar_registro_carrinho(
            [{"titulo": titulo_teste, "url": url_produto, "codigo": codigo}],
            registro_path)
        # 4. Aplica uma vez e le o desconto deste item.
        passo = page.evaluate(_APLICAR_CUPOM_JS, codigo)
        if not isinstance(passo, dict) or not passo.get("ok"):
            resultado["motivo"] = (passo or {}).get(
                "motivo", "campo_cupom_nao_encontrado")
            return resultado
        page.wait_for_timeout(espera_ms + 700)
        guard(page)
        leitura = page.evaluate(_LER_CARRINHO_JS)
        texto = leitura.get("texto", "") if isinstance(leitura, dict) else ""
        lido = interpretar_carrinho(texto, codigo)
        if lido["estado"] == "pegou" and preco_item and \
                lido.get("desconto") and lido["desconto"] >= preco_item:
            lido = {"estado": "nao_testavel", "desconto": None,
                    "preco_final": None, "motivo": "desconto_incoerente"}
            if log:
                log(f"Desconto lido maior/igual ao preco do item "
                    f"(R$ {preco_item:.2f}): leitura incoerente, "
                    "nao anuncio preco final.")
        lido["variacoes"] = resultado["variacoes"]
        lido["preco_variacao"] = resultado["preco_variacao"]
        lido["versao_teste"] = VERSAO_TESTE_CARRINHO
        lido["itens_previos"] = resultado["itens_previos"]
        resultado = lido
        return resultado
    except StopPilot as exc:
        resultado["motivo"] = str(exc)  # verificacao/login/401/403/429
        return resultado
    except Exception as exc:  # timeout, pagina mudou, etc.: sem retry
        resultado["motivo"] = f"erro_{type(exc).__name__}"
        return resultado
    finally:
        if adicionou:
            # Remove o item do teste e CONFIRMA; se falhar, o registro
            # fica para a proxima limpeza e o erro vai pro log.
            try:
                if urlsplit(page.url).hostname in PAGE_HOSTS:
                    if "/gz/cart" not in page.url:
                        visit(page, CARRINHO_URL)
                        page.wait_for_timeout(espera_ms)
                    # Carrinho estava VAZIO antes do teste (conferido
                    # no passo 1): tudo que estiver nele agora e do
                    # teste e sai, mesmo se o titulo lido divergir.
                    # Sem isso o carrinho lota e o teste seguinte
                    # trava (Wallaci 22/12).
                    for _ in range(5):
                        sobrando = _itens_carrinho(page)
                        if not sobrando:
                            break
                        alvo = titulo_teste or sobrando[0].get("titulo")
                        if not alvo or not _remover_item_confirmando(
                                page, alvo, espera_ms):
                            # titulo nao casou: tenta o titulo real
                            real = sobrando[0].get("titulo")
                            if real == alvo or not real or \
                                    not _remover_item_confirmando(
                                        page, real, espera_ms):
                                break
                        titulo_teste = None
                    if not _itens_carrinho(page):
                        resultado["limpeza"] = "ok"
                        _salvar_registro_carrinho([], registro_path)
                        if log:
                            log("Carrinho: item do teste removido e "
                                "confirmado; carrinho vazio.")
                    else:
                        resultado["limpeza"] = "falhou"
                        if titulo_teste:
                            _salvar_registro_carrinho(
                                [{"titulo": titulo_teste,
                                  "url": url_produto, "codigo": codigo}],
                                registro_path)
                        if log:
                            log("ERRO: nao consegui remover o item do "
                                f"teste ('{str(titulo_teste)[:60]}') do "
                                "carrinho; ficou registrado e a proxima "
                                "limpeza remove. Confira o carrinho.")
            except Exception:
                resultado["limpeza"] = "falhou"
                if log:
                    log("ERRO: limpeza do item do teste falhou; confira "
                        "o carrinho antes do proximo teste.")
