import hashlib
import json
import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from commercial import Availability
from config import Settings
from kw_pega import featured_ml, product_url, resolve, rss_posts, telegram_posts
from kw_v23 import Builder, ShopeeLinks, admin_status, collect_signals, gate, ml_item, snapshot
from main import run_cycle
from models import Product
from notifiers import SendResult
from storage import SeenStore

NOW = datetime.now(timezone.utc)
LISTING = 'https://produto.mercadolivre.com.br/MLB-123456789-fone'
SOCIAL = 'https://www.mercadolivre.com.br/social/kw?matt_word=kw&matt_tool=12345&ref=abcdefghijklmnop'
TITLE = 'Fone de ouvido sem fio Bluetooth Sony WH-1000XM5'
AMAZON = 'https://www.amazon.com.br/dp/B012345678'
SHOPEE = 'https://shopee.com.br/product/123456/987654321'


def preview(link=LISTING, channel='ofertaskw'):
    return (f'<div class="tgme_widget_message_wrap"><div data-post="{channel}/10">'
            f'<div class="tgme_widget_message_text js-message_text">R$ 1,00 <a href="{link}">VEJA</a></div>'
            f'<time datetime="{NOW.isoformat()}"></time></div>')


def item():
    return dict(id='MLB123456789', title=TITLE, permalink=LISTING, price=50, original_price=100,
                currency_id='BRL', condition='new', status='active', available_quantity=20, seller_id=1, variations=[],
                category_id='MLB123', attributes=[{'id':'BRAND','value_name':'Sony'},
                    {'id':'MODEL','value_name':'WH-1000XM5'},{'id':'CONNECTIVITY','value_name':'Bluetooth'}])


def product(source='amazon', link=AMAZON, key='B012345678'):
    return Product(source, key, TITLE, link, 50, 100, fetched_at=NOW,
                   rating=4.9, rating_count=100, category='electronics',
                   identity={'condition':'new','brand':'Sony','model':'WH-1000XM5','interface':'Bluetooth'},
                   availability=Availability('available', source, checked_at=NOW.isoformat(), confidence='verified'),
                   image_url='https://example.org/fone.jpg')


class Channel:
    name = 'test'
    kind = 'plain'
    def __init__(self):
        self.sent = []
    def send(self, text, image=None):
        self.sent.append(text)
        return SendResult(True, message_id='mock-1')


class V23Tests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(':memory:')
        self.addCleanup(self.store.close)
        self.cfg = Settings(v23_enabled=True, admission_mode='active', amazon_tag='kw-20',
                            require_affiliate=True, promo_admission='0,0,0,0',
                            v23_telegram_channels=['ofertaskw'], send_interval_seconds=0)

    def test_telegram_authorized_channel_only(self):
        rows = telegram_posts(preview()+preview(channel='untrusted'), 'ofertaskw')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].urls,(LISTING,))
        self.assertEqual(telegram_posts(preview(), 'untrusted'), [])

    def test_rss_only_links_and_dated(self):
        rss = f'<rss><channel><item><guid>id1</guid><pubDate>{NOW.isoformat()}</pubDate><link>{AMAZON}</link><description>R$1</description></item></channel></rss>'
        self.assertEqual(rss_posts(rss.encode())[0].urls,(AMAZON,))
        with self.assertRaises(ValueError):
            rss_posts(b'<!DOCTYPE r [<!ENTITY x "boom">]><rss/>')

    def test_social_uses_featured_only(self):
        page = '{"id":"card-featured","url":"'+LISTING+'"},{"id":"card-other","url":"https://produto.mercadolivre.com.br/MLB-999-fone"}'
        self.assertEqual(featured_ml(page), LISTING)
        self.assertIsNone(featured_ml('{"id":"card-other","url":"'+LISTING+'"}'))
        response = Mock(return_value=(200,'',page.encode()))
        self.assertEqual(resolve(SOCIAL,request=response),('mercadolivre','MLB123456789',LISTING))

    def test_redirect_unsafe_and_tracking(self):
        with self.assertRaises(ValueError):
            resolve('https://meli.la/example',request=lambda *_:(302,'https://127.0.0.1/private',b''))
        self.assertEqual(product_url(AMAZON+'?tag=other-20&linkCode=olp')[2],AMAZON)
        self.assertEqual(product_url(LISTING+'?matt_word=third&variation=123')[2],LISTING+'?variation=123')
        self.assertIsNone(product_url('https://www.mercadolivre.com.br/p/MLB123'))

    def test_ml_independent_lookup(self):
        auth = Mock();auth.header.return_value={'Authorization':'Bearer mock'}
        fresh = ml_item('MLB123456789',LISTING,auth,fetch=lambda *a,**k:item(),now=NOW)
        self.assertEqual(fresh.price,50)
        self.assertEqual(fresh.identity['condition'],'new')
        for invalid in ({'condition':'used'},{'status':'paused'},{'available_quantity':0},{'variations':[{}]},{'id':'MLB6'}):
            self.assertIsNone(ml_item('MLB123456789',LISTING,auth,fetch=lambda *a,**k:item()|invalid,now=NOW))

    def test_automatic_hint_collection_idempotent(self):
        req = lambda *_:(200,'',preview().encode())
        lookup = Mock(return_value=product('mercadolivre',LISTING,'MLB123456789'))
        products,counts = collect_signals(self.store,self.cfg,object(),request=req,lookup=lookup,now=NOW)
        self.assertEqual(counts['new_signals'],1)
        self.assertEqual(products[0].price,50)  # never R$1 from the source text
        _,repeat = collect_signals(self.store,self.cfg,object(),request=req,lookup=lookup,now=NOW)
        self.assertEqual(repeat.get('new_signals',0),0)

    def test_global_gate_legacy_unavailable_unknown_condition(self):
        p=product()
        self.assertIsNone(gate(p,self.cfg,NOW))
        self.assertIsNotNone(gate(replace(p,title='Console PlayStation 4'),self.cfg,NOW))
        self.assertIsNotNone(gate(replace(p,identity={}),self.cfg,NOW))
        self.assertIsNotNone(gate(replace(p,availability=None),self.cfg,NOW))
        self.assertIsNotNone(gate(replace(p,fetched_at=NOW-timedelta(hours=1)),self.cfg,NOW))

    def test_ml_converter_requires_real_official_link_and_identity(self):
        p=replace(product('mercadolivre',LISTING,'MLB123456789'),seller='1')
        cfg=replace(self.cfg,v23_ml_converter_url='https://converter.example.com/v1',v23_ml_converter_token='test-secret',
                    ml_matt_word='kw',ml_matt_tool='12345')
        reply = Mock(return_value={'external_id':p.external_id,'affiliate_url':SOCIAL})
        builder=Builder(cfg,self.store,send=reply,resolver=lambda _:('mercadolivre',p.external_id,LISTING),
                        ml_auth=object(),lookup=lambda *_:p,current_products=[p])
        self.assertEqual(builder.build(p).url,SOCIAL)
        self.assertTrue(builder.build(p).tracked)
        self.assertEqual(reply.call_count,1)
        mismatch=Builder(cfg,self.store,send=reply,resolver=lambda _:('mercadolivre','MLB9',LISTING),
                         ml_auth=object(),lookup=lambda *_:p)
        self.assertFalse(mismatch.build(p).tracked)
        self.assertFalse(Builder(self.cfg,self.store).build(p).tracked)
        self.assertFalse(Builder(cfg,self.store,diagnostic=True,send=reply,ml_auth=object()).build(p).tracked)

    def test_shopee_signed_conversion_no_fallback(self):
        p=product('shopee',SHOPEE,'987654321')
        responses=[{'data':{'productOfferV2':{'nodes':[dict(shopId=123456,itemId=987654321,priceMin='50',priceMax='50',productLink=SHOPEE)]}}},
                   {'data':{'generateShortLink':{'shortLink':'https://s.shopee.com.br/abc123'}}}]
        def transport(url,body,headers):
            auth=headers['Authorization']
            stamp=auth.split('Timestamp=')[1].split(',')[0]
            expected=hashlib.sha256(('123'+stamp).encode()+body+b'secret').hexdigest()
            self.assertTrue(auth.endswith('Signature='+expected))
            self.assertIn('graphql',url)
            return responses.pop(0)
        shopee=ShopeeLinks('123','secret',send=transport,reserve_call=nullcontext)
        self.assertTrue(shopee.verified_price(p))
        self.assertEqual(shopee.convert(p),'https://s.shopee.com.br/abc123')
        broken=ShopeeLinks('123','secret',send=lambda *_:{'data':{'generateShortLink':{'shortLink':'https://other.example/abc'}}},
                           reserve_call=nullcontext)
        self.assertIsNone(broken.convert(p))

    def test_automatic_amazon_pipeline_with_existing_curator_queue_and_dedupe(self):
        p=product()
        self.store.record_prices(replace(p,price=100,fetched_at=NOW-timedelta(days=d)) for d in range(1,11))
        channel=Channel()
        builder=Builder(self.cfg,self.store,current_products=[p])
        report,_=run_cycle(self.cfg,[channel],builder,self.store,[p],[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications,1)
        self.assertEqual(len(channel.sent),1)
        self.assertIn('tag=kw-20',channel.sent[0])
        report2,_=run_cycle(self.cfg,[channel],Builder(self.cfg,self.store,current_products=[p]),self.store,[p],[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report2.posted,0)
        self.assertEqual(len(channel.sent),1)

    def test_full_mercadolivre_automatic_pipeline(self):
        # No manually submitted products, link files or approvals: source event -> lookup
        # -> independent history -> authorized conversion provider -> existing queue.
        auth=Mock()
        auth.header.return_value={"Authorization":"Bearer fixture"}
        lookup=lambda key,url,account: ml_item(key,url,account,fetch=lambda *a,**k:item(),now=NOW)
        products, counts=collect_signals(self.store,self.cfg,auth,request=lambda *_:(200,"",preview().encode()),
                                         lookup=lookup,now=NOW)
        self.assertEqual(counts["verified"],1)
        p=products[0]
        self.store.record_prices(replace(p,price=100,fetched_at=NOW-timedelta(days=d)) for d in range(1,11))
        cfg=replace(self.cfg,v23_ml_converter_url="https://converter.example.com/generate",v23_ml_converter_token="fake",
                    ml_matt_word="kw",ml_matt_tool="12345")
        converter=Mock(return_value={"external_id":p.external_id,"affiliate_url":SOCIAL})
        builder=Builder(cfg,self.store,send=converter,resolver=lambda _:("mercadolivre",p.external_id,LISTING),
                        ml_auth=auth,lookup=lookup,current_products=products)
        channel=Channel()
        report,_=run_cycle(cfg,[channel],builder,self.store,products,[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications,1)
        self.assertEqual(len(channel.sent),1)
        self.assertIn(SOCIAL,channel.sent[0])
        self.assertNotIn("R$ 1,00",channel.sent[0])

    def test_shopee_verified_api_to_queue(self):
        from collectors import GenericJsonCollector
        row={"id":"987654321","title":TITLE,"url":SHOPEE,"price":50,"original_price":100,
             "currency_id":"BRL","condition":"new","observed_at":NOW.isoformat(),
             "identity":{"brand":"Sony","model":"WH-1000XM5","interface":"Bluetooth"},
             "availability":{"state":"available","origin":"provider","checked_at":NOW.isoformat(),"confidence":"verified"}}
        collector=GenericJsonCollector("shopee","https://provider.example.com/catalog",["fone"],
                                       fetch=lambda *_:[row])
        collector.require_observation=True
        p,=collector.collect()
        self.assertEqual(p.fetched_at,NOW)
        self.assertTrue(p.is_valid())
        self.store.record_prices(replace(p,price=100,fetched_at=NOW-timedelta(days=d)) for d in range(1,11))
        shopee=Mock()
        shopee.verified_price.return_value=True
        shopee.convert.return_value="https://s.shopee.com.br/abc123"
        channel=Channel()
        report,_=run_cycle(self.cfg,[channel],Builder(self.cfg,self.store,shopee=shopee,current_products=[p]),
                           self.store,[p],[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications,1)
        self.assertIn("https://s.shopee.com.br/abc123",channel.sent[0])
        # If independent stock evidence disappears, the same connector must not release it.
        row.pop("observed_at")
        invalid,=collector.collect()
        self.assertFalse(invalid.is_valid())

    def test_unknown_price_history_blocks_publication(self):
        p=product()
        channel=Channel()
        report,_=run_cycle(self.cfg,[channel],Builder(self.cfg,self.store,current_products=[p]),self.store,[p],[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications,0)
        self.assertFalse(channel.sent)

    def test_snapshot_no_links_or_tokens(self):
        from main import CycleReport
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'db.sqlite'
            with SeenStore(str(path)) as store:
                snapshot(store,self.cfg,{'signals':1},CycleReport(confirmed_publications=1),NOW)
            data=admin_status(path,self.cfg)
            self.assertEqual(data['last_cycle']['confirmed'],1)
            self.assertNotIn('ofertaskw',json.dumps(data))


if __name__=='__main__':
    unittest.main()
