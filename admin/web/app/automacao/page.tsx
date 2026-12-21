'use client'
import {useEffect,useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {CuradoriaChips,CuradoriaDetalhe,CriteriosCuradoria,EstadoCuradoria,PrioridadeCuradoria} from '@/components/modulos'
import './automation.css'

type KwOferta={id:number;titulo:string;preco:string;preco_antigo:string;desconto:number;nota:number|null;vendidos:number|null;tem_imagem:boolean;categoria:string;prioridade:string;marca:string;score:number;estado_curadoria?:EstadoCuradoria|string|null;faixa_curadoria?:string|null;prioridade_curadoria?:PrioridadeCuradoria|string|null;score_minimo?:number|null;criterios_curadoria?:CriteriosCuradoria|null;desconto_min_categoria?:number|null;status?:string;cupom:string;link:string;loja:string;fonte_grupo?:string;chamada_grupo?:string}
type KwCfg={intervalo_minutos:number;hora_inicio:number;hora_fim:number;desconto_min:number;nota_min:number;vendidos_min:number;limite_dia:number;exigir_qualidade:boolean;usar_amazon:boolean;usar_shopee:boolean;usar_ofertas_grupo:boolean;busca_propria_complemento:boolean;fontes_busca:string}
type KwEstado={admin:string;status:{pendentes:number;fila:Record<string,number>;whatsapp_configurado:boolean;tag_amazon_configurada:boolean;shopee_feed_configurado:boolean};rodando:string|null;loop_ligado:boolean;ultimo_resultado:string;log:string[];buscas:string[];cfg:KwCfg;fila:KwOferta[]}

const LOJA:Record<string,string>={mercadolivre:'Mercado Livre',amazon:'Amazon',shopee:'Shopee'}

export default function Automation(){
  const [kw,setKw]=useState<KwEstado|null>(null)
  const [cfg,setCfg]=useState<KwCfg|null>(null)
  const [msg,setMsg]=useState('')
  const [confirmando,setConfirmando]=useState<{nome:string;texto:string}|null>(null)
  async function load(){
    try{
      const res=await fetch('/api/kw-auto',{cache:'no-store'})
      if(res.status===401){window.location.replace('/login');return}
      if(!res.ok)throw new Error()
      const d=await res.json() as KwEstado
      setKw(d);setCfg(prev=>prev??d.cfg)
    }catch{setMsg('Motor KW indisponível no momento.')}
  }
  useEffect(()=>{void load();const t=setInterval(load,4000);return ()=>clearInterval(t)},[])
  async function post(rota:string,corpo:unknown){
    try{
      const res=await fetch(rota,{method:'POST',headers:{'Content-Type':'application/json','X-KW-Request':'admin'},body:JSON.stringify(corpo)})
      if(res.status===401){window.location.replace('/login');return null}
      const r=await res.json().catch(()=>null)
      if(!res.ok)return{erro:'Erro '+res.status+': '+String(r?.detail?.[0]?.msg??r?.detail??r?.erro??'resposta inesperada do servidor')}
      return r
    }catch{return{erro:'Sem resposta do admin. Confira se ele está rodando e tente de novo.'}}
  }
  async function acao(nome:string,confirmar?:string){
    if(confirmar){setConfirmando({nome,texto:confirmar});setMsg('');return}
    setMsg('Enviando: '+nome+'…')
    const r=await post('/api/kw-auto/action',{acao:nome})
    setMsg(r?.erro?String(r.erro):String(r?.mensagem??'Feito: '+nome+'. Veja o log abaixo.'))
    void load()
  }
  async function salvar(){
    if(!cfg)return
    await post('/api/kw-auto/config',cfg)
    setMsg('Ajustes salvos.')
    void load()
  }
  const ocupado=!!kw?.rodando
  const num=(campo:keyof KwCfg)=>(e:React.ChangeEvent<HTMLInputElement>)=>setCfg(c=>c?{...c,[campo]:Number(e.target.value)}:c)
  const sim=(campo:keyof KwCfg)=>(e:React.ChangeEvent<HTMLSelectElement>)=>setCfg(c=>c?{...c,[campo]:e.target.value==='true'}:c)
  return <Shell automation admin={kw?.admin} data={kw}>
    <div className="heading"><div><h1>Automação de ofertas</h1>
      <p>Grupos monitorados (fonte principal) + busca própria como complemento → WhatsApp.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      <h2>Motor KW</h2>
      <p>Capta as ofertas dos grupos monitorados (diversidade com curadoria humana), revalida o preço na página, gera o seu link de afiliado e posta no seu grupo. Link dos outros grupos nunca é postado. Tudo por aqui, sem terminal.</p>
      {msg&&<p role="alert">{msg}</p>}
      {!kw?<p>Carregando motor…</p>:<>
      <div className="automation-row"><span>WhatsApp</span><b>{kw.status.whatsapp_configurado?'Conectado':'Desligado'}</b></div>
      <div className="automation-row"><span>Amazon (tag) / Shopee (feed)</span><b>{kw.status.tag_amazon_configurada?'configurada':'sem tag'} / {kw.status.shopee_feed_configurado?'configurado':'sem feed'}</b></div>
      <div className="automation-row"><span>Na fila{kw.status.fila.monitorando?' / monitorando':''} / postadas / incertas</span><b>{kw.status.pendentes}{kw.status.fila.monitorando?' / '+kw.status.fila.monitorando:''} / {kw.status.fila.postada??0} / {kw.status.fila.incerta??0}</b></div>
      <div className="automation-row"><span>Automático</span><b>{kw.loop_ligado?'LIGADO':'Desligado'}{kw.rodando?' · '+kw.rodando+'…':''}</b></div>
      {kw.ultimo_resultado&&<p>Último resultado: {kw.ultimo_resultado}</p>}
      {/verifica/i.test(kw.ultimo_resultado)&&<div role="alert" className="kw-alert">
        <b>⚠️ O Mercado Livre pediu verificação de segurança.</b><br/>
        A janela do Edge dedicado vai abrir e ficar aberta por até 10 min: resolva o captcha nela, sem fechar antes. Quando a página de ofertas voltar, o diagnóstico confirma sozinho — aí você clica Postar/Buscar de novo. O motor não contorna a verificação.<br/>
        <button type="button" disabled={ocupado} onClick={()=>acao('diagnostico')} style={{marginTop:10,fontWeight:700}}>🛡️ Resolver verificação</button>
      </div>}
      <div className="kw-botoes">
        <button type="button" disabled={ocupado} onClick={()=>acao('buscar')}>🔎 Buscar ofertas</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('dry-run')}>🧪 Testar sem enviar</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('postar','Postar 1 oferta agora no grupo do WhatsApp?')}>🚀 Postar 1 agora</button>
        <button type="button" disabled={kw.loop_ligado} onClick={()=>acao('loop-ligar')}>▶️ Ligar automático</button>
        <button type="button" disabled={!kw.loop_ligado} onClick={()=>acao('loop-parar')}>⏹️ Parar automático</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('reativar','Só reative se você conferiu que a mensagem NÃO chegou no grupo. Continuar?')}>↩️ Reativar incertas</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('confirmar','As incertas CHEGARAM no grupo? Elas serão marcadas como postadas e não voltam pra fila.')}>✅ Incertas chegaram</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('login')}>🔐 Login Mercado Livre</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('diagnostico')}>🩺 Diagnóstico</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('limpar-fila','Apagar os produtos que a busca já achou (pendentes, monitorando, expiradas e recusadas automáticas)? Postadas, incertas, histórico anti-repetido, cupons e recusadas na Curadoria ficam.')}>🗑️ Limpar fila</button>
        <button type="button" disabled={ocupado} onClick={()=>acao('limpar-e-buscar','Apagar os produtos já achados e fazer uma busca nova agora? Postadas, incertas, histórico anti-repetido e cupons ficam.')}>🔄 Limpar e buscar</button>
      </div>
      {ocupado&&<p role="status">⏳ Botões travados porque está rodando: {kw.rodando}… Espere terminar no log.</p>}
      {confirmando&&<div role="alert" className="kw-alert"><b>Confirmar?</b><br/>{confirmando.texto}<br/>
        <button type="button" style={{marginTop:10,fontWeight:700}} onClick={()=>{const n=confirmando.nome;setConfirmando(null);void acao(n)}}>✅ Sim, continuar</button>{' '}
        <button type="button" style={{marginTop:10}} onClick={()=>{setConfirmando(null);setMsg('Cancelado — nada foi feito.')}}>Cancelar</button>
      </div>}
      {cfg&&<><h2>Ajustes do motor</h2><div className="kw-grade">
        <label>Intervalo (min)<input type="number" min={5} value={cfg.intervalo_minutos} onChange={num('intervalo_minutos')}/></label>
        <label>Começa às (h)<input type="number" min={0} max={23} value={cfg.hora_inicio} onChange={num('hora_inicio')}/></label>
        <label>Termina às (h)<input type="number" min={1} max={24} value={cfg.hora_fim} onChange={num('hora_fim')}/></label>
        <label>Desconto mínimo %<input type="number" min={0} max={90} value={cfg.desconto_min} onChange={num('desconto_min')}/></label>
        <label>Nota mínima<input type="number" min={0} max={5} step={0.1} value={cfg.nota_min} onChange={num('nota_min')}/></label>
        <label>Vendidos mínimos<input type="number" min={0} value={cfg.vendidos_min} onChange={num('vendidos_min')}/></label>
        <label>Limite por dia (0=sem)<input type="number" min={0} value={cfg.limite_dia} onChange={num('limite_dia')}/></label>
        <label>Só marcas de qualidade<select value={String(cfg.exigir_qualidade)} onChange={sim('exigir_qualidade')}><option value="true">Sim</option><option value="false">Não, aceita genéricos</option></select></label>
        <label>Fontes da busca<select value={cfg.fontes_busca??'cinco_abas'} onChange={e=>setCfg(c=>c?{...c,fontes_busca:e.target.value}:c)}><option value="cinco_abas">Só as 5 abas (hub + ofertas)</option><option value="completa">Completa (catálogo, Amazon, Shopee)</option></select></label>
        <label>Captar Amazon<select value={String(cfg.usar_amazon)} onChange={sim('usar_amazon')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Captar Shopee<select value={String(cfg.usar_shopee)} onChange={sim('usar_shopee')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Ofertas dos grupos (fonte principal)<select value={String(cfg.usar_ofertas_grupo)} onChange={sim('usar_ofertas_grupo')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Busca própria só como complemento<select value={String(cfg.busca_propria_complemento)} onChange={sim('busca_propria_complemento')}><option value="true">Sim, grupos primeiro</option><option value="false">Não, buscar sempre</option></select></label>
      </div><p><button type="button" className="automation-refresh" onClick={salvar}>💾 Salvar ajustes</button></p></>}
      <h2>Esteira de ofertas ({kw.fila.length})</h2>
      {kw.fila.length===0?<p>Fila vazia. Clique em Buscar ofertas.</p>:kw.fila.map(o=>
        <div className="kw-oferta" key={o.id}>
          {o.tem_imagem&&<img src={'/api/kw-auto/image/'+o.id} alt="" width={52} height={52}/>}
          <div><b>{o.titulo}</b><br/>
          <span>{o.preco_antigo&&<s>{o.preco_antigo}</s>} <b>{o.preco}</b> · -{o.desconto}% · nota {o.nota??'-'} · {o.vendidos??'-'} vendidos</span><br/>
          <span style={{display:'inline-flex',gap:6,flexWrap:'wrap',marginTop:5}}><span className="kw-chip">🛒 {LOJA[o.loja]??o.loja}</span>{o.categoria&&<span className="kw-chip">{o.categoria}</span>}{o.marca&&<span className="kw-chip">{o.marca}</span>}<CuradoriaChips o={o}/>{o.cupom&&<span className="kw-chip cupom">🎟️ {o.cupom}</span>}{o.fonte_grupo&&<span className="kw-chip cupom">👥 grupo · {o.fonte_grupo}</span>}</span>
          <CuradoriaDetalhe o={o}/>
          {o.link&&<><br/><a href={o.link} target="_blank" rel="noreferrer">{o.link}</a></>}
          </div>
        </div>)}
      <h2>Buscas configuradas</h2>
      <p>{kw.buscas.join(' · ')}</p>
      <h2>Log ao vivo</h2><p>Versão da tela: build18 · Se os botões Limpar não aparecerem ou nada mudar, extraia o zip novo em admin\\web\\out e aperte Ctrl+F5.</p>
      <pre className="kw-log">{kw.log.join('\n')||'Sem registros ainda.'}</pre>
      </>}
    </section>
  </Shell>
}
