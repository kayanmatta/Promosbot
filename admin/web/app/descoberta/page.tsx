'use client'
import {useEffect,useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {CuradoriaChips,CuradoriaDetalhe,CriteriosCuradoria,EstadoCuradoria,PrioridadeCuradoria} from '@/components/modulos'
import '../automacao/automation.css'

type Oferta={id:number;titulo:string;preco:string;preco_antigo:string;desconto:number;nota:number|null;vendidos:number|null;tem_imagem:boolean;categoria:string;prioridade:string;marca:string;score:number;estado_curadoria?:EstadoCuradoria|string|null;faixa_curadoria?:string|null;prioridade_curadoria?:PrioridadeCuradoria|string|null;score_minimo?:number|null;criterios_curadoria?:CriteriosCuradoria|null;desconto_min_categoria?:number|null;status?:string;cupom:string;link:string;loja:string;fonte_grupo?:string;chamada_grupo?:string}
type Estado={admin:string;fila:Oferta[];status:{pendentes:number}}

const LOJA:Record<string,string>={mercadolivre:'Mercado Livre',amazon:'Amazon',shopee:'Shopee'}

export default function Descoberta(){
  const [dados,setDados]=useState<Estado|null>(null)
  const [filtro,setFiltro]=useState('todas')
  async function load(){
    try{
      const res=await fetch('/api/kw-auto',{cache:'no-store'})
      if(res.status===401){window.location.replace('/login');return}
      if(res.ok)setDados(await res.json() as Estado)
    }catch{/* mantem o que ja tem */}
  }
  useEffect(()=>{void load();const t=setInterval(load,8000);return ()=>clearInterval(t)},[])
  const ofertas=(dados?.fila??[]).filter(o=>filtro==='todas'||(filtro==='grupo'?!!o.fonte_grupo:filtro==='publicar'||filtro==='monitorar'?(o.estado_curadoria??(o.status==='monitorando'?'monitorar':null))===filtro:o.loja===filtro))
  const contaEstado=(estado:string)=>(dados?.fila??[]).filter(o=>(o.estado_curadoria??(o.status==='monitorando'?'monitorar':null))===estado).length
  const contaGrupo=(dados?.fila??[]).filter(o=>o.fonte_grupo).length
  const conta=(loja:string)=>(dados?.fila??[]).filter(o=>o.loja===loja).length
  return <Shell discovery admin={dados?.admin} data={dados}>
    <div className="heading"><div><h1>Descoberta</h1>
      <p>Produtos da esteira na ordem de postagem — ofertas dos grupos monitorados primeiro (👥), busca própria como complemento. Score 0–100: ✅ Publicar posta; 👀 Monitorar fica na fila aguardando melhorar.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      <div className="kw-botoes">
        <button type="button" onClick={()=>setFiltro('todas')}>Todas ({dados?.fila.length??0})</button>
        <button type="button" onClick={()=>setFiltro('grupo')}>👥 Grupos ({contaGrupo})</button>
        <button type="button" onClick={()=>setFiltro('publicar')}>✅ Publicar ({contaEstado('publicar')})</button>
        <button type="button" onClick={()=>setFiltro('monitorar')}>👀 Monitorar ({contaEstado('monitorar')})</button>
        <button type="button" onClick={()=>setFiltro('mercadolivre')}>Mercado Livre ({conta('mercadolivre')})</button>
        <button type="button" onClick={()=>setFiltro('amazon')}>Amazon ({conta('amazon')})</button>
        <button type="button" onClick={()=>setFiltro('shopee')}>Shopee ({conta('shopee')})</button>
      </div>
      {!dados?<p>Carregando produtos…</p>:ofertas.length===0?
        <p>Nenhum produto aqui. Vá em Automação e clique em Buscar ofertas.</p>:
        ofertas.map(o=>
        <div className="kw-oferta" key={o.id}>
          {o.tem_imagem&&<img src={'/api/kw-auto/image/'+o.id} alt="" width={64} height={64}/>}
          <div><b>{o.titulo}</b><br/>
          <span>{o.preco_antigo&&<s>{o.preco_antigo}</s>} <b>{o.preco}</b> · -{o.desconto}% · nota {o.nota??'-'} · {o.vendidos??'-'} vendidos</span><br/>
          <span style={{display:'inline-flex',gap:6,flexWrap:'wrap',marginTop:5}}><span className="kw-chip">🛒 {LOJA[o.loja]??o.loja}</span>{o.categoria&&<span className="kw-chip">{o.categoria}</span>}{o.marca&&<span className="kw-chip">{o.marca}</span>}<CuradoriaChips o={o}/>{o.cupom&&<span className="kw-chip cupom">🎟️ {o.cupom}</span>}{o.fonte_grupo&&<span className="kw-chip cupom">👥 grupo · {o.fonte_grupo}</span>}</span>
          <CuradoriaDetalhe o={o}/>
          {o.link&&<><br/><a href={o.link} target="_blank" rel="noreferrer">{o.link}</a></>}
          </div>
        </div>)}
    </section>
  </Shell>
}
