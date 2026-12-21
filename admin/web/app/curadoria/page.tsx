'use client'
import {useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {LOJA,OfertaLinha,postKw,useModulos} from '@/components/modulos'
import '../automacao/automation.css'

export default function Curadoria(){
  const {dados,load}=useModulos()
  const [ocupado,setOcupado]=useState(false)
  const [loja,setLoja]=useState('todas')
  const [estado,setEstado]=useState('todos')
  const [marcadas,setMarcadas]=useState<Set<number>>(new Set())
  async function recusar(id:number,titulo:string){
    if(!window.confirm('Recusar esta oferta? Ela sai da fila e não posta.\n\n'+titulo))return
    setOcupado(true)
    try{await postKw('/api/kw-auto/recusar',{id});await load()}finally{setOcupado(false)}
  }
  async function recusarMarcadas(){
    const ids=[...marcadas]
    if(ids.length===0)return
    if(!window.confirm('Recusar '+ids.length+' oferta(s) marcada(s)? Elas saem da fila e não postam.'))return
    setOcupado(true)
    try{for(const id of ids)await postKw('/api/kw-auto/recusar',{id})
      setMarcadas(new Set());await load()}finally{setOcupado(false)}
  }
  function alternar(id:number){
    setMarcadas(prev=>{const novo=new Set(prev);if(novo.has(id))novo.delete(id);else novo.add(id);return novo})
  }
  async function confirmarIncertas(){
    if(!window.confirm('As incertas CHEGARAM no grupo? Elas serão marcadas como postadas e não voltam pra fila.'))return
    setOcupado(true)
    try{await postKw('/api/kw-auto/action',{acao:'confirmar'});await load()}finally{setOcupado(false)}
  }
  const pendentes=dados?.curadoria.pendentes??[]
  const incertas=dados?.curadoria.incertas??[]
  const lojas=[...new Set(pendentes.map(o=>o.loja))]
  const deGrupo=pendentes.filter(o=>o.fonte_grupo)
  const estadoDe=(o:typeof pendentes[number])=>o.estado_curadoria??(o.status==='monitorando'?'monitorar':null)
  const porLoja=loja==='todas'?pendentes:loja==='grupo'?deGrupo:pendentes.filter(o=>o.loja===loja)
  const visiveis=estado==='todos'?porLoja:porLoja.filter(o=>estadoDe(o)===estado)
  return <Shell modulo="Curadoria" admin={dados?.admin} data={dados}>
    <div className="heading"><div><h1>Curadoria</h1>
      <p>Fila na ordem em que vai postar — ofertas dos grupos (👥) primeiro. Score 0–100 com os critérios embaixo de cada oferta: ✅ Publicar posta; 👀 Monitorar aguarda na fila. Recuse o que não vale; o resto segue sozinho.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      <h2>Na fila ({pendentes.length})</h2>
      {pendentes.length>0&&<div className="kw-botoes">
        <button type="button" disabled={loja==='todas'} onClick={()=>setLoja('todas')}>Todas ({pendentes.length})</button>
        <button type="button" disabled={loja==='grupo'} onClick={()=>setLoja('grupo')}>👥 Grupos ({deGrupo.length})</button>
        {lojas.map(l=><button key={l} type="button" disabled={loja===l} onClick={()=>setLoja(l)}>{LOJA[l]??l} ({pendentes.filter(o=>o.loja===l).length})</button>)}
        <button type="button" disabled={estado==='todos'} onClick={()=>setEstado('todos')}>Todos os estados</button>
        <button type="button" disabled={estado==='publicar'} onClick={()=>setEstado('publicar')}>✅ Publicar ({pendentes.filter(o=>estadoDe(o)==='publicar').length})</button>
        <button type="button" disabled={estado==='monitorar'} onClick={()=>setEstado('monitorar')}>👀 Monitorar ({pendentes.filter(o=>estadoDe(o)==='monitorar').length})</button>
        <button type="button" disabled={ocupado||marcadas.size===0} onClick={()=>void recusarMarcadas()}>✖ Recusar marcadas ({marcadas.size})</button>
      </div>}
      {!dados?<p>Carregando fila…</p>:pendentes.length===0?
        <p>Fila vazia. Vá em <a href="/automacao">Automação</a> e clique em <b>🔎 Buscar ofertas</b> para repor a esteira.</p>:
        visiveis.length===0?<p>Nenhuma oferta com esse filtro na fila agora.</p>:
        visiveis.map(o=><OfertaLinha key={o.id} o={o} extra={
          <div style={{display:'grid',gap:6,justifyItems:'end'}}>
            <span>#{pendentes.indexOf(o)+1}</span>
            <label style={{display:'flex',gap:6,alignItems:'center'}}>
              <input type="checkbox" checked={marcadas.has(o.id)} onChange={()=>alternar(o.id)}/> marcar</label>
            <button type="button" disabled={ocupado} onClick={()=>void recusar(o.id,o.titulo)}>✖ Recusar</button>
          </div>}/>)}
    </section>
    <section className="panel automation-panel automation-preview">
      <h2>Incertas ({incertas.length})</h2>
      <p>Envio sem confirmação. Confira no grupo antes de decidir — nunca reenvie no escuro.</p>
      {incertas.length>0&&<div className="kw-botoes">
        <button type="button" disabled={ocupado} onClick={()=>void confirmarIncertas()}>✅ Incertas chegaram</button>
      </div>}
      {dados&&incertas.length===0&&<p>Nenhuma incerta. 🎉</p>}
      {incertas.map(o=><OfertaLinha key={o.id} o={o}/>)}
    </section>
  </Shell>
}
