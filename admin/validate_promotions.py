"""Verificação pontual da API oficial. Sem envios, sem salvar payloads."""
import argparse
import json
import re
import time
from collections import Counter

from .catalog import Catalog
from .discovery import environment, reserve, lab

FIELDS = "itemId productName shopId productCatIds priceMin priceMax"
SIGNAL = re.compile("voucher|coupon|campaign|promotion|flash|discount|collection|matchId|selected",re.I)


def schema_summary(data):
    schema = data.get("__schema") or {}
    query = (schema.get("queryType") or {}).get("fields") or []
    ops = {r["name"]:[a["name"] for a in r["args"]] for r in query
           if r["name"] in ("productOfferV2","shopeeOfferV2","shopOfferV2") or SIGNAL.search(r["name"])}
    fields = sorted({f["name"] for t in schema.get("types",[]) for f in t.get("fields") or []
                     if SIGNAL.search(f["name"])})
    return ops,fields


def run(c,shop):
    products, offers = set(),set()
    stats = Counter()

    def page(tag, arg, op="productOfferV2", fields=lab.PRODUCT, n=1, limit=20):
        q=f"{{{op}({arg},page:{n},limit:{limit}){{nodes{{{fields}}} pageInfo{{hasNextPage}}}}}}"
        data=c.call(tag,q).get(op) or {}
        rows=data.get("nodes") or []
        if len(rows)>limit:
            raise lab.Stop("tamanho")
        if op=="productOfferV2":
            products.update(k for r in rows if (k:=lab.identifier(r.get("itemId"))))
        if op=="shopeeOfferV2":
            for r in rows:
                offers.add(tuple(r.get(k) for k in ("offerName","categoryId","collectionId","periodStartTime","periodEndTime")))
                stats["colecao"]+=bool(lab.identifier(r.get("collectionId")))
                stats["periodo"]+=bool(r.get("periodStartTime") and r.get("periodEndTime"))
                stats["termo"]+=bool(re.search(r"01[./]01|11[./]11|12[./]12|flash|rel.mpago|super ?oferta|cupom",r.get("offerName") or "",re.I))
        print(tag,c.events.get(tag),c.codes.get(tag,[]),len(rows),flush=True)
        return rows, bool((data.get("pageInfo") or {}).get("hasNextPage"))

    schema=c.call("schema","{__schema{queryType{fields{name args{name}}} types{fields{name}}}}")
    print("schema",c.events.get("schema"),schema_summary(schema),flush=True)
    for tag,arg in [("category","productCatId:100578"),("keyword",'keyword:"JBL Tune"'),("shop","shopId:"+shop)]:
        for suffix,fields,size in [("",lab.PRODUCT,20),("_small",FIELDS,5)]:
            rows,more=page(tag+suffix,arg,fields=fields,limit=size)
            if rows:
                matches=sum((str(r.get("shopId"))==shop if tag=="shop" else
                             "100578" in map(str,r.get("productCatIds") or []) if tag=="category" else
                             all(w in (r.get("productName") or "").lower() for w in ("jbl","tune"))) for r in rows)
                print("aderencia",tag,matches,len(rows))
                if more and suffix=="":
                    page(tag+"_2",arg,n=2,fields=fields,limit=size)
                break
    _,more=page("recent","sortType:1","shopeeOfferV2",lab.OFFER)
    if more:
        page("recent_2","sortType:1","shopeeOfferV2",lab.OFFER,n=2)
    for term in ("11.11","12.12","01.01","relâmpago","superofertas","cupom","voucher"):
        page(term,"keyword:"+json.dumps(term,ensure_ascii=False),"shopeeOfferV2",lab.OFFER,limit=10)
    shops,_=page("official","shopType:[1]","shopOfferV2",lab.SHOP,limit=5)
    if shops and (sid:=lab.identifier(shops[0].get("shopId"))):
        rows,_=page("official_products","shopId:"+sid,limit=5)
        if c.events.get("official_products") == "ok":
            print("loja_confirmada",sum(str(r.get("shopId"))==sid for r in rows))
    print("produtos",len(products),"ofertas_afiliado",len(offers),dict(stats))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--real",action="store_true",required=True)
    parser.parse_args()
    catalog=Catalog()
    shops=catalog.directory("shops",1,1)["itens"]
    if not shops or not lab.identifier(shops[0]["id"]):
        raise SystemExit("Sem loja de referência")
    env=environment()
    env["SHOPEE_API_MAX_RETRIES"]="0"
    def transport(*args):
        reserve(catalog,"shopee",min(100,int(env.get("SHOPEE_API_HOURLY_BUDGET","100")),
                                     int(env.get("SHOPEE_API_RATE_LIMIT","8000"))),client.interval)
        client.next=time.monotonic()+client.interval
        return lab.post(*args)
    client=lab.Client(env,20,transport)
    try:
        run(client,shops[0]["id"])
    except lab.Stop as exc:
        if str(exc) in ("http_429","limite_remoto"):
            reserve(catalog,"shopee_pause",1)
        raise SystemExit("Interrupção controlada: "+str(exc)) from None
    finally:
        print("tentativas",client.count)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(type(exc).__name__) from None
