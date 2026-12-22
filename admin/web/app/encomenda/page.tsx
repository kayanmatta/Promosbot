'use client'
import {useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {LOJA,useKwMotor} from '@/components/kw-motor'
import '../automacao/automation.css'

export default function Encomenda(){
  const {kw,msg,setMsg,load,post,ocupado}=useKwMotor()
  const [termoEnc,setTermoEnc]=useState('')
  const [relaxarEnc,setRelaxarEnc]=useState(true)
  const [carrossel,setCarrossel]=useState(false)
  const [precoMax,setPrecoMax]=useState('50')
  async function encomendaBuscar(){
    if(termoEnc.trim().length<2){setMsg('Digite o produto procurado.');return}
    setMsg('Buscando encomenda: '+termoEnc+'…')
    const r=await post('/api/kw-auto/encomenda',{termo:termoEnc.trim(),relaxar:relaxarEnc,carrossel,preco_max:carrossel&&precoMax?Number(precoMax.replace(',','.')):null})
    setMsg(r?.erro?String(r.erro):'Busca sob encomenda rodando; resultados aparecem abaixo.')
    void load()
  }
  async function encomendaAcao(rota:string,id:number,enviar=false){
    const r=await post(rota,{id,enviar})
    setMsg(r?.erro?String(r.erro):'Feito. Veja o log e os resultados abaixo.')
    void load()
  }
  async function limparBuscas(){
    if(!window.confirm('Apagar os resultados e o histórico de buscas sob encomenda? A fila de ofertas não é tocada.'))return
    const r=await post('/api/kw-auto/encomenda/limpar',{})
    setMsg(r?.erro?String(r.erro):'Buscas limpas.')
    void load()
  }
  async function copiarMensagem(texto:string){
    try{await navigator.clipboard.writeText(texto);setMsg('Mensagem copiada.')}
    catch{setMsg('Nao consegui copiar; selecione o texto manualmente.')}
  }
  return <Shell modulo="Busca sob encomenda" admin={kw?.admin} data={kw}>
    <div className="heading"><div><h1>Busca sob encomenda</h1>
      <p>Produto específico que o cliente pediu, fora da fila automática.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      {msg&&<p role="alert">{msg}</p>}
      {!kw?<p>Carregando motor…</p>:<>
      <div className="automation-row"><span>Automático</span><b>{kw.loop_ligado?'LIGADO':'Desligado'}{kw.rodando?' · '+kw.rodando+'…':''}</b></div>
      {ocupado&&<p role="status">⏳ Botões travados porque está rodando: {kw.rodando}… Espere terminar no log.</p>}
      <p>Produto que o cliente pediu: busca no Mercado Livre e na Amazon, ordena por preço final e marca quem está fora do filtro. No modo carrossel, só entra quem tem muitos vendidos, desconto alto e entrega Full comprovada, ordenado pelo gatilho de vendas.</p>
      <div className="kw-grade">
        <label>Produto procurado<input type="text" maxLength={80} value={termoEnc} onChange={e=>setTermoEnc(e.target.value)} placeholder="ex.: blender"/></label>
        <label>Relaxar filtro (mostrar fora do filtro marcado)<select value={String(relaxarEnc)} onChange={e=>setRelaxarEnc(e.target.value==='true')}><option value="true">Sim</option><option value="false">Não, só dentro do filtro</option></select></label>
        <label>Modo carrossel (gatilho de vendas + Full)<select value={String(carrossel)} onChange={e=>setCarrossel(e.target.value==='true')}><option value="false">Não, encomenda normal</option><option value="true">Sim: muitos vendidos + desconto alto + entrega Full</option></select></label>
        {carrossel&&<label>Preço máximo do carrossel (R$)<input type="text" inputMode="decimal" value={precoMax} onChange={e=>setPrecoMax(e.target.value)} placeholder="50"/></label>}
      </div>
      <p><button type="button" disabled={ocupado} onClick={encomendaBuscar}>🔎 Buscar encomenda</button>{' '}
      <button type="button" disabled={ocupado||!kw.encomenda} onClick={limparBuscas}>🗑️ Limpar buscas</button></p>
      {!kw.encomenda&&<p>Nenhuma busca sob encomenda ainda.</p>}
      {kw.encomenda&&<><p>Última encomenda: <b>{kw.encomenda.termo}</b> · {kw.encomenda.resultados.length} resultado(s)</p>
      {kw.encomenda.resultados.map(r=>
        <div className="kw-oferta" key={r.id}>
          <div><b>{r.titulo}</b><br/>
          <span>{r.preco_antigo&&<s>{r.preco_antigo}</s>} <b>{r.preco_final_texto}</b>{r.cupom?' com cupom '+r.cupom:''} · {LOJA[r.loja]??r.loja} · nota {r.nota??'-'} · {r.vendidos??'-'} vendidos</span><br/>
          {r.motivos.length>0&&<span>⚠️ Fora do filtro: {r.motivos.join('; ')}</span>}
          <span style={{display:'flex',gap:6,flexWrap:'wrap',marginTop:5}}>
            <button type="button" disabled={ocupado} onClick={()=>encomendaAcao('/api/kw-auto/encomenda/enfileirar',r.id)}>➕ Colocar na fila</button>
            <button type="button" disabled={ocupado} onClick={()=>encomendaAcao('/api/kw-auto/encomenda/preparar',r.id)}>🧾 Preparar mensagem</button>
            <button type="button" disabled={ocupado} onClick={()=>encomendaAcao('/api/kw-auto/encomenda/preparar',r.id,true)}>🚀 Postar no grupo</button>
            {r.mensagem&&<button type="button" onClick={()=>copiarMensagem(r.mensagem)}>📋 Copiar mensagem</button>}
          </span>
          {r.mensagem&&<pre className="kw-log">{r.mensagem}</pre>}
          </div>
        </div>)}</>}
      <h2>Log ao vivo</h2>
      <pre className="kw-log">{kw.log.join('\n')||'Sem registros ainda.'}</pre>
      </>}
    </section>
  </Shell>
}
