const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = require("node:fs").readFileSync(require("node:path").join(__dirname, "ml-oauth.js"), "utf8");
const setup = "/oauth/mercadolivre";

async function callback(search) {
  const events = [];
  const context = {
    URLSearchParams,
    document: {getElementById: () => ({})},
    location: {pathname: setup + "/callback", search, hash: "", replace: url => events.push(url)},
    history: {replaceState: (_, __, url) => events.push(url)},
    fetch: async (url, options) => {
      events.push({url, options});
      return {ok: true, json: () => ({})};
    }
  };
  await vm.runInNewContext(source, context);
  return events;
}

test("limpa a URL antes de confirmar o retorno na mesma origem", async () => {
  const [clean, request, next] = await callback("?state=example&code=synthetic");
  assert.equal(clean, setup);
  assert.equal(request.url, "/api/ml/finish");
  assert.equal(request.options.method, "POST");
  assert.equal(request.options.headers["X-KW-Request"], "admin");
  assert.equal(request.options.redirect, "error");
  assert.deepEqual(JSON.parse(request.options.body), {state: "example", code: "synthetic"});
  assert.equal(next, setup);
});

test("retorno ambíguo ou incompleto não inicia troca", async () => {
  for (const query of ["?code=test", "?state=a&code=b&code=c", "?state=x&code=z&next=other"]) {
    assert.deepEqual(await callback(query), [setup]);
  }
});

test("recusa descarta código e detalhes do provedor", async () => {
  const [, request] = await callback("?state=s&error=denied&error_description=private");
  assert.deepEqual(JSON.parse(request.options.body), {state: "s", code: ""});
});
