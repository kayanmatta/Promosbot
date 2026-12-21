'use client'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {LOJA,useModulos} from '@/components/modulos'
import '../automacao/automation.css'

const STATUS:Record<string,string>={pendente:'Na fila (publicar)',monitorando:'👀 Monitorando',postada:'Postadas',incerta:'Incertas',recusada:'Recusadas',expirada:'Expiradas'}

export default function Esteira(){
  const {dados,load}=useModulos()
  const e=dados?.esteira
  const u=e?.ultima_busca
  return <Shell modulo="Esteira" admin={dados?.admin} data={dados}>
    <div className="heading"><div><h1>Esteira</h1>
      <p>O que entrou de cada plataforma e o que aconteceu com cada oferta.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel">
      <h2>Última busca{u?' · '+u.quando:''}</h2>
      {!dados?<p>Carregando…</p>:!u?<p>Sem busca registrada no log ainda. Rode <b>🔎 Buscar ofertas</b> na Automação.</p>:<>
        <div className="automation-row"><span>Novas na fila</span><b>{u.novas}</b></div>
        {Object.entries(u.novas_por_loja).map(([loja,n])=>
          <div className="automation-row" key={loja}><span>🛒 {LOJA[loja]??loja}</span><b>{n} novas</b></div>)}
        {u.cartoes_lidos!=null&&<div className="automation-row"><span>Cartões lidos no Mercado Livre</span><b>{u.cartoes_lidos}</b></div>}
        {u.paginas_ok!=null&&<div className="automation-row"><span>Páginas lidas sem erro</span><b>{u.paginas_ok}</b></div>}
        {u.recusas.length>0&&<><h2 style={{marginTop:16}}>Principais recusas</h2>
          {u.recusas.map(r=><div className="automation-row" key={r.motivo}><span>{r.motivo}</span><b>{r.quantidade}</b></div>)}</>}
      </>}
    </section>
    <section className="panel automation-panel automation-preview">
      <h2>Por plataforma (histórico)</h2>
      {!e?<p>Carregando…</p>:Object.keys(e.por_loja).length===0?<p>Nenhuma oferta captada ainda.</p>:
        Object.entries(e.por_loja).map(([loja,status])=><div key={loja}>
          <div className="automation-row"><span><b>🛒 {LOJA[loja]??loja}</b></span>
            <b>{Object.values(status).reduce((a,b)=>a+b,0)} ofertas</b></div>
          {Object.entries(status).map(([s,n])=>
            <div className="automation-row" key={s}><span>{STATUS[s]??s}</span><b>{n}</b></div>)}
        </div>)}
      {e&&<p>Fontes ligadas: Mercado Livre sempre{e.usar_amazon?' · Amazon':''}{e.usar_shopee?' · Shopee':''} (ajusta na Automação).</p>}
    </section>
    <section className="panel automation-panel automation-preview">
      <h2>Registro das buscas</h2>
      {!dados?<p>Carregando…</p>:e&&e.ultimas_buscas.length===0?
        <p>Sem registro de busca no log ainda.</p>:
        <pre className="kw-log" style={{height:'auto'}}>{e?.ultimas_buscas.join('\n')}</pre>}
    </section>
  </Shell>
}
