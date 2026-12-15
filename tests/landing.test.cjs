const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {communities,validLink} = require("../landing/app.js");
const {approved,build,files} = require("../tools/package-landing.cjs");
const rows = require("../landing/communities.json");
const fixture = {...rows[0],visible:true,launched:true,whatsapp:null,telegram:null};
const whatsapp = "https://chat.whatsapp.com/" + "x".repeat(22);
const telegram = "https://t.me/+" + "a".repeat(16);
const read = f => fs.readFileSync(path.join(__dirname,"../landing",f),"utf8");

test("configuração e ícones", () => {
  assert.ok(rows.length);
  approved(rows);
  for (const row of rows) assert.ok(files.includes("assets/icons/"+row.icon+".svg"));
});
test("rejeita duplicatas inclusive ocultas", () => {
  assert.throws(() => communities([fixture,{...fixture,visible:false}]));
});
test("formato estrito", () => {
  for (const input of [null,{},[null],[1],...[{extra:1},{visible:0},{order:NaN},{icon:"../x"},{id:""},{description:[]},{name:" "},{launched:"false"}].map(o=>[{...fixture,...o}])])
    assert.throws(() => approved(input));
});
test("convites permitidos", () => {
  assert.ok(validLink("whatsapp",whatsapp));
  assert.ok(validLink("telegram",telegram));
  assert.ok(validLink("telegram",telegram.replace("+","joinchat/")));
});
test("rejeita protocolos, hosts parecidos, credenciais e caminhos fora da lista", () => {
  for (const s of [1,{},null,whatsapp,"javascript:alert(1)",telegram+"?next=x",telegram+"#x",
    telegram.replace("https","http"),telegram.replace("t.me","t.me.evil.test"),
    telegram.replace("t.me","user@t.me"),telegram.replace("t.me","t.me:443"),
    telegram.replace("+","../+"),telegram.replace("+","%2B"),"https://t.me/admin"])
    assert.equal(validLink("telegram",s),false);
  assert.equal(validLink("whatsapp",whatsapp.replace(".com",".com.example")),false);
  assert.equal(validLink("other",telegram),false);
});
test("ordem, ocultas e lista vazia", () => {
  assert.deepEqual(approved([{...fixture,visible:false}]),[]);
  assert.deepEqual(communities([]),[]);
  assert.equal(communities([{...fixture,order:2},{...fixture,id:"first",order:1}])[0].id,"first");
});
test("sem convite ou sem lançamento", () => {
  for(const row of [fixture,{...fixture,whatsapp:false},{...fixture,telegram,launched:false}])
    assert.deepEqual(communities([row])[0].links,[]);
});
test("somente plataformas válidas", () => {
  assert.deepEqual(communities([{...fixture,telegram,whatsapp:"bad"}])[0].links,["telegram"]);
  assert.deepEqual(communities([{...fixture,telegram,whatsapp}])[0].links,["whatsapp","telegram"]);
});
test("pacote bloqueia links não publicáveis", () => {
  for(const o of [{visible:false,telegram},{launched:false,whatsapp},{telegram:{}}])
    assert.throws(()=>approved([{...fixture,...o}]));
});
test("pacote isolado, sem arquivos internos ou sobrescrita", () => {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(),"kw-test-")),"public");
  build(dir);
  assert.throws(()=>build(dir));
  const names = fs.readdirSync(dir,{recursive:true}).filter(f=>fs.statSync(path.join(dir,f)).isFile()).map(f=>f.split(path.sep).join("/"));
  assert.deepEqual(names.sort(),[...files].sort());
  assert.equal(names.length,19);
  for(const file of names) assert.doesNotMatch(file,/\.env|\.db|\.md|\.py|token|secret|session|auth|\.sqlite/i);
});
test("recursos locais e âncoras existentes", () => {
  for(const file of files.filter(f=>f.endsWith(".html"))) {
    const html = read(file);
    assert.equal(html.match(/<h1[ >]/g).length,1);
    for (const [,url] of html.matchAll(/(?:src|href|property="og:image" content)="([^"]+)"/g)) {
      const [pathname,id] = url.split("#");
      const target = pathname === "/" ? "index.html" : pathname.slice(1);
      if(pathname) assert.ok(files.includes(target),url);
      if(id) assert.ok(read(target||file).includes('id="'+id+'"'),url);
    }
  }
});
test("sem backend, execução dinâmica ou dependências remotas", () => {
  for (const f of files.filter(f=>/\.(html|js|css|svg)$/.test(f)))
    assert.doesNotMatch(read(f),/innerHTML|eval\(|new Function|sqlite|\/api\/|localhost|<iframe|onload=|<script(?! defer src="\/app.js")|@import|(?<!new )url\(|(?:href|src)="https?:/i);
  assert.deepEqual(read("app.js").match(/fetch\([^,]+/g),['fetch("/communities.json"']);
});
test("políticas de segurança", () => {
  const headers = read("_headers");
  for (const directive of ["Content-Security-Policy: default-src 'none'","script-src 'self'","connect-src 'self'","frame-ancestors 'none'","base-uri 'none'","X-Frame-Options: DENY","Permissions-Policy:","X-Content-Type-Options: nosniff","Referrer-Policy: no-referrer"])
    assert.ok(headers.includes(directive));
  assert.doesNotMatch(headers,/unsafe-/);
});
function staging() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(),"kw-stage-"));
  const source = path.join(base,"source");
  for (const file of files) {
    const target = path.join(source,file);
    fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.copyFileSync(path.join(__dirname,"../landing",file),target);
  }
  return {source, output:path.join(base,"public")};
}

test("rejeita arquivo inesperado antes de criar o pacote", () => {
  for (const file of ["extra.txt","assets/icons/extra.svg"]) {
    const {source,output} = staging();
    fs.writeFileSync(path.join(source,file),"fixture");
    assert.throws(()=>build(output,source),/inesperado/);
    assert.ok(!fs.existsSync(output));
  }
});

test("rejeita configuração inválida antes de criar o pacote", () => {
  for (const data of ["{",JSON.stringify([fixture,fixture]),JSON.stringify([{...fixture,whatsapp:"bad"}])]) {
    const {source,output} = staging();
    fs.writeFileSync(path.join(source,"communities.json"),data);
    assert.throws(()=>build(output,source));
    assert.ok(!fs.existsSync(output));
  }
});

test("CTA depois do FAQ e copyright nas três páginas", () => {
  assert.match(read("index.html"),/id="faq"[\s\S]+Sua próxima economia começa aqui\.[\s\S]+href="#comunidades"[\s\S]+<footer/);
  for (const file of files.filter(f=>f.endsWith(".html")))
    assert.match(read(file),/<footer[\s\S]+© \d{4} KW Promos/);
});
