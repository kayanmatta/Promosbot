import test from "node:test";
import assert from "node:assert/strict";
import {validateBatch, validAffiliate, propose, buildResponse} from "./protocol.mjs";
const now = new Date("2026-12-18T12:00:00Z").getTime();
const batch = {version:1,batch_id:"a".repeat(32),account:"example",tool:"12345",created_at:new Date(now).toISOString(),requests:[
  {request_id:"a".repeat(64),source:"mercadolivre",external_id:"MLB123",account:"example",kind:"listing",original_url:"https://produto.mercadolivre.com.br/MLB-123-fone-_JM",snapshot:null,title:null,seller:null,price:null},
  {request_id:"b".repeat(64),source:"mercadolivre",external_id:"MLB456",account:"example",kind:"catalog",original_url:"https://www.mercadolivre.com.br/fone/p/MLB456",snapshot:null,title:null,seller:null,price:null}
]};
const link = i=>"https://www.mercadolivre.com.br/social/example?matt_word=example&matt_tool=12345&forceInApp=true&ref=FAKEexampleRef"+i+"%3D%3D";
test("lote válido e expirado",()=>{assert.equal(validateBatch(batch,now),batch);assert.throws(()=>validateBatch(batch,now+86400001));});
test("originais host malicioso e id divergente",()=>{
  for(const raw of ["https://evil.com/MLB-123", "https://produto.mercadolivre.com.br/MLB-999"]){
    const b=structuredClone(batch);b.requests[0].original_url=raw;assert.throws(()=>validateBatch(b,now));
  }
});
test("etiqueta, ferramenta, referência",()=>{
  assert.equal(validAffiliate(link(1),"example","12345"),true);
  for(const raw of [link(1)+"&matt_word=example",link(1).replace("matt_tool=12345","matt_tool=1"),"https://meli.la/short", link(1).replace("/social/example","/social/other")]){
    assert.equal(validAffiliate(raw,"example","12345"),false);
  }
});
test("proposta não aceita linhas de erro ou quantidade diferente",()=>{
  assert.deepEqual(propose(batch,link(1)+"\n"+link(2)),[link(1),link(2)]);
  assert.throws(()=>propose(batch,link(1)+"\nErro"));
  assert.throws(()=>propose(batch,link(1)));
  assert.throws(()=>propose(batch,link(1)+"\n"+link(1)));
});
test("somente confirmados saem",()=>{
  const r=buildResponse(batch,[{url:link(1),confirmed:false},{url:link(2),confirmed:true}],now);
  assert.equal(r.responses.length,1); assert.equal(r.responses[0].request_id,batch.requests[1].request_id);
  assert.throws(()=>buildResponse(batch,[{url:link(1),confirmed:false},{url:link(2),confirmed:false}],now));
  assert.throws(()=>buildResponse(batch,[{url:link(1),confirmed:true},{url:link(1),confirmed:true}],now));
});
