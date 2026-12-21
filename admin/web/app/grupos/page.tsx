'use client'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {OfertaLinha,quando,useModulos} from '@/components/modulos'
import '../automacao/automation.css'

export default function Grupos(){
  const {dados,load}=useModulos()
  const g=dados?.grupos
  return <Shell modulo="Grupos WhatsApp" admin={dados?.admin} data={dados}>
    <div className="heading"><div><h1>Grupos WhatsApp</h1>
      <p>Conexão, destinos e últimas postagens do motor.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel">
      <h2>Conexão</h2>
      {!g?<p>Carregando…</p>:<>
        <div className="automation-row"><span>WhatsApp configurado</span><b>{g.whatsapp_configurado?'✅ Sim':'❌ Não'}</b></div>
        <div className="automation-row"><span>Envio habilitado</span><b>{g.whatsapp_enabled?'✅ Sim':'❌ Não'}</b></div>
        <div className="automation-row"><span>Modo</span><b>{g.whatsapp_modo??'-'}</b></div>
        <div className="automation-row"><span>Destinos (grupos)</span><b>{g.destinos}</b></div>
        <div className="automation-row"><span>Automático</span><b>{g.loop_ligado?'▶️ Ligado':'⏸️ Desligado'}</b></div>
        <div className="automation-row"><span>Rodando agora</span><b>{g.rodando??'nada'}</b></div>
      </>}
    </section>
    <section className="panel automation-panel automation-preview">
      <h2>Últimas postagens</h2>
      {!dados?<p>Carregando…</p>:g&&g.ultimas_postagens.length===0?
        <p>Nenhuma postagem ainda.</p>:
        g?.ultimas_postagens.map(o=><OfertaLinha key={o.id} o={o} extra={
          <span>{o.status==='incerta'?'⚠️ incerta':'✅ postada'}<br/>{quando(o.postada_em??o.criada_em)}</span>}/>)}
    </section>
  </Shell>
}
