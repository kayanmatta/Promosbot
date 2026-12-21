"""Evidência documental privada. Não abre URLs nem interpreta documentos."""
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from shopee_evidence import unique_object
from utils import normalize


@dataclass(frozen=True)
class Evidence:
    shop_id: str
    seller: str
    brand: str
    title: str
    relationship: str
    checked: datetime
    expires: datetime
    digest: str
    condition: str = ""
    price_basis: str = ""
    model_id: str = ""
    model_name: str = ""


def load_registry(folder):
    """Registro mantido pelos administradores, fora de controle de versão."""
    index = folder / "registro.json"
    if folder.is_symlink() or index.is_symlink() or folder.resolve() != folder.absolute():
        raise ValueError("diretorio_procedencia")
    if not index.exists():
        return {}
    if not index.is_file() or index.stat().st_size > 2**20:
        raise ValueError("registro_procedencia")
    records = json.loads(index.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(records, dict):
        raise ValueError("registro_procedencia")
    result, hashes = {}, set()
    remaining = 64 << 20
    for key, data in records.items():
        if not isinstance(data, dict) or not all(isinstance(v, str) and v.strip() for v in data.values()):
            raise ValueError("dados_procedencia")
        try:
            proof = Evidence(**{**data, "checked": datetime.fromisoformat(data["checked"]),
                                "expires": datetime.fromisoformat(data["expires"])})
        except (KeyError, TypeError, ValueError):
            raise ValueError("dados_procedencia") from None
        if (proof.condition not in ("", "new", "used", "refurbished")
                or proof.price_basis not in ("", "sem_variantes", "variante_unica", "acessorio", "cupom", "pagamento")
                or (proof.price_basis == "variante_unica" and not (
                    re.fullmatch("[1-9][0-9]{0,18}", proof.model_id)
                    and re.fullmatch(r"[^|<>\x00-\x1f]{1,160}", proof.model_name)
                    and not re.search(r"(?i)://|@|token|secret|password|assinatura", proof.model_name)))
                or (proof.price_basis != "variante_unica" and (proof.model_id or proof.model_name))):
            raise ValueError("dados_opcao")
        if (not all(re.fullmatch("[1-9][0-9]{0,18}", v) for v in (key, proof.shop_id))
                or proof.relationship not in ("fabricante", "loja_oficial", "revendedor_autorizado", "revogado")
                or not re.fullmatch("[a-f0-9]{64}", proof.digest)
                or not proof.checked.tzinfo or not proof.expires.tzinfo or proof.checked >= proof.expires):
            raise ValueError("dados_procedencia")
        if proof.digest not in hashes:
            doc = folder / (proof.digest + ".bin")
            if doc.is_symlink() or not doc.is_file() or not 0 < doc.stat().st_size <= min(remaining, 8 << 20):
                raise ValueError("documento_procedencia")
            with doc.open("rb") as stream:
                raw = stream.read((8 << 20) + 1)
            if not 0 < len(raw) <= min(remaining, 8 << 20) or hashlib.sha256(raw).hexdigest() != proof.digest:
                raise ValueError("integridade_procedencia")
            remaining -= len(raw)
            hashes.add(proof.digest)
        result[key] = proof
    return result


def same(a, b):
    return " ".join(normalize(a).split()) == " ".join(normalize(b).split())


def supplement(row, item, registry, now):
    """Complemento atestado no registro privado, nunca uma alegação do formulário."""
    proof = (registry or {}).get(row["itemid"])
    if (not proof or proof.relationship == "revogado" or not proof.checked <= now < proof.expires
            or proof.shop_id != str(item.get("shopId")) or str(item.get("itemId")) != row["itemid"]
            or not same(proof.seller, row.get("shop_name", "")) or not same(proof.title, row["title"])):
        return row
    enriched = dict(row)
    if proof.condition:
        enriched["condition"] = proof.condition
    if proof.price_basis == "variante_unica":
        enriched.update(model_ids=proof.model_id, model_names=proof.model_name)
    enriched["_price_basis"] = proof.price_basis
    enriched["_document"] = proof.digest
    return enriched


def assess(row, item, proof, condition, brand, now, *, inconsistent=False):
    if inconsistent or condition in ("usado", "recondicionado", "possivel_usado", "conflito"):
        return "contraditoria", "inconsistencia_comercial"
    if proof and proof.relationship == "revogado":
        return "contraditoria", "vinculo_revogado"
    if not item:
        return "insuficiente", "sem_identidade_api"
    shop, key = str(item.get("shopId", "")), str(item.get("itemId", ""))
    seller = item.get("shopName") or ""
    if not shop.isdecimal() or not key.isdecimal() or not seller.strip():
        return "insuficiente", "vendedor_incompleto"
    url = urlsplit(item.get("productLink") or "")
    if (key != row["itemid"] or not same(seller, row.get("shop_name") or "")
            or not same(item.get("productName") or "", row["title"])
            or url.scheme != "https" or url.netloc.lower() not in ("shopee.com.br", "www.shopee.com.br")
            or not re.fullmatch(rf"/(?:product/{shop}/|[^/]+-i\.{shop}\.){key}/?", url.path)):
        return "contraditoria", "identidade_divergente"
    if not proof:
        return "insuficiente", "sem_documento_vinculo"
    if (proof.shop_id != shop or not same(proof.seller, seller) or not same(proof.title, row["title"])
            or brand and not same(proof.brand, brand)):
        return "contraditoria", "documento_divergente"
    if not proof.checked <= now < proof.expires:
        return "insuficiente", "documento_fora_validade"
    if condition != "novo_declarado":
        return "insuficiente", "condicao_incerta"
    return "verificavel", proof.relationship
