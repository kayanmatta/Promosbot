'use client'

import {FormEvent, useCallback, useEffect, useState} from 'react'
import {Check, RefreshCw, TicketPercent} from 'lucide-react'
import {Shell} from '@/components/shell'
import {Cupom, LOJA, quando, postKw, useModulos} from '@/components/modulos'
import '../automacao/automation.css'

type Grupo={token:string;nome:string;selecionado:boolean;ultima_mensagem_em?:number|null;ultima_captura_em?:number|null;ultimo_erro?:string|null}
type Captador={ligado?:boolean;desde?:number|null;ultimo?:string;ultima_mensagem_em?:number|null;ultimo_cupom?:string|null;ultimo_cupom_em?:number|null;ultimo_erro?:string|null;ciclos?:number}
type ApiResult={ok?:boolean;erro?:string;capturados?:number;codigos?:string[];grupos?:Grupo[];parcial?:boolean;mensagens_lidas?:number;captador?:Captador;por_grupo?:{nome:string;mensagens:number;novos:number;conhecidos:number;esgotados:number}[]}

function readableError(result:ApiResult|undefined, fallback:string){
  return result?.erro || fallback
}

function textoPrazo(c: Cupom){
  const capturado=c.capturado_em?`capturado em ${quando(c.capturado_em)}`:'captura sem data'
  const visto=c.ultimo_visto_em&&c.ultimo_visto_em!==c.capturado_em?` · visto por último em ${quando(c.ultimo_visto_em)}`:''
  if(c.validade_informada||typeof c.validade==='number'){
    const ate=typeof c.validade==='number'?quando(c.validade):(c.expira_em?quando(c.expira_em):c.validade_texto||'data informada')
    return `${capturado}${visto} · válido até ${ate}`
  }
  if(c.expira_em) return `${capturado}${visto} · sem validade informada · expira em ${quando(c.expira_em)} se não reaparecer`
  return `${capturado}${visto} · sem validade informada`
}

function textoEscopo(c: Cupom){
  const loja=c.loja?(LOJA[c.loja]??c.loja):'loja não identificada'
  const tipo=c.escopo_tipo||'desconhecido'
  const detalhe=tipo==='produto'?`produto: ${c.produto_titulo||c.escopo_valor||'pareado da mensagem'}`
    :tipo==='categoria'?`categoria: ${c.escopo_valor||''}`
    :tipo==='marca'?`marca: ${c.escopo_valor||''}`
    :tipo==='loja_oficial'?`loja oficial: ${c.escopo_valor||''}`
    :tipo==='selecionados'?'produtos selecionados (teste no carrinho decide)'
    :tipo==='geral'?'geral'
    :'escopo não identificado (teste no carrinho decide)'
  return `${loja} · ${detalhe}`
}

export default function Cupons(){
  const {dados,load}=useModulos()
  const cupons=dados?.cupons??[]
  const ignorados=dados?.cupons_ignorados??[]
  const [grupos,setGrupos]=useState<Grupo[]>([])
  const [selectionChanged,setSelectionChanged]=useState(false)
  const [texto,setTexto]=useState('')
  const [busy,setBusy]=useState('')
  const [notice,setNotice]=useState('')
  const [error,setError]=useState('')
  const [captador,setCaptador]=useState<Captador>({})

  const loadGrupos=useCallback(async()=>{
    try{
      const res=await fetch('/api/kw-auto/cupons/grupos',{cache:'no-store'})
      const body=await res.json() as ApiResult
      if(res.status===401){window.location.replace('/login');return}
      if(!res.ok||!body.ok) throw new Error(readableError(body,'Não foi possível carregar os grupos.'))
      setGrupos(body.grupos??[]);setCaptador(body.captador??{})
      setSelectionChanged(false)
    }catch(e){setError(e instanceof Error?e.message:'Não foi possível carregar os grupos.')}
  },[])

  useEffect(()=>{void loadGrupos()},[loadGrupos])
  useEffect(()=>{const t=setInterval(()=>{void loadGrupos();void load()},15000);return ()=>clearInterval(t)},[loadGrupos,load])

  async function action(key:string,url:string,body:unknown,success:string){
    setBusy(key);setError('');setNotice('')
    try{
      const res=await postKw(url,body)
      if(res.status===401){window.location.replace('/login');return}
      const result=await res.json() as ApiResult
      if(result.parcial){
        await load()
        setError(`${result.erro||'Captura interrompida.'} ${result.mensagens_lidas??0} mensagem(ns) lida(s), ${result.capturados??0} cupom(ns) capturado(s).`)
        return
      }
      if(!res.ok||!result.ok) throw new Error(readableError(result,'A operação não foi concluída.'))
      setNotice(typeof result.capturados==='number'?`${success} ${result.capturados} cupom(ns) novo(s), ${result.mensagens_lidas??0} mensagem(ns) lida(s).${result.por_grupo?.length?' '+result.por_grupo.map(g=>`${g.nome}: ${g.mensagens} msg, ${g.novos} novo(s), ${g.conhecidos} conhecido(s), ${g.esgotados} esgotado(s)`).join('; '):''}`:success)
      await load()
      if(key==='groups-refresh'){setGrupos(result.grupos??[]);setSelectionChanged(false)}
      if(key==='groups-save') await loadGrupos()
      if(key==='capture') await loadGrupos()
      return result
    }catch(e){setError(e instanceof Error?e.message:'A operação não foi concluída.')}
    finally{setBusy('')}
  }

  async function manualSubmit(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    if(!texto.trim()) return
    const result=await action('manual','/api/kw-auto/cupons/manual',{texto},'Cupom processado.')
    if(result) setTexto('')
  }

  const selected=grupos.filter(g=>g.selecionado).map(g=>g.token)
  return <Shell modulo="Cupons" admin={dados?.admin} data={dados}>
    <div className="heading">
      <div><h1>Cupons</h1><p>Cupons ativos capturados das mensagens selecionadas.</p></div>
      <button type="button" className="automation-refresh" disabled={!!busy} onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button>
    </div>

    {(notice||error)&&<p role={error?'alert':'status'}>{error||notice}</p>}

    <section className="panel automation-panel automation-preview">
      <h2>Grupos monitorados</h2>
      <p>Com grupos salvos, o captador fica ligado sozinho enquanto o admin estiver aberto: lê o histórico recente (48h) na subida e escuta as mensagens novas. Capturar é só reforço.</p>
      <p role="status"><b>{captador.ligado?'🟢 Captador ligado':'🔴 Captador desligado'}</b>
        {captador.ligado&&captador.desde?<> desde {quando(captador.desde)}</>:null}
        {captador.ultima_mensagem_em?<> · última mensagem lida: {quando(captador.ultima_mensagem_em)}</>:<> · nenhuma mensagem lida ainda</>}
        {captador.ultimo_cupom?<> · último cupom: <b>{captador.ultimo_cupom}</b>{captador.ultimo_cupom_em?<> ({quando(captador.ultimo_cupom_em)})</>:null}</>:null}
        {captador.ultimo?<> · último ciclo: {captador.ultimo}</>:null}
        {captador.ultimo_erro?<> · ⚠️ {captador.ultimo_erro}</>:null}
      </p>
      <div className="heading">
        <button type="button" className="automation-refresh" disabled={!!busy} onClick={()=>void action('groups-refresh','/api/kw-auto/cupons/grupos/atualizar',{},'Lista de grupos atualizada.')}><RefreshCw size={16}/> Atualizar grupos</button>
        <button type="button" className="automation-refresh" disabled={!!busy||selected.length===0||selectionChanged} onClick={()=>void action('capture','/api/kw-auto/cupons/capturar',{},'Captura concluída.')}>
          <TicketPercent size={16}/>{busy==='capture'?'Capturando…':'Capturar'}
        </button>
      </div>
      {grupos.length===0?<p>Nenhum grupo carregado. Atualize a lista.</p>:grupos.map(g=><label className="kw-oferta" key={g.token}>
        <input type="checkbox" checked={g.selecionado} disabled={!!busy} onChange={event=>{setSelectionChanged(true);setGrupos(current=>current.map(item=>item.token===g.token?{...item,selecionado:event.target.checked}:item))}}/>
        <span>{g.nome}{g.ultima_mensagem_em?<> · última mensagem {quando(g.ultima_mensagem_em)}</>:null}{g.ultimo_erro?<> · ⚠️ {g.ultimo_erro}</>:null}</span>
      </label>)}
      {grupos.length>0&&<button type="button" className="automation-refresh" disabled={!!busy} onClick={()=>void action('groups-save','/api/kw-auto/cupons/grupos',{tokens:selected},'Grupos salvos.')}><Check size={16}/> Salvar seleção</button>}
      {selectionChanged&&<p>Salve a seleção antes de capturar.</p>}
    </section>

    <section className="panel automation-panel automation-preview">
      <h2>Colar cupom</h2>
      <p>O texto colado passa pelo mesmo parser usado na captura das mensagens.</p>
      <form onSubmit={manualSubmit}>
        <label htmlFor="coupon-text">Mensagem com cupom</label>
        <textarea id="coupon-text" value={texto} onChange={event=>setTexto(event.target.value)} rows={5} maxLength={4000} disabled={!!busy}/>
        <button type="submit" className="automation-refresh" disabled={!!busy||!texto.trim()}>{busy==='manual'?'Processando…':'Processar cupom'}</button>
      </form>
    </section>

    <section className="panel automation-panel automation-preview">
      <h2>Ativos ({cupons.length})</h2>
      {!dados?<p>Carregando…</p>:cupons.length===0?<p>Nenhum cupom ativo encontrado.</p>:cupons.map((c,i)=><div className="kw-oferta" key={c.codigo+i}>
        <div style={{flex:1}}><b>🎟️ {c.codigo}</b>{c.percentual!=null&&<> · {c.percentual}% OFF</>}<br/>
          <span>
            {c.compra_minima!=null&&<>Compra mínima R$ {c.compra_minima} · </>}
            {c.desconto_maximo!=null&&<>Desconto máx. R$ {c.desconto_maximo} · </>}
            {textoPrazo(c)} · Fonte: {c.fonte||'—'} · {textoEscopo(c)}
            {c.teste_resultado&&<> · Teste carrinho: {c.teste_resultado}</>}
          </span>
        </div>
      </div>)}
    </section>

    {ignorados.length>0&&<section className="panel automation-panel automation-preview">
      <h2>Ignorados — outra loja ({ignorados.length})</h2>
      <p>Cupons fora da esteira (Mercado Livre, Amazon e Shopee). Não cruzam com ofertas nem vão para o post.</p>
      {ignorados.map((c,i)=><div className="kw-oferta" key={c.codigo+i}>
        <div style={{flex:1}}><b>🎟️ {c.codigo}</b>{c.percentual!=null&&<> · {c.percentual}% OFF</>}<br/>
          <span>{textoPrazo(c)} · Fonte: {c.fonte||'—'} · {textoEscopo(c)}</span>
        </div>
      </div>)}
    </section>}
  </Shell>
}
