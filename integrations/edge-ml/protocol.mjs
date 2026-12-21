export const MAX_FILE = 256 * 1024;
export const OFFICIAL = "https://www.mercadolivre.com.br/afiliados/linkbuilder#hub";
const accounts = /^[a-zA-Z0-9_-]{1,64}$/;
const tools = /^[0-9]{1,20}$/;
const id = /^[a-f0-9]{64}$/;
const validUrl = raw => typeof raw === "string" && raw.length <= 1200 &&
  !/[\s\\<>"{}\x00-\x1f\x7f]/.test(raw) && !/%(?![0-9a-fA-F]{2})/.test(raw);
const fail = message => { throw new Error(message); };

function original(raw, externalId, kind) {
  if (!validUrl(raw)) return false;
  try {
    const url = new URL(raw);
    if (url.protocol !== "https:" || url.username || url.password || url.port || url.hash) return false;
    if (![...url.searchParams].every(([k,v])=>! /^(matt_.*|ref|.*token.*|.*secret.*|.*cookie.*|.*session.*|.*password.*|.*signature.*|.*auth.*)$/i.test(k) && !/https?:\/\//i.test(v))) return false;
    if (kind === "listing" && url.hostname === "produto.mercadolivre.com.br") {
      const m = url.pathname.match(/^\/(MLB)-?([0-9]{1,20})(?:-[^/]+)?\/?$/);
      return !!m && m[1]+m[2]===externalId;
    }
    if (kind === "catalog" && ["www.mercadolivre.com.br", "mercadolivre.com.br"].includes(url.hostname)) {
      const m = url.pathname.match(/^(?:\/[^/]+)?\/p\/(MLB[0-9]{1,20})\/?$/);
      return !!m && m[1] === externalId;
    }
    return false;
  } catch { return false; }
}

export function validateBatch(batch, now = Date.now()) {
  if (!batch || batch.version !== 1 || !/^[a-f0-9]{32}$/.test(batch.batch_id) ||
      typeof batch.account !== "string" || !accounts.test(batch.account) ||
      typeof batch.tool !== "string" || !tools.test(batch.tool) ||
      !Array.isArray(batch.requests) || !batch.requests.length || batch.requests.length > 20)
    fail("Lote inválido.");
  const stamp = Date.parse(batch.created_at);
  if (!Number.isFinite(stamp) || stamp > now || now-stamp > 86400000) fail("Lote expirado.");
  const seen = new Set();
  for (const r of batch.requests) {
    if (!r || r.source !== "mercadolivre" || r.account !== batch.account || !id.test(r.request_id) ||
        typeof r.external_id !== "string" || !original(r.original_url,r.external_id,r.kind) ||
        seen.has(r.request_id) || (r.title !== null && typeof r.title !== "string") ||
        (r.seller !== null && typeof r.seller !== "string") ||
        (r.price !== null && (!Number.isFinite(r.price) || r.price <= 0)))
      fail("Item inválido no lote.");
    seen.add(r.request_id);
  }
  return batch;
}

export function validAffiliate(raw, account, tool) {
  if (!validUrl(raw)) return false;
  try {
    const url = new URL(raw);
    if (url.protocol !== "https:" || url.username || url.password || url.port || url.hash ||
        !["www.mercadolivre.com.br", "mercadolivre.com.br"].includes(url.hostname) ||
        url.pathname.replace(/\/$/,"") !== "/social/"+account) return false;
    const pairs = [...url.searchParams], keys = pairs.map(([k])=>k);
    if (new Set(keys).size !== keys.length || keys.some(k=>!["matt_word","matt_tool","forceInApp","ref"].includes(k))) return false;
    return url.searchParams.get("matt_word") === account && url.searchParams.get("matt_tool") === tool &&
      /^[A-Za-z0-9+/=_-]{12,1100}$/.test(url.searchParams.get("ref") || "") &&
      (!url.searchParams.has("forceInApp") || ["true","false"].includes(url.searchParams.get("forceInApp")));
  } catch { return false; }
}

export function propose(batch, text) {
  const lines = text.trim().split(/\r?\n/).map(s=>s.trim());
  if (lines.length !== batch.requests.length || new Set(lines).size !== lines.length ||
      !lines.every(s=>validAffiliate(s,batch.account,batch.tool)))
    fail("Quantidade, etiqueta ou linha inválida. Preencha os resultados manualmente.");
  return lines; // Provisional only. No row is confirmed.
}

export function buildResponse(batch, rows, now = Date.now()) {
  validateBatch(batch, now);
  if (rows.length !== batch.requests.length) fail("Lote alterado.");
  const responses = [], seen = new Set();
  rows.forEach((row,i)=>{
    if (row.confirmed !== true) return;
    const url = row.url.trim(), r = batch.requests[i];
    if (!validAffiliate(url,batch.account,batch.tool) || seen.has(url))
      fail("Link confirmado inválido ou repetido.");
    seen.add(url);
    responses.push({request_id:r.request_id,source:r.source,external_id:r.external_id,
      original_url:r.original_url,account:r.account,affiliate_url:url,confirmed:true});
  });
  if (!responses.length) fail("Confirme pelo menos uma linha.");
  return {version:1,batch_id:batch.batch_id,responses};
}
