'use client'
import {FormEvent, useEffect, useRef, useState} from 'react'
import {ArrowLeft, ArrowRight, ChevronRight, Inbox, Plus, ShieldCheck, X} from 'lucide-react'
import {Shell} from '@/components/shell'
import {post} from '@/lib/utils'
import './radar.css'

const markets:Record<string,string> = {shopee:'Shopee',mercadolivre:'Mercado Livre',amazon:'Amazon',kabum:'KaBuM / Awin'}
const sources:Record<string,string> = {manual:'Cadastro manual',externa:'Fonte externa declarada (não verificada)',watchlist:'Watchlist',campanha:'Campanha oficial',descoberta:'Descoberta automática'}
const groups: [string, [string,string,string?][]][] = [
  ['Entrada rápida', [['market','Marketplace *'],['fonte','Origem declarada'],['nome','Título do produto *'],['preco','Preço atual (R$)','decimal'],['categoria','Categoria comercial'],['recebido_link','Link recebido (não verificado)','url'],['original','URL original','url'],['anuncio','ID do anúncio'],['observado','Observado em (hora local)','datetime-local']]],
  ['Produto e variações', [['marca','Marca'],['modelo','Modelo'],['subcategoria','Subcategoria'],['unidades','Unidades no kit','numeric'],['variante','Variações e opção do preço'],['imagem','URL de imagem autorizada','url']]],
  ['Preço, cupom e afiliado', [['referencia','Referência informada (R$)','decimal'],['frete','Frete conhecido (R$)','decimal'],['cupom','Cupom ou resgate'],['condicoes','Condições do cupom'],['pagamento','Condições de pagamento'],['pix','Preço Pix (R$)','decimal'],['preco_cupom','Preço com cupom (R$)','decimal'],['prova_cupom','Evidência de elegibilidade do cupom'],['afiliado','Link oficial de afiliado','url']]],
  ['Vendedor e evidências', [['vendedor','Nome do vendedor'],['comprovante_loja','Evidência de loja oficial'],['nota','Nota de 0 a 5','decimal'],['avaliacoes','Número de avaliações','numeric'],['vendas','Vendas informadas','numeric'],['natureza','Natureza da oferta'],['condicao','Condição'],['disponibilidade','Disponibilidade'],['prova_comercial','Evidência de qualidade e oportunidade'],['prova_afiliado','Conferência do link afiliado'],['notas','Observações administrativas']]]
]
type Fields = Record<string,string>
type BatchRow = {numero:number;campos:Fields;avisos:string[];importavel:boolean}
const displayField=(k:string,v:string)=>k==='market'?(markets[v]??v):['preco','referencia'].includes(k)?Number(v).toLocaleString('pt-BR',{style:'currency',currency:'BRL'}):v
type Entry = {id:string;revision:string;entrada:Record<string,string|boolean> & {market:string;categoria:string;fonte:string;autorizada:boolean};nome:string;valor:string|null;faltam:string[];versao:number;criado_por:string;editado_por:string;recebido:number;atualizado:number;linked:boolean}
type Page = {admin:string;total:number;items:Entry[];categories:string[]}
const date = (stamp:number)=>new Date(stamp*1000).toLocaleString('pt-BR')
function local(value:string){
  const d=new Date(value)
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19)
}

export default function Radar(){
  const [data,setData]=useState<Page>()
  const [page,setPage]=useState(1)
  const [tick,reload]=useState(0)
  const [failure,fail]=useState('')
  const [notice,notify]=useState('')
  const [error,setError]=useState('')
  const [busy,saving]=useState(false)
  const [interpreting,setInterpreting]=useState(false)
  const [raw,setRaw]=useState('')
  const [warnings,setWarnings]=useState<string[]>([])
  const [suggestion,setSuggestion]=useState<Fields>({})
  const [batchRaw,setBatchRaw]=useState('')
  const [batchRows,setBatchRows]=useState<BatchRow[]>([])
  const [chosen,setChosen]=useState<number[]>([])
  const [outcomes,setOutcomes]=useState<Record<number,string>>({})
  const [batchBusy,setBatchBusy]=useState(false)
  const [batchError,setBatchError]=useState('')
  const batchDialog=useRef<HTMLDialogElement>(null)
  async function previewBatch(){
    if(batchBusy||!batchRaw.trim())return
    setBatchBusy(true);setBatchError('');setBatchRows([]);setChosen([]);setOutcomes({})
    try{
      const res=await post('/api/radar/batch',{text:batchRaw})
      if(res.status===401)return location.replace('/login')
      if(!res.ok)throw Error()
      setBatchRows((await res.json()).items)
    }catch{setBatchError('Não foi possível interpretar o lote. Confira os separadores e limites.')}
    finally{setBatchBusy(false)}
  }
  async function importBatch(){
    if(batchBusy||!chosen.length)return
    setBatchBusy(true);setBatchError('')
    try{
      for(const row of batchRows.filter(r=>r.importavel&&chosen.includes(r.numero)&&!outcomes[r.numero])){
        try{
          const res=await post('/api/radar',row.campos)
          if(res.status===401){location.replace('/login');break}
          const message=res.ok?'Salva para revisão':res.status===409?'Conflito: já cadastrada ou na descoberta':res.status===422?'Dados inválidos':'Não confirmada; confira a lista antes de repetir'
          setOutcomes(o=>({...o,[row.numero]:message}))
          if(!res.ok&&![409,422].includes(res.status))break
        }catch{setOutcomes(o=>({...o,[row.numero]:'Não confirmada; confira a lista antes de repetir'}));break}
      }
    }finally{setChosen([]);setBatchBusy(false);setPage(1);reload(t=>t+1)}
  }
  const formRef=useRef<HTMLFormElement>(null)
  const [edit,select]=useState<Entry>()
  const [confirmed,setConfirmed]=useState(false)
  const [copyStatus,setCopyStatus]=useState('')
  const [version,reset]=useState(0)
  const [pilotMessage,setPilotMessage]=useState('')
  const [pilotState,setPilotState]=useState('')
  const [target,setTarget]=useState('')
  const [price,setPrice]=useState('')
  const [variant,setVariant]=useState('')
  const [proof,setProof]=useState('')
  const [available,setAvailable]=useState(false)
  async function pilot(action:string){
    if(!edit||busy||!target)return
    saving(true);setCopyStatus('')
    const body={action,key:edit.id,market:edit.entrada.market,revision:edit.revision,destino:target,
      confirmado:confirmed,disponivel:available,preco:price,variante:variant,evidencia:proof}
    try{
      const r=await post('/api/radar/pilot',body)
      const result=await r.json()
      if(r.status===401)return location.replace('/login')
      if(!r.ok){if(r.status===409)setPilotState('');setCopyStatus(typeof result.detail==='string'?result.detail:'Confira os dados.');return}
      if(result.message)setPilotMessage(result.message)
      setPilotState(result.state==='preview'?(result.reservation??'preview'):result.state)
      if(action==='approve'){setAvailable(false);setPrice('');setVariant('');setProof('')}
      if(action==='copy'){
        await navigator.clipboard.writeText(result.message)
        const ack=await post('/api/radar/pilot',{...body,action:'copied'})
        setCopyStatus(ack.ok?'Mensagem copiada.':'Mensagem copiada. Registro administrativo pendente.')
      }else setCopyStatus(({approved:'Versão aprovada por dez minutos.',PROCESSING:'Reserva simulada registrada.',FAILED:'Falha simulada registrada.',UNKNOWN:'Resultado incerto registrado.',SENT:'Simulação concluída localmente.',preview:'Prévia da versão salva. Reserva simulada: '+(result.reservation??'nenhuma')} as Record<string,string>)[result.state])
    }catch{setCopyStatus('Operação sem confirmação. Confira o estado antes de repetir.')}
    finally{saving(false)}
  }
  const dialog=useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const ctrl=new AbortController()
    fail('')
    fetch('/api/radar?page='+page,{cache:'no-store',signal:AbortSignal.any([ctrl.signal,AbortSignal.timeout(15000)])})
      .then(async r=>{
        if(r.status===401) return location.replace('/login')
        if(!r.ok) throw Error()
        const result=await r.json()
        if(!ctrl.signal.aborted)setData(result)
      }).catch(()=>{if(!ctrl.signal.aborted)fail('Não foi possível carregar o Radar.')})
    return ()=>ctrl.abort()
  },[page,tick])
  function open(entry?:Entry){
    setPilotState('');setPilotMessage('');setTarget('');setPrice('');setVariant('');setProof('');setAvailable(false);setConfirmed(false);setCopyStatus('');select(entry); reset(n=>n+1);setError('');notify('');setRaw('');setWarnings([]);setSuggestion({})
    dialog.current?.showModal()
    dialog.current?.scrollTo(0,0)
    requestAnimationFrame(()=>dialog.current?.querySelector<HTMLInputElement>('input[name=nome]')?.focus())
  }
  async function parseOffer(){
    if(busy||interpreting||!raw.trim())return
    setInterpreting(true);setWarnings([]);setSuggestion({});setError('')
    try{
      const res=await post('/api/radar/interpret',{text:raw})
      if(res.status===401)return location.replace('/login')
      if(!res.ok)throw Error()
      const result=await res.json()
      setSuggestion(result.campos);setWarnings(result.avisos)
    }catch{setWarnings(['Não foi possível interpretar. Confira o texto e os links.'])}
    finally{setInterpreting(false)}
  }
  function applySuggestion(){
    const form=formRef.current
    if(!form||edit||busy||interpreting)return
    const keys=['market','nome','preco','referencia','original','anuncio','cupom','pagamento','recebido_link','categoria','marca','modelo']
    const market=form.elements.namedItem('market') as HTMLSelectElement
    const occupied=keys.some(key=>key!=='market'&&!!(form.elements.namedItem(key) as HTMLInputElement)?.value)
    if(occupied&&suggestion.market&&market.value!==suggestion.market){
      setWarnings(w=>[...w,'Marketplace diferente: abra uma nova ficha para evitar misturar ofertas.']);return
    }
    if(!occupied&&suggestion.market)market.value=suggestion.market
    const skipped:string[]=[]
    for(const key of keys.filter(k=>k!=='market')){
      const field=form.elements.namedItem(key) as HTMLInputElement|null
      if(!field||!suggestion[key])continue
      if(field.value){if(field.value!==suggestion[key])skipped.push(key);continue}
      field.value=suggestion[key]
      field.closest('details')?.setAttribute('open','')
    }
    setWarnings(w=>[...w,'Sugestões aplicadas somente aos campos vazios. Revise a origem e as condições.',...(skipped.length?['Campos preservados: '+skipped.join(', ')]:[])])
    setSuggestion({})
  }
  async function archiveEntry(){
    if(!edit||busy||interpreting)return
    if(!window.confirm('Arquivar somente esta oportunidade? '+edit.nome+' · '+(edit.valor??'Preço pendente')))return
    saving(true);setError('')
    try{
      const res=await post('/api/radar/archive',{market:edit.entrada.market,key:edit.id,revision:edit.revision})
      if(res.status===401)return location.replace('/login')
      if(res.status===409)return setError('Ficha alterada. Feche e atualize a lista.')
      if(!res.ok)throw Error()
      dialog.current?.close();notify('Oportunidade arquivada. Histórico preservado.');setPage(1);reload(t=>t+1)
    }catch{setError('Não foi possível confirmar o arquivamento. Confira a lista.')}
    finally{saving(false)}
  }
  async function save(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(busy||interpreting)return
    const values=Object.fromEntries(new FormData(e.currentTarget)) as Fields
    if(values.observado) values.observado=new Date(values.observado).toISOString()
    saving(true);setError('')
    try{
      const res=await post('/api/radar',{...values,autorizada:!!values.autorizada,key:edit?.id,revision:edit?.revision})
      if(res.status===401)return location.replace('/login')
      if(res.status===413)return setError('Dados muito longos. Reduza as URLs ou observações.')
      if(res.status===409)return setError((await res.json()).detail)
      if(res.status===422)return setError('Confira ID, data, preços e links oficiais. Use apenas texto simples sem segredos.')
      if(!res.ok)throw Error()
      const response=await res.json()
      dialog.current?.close()
      notify('Ficha salva para revisão.'+(response.similar?' Há outro anúncio com o mesmo título. Compare as variantes.':''))
      setData(undefined);setPage(1);reload(t=>t+1)
    }catch{setError('Não foi possível confirmar. Confira a lista antes de reenviar.')}
    finally{saving(false)}
  }
  const options:Record<string,Record<string,string>>={market:markets,fonte:sources,natureza:{'':'Selecione',real:'Real',ficticia:'Fictícia'},condicao:{'':'Desconhecida',novo:'Novo',usado:'Usado',recondicionado:'Recondicionado'},disponibilidade:{'':'Desconhecida',disponivel:'Disponível',indisponivel:'Indisponível'},categoria:Object.fromEntries((data?.categories??[]).map(c=>[c,c]))}
  return (<Shell radar admin={data?.admin} data={data}><section className="radar">
    <div className="heading"><div><h1>Radar de Ofertas</h1><p><ShieldCheck size={16}/>Entrada manual · Revisão obrigatória antes de qualquer envio</p></div>
      <button className="r-primary" disabled={!data} onClick={()=>open()}><Plus size={18}/>Nova oportunidade</button>
      <button className="r-primary" disabled={!data} onClick={()=>batchDialog.current?.showModal()}>Importar lote</button></div>
    {notice&&<p role="status">{notice}</p>}
    {failure?<p role="alert">{failure} <button onClick={()=>reload(n=>n+1)}>Tentar novamente</button></p>:!data?<p role="status">Carregando oportunidades…</p>:
    <div className="panel">
      <div className="panel-title"><h2>Caixa de entrada · {data.total}</h2></div>
      {!data.total&&<div className="r-empty"><Inbox size={36}/><h2>Seu Radar está vazio</h2><p>Comece com o marketplace e o título. Complete as evidências depois.</p></div>}
      {data.items.map(item=><button className="r-row" key={item.id} onClick={()=>open(item)}>
        <span><small>{markets[item.entrada.market]} · {item.entrada.categoria||'Sem categoria'}</small>
          <b>{item.nome}</b><small>{item.entrada.fonte==='manual'?'Cadastro manual':'Manual · '+sources[item.entrada.fonte]} · {date(item.atualizado)}{item.linked?' · Mesmo ID na descoberta':''}</small></span>
        <strong>{item.valor??'Preço pendente'}</strong>
        <span><b className="r-tag">{item.faltam.length?'Aguardando complementação':'Aguardando validação'}</b>
          <small>{item.faltam.length?'Falta informar: '+item.faltam.join(', '):'Procedência insuficiente'}</small></span>
        <ChevronRight size={18}/></button>)}
      {data.total>12&&<footer><button aria-label="Anterior" disabled={page===1} onClick={()=>{setData(undefined);setPage(page-1)}}><ArrowLeft/></button>
      Página {page} de {Math.ceil(data.total/12)}<button aria-label="Próxima" disabled={page*12>=data.total} onClick={()=>{setData(undefined);setPage(page+1)}}><ArrowRight/></button></footer>}
    </div>}
    <dialog ref={batchDialog} aria-labelledby="batch-title" onCancel={e=>{if(batchBusy)e.preventDefault()}}>
      <div className="r-batch"><header><h2 id="batch-title">Importar ofertas em lote</h2><button type="button" aria-label="Fechar" disabled={batchBusy} onClick={()=>batchDialog.current?.close()}><X/></button></header>
      <p>Separe cada oferta por uma linha contendo apenas ---. Até 20 ofertas de fontes autorizadas. Não inclua credenciais.</p>
      <textarea aria-label="Ofertas do lote" rows={7} maxLength={24000} value={batchRaw} disabled={batchBusy} onChange={e=>{setBatchRaw(e.target.value);setBatchRows([]);setChosen([]);setOutcomes({})}}/>
      <button className="r-primary" disabled={batchBusy||!batchRaw.trim()} onClick={previewBatch}>Interpretar lote</button>
      {batchError&&<p role="alert">{batchError}</p>}
      {batchRows.map(row=><div className="r-preview" key={row.numero}>
        <label><input type="checkbox" disabled={batchBusy||!row.importavel||!!outcomes[row.numero]} checked={chosen.includes(row.numero)} onChange={e=>setChosen(c=>e.target.checked?[...c,row.numero]:c.filter(n=>n!==row.numero))}/> {row.numero}. {row.campos.nome||'Entrada pendente'}</label>
        {Object.entries(row.campos).filter(([k])=>!['nome','fonte'].includes(k)).map(([k,v])=><p key={k}>{groups.flatMap(([,fields])=>fields).find(([key])=>key===k)?.[1]??k}: {displayField(k,v)}</p>)}
        {row.avisos.map((w,i)=><small key={i}>{w}</small>)}
        {outcomes[row.numero]&&<p role="status">{outcomes[row.numero]}</p>}
      </div>)}
      <button className="r-primary" disabled={batchBusy||!chosen.length} onClick={importBatch}>Salvar {chosen.length} selecionada(s) para revisão</button>
      </div>
    </dialog>
    <dialog ref={dialog} aria-labelledby="r-title" onCancel={e=>{if(busy||interpreting)e.preventDefault()}}>
      <form ref={formRef} key={version} onSubmit={save} autoComplete="off">
      <header><h2 id="r-title">{edit?'Ficha da oportunidade':'Nova oportunidade'}</h2>
        <button aria-label="Fechar" type="button" disabled={busy||interpreting} onClick={()=>dialog.current?.close()}><X/></button></header>
      {!edit&&<div className="r-import">
        <label htmlFor="r-input">Mensagem ou link de oferta</label>
        <textarea id="r-input" value={raw} maxLength={4000} rows={5} disabled={interpreting||busy} onChange={e=>{setRaw(e.target.value);setSuggestion({});setWarnings([])}} placeholder="Cole uma oferta de fonte autorizada. Não inclua credenciais."/>
        <button type="button" className="r-primary" disabled={busy||interpreting||!raw.trim()} onClick={parseOffer}>{interpreting?'Interpretando…':'Interpretar oferta'}</button>
        {Object.keys(suggestion).length>0&&<div className="r-preview"><p>Sugestões não verificadas:</p>
          {Object.entries(suggestion).filter(([k])=>k!=='fonte').map(([k,v])=><p key={k}>{groups.flatMap(([,fields])=>fields).find(([key])=>key===k)?.[1]??k}: {displayField(k,v)}</p>)}
          <button type="button" className="r-primary" disabled={busy||interpreting} onClick={applySuggestion}>Preencher campos vazios</button></div>}
        {warnings.length>0&&<div role="status">{warnings.map((w,i)=><p key={i}>{w}</p>)}</div>}
      </div>}
      {edit&&<div className="r-preview"><small>Prévia da versão salva · Dados manuais sem verificação</small>
        <h3>{edit.nome} · {edit.valor??'Preço pendente'}</h3>
        {edit.entrada.cupom&&<p>Cupom pendente de validação. Nenhum desconto aplicado.</p>}
        <p>Recebida por {edit.criado_por} em {date(edit.recebido)} · Versão {edit.versao} por {edit.editado_por}</p>
        <p>Em revisão · {edit.faltam.length?'Falta informar: '+edit.faltam.join(', '):'Validação pendente'} · {edit.entrada.afiliado?'Atribuição não verificada':'Sem link afiliado'}</p></div>}
      {edit&&<details open><summary>Preparar publicação supervisionada</summary>
        <div className="r-pilot">
          <p>Versão salva · conferência manual · nenhuma mensagem real será enviada.</p>
          <ol className="r-pilot-steps" aria-label="Etapas da publicação">
            {['Validação','Prévia','Reconferência','Entrega'].map((step,i)=><li key={step} aria-current={i===(!pilotState?0:pilotState==='preview'?1:pilotState==='approved'?2:3)?'step':undefined}>{i+1}. {step}</li>)}
          </ol>
          <div className="r-grid"><label className="r-wide">Destino<select disabled={busy||!!pilotState} value={target} onChange={e=>setTarget(e.target.value)}><option value="">Selecione</option><option value="simulado">Simulado local</option></select></label></div>
          <button className="r-primary" type="button" disabled={busy||!target} onClick={()=>pilot('preview')}>Consultar estado e preparar prévia</button>
          {pilotMessage&&<label className="r-pilot-field">Prévia da mensagem<textarea readOnly aria-label="Prévia do piloto" value={pilotMessage} rows={7}/></label>}
          {pilotState==='preview'&&<section className="r-pilot-stage"><h3>Confirmação comercial</h3>
            <label className="r-pilot-check"><input type="checkbox" disabled={busy} checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>Confirmo a oferta real, procedência, qualidade, oportunidade, atribuição, condições e destino simulado.</label>
            <button className="r-primary" type="button" disabled={busy||!confirmed} onClick={()=>pilot('approve')}>Aprovar versão salva</button>
          </section>}
          {pilotState==='approved'&&<section className="r-pilot-stage"><h3>Reconferência manual</h3><p>A aprovação vale dez minutos. Confira a mesma opção no vendedor.</p>
            <div className="r-grid">
              <label>Preço normal reconferido<input disabled={busy} value={price} onChange={e=>setPrice(e.target.value)} inputMode="decimal"/></label>
              <label>Variante reconferida<input disabled={busy} value={variant} onChange={e=>setVariant(e.target.value)}/></label>
              <label className="r-wide">Evidência da reconferência<input disabled={busy} value={proof} onChange={e=>setProof(e.target.value)} maxLength={240}/></label>
            </div>
            <label className="r-pilot-check"><input type="checkbox" disabled={busy} checked={available} onChange={e=>setAvailable(e.target.checked)}/>Conferi agora estoque, preços e condições desta opção no vendedor.</label>
            <button className="r-primary" type="button" disabled={busy||!available||!confirmed||!price.trim()||!variant.trim()||proof.trim().length<8} onClick={()=>pilot('reserve')}>Reservar no simulador</button>
          </section>}
          {pilotState==='PROCESSING'&&<section className="r-pilot-stage"><h3>Entrega reservada no simulador</h3>
            <button className="r-primary" type="button" disabled={busy} onClick={()=>pilot('copy')}>Copiar mensagem</button>
            <button className="r-secondary" type="button" disabled={busy} onClick={()=>pilot('simulated')}>Concluir simulação local</button>
            <button className="r-secondary" type="button" disabled={busy} onClick={()=>pilot('failed')}>Registrar falha simulada</button>
            <button className="r-secondary" type="button" disabled={busy} onClick={()=>pilot('unknown')}>Registrar resultado incerto</button>
          </section>}
          {['SENT','FAILED','UNKNOWN'].includes(pilotState)&&<p className="r-pilot-result">{({SENT:'Simulação concluída. Nenhum envio real.',FAILED:'Falha simulada registrada.',UNKNOWN:'Resultado incerto. Não repita a entrega.'} as Record<string,string>)[pilotState]}</p>}
          {copyStatus&&<p role="status" className="r-pilot-result">{copyStatus}</p>}
        </div></details>}
      <p>* Obrigatório. Valores em reais, sem separador de milhar. Deixe em branco o que desconhece. Dados e links ficam pendentes de verificação.</p>
      {groups.map(([title,fields],i)=><details key={title} open={!i||!!edit}>
        <summary>{title}</summary><div className="r-grid">{fields.map(([key,label,type])=>{
          const value=String(edit?.entrada[key]??'')
          return <label key={key} className={key==='nome'||type==='url'?'r-wide':''}>{label}
            {options[key]?<select name={key} disabled={!!edit&&key==='market'} defaultValue={value||undefined}>
              {key==='categoria'&&<option value="">Sem classificação</option>}
              {Object.entries(options[key]).map(([code,name])=><option key={code} value={code}>{name}</option>)}</select>:
            <input name={key} maxLength={key==='nome'?180:type==='url'?1200:400} required={key==='nome'}
              type={type==='url'||type==='datetime-local'?type:'text'} step={type==='datetime-local'?1:undefined}
              inputMode={type==='decimal'||type==='numeric'?type:undefined}
              defaultValue={value&&key==='observado'?local(value):value}/>}</label>})}
            {i===1&&<label className="r-wide"><input type="checkbox" name="autorizada" defaultChecked={edit?.entrada.autorizada}/> Tenho autorização para usar a imagem. Nenhuma imagem será baixada.</label>}
        </div></details>)}
      {edit&&<input type="hidden" name="market" value={edit.entrada.market}/>}
      <div className="r-actions">{error&&<p role="alert">{error}</p>}
        {edit&&<button type="button" disabled={busy||interpreting} onClick={archiveEntry}>Arquivar oportunidade</button>}
        <button className="r-primary" disabled={busy||interpreting}>{busy?'Salvando…':edit?'Salvar alterações':'Salvar para revisão'}</button></div>
      </form>
    </dialog>
  </section></Shell>
  )
}
