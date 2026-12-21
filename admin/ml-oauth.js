"use strict";
(async () => {
  const result = document.getElementById("status");
  const setup = "/oauth/mercadolivre";
  const fail = () => {
    result.textContent = "Autorização não concluída. Confira a sessão e reinicie em " + setup;
  };
  async function call(action, data) {
    const response = await fetch("/api/ml/" + action, data ? {
      method: "POST", headers: {"X-KW-Request": "admin", "Content-Type": "application/json"},
      body: JSON.stringify(data), redirect: "error"
    } : {});
    if (!response.ok) throw new Error();
    return response.json();
  }
  if (location.pathname === setup + "/callback") {
    const params = new URLSearchParams(location.search);
    const fragment = location.hash;
    history.replaceState(null, "", setup);
    if (fragment || !params.get("state")) return fail();
    if (params.has("error")) {
      await call("finish", {state: params.get("state"), code: ""}).catch(fail);
      return fail();
    }
    if (params.size !== 2 || !params.get("code")) return fail();
    try {
      await call("finish", Object.fromEntries(params));
      location.replace(setup);
    } catch { fail(); }
    return;
  }
  const show = data => { result.textContent = JSON.stringify(data, null, 2); };
  document.getElementById("start").onclick = () =>
    call("start", {}).then(({url}) => location.assign(url)).catch(fail);
  document.getElementById("revoke").onclick = () => {
    if (confirm("Remover a concessão local? Revogue também no Mercado Livre.")) {
      call("revoke", {}).then(show).catch(fail);
    }
  };
  await call("status").then(show).catch(fail);
})();
