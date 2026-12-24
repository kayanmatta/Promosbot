'use client'
import {useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {CuradoriaChips,CuradoriaDetalhe} from '@/components/modulos'
import {LOJA,useKwMotor} from '@/components/kw-motor'
import './automation.css'

export default function Automation(){
  const {kw,msg,setMsg,load,post,ocupado}=useKwMotor()
  const [confirmando,setConfirmando]=useState<{nome:string;texto:string}|null>(null)
  const [filtroFila,setFiltroFila]=useState<'todas'|'grupos'|'busca'|'cupom'>('todas')
  async function ofertaAcao(id:number,acao:'aprovar'|'testar'|'recusar',titulo:string){
    if(acao==='aprovar'&&!window.confirm('Aprovar e postar agora no grupo?\n\n'+titulo))return
    setMsg(acao==='aprovar'?'Aprovando e postando…':acao==='testar'?'Testando sem enviar (revalida e testa o cupom)…':'Recusando…')
    const r=await post('/api/kw-auto/oferta',{id,enviar:acao==='aprovar',acao})
    setMsg(r?.erro?String(r.erro):(acao==='aprovar'?'Oferta aprovada; veja o log.':acao==='testar'?'Teste pronto: abre a aba Teste mensagem pra ver como sairia.':'Oferta recusada e fora da fila.'))
    void load()
  }
  async function acao(nome:string,confirmar?:string){
    if(confirmar){setConfirmando({nome,texto:confirmar});setMsg('');return}
    setMsg('Enviando: '+nome+'…')
    const r=await post('/api/kw-auto/action',{acao:nome})
    setMsg(r?.erro?String(r.erro):String(r?.mensagem??'Feito: '+nome+'. Veja o log abaixo.'))
    void load()
  }
  return <Shell automation admin={kw?.admin} data={kw}>
    <div className="heading"><div><h1>Automação de ofertas</h1>
      <p>Grupos monitorados (fonte principal) + busca própria como complemento → WhatsApp.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      <h2>Motor KW</h2>
      <p>Capta as ofertas dos grupos monitorados (diversidade com curadoria humana), revalida o preço na página, gera o seu link de afiliado e posta no seu grupo. Link dos outros grupos nunca é postado. Tudo por aqui, sem terminal.</p>
      {msg&&<p role="alert">{msg}</p>}
      {!kw?<p>Carregando motor…</p>:<>
      <div className="automation-row"><span>WhatsApp</span><b>{kw.status.whatsapp_configurado?'Conectado':'Desligado'}</b></div>
      <div className="automation-row"><span>Amazon (tag) / Shopee (feed)</span><b>{kw.status.tag_amazon_configurada?'configurada':'sem tag'} / {kw.status.shopee_feed_configurado?'configurado':'sem feed'}</b></div>
      <div className="automation-row"><span>Na fila{kw.status.fila.monitorando?' / monitorando':''} / postadas</span><b>{kw.status.pendentes}{kw.status.fila.monitorando?' / '+kw.status.fila.monitorando:''} / {kw.status.fila.postada??0}</b></div>
      <div className="automation-row"><span>Automático</span><b>{kw.loop_ligado?'LIGADO':'Desligado'}{kw.rodando?' · '+kw.rodando+'…':''}</b></div>
      {kw.ultimo_resultado&&<p>Último resultado: {kw.ultimo_resultado}</p>}
      {/verifica/i.test(kw.ultimo_resultado)&&<div role="alert" className="kw-alert">
        <b>⚠️ O Mercado Livre pediu verificação de segurança.</b><br/>
        A janela do navegador dedicado vai abrir e ficar aberta por até 10 min: resolva o captcha nela, sem fechar antes. Quando a página de ofertas voltar, o diagnóstico confirma sozinho — aí você clica Postar/Buscar de novo. O motor não contorna a verificação.<br/>
        <button type="button" disabled={ocupado} onClick={()=>acao('diagnostico')} style={{marginTop:10,fontWeight:700}}>🛡️ Resolver verificação</button>
      </div>}
      <div className="kw-botoes">
        <button type="button" disabled={ocupado} onClick={()=>acao('buscar')}>🔎 Buscar ofertas</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('dry-run')}>🧪 Testar sem enviar</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('postar','Postar 1 oferta agora no grupo do WhatsApp?')}>🚀 Postar 1 agora</button>
        <button type="button" disabled={kw.loop_ligado} onClick={()=>acao('loop-ligar')}>▶️ Ligar automático</button>
        <button type="button" disabled={!kw.loop_ligado} onClick={()=>acao('loop-parar')}>⏹️ Parar automático</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('login')}>🔐 Login Mercado Livre</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('diagnostico')}>🩺 Diagnóstico</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('limpar-fila','Apagar os produtos que a busca já achou (pendentes, monitorando, expiradas e recusadas automáticas)? Postadas, histórico anti-repetido, cupons e recusadas na Curadoria ficam.')}>🗑️ Limpar fila</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('campanha-aviso','Mandar aviso de cupons da campanha agora no grupo?')}>🎟️ Avisar cupons agora</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('limpar-e-buscar','Apagar os produtos já achados e fazer uma busca nova agora? Postadas, histórico anti-repetido e cupons ficam.')}>🔄 Limpar e buscar</button>
      </div>
      {ocupado&&<p role="status">⏳ Botões travados porque está rodando: {kw.rodando}… Espere terminar no log.</p>}
      {confirmando&&<div role="alert" className="kw-alert"><b>Confirmar?</b><br/>{confirmando.texto}<br/>
        <button type="button" style={{marginTop:10,fontWeight:700}} onClick={()=>{const n=confirmando.nome;setConfirmando(null);void acao(n)}}>✅ Sim, continuar</button>{' '}
        <button type="button" style={{marginTop:10}} onClick={()=>{setConfirmando(null);setMsg('Cancelado — nada foi feito.')}}>Cancelar</button>
      </div>}
      <h2>Esteira de ofertas ({kw.fila.length})</h2><p>Na ordem em que vão sair: o 1º é o próximo post. Quem já postou parecido fica no fim, esperando a vez.</p>
      <span style={{display:'flex',gap:6,flexWrap:'wrap',marginBottom:10}}>
        <button type="button" onClick={()=>setFiltroFila('todas')} style={{fontWeight:filtroFila==='todas'?700:400}}>Todas ({kw.fila.length})</button>
        <button type="button" onClick={()=>setFiltroFila('grupos')} style={{fontWeight:filtroFila==='grupos'?700:400}}>👥 Dos grupos ({kw.fila.filter(o=>o.fonte_grupo).length})</button>
        <button type="button" onClick={()=>setFiltroFila('busca')} style={{fontWeight:filtroFila==='busca'?700:400}}>🔎 Busca própria ({kw.fila.filter(o=>!o.fonte_grupo).length})</button>
        <button type="button" onClick={()=>setFiltroFila('cupom')} style={{fontWeight:filtroFila==='cupom'?700:400}}>🎟️ Produtos com cupom ({kw.fila.filter(o=>o.cupom||(o.fonte_encomenda||'').startsWith('cupom')).length})</button>
      </span>
      {kw.fila.filter(o=>filtroFila==='todas'||(filtroFila==='grupos'?!!o.fonte_grupo:filtroFila==='cupom'?!!(o.cupom||(o.fonte_encomenda||'').startsWith('cupom')):!o.fonte_grupo)).length===0?<p>Nada aqui nesse filtro.</p>:kw.fila.filter(o=>filtroFila==='todas'||(filtroFila==='grupos'?!!o.fonte_grupo:filtroFila==='cupom'?!!(o.cupom||(o.fonte_encomenda||'').startsWith('cupom')):!o.fonte_grupo)).map(o=>
        <div className="kw-oferta" key={o.id}>
          {o.tem_imagem&&<img src={'/api/kw-auto/image/'+o.id} alt="" width={52} height={52}/>}
          <div><b>{o.posicao?o.posicao+'º a sair · ':''}{o.titulo}</b>{o.status==='monitorando'&&<span className="kw-chip">⏳ esperando a vez (já postou parecido; volta se cair 15% ou em 7 dias)</span>}<br/>
          <span>{o.preco_antigo&&<s>{o.preco_antigo}</s>} <b>{o.preco}</b> · -{o.desconto}% · nota {o.nota??'-'} · {o.vendidos??'-'} vendidos</span><br/>
          <span style={{display:'inline-flex',gap:6,flexWrap:'wrap',marginTop:5}}><span className="kw-chip">🛒 {LOJA[o.loja]??o.loja}</span>{o.categoria&&<span className="kw-chip">{o.categoria}</span>}{o.marca&&<span className="kw-chip">{o.marca}</span>}<CuradoriaChips o={o}/>{o.cupom&&<span className="kw-chip cupom">🎟️ {o.cupom}</span>}{o.fonte_grupo&&<span className="kw-chip cupom">👥 grupo · {o.fonte_grupo}</span>}{o.preco_pix&&<span className="kw-chip">no Pix</span>}{o.chega_antes_natal&&<span className="kw-chip">🎄 antes do Natal</span>}{o.fonte_encomenda&&<span className="kw-chip cupom">📦 encomenda · {o.fonte_encomenda}</span>}</span>
          <CuradoriaDetalhe o={o}/>
          {o.link&&<><br/><a href={o.link} target="_blank" rel="noreferrer">{o.link}</a></>}
          <span style={{display:'flex',gap:6,flexWrap:'wrap',marginTop:6}}>
            <button type="button" disabled={ocupado} onClick={()=>ofertaAcao(o.id,'aprovar',o.titulo)}>✅ Aprovar e postar</button>
            <button type="button" disabled={ocupado} onClick={()=>ofertaAcao(o.id,'testar',o.titulo)}>🧪 Testar sem enviar</button>
            <button type="button" disabled={ocupado} onClick={()=>ofertaAcao(o.id,'recusar',o.titulo)}>❌ Recusar</button>
          </span>
          </div>
        </div>)}
      <h2>Log ao vivo</h2><p>Versão da tela: build20 · Se os botões Limpar não aparecerem ou nada mudar, extraia o zip novo em admin\\web\\out e aperte Ctrl+F5.</p>
      <pre className="kw-log">{kw.log.join('\n')||'Sem registros ainda.'}</pre>
      </>}
    </section>
  </Shell>
}
