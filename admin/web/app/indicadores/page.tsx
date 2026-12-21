'use client'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {LOJA,useModulos} from '@/components/modulos'
import '../automacao/automation.css'

export default function Indicadores(){
  const {dados,load}=useModulos()
  const i=dados?.indicadores
  return <Shell modulo="Indicadores" admin={dados?.admin} data={dados}>
    <div className="heading"><div><h1>Indicadores</h1>
      <p>Números do motor, direto do banco de ofertas.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel">
      <h2>Postagens</h2>
      {!i?<p>Carregando…</p>:<>
        <div className="automation-row"><span>Postadas hoje</span><b>{i.postadas_hoje}</b></div>
        <div className="automation-row"><span>Postadas no total</span><b>{i.postadas_total}</b></div>
        {Object.entries(i.postadas_por_loja).map(([loja,n])=>
          <div className="automation-row" key={loja}><span>🛒 {LOJA[loja]??loja}</span><b>{n}</b></div>)}
        <div className="automation-row"><span>Desconto médio das postadas</span>
          <b>{i.desconto_medio_postadas!=null?i.desconto_medio_postadas+'%':'-'}</b></div>
      </>}
    </section>
    <section className="panel automation-panel automation-preview">
      <h2>Fila</h2>
      {i&&<>
        <div className="automation-row"><span>Na fila (pendentes)</span><b>{i.pendentes}</b></div>
        <div className="automation-row"><span>Incertas</span><b>{i.incertas}</b></div>
        <div className="automation-row"><span>Recusadas</span><b>{i.recusadas}</b></div>
        <div className="automation-row"><span>Expiradas</span><b>{i.expiradas}</b></div>
      </>}
      <p>Cliques e comissão ficam nos painéis de afiliados por enquanto — aqui só entra número que o sistema comprova.</p>
    </section>
  </Shell>
}
