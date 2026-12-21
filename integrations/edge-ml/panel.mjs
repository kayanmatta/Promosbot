import {MAX_FILE, OFFICIAL, validateBatch, validAffiliate, propose, buildResponse} from "./protocol.mjs";
const $ = id=>document.getElementById(id);
let batch = null, controls = [];
function message(text, error=false) { $("status").textContent=text; $("status").dataset.error=String(error); }
function values() { return controls.map(c=>({url:c.input.value,confirmed:c.check.checked})); }
function update() {
  const count=controls.filter(c=>c.check.checked).length;
  $("count").textContent=count+" de "+controls.length+" conferidos";
  $("export").disabled=!count;
}
function node(tag,text,cls) {
  const n=document.createElement(tag);
  if(text!==undefined) n.textContent=text;
  if(cls) n.className=cls;
  return n;
}
function render() {
  $("rows").replaceChildren(); controls=[];
  batch.requests.forEach((r,i)=>{
    const item=node("div",undefined,"item");
    item.append(node("h3",(i+1)+". "+(r.title||r.external_id)));
    const details=[r.kind==="catalog"?"Catálogo — vendedor a confirmar":"Anúncio "+r.external_id];
    if (r.seller) details.push("Vendedor: "+r.seller);
    if (r.price!==null) details.push(new Intl.NumberFormat("pt-BR",{style:"currency",currency:"BRL"}).format(r.price)+" (observação)");
    item.append(node("p",details.join(" · "),"muted"));
    const a=node("a",r.original_url); a.href=r.original_url; a.target="_blank"; a.rel="noopener noreferrer";
    item.append(a);
    const label=node("label","Link oficial completo"); label.htmlFor="link-"+i;
    const input=node("input"); input.type="text"; input.id="link-"+i; input.maxLength=1200; input.autocomplete="off"; input.spellcheck=false;
    const confirm=node("label",undefined,"confirm");
    const check=node("input"); check.type="checkbox"; check.disabled=true;
    confirm.append(check,node("span","Conferi no portal que o link pertence à minha etiqueta e corresponde ao anúncio, vendedor e opção desta linha."));
    item.append(label,input,confirm);
    input.addEventListener("input",()=>{check.checked=false;check.disabled=!validAffiliate(input.value.trim(),batch.account,batch.tool);update();});
    check.addEventListener("change",update);
    controls.push({input,check}); $("rows").append(item);
  });
  $("bulk").value=""; $("review").hidden=false; $("copy").disabled=false; update();
}
$("batch").addEventListener("change",async()=>{
  batch=null; controls=[]; $("review").hidden=true; $("copy").disabled=true; $("batch-info").textContent="Nenhum lote carregado.";
  try {
    const file=$("batch").files[0];
    if(!file||file.size>MAX_FILE) throw Error("Arquivo ausente ou grande demais.");
    batch=validateBatch(JSON.parse((await file.text()).replace(/^\uFEFF/,"")));
    $("batch-info").textContent=batch.requests.length+" URLs · Etiqueta: "+batch.account+" · Ferramenta: "+batch.tool;
    render();message("Lote carregado.");
  } catch(e){message(e.message,true);}
});
$("open").addEventListener("click",()=>chrome.tabs.create({url:OFFICIAL}));
$("copy").addEventListener("click",async()=>{
  try {
    validateBatch(batch);
    await navigator.clipboard.writeText(batch.requests.map(r=>r.original_url).join("\n"));
    message("URLs copiadas. Cole no gerador oficial.");
  } catch(e){message("Não foi possível copiar. "+e.message,true);}
});
$("fill").addEventListener("click",()=>{
  try {
    validateBatch(batch);
    const lines=propose(batch,$("bulk").value);
    controls.forEach((c,i)=>{c.input.value=lines[i];c.check.checked=false;c.check.disabled=false;});
    update();message("Propostas preenchidas. Confira individualmente antes de baixar.");
  } catch(e){message(e.message,true);}
});
$("export").addEventListener("click",()=>{
  try {
    const response=buildResponse(batch,values());
    const blob=new Blob([JSON.stringify(response,null,2)],{type:"application/json"});
    const url=URL.createObjectURL(blob);
    const a=node("a");a.href=url;a.download="kw-ml-resposta-"+batch.batch_id.slice(0,8)+".json";
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
    message("Resposta preparada para download. Importe no Python; nenhuma publicação foi iniciada.");
  }catch(e){message(e.message,true);}
});
