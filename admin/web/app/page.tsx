"use client"

import {useEffect, useRef, useState} from "react"
import {ArrowUpRight, BadgeCheck, Ban, CalendarDays, ChevronLeft, ChevronRight, CircleAlert,
  Clock3, Coffee, Dumbbell, FileSearch, Headphones, Heart, Info, Keyboard,
  Layers3, Mouse, Package, PawPrint, Radar, RefreshCw,
  Search, Smartphone, Store, X, type LucideIcon} from "lucide-react"
import {Button} from "@/components/ui/button"
import {Shell} from "@/components/shell"


type Row = {
  id:string; nome:string; categoria:string; decisao:string; marketplace:string; preco:number|null
  desejabilidade:number|null; confianca:number|null; confiabilidade:number|null; nota:number|null
  vendas:number|null; vendedor:string; origem:string; procedencia:string; condicao:string
  oportunidade:string; motivos:string[]; vetos:string[]; evidencias:string[]
}
type Counts = Record<string, number>
type Result = {
  admin:string; rodada:null|{data:string; total:number; estados:Counts; disponiveis:number
    categorias:string[]; amostra:boolean; legado:boolean}
  contagens:Counts; total:number; itens:Row[]
}
const states:Record<string,string> = {monitorar:"Monitorar",candidato:"Candidato",revisao:"Revisão",
  rejeitados:"Rejeitado",elegiveis:"Elegível"}
const words:Record<string,string> = {
  title:"Título",description:"Descrição",image:"Imagem",family:"Família",category:"Categoria",
  subcategory:"Subcategoria", rating_average:"Nota média",price_variant:"Variação de preço",
  preco_sem_opcao:"Preço sem opção definida", historico_insuficiente:"Histórico insuficiente",
  autenticidade_pendente:"Autenticidade pendente na rodada", sem_revalidacao_api:"Sem revalidação pela API",
  nota_abaixo_piso:"Nota abaixo do mínimo",revalidacao_ou_afiliado:"Revalidação ou afiliado pendente",
  procedimento:"Procedimento",procedencia_insuficiente:"Procedência insuficiente",
  novo_declarado:"Novo declarado", verificavel:"Verificável",contraditoria:"Contraditória",
  evidencia_favoravel:"Evidência favorável", preco_nao_vinculado:"Preço sem vínculo", exclusao_global:"Exclusão global"
}
const fmt=(n:number)=>n.toLocaleString("pt-BR")
const money=(v:number|null)=>v==null?"—":v.toLocaleString("pt-BR",{style:"currency",currency:"BRL"})
const label=(v:string)=>words[v] || (v?v[0].toUpperCase()+v.slice(1).replaceAll("_"," "):"Não informado")
const pageSize=8

function ProductIcon({name}:{name:string}) {
  const map:[RegExp,LucideIcon,string][]=[
    [/Fones|som|Micro/,Headphones,"plum"],[/Cafeteira|Panelas|cozinha/,Coffee,"peach"],
    [/academia|Tênis/,Dumbbell,"mint"],[/Mouse/,Mouse,"sky"],[/Teclado|Notebook|Monitores/,Keyboard,"plum"],
    [/pets/,PawPrint,"peach"],[/Perfume|Cosmético/,Heart,"rose"],[/Smart|Tablet/,Smartphone,"sky"]]
  const [,Icon,color]=map.find(([exp])=>exp.test(name)) || [null,Package,"mint"] as const
  return <span className={"tile "+color}><Icon size={19}/></span>
}

function Metric({name,value,icon:Icon,color}:{name:string;value:number;icon:LucideIcon;color:string}) {
  return <article className={"metric "+color}><span className="metric-icon"><Icon size={20}/></span>
    <div><p>{name}</p><strong>{fmt(value)}</strong></div></article>
}

function Reasons({title,values}:{title:string;values:string[]}) {
  return <section><h3>{title}</h3><div className="tags">{values.length? values.map((v,i)=>
    <span key={i}>{label(v)}</span>):<p>Sem registro nesta rodada.</p>}</div></section>
}

function Detail({r,close}:{r:Row;close:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{ref.current?.showModal()},[])
  return <dialog ref={ref} className="detail" onClose={close} aria-labelledby="detail-title">
    <div className="flex justify-between items-center"><b>Detalhes do candidato</b>
      <Button size="icon" variant="ghost" onClick={()=>ref.current?.close()} aria-label="Fechar detalhes"><X size={20}/></Button></div>
    <section><span className={"badge "+r.decisao}>{states[r.decisao]}</span>
      <h2 id="detail-title">{r.nome || "Título indisponível"}</h2><p>{r.categoria} · Shopee · {r.id}</p>
      <strong className="text-2xl mt-3 block">{money(r.preco)}</strong><p>Preço registrado na rodada</p></section>
    <dl>{[["Vendedor",r.vendedor||"Não informado"],["Nota média",r.nota?.toLocaleString("pt-BR")],
      ["Vendas informadas",r.vendas==null?null:fmt(r.vendas)],["Fonte",r.origem||"Não informada"],
      ["Condição",label(r.condicao)],["Procedência",label(r.procedencia)],
      ["Desejabilidade",r.desejabilidade],["Confiabilidade do anúncio",r.confiabilidade],
      ["Confiança nas evidências",r.confianca],["Oportunidade",label(r.oportunidade)]].map(([k,v])=>
        <div key={k}><dt>{k}</dt><dd>{v??"—"}</dd></div>)}</dl>
    <Reasons title="Bloqueios" values={r.vetos}/><Reasons title="Motivos da decisão" values={r.motivos}/>
    <Reasons title="Evidências disponíveis" values={r.evidencias}/>
    <p>Notas heurísticas de 0 a 100. O período das vendas é desconhecido. Esta consulta não autoriza publicação.</p>
  </dialog>
}

export default function Dashboard(){
  const [data,setData]=useState<Result|null>(null)
  const [error,setError]=useState(false)
  const [loading,setLoading]=useState(true)
  const [page,setPage]=useState(1)
  const [search,setSearch]=useState("")
  const [state,setState]=useState("")
  const [category,setCategory]=useState("")
  const [refresh,reload]=useState(0)
  const [detail,setDetail]=useState<Row|null>(null)
  const run=data?.rodada
  const reset=()=>{setSearch("");setCategory("");setState("");setPage(1)}
  useEffect(()=>{
    const control=new AbortController()
    setLoading(true)
    setError(false)
    const timer=setTimeout(async()=>{
      try {
        const params=new URLSearchParams({page:String(page),size:String(pageSize),state,category,search})
        const res=await fetch("/api/candidates?"+params,{signal:AbortSignal.any([control.signal,AbortSignal.timeout(15000)]),cache:"no-store"})
        if(res.status===401){window.location.replace("/login");return}
        if(!res.ok)throw Error()
        const value=await res.json()
        if(!control.signal.aborted)setData(value)
      }catch{if(!control.signal.aborted){setError(true);setData(null)}}
      finally{if(!control.signal.aborted)setLoading(false)}
    },search?260:0)
    return ()=>{clearTimeout(timer);control.abort()}
  },[page,state,category,search,refresh])
  return <Shell admin={data?.admin} data={data}>
      <div className="heading"><div><h1>Visão geral</h1>
        <p><CalendarDays size={16}/>{run?"Rodada de "+run.data:"Última rodada da curadoria"}</p></div>
        <Button variant="outline" onClick={()=>{reset();reload(refresh+1)}} disabled={loading}>
          <RefreshCw size={16} className={loading?"animate-spin":""}/>Atualizar</Button></div>
      {error?<div className="empty" role="alert"><CircleAlert/>Não foi possível ler a rodada. Confira os relatórios e tente novamente.</div>:
       !run?<div className="empty" role="status"><FileSearch/>{loading?"Carregando curadoria…":"Nenhuma rodada concluída disponível."}</div>:
      <>
      <div className="metrics">
        <Metric name="Avaliados" value={run.total} icon={Layers3} color="hero"/>
        <Metric name="Elegíveis" value={run.estados.elegiveis??0} icon={BadgeCheck} color="mint"/>
        <Metric name="Monitorar" value={run.estados.monitorar??0} icon={Radar} color="plum"/>
        <Metric name="Rejeitados" value={run.estados.rejeitados??0} icon={Ban} color="rose"/>
      </div>
      <div className="summary"><Clock3 size={16}/><b>{fmt(run.estados.revisao??0)} em revisão</b>
        {run.legado&&<span>Rodada anterior à política de procedência.</span>}
        {!!run.estados.candidato&&<span>{fmt(run.estados.candidato)} candidatos fora do monitoramento.</span>}</div>
      <section className="panel">
        <div className="panel-title"><div><h2>Candidatos</h2>
          <p>{run.amostra?"Amostra salva":"Registros salvos"} · {fmt(run.disponiveis)} anúncios disponíveis</p></div>
          <div className="filters">
            <label className="field"><Search/><input type="search" maxLength={80} value={search} aria-label="Buscar produto ou ID" placeholder="Buscar produto ou ID" onChange={e=>{setPage(1);setSearch(e.target.value)}}/></label>
            <select value={category} aria-label="Categoria" onChange={e=>{setPage(1);setCategory(e.target.value)}}>
              <option value="">Todas as categorias</option>{run.categorias.map(c=><option key={c}>{c}</option>)}
            </select>
          </div>
        </div>
        <div className="tabs">{["",...Object.keys(states)].map(s=>{
          if(s&&!data.contagens[s]&&s!==state)return null
          return <button key={s} aria-pressed={s===state} onClick={()=>{setState(s);setPage(1)}}>{states[s]||"Todos"}<span>{s?data.contagens[s]??0:Object.values(data.contagens).reduce((a,b)=>a+b,0)}</span></button>
        })}</div>
        <div aria-busy={loading}>
        {loading?<div className="empty" role="status">Carregando anúncios…</div>:!data.itens.length?
          <div className="empty"><Info/>Nenhum anúncio encontrado.<Button variant="outline" onClick={reset}>Limpar filtros</Button></div>:
          <table><thead><tr><th>Produto</th><th>Preço</th><th>Desejabilidade</th><th>Confiança</th><th>Decisão</th><th aria-label="Detalhes"/></tr></thead>
            <tbody>{data.itens.map(r=><tr key={r.id} onClick={()=>setDetail(r)}>
              <td><div className="product"><ProductIcon name={r.categoria}/><div><button onClick={()=>setDetail(r)}>{r.nome||"Título indisponível"}</button>
                <p>{r.categoria} <span>·</span> {r.marketplace}</p></div></div></td>
              <td>{money(r.preco)}</td>
              <td><span className="score">{r.desejabilidade!=null&&<progress value={r.desejabilidade} max="100"/>}{r.desejabilidade??"—"}</span></td>
              <td>{r.confianca??"—"} <small>/ 100</small></td>
              <td><span className={"badge "+r.decisao}>{states[r.decisao]}</span></td>
              <td><ArrowUpRight size={17}/></td>
            </tr>)}</tbody></table>}
        </div>
        <footer><span>{data.total?fmt((page-1)*pageSize+1):0}–{fmt(Math.min(page*pageSize,data.total))} de {fmt(data.total)}</span>
          <div><Button size="icon" variant="outline" aria-label="Página anterior" disabled={loading||page===1} onClick={()=>setPage(page-1)}><ChevronLeft size={17}/></Button>
            <span>{page} / {Math.max(1,Math.ceil(data.total/pageSize))}</span>
            <Button size="icon" variant="outline" aria-label="Próxima página" disabled={loading||page*pageSize>=data.total} onClick={()=>setPage(page+1)}><ChevronRight size={17}/></Button></div></footer>
      </section>
      <p className="footnote"><Store size={15}/> Shopee · Preços da rodada, sem consulta ao marketplace.</p>
      </>}
    {detail&&<Detail r={detail} close={()=>setDetail(null)}/>}
  </Shell>
}
