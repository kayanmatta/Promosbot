import {useEffect,useRef,useState} from "react"
import {Activity,X} from "lucide-react"
import {Button} from "@/components/ui/button"

type Mode={mode:string;attempts:number;ok:number;pause:number;failures:number;outcome:string;code?:string}
type Stats={
  coverage?:{stamp:number;mode:string;state:string;counts:Record<string,number>;reasons:Record<string,number>;
    combinations:Record<string,number>;categories:Record<string,{identificados:number;relevantes?:number}>}
  now:number;interval:number;strategy:string;automatic:boolean;next_at:number|null;schedule_error?:string;degraded:boolean
  last_success:number;last_failure:number;used:number;limit:number|null;paused:Record<string,number>
  running?:{route_mode:string;market:string;started:number;term?:string;done:number;total:number;automatic:boolean}
  completed:number;total:number;cycle:number;categories:{name:string;count:number}[]
  size:number;counts?:{created:number;updated:number;duplicates:number;rejected:number;excluded:number}
  trend:{stamp:number;size:number}[];modes:Mode[]
  attempts:{stamp:number;mode:string;page:number;size:number;category?:string;outcome:string;code?:string;ms:number}[]
  logs:{stamp:number;first?:number;last?:number;streak?:number;resume?:number;following?:number;mode:string;term?:string;automatic:boolean|null;pages?:number;state?:string;reason?:string;returned?:number;done?:number;created?:number;updated?:number;duplicates?:number;discarded?:number}[]
}
const labels:Record<string,string>={aguardando_cache:"Aguardando renovação do cache ou novas páginas",orcamento:"Orçamento esgotado",limite_remoto:"Limite da Shopee",ocupado:"Outra consulta em andamento",pausa_modalidade:"Modalidades em pausa",keyword_sales:"Termo por vendas",keyword:"Palavra-chave",popular:"Melhor desempenho",recommended:"Recomendações",
  category:"Categoria",category_sales:"Categoria por vendas",shop:"Produtos da loja",shops:"Lojas",item:"Anúncio por ID",campaigns:"Campanhas",
  done:"Concluída",partial:"Parcial",ok:"Sucesso",empty:"Vazia",cached:"Cache",error:"Falha",graphql:"GraphQL",http:"HTTP",global:"Geral"}
const label=(s:string)=>labels[s]??s.replaceAll("_"," ")
const stages:Record<string,string>={qualidade:"Rejeitados por nota",obsolescencia:"Rejeitados por obsolescência",
  incompletos:"Evidências incompletas",qualificadas:"Oportunidades comprovadas"}
const date=(n:number)=>n?new Date(n*1000).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"medium"}):"—"
const left=(end:number,now:number)=>new Date(Math.max(0,Math.ceil(end-now))*1000).toISOString().slice(11,19)

export function Health({get,close}:{get:(path:string,signal:AbortSignal)=>Promise<Stats>;close:()=>void}){
  const ref=useRef<HTMLDialogElement>(null)
  const [data,set]=useState<Stats>()
  const [error,fail]=useState(false)
  const [now,tick]=useState(0)
  useEffect(()=>{
    if(!ref.current?.open)ref.current?.showModal()
    const c=new AbortController()
    let timer:ReturnType<typeof setTimeout>,offset=0
    const clock=setInterval(()=>tick(Math.floor(Date.now()/1000)+offset),1000)
    async function poll(){
      try{
        const stats=await get("/health",c.signal)
        if(c.signal.aborted)return
        offset=stats.now-Math.floor(Date.now()/1000)
        tick(stats.now);set(stats);fail(false)
      }catch{if(!c.signal.aborted)fail(true)}
      if(!c.signal.aborted)timer=setTimeout(poll,5000)
    }
    poll()
    return ()=>{c.abort();clearInterval(clock);clearTimeout(timer)}
  },[get])
  const d=data,r=d?.running,c=d?.counts
  const seen=d?.categories.filter(a=>a.count>0)??[]
  const peak=Math.max(1,...(d?.trend.map(t=>t.size)??[]))
  return <dialog className="ops" ref={ref} onClose={close} aria-label="Saúde da API">
    <header><Activity size={21}/><h2>Saúde da API</h2><span>Shopee</span>
      <Button variant="ghost" size="icon" aria-label="Fechar saúde" onClick={()=>ref.current?.close()}><X/></Button></header>
    <div className="ops-body">
    {error&&<p role="alert">Leitura local indisponível. Os dados exibidos podem estar desatualizados.</p>}
    {!d&&!error&&<p>Carregando atividade…</p>}
    {d&&<>
      <div className="ops-row"><b className={d.automatic?"on":""}>Descoberta automática {d.automatic?"ativa":"desativada"}</b>
        <span>Atualizado às {date(d.now).slice(-8)} · leitura local a cada 5 s</span></div>
      {d.strategy==="adaptive"&&<section>
        <div className="ops-row"><h3>Estratégia adaptativa</h3><b>Intervalo configurado · {d.interval} s</b></div>
        <p>Uma busca por vez. Prioridade para rotas saudáveis e termos pendentes. Resultados repetidos espaçam novas buscas. A publicação tem agenda independente.</p>
      </section>}
      {!d.automatic&&<p>Inicie o servidor com <code>--sources --auto</code> para executar a rotação em segundo plano.</p>}
      {d.schedule_error&&<p>Último agendamento · {label(d.schedule_error)}</p>}
      <div className="ops-kpis">
        <div>Em execução<strong>{r?label(r.route_mode):"Nenhuma"}</strong>{r&&<small>{r.market} · {r.automatic?"automática":"manual"} {r.term} · {r.done}/{r.total} páginas · desde {date(r.started)}</small>}</div>
        <div>Próxima busca<strong>{d.next_at?left(d.next_at,now):"Sem agenda"}</strong>{d.next_at&&date(d.next_at)}</div>
        <div>Requisições na última hora<strong>{d.used} / {d.limit??"—"}</strong>{d.limit==null?"Limite indisponível":Math.max(0,d.limit-d.used)+" restantes"}</div>
      </div>
      <section><div className="ops-row"><h3>Rotação {d.cycle}</h3><b>{d.completed} / {d.total} consultas</b></div>
        <progress value={d.completed} max={d.total} aria-label="Consultas concluídas"/>
        <p>Três termos por categoria. Só contam buscas automáticas completas desde a ativação desta medição, inclusive vazias.</p>
        <details><summary>{seen.length} categorias consultadas · {d.categories.length-seen.length} ainda sem consulta concluída</summary>
          <div className="ops-tags">{d.categories.map(a=><span className={a.count?"on":""} key={a.name}>{a.name} · {a.count}/3</span>)}</div>
        </details>
      </section>
      <section><div className="ops-row"><h3>Catálogo da API</h3><b>{d.size} anúncios internos</b></div>
        <p>Inclui auditoria. Contagens por consulta nas últimas 24 h, com repetições possíveis entre buscas.</p>
        <div className="ops-counts">{Object.entries({"Novos":c?.created,"Atualizados":c?.updated,"Duplicados":c?.duplicates,"Rejeitados":c?.rejected,"Fora do recorte":c?.excluded}).map(([k,v])=><div key={k}><strong>{v??"—"}</strong>{k}</div>)}</div>
        {d.trend.length?<><div className="ops-chart">{d.trend.map((t,i)=><div key={i} title={date(t.stamp)+" · "+t.size}><svg viewBox="0 0 10 60" preserveAspectRatio="none"><rect x="0" y={60-60*t.size/peak} width="10" height={60*t.size/peak}/></svg></div>)}</div>
          <p>{date(d.trend[0].stamp)} · {d.trend[0].size} → {d.size} agora · até 24 leituras nas últimas 24 h</p></>:<p>Evolução disponível após a próxima leitura direta.</p>}
      </section>
      <section><h3>Cobertura comercial · última consulta de produtos</h3>
        {!d.coverage?<p>Sem diagnóstico nas últimas 24 horas.</p>:<>
          <p>{label(d.coverage.mode)} · {label(d.coverage.state)} · {date(d.coverage.stamp)}</p>
          <div className="ops-tags">{Object.entries(d.coverage.counts).map(([key,n])=>
            <span key={key}>{stages[key]??label(key)} · {n}</span>)}</div>
          <p>Cada ID conta uma vez por indicador. Um anúncio pode ter vários bloqueios. Falta de evidência não indica baixa qualidade.</p>
          <details><summary>Bloqueios e combinações</summary>
            {Object.entries(d.coverage.reasons).map(([reason,n])=><p key={reason}>{n} · {label(reason)}</p>)}
            <h4>Simultâneos</h4>
            {Object.entries(d.coverage.combinations).map(([reason,n])=><p key={reason}>{n} · {label(reason)}</p>)}
          </details>
          <details><summary>Relevantes por categoria</summary>
            {Object.entries(d.coverage.categories).map(([name,c])=><p key={name}>{name} · {c.relevantes??0} de {c.identificados}</p>)}
          </details>
        </>}
      </section>
      <section><h3>Saúde por modalidade · 24 h</h3>
        <div className="ops-row"><span>Último sucesso · {date(d.last_success)}</span><span>Última falha registrada · {date(d.last_failure)}</span></div>
        {d.paused.global>now&&<b>Pausa geral · {left(d.paused.global,now)}</b>}
        <div className="ops-scroll"><table><thead><tr><th>Modalidade</th><th>Sucessos</th><th>Última resposta</th><th>Circuito</th></tr></thead>
        <tbody>{d.modes.map(m=><tr key={m.mode}><td>{label(m.mode)}</td><td>{m.attempts?m.ok+"/"+m.attempts+" · "+Math.round(100*m.ok/m.attempts)+"%":"—"}</td>
          <td>{label(m.outcome)} {m.code}</td><td>{m.pause>now?"Pausa "+left(m.pause,now):m.pause?"Aguarda teste":m.failures?"Instável":"Normal"}</td></tr>)}</tbody></table></div>
        <p>Até 5.000 tentativas registradas. Respostas vazias válidas contam como sucesso técnico.</p>
      </section>
      <section><h3>Últimas consultas · 24 h</h3>
        {!d.logs.length&&<p>Nenhuma consulta registrada.</p>}
        {d.logs.map((l,i)=><article key={i}><b>{label(l.mode)} {l.term}</b> · {l.automatic==null?"Origem não registrada":l.automatic?"Automática":"Manual"} · {date(l.stamp)}
        <p>{l.state?label(l.state):"Registro anterior"} {l.reason&&label(l.reason)} · {l.returned??"—"} retornos · {l.done??"—"} registros {l.pages&&"· até "+l.pages+" pág."}</p>
        {l.first!=null&&<p>Páginas {l.first}–{l.last}{l.following&&l.following>1?" · continuação prevista na página "+l.following:""}
          {!!l.streak&&l.resume&&" · conjunto repetido "+l.streak+"× · nova tentativa a partir de "+date(l.resume)}</p>}
        {l.created!=null&&<p>{l.created} novos · {l.updated} atualizados · {l.duplicates} duplicados · {l.discarded} descartados</p>}</article>)}
      </section>
      <details><summary>Últimas tentativas HTTP e erros ({d.attempts.length})</summary>
        {d.attempts.map((a,i)=><article key={i}>{date(a.stamp)} · {label(a.mode)} {a.category} · pág. {a.page} · limite {a.size} · {a.ms} ms · <b>{label(a.outcome)} {a.code}</b></article>)}
      </details>
    </>}
    </div>
  </dialog>
}
