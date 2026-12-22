'use client'
import {useCallback,useEffect,useState} from 'react'

export type EstadoCuradoria='publicar'|'monitorar'|'descartar'
export type PrioridadeCuradoria='alta'|'normal'|'otimo_preco'|'bloqueado'
export type CriterioCuradoria=number|string|boolean|null|{pontos?:number|null;maximo?:number|null;max?:number|null;descricao?:string|null;motivo?:string|null;detalhe?:string|null;[chave:string]:unknown}
export type CriteriosCuradoria=Partial<Record<'preco'|'demanda'|'marca'|'categoria'|'avaliacoes'|'cupom'|'fontes',CriterioCuradoria>>&Record<string,CriterioCuradoria|undefined>
export type CuradoriaComercial={score?:number|null;estado_curadoria?:EstadoCuradoria|string|null;faixa_curadoria?:string|null;prioridade_curadoria?:PrioridadeCuradoria|string|null;score_minimo?:number|null;criterios_curadoria?:CriteriosCuradoria|null;desconto_min_categoria?:number|null;status?:string}
export type Oferta={id:number;titulo:string;preco:string;preco_antigo:string;desconto:number;nota:number|null;vendidos:number|null;tem_imagem:boolean;categoria:string;prioridade?:string;marca?:string;score:number;estado_curadoria?:EstadoCuradoria|string|null;faixa_curadoria?:string|null;prioridade_curadoria?:PrioridadeCuradoria|string|null;score_minimo?:number|null;criterios_curadoria?:CriteriosCuradoria|null;desconto_min_categoria?:number|null;cupom:string;cupom_afiliado?:boolean;ganhos_extras_pct?:number|null;fonte_hub?:string;fonte_grupo?:string;chamada_grupo?:string;loja:string;status:string;link:string;criada_em:number;postada_em:number|null}
export type Cupom={id?:number|null;codigo:string;percentual:number|null;valor?:number|null;compra_minima:number|null;desconto_maximo:number|null;validade:number|string|null;validade_texto?:string|null;capturado_em?:number|null;ultimo_visto_em?:number|null;expira_em?:number|null;validade_informada?:boolean;sem_validade_horas?:number;fonte:string;link:string;loja?:string|null;esgotado?:boolean;testado_em?:number|null;teste_resultado?:string;escopo_tipo?:string|null;escopo_valor?:string|null;produto_titulo?:string|null;produto_id?:string|null}
export type Modulos={
  admin:string
  curadoria:{pendentes:Oferta[];incertas:Oferta[]}
  grupos:{whatsapp_configurado:boolean;whatsapp_enabled:boolean;whatsapp_modo:string|null;destinos:number;loop_ligado:boolean;rodando:string|null;ultimas_postagens:Oferta[]}
  esteira:{por_loja:Record<string,Record<string,number>>;por_status:Record<string,number>;ultimas_buscas:string[];ultima_busca:{quando:string;novas:number;novas_por_loja:Record<string,number>;cartoes_lidos:number|null;paginas_ok:number|null;recusas:{motivo:string;quantidade:number}[]}|null;usar_amazon:boolean;usar_shopee:boolean}
  ultimo_teste?:{texto:string;imagem?:string|null;quando?:number}|null
  cupons:Cupom[]
  cupons_ignorados?:Cupom[]
  indicadores:{postadas_hoje:number;postadas_total:number;pendentes:number;incertas:number;recusadas:number;expiradas:number;postadas_por_loja:Record<string,number>;desconto_medio_postadas:number|null;desconto_medio_por_loja:Record<string,number>;postadas_por_dia:{dia:string;total:number;por_loja:Record<string,number>}[]}
}

export const LOJA:Record<string,string>={mercadolivre:'Mercado Livre',amazon:'Amazon',shopee:'Shopee',centauro:'Centauro',netshoes:'Netshoes',magalu:'Magalu',kabum:'KaBuM',aliexpress:'AliExpress',shein:'Shein',outra:'Outra loja'}

export function useModulos(){
  const [dados,setDados]=useState<Modulos|null>(null)
  const load=useCallback(async()=>{
    try{
      const res=await fetch('/api/kw-auto/modulos',{cache:'no-store'})
      if(res.status===401){window.location.replace('/login');return}
      if(res.ok)setDados(await res.json() as Modulos)
    }catch{/* mantem o que ja tem */}
  },[])
  useEffect(()=>{void load();const t=setInterval(load,10000);return ()=>clearInterval(t)},[load])
  return {dados,load}
}

export async function postKw(rota:string,corpo:unknown){
  const res=await fetch(rota,{method:'POST',headers:{'Content-Type':'application/json','X-KW-Request':'admin'},body:JSON.stringify(corpo)})
  return res
}

export function quando(epoch:number|null){
  if(!epoch)return '-'
  return new Date(epoch*1000).toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})
}

const CRITERIO_LABEL:Record<string,string>={preco:'Preço',demanda:'Demanda',marca:'Marca',categoria:'Categoria',avaliacoes:'Avaliações',cupom:'Cupom',fontes:'Fontes'}
const CRITERIO_ORDEM=['preco','demanda','marca','categoria','avaliacoes','cupom','fontes']
const ESTADO_LABEL:Record<string,string>={publicar:'✅ Publicar',monitorar:'👀 Monitorar',descartar:'✖ Descartar'}
const PRIORIDADE_LABEL:Record<string,string>={alta:'🔥 Prioridade alta',normal:'Prioridade normal',otimo_preco:'💸 Ótimo preço',bloqueado:'⛔ Bloqueado'}

function fmtNum(n:number){return Number.isInteger(n)?String(n):n.toFixed(1).replace('.',',')}
function humanizar(s:string){const t=s.replace(/_/g,' ').replace(/otimo/g,'ótimo').replace(/avaliacoes/g,'avaliações').replace(/preco/g,'preço');return t.charAt(0).toUpperCase()+t.slice(1)}

function criterioTexto(chave:string,valor:CriterioCuradoria|undefined):string|null{
  if(valor==null||valor==='')return null
  const label=CRITERIO_LABEL[chave]??humanizar(chave)
  if(typeof valor==='number')return label+' '+fmtNum(valor)
  if(typeof valor==='boolean')return label+' '+(valor?'sim':'não')
  if(typeof valor==='string')return label+': '+valor
  const partes:string[]=[]
  const max=valor.maximo??valor.max
  if(typeof valor.pontos==='number')partes.push(fmtNum(valor.pontos)+(typeof max==='number'?'/'+fmtNum(max):''))
  const texto=valor.descricao??valor.motivo??valor.detalhe
  if(texto)partes.push(String(texto))
  if(partes.length===0){
    for(const [k,v] of Object.entries(valor)){
      if(v==null||v==='')continue
      if(typeof v==='number'||typeof v==='string'||typeof v==='boolean')partes.push(humanizar(k)+' '+String(v))
    }
  }
  return partes.length?label+' '+partes.join(' — '):null
}

export function curadoriaInfo(o:CuradoriaComercial){
  const score=typeof o.score==='number'&&Number.isFinite(o.score)?Math.max(0,Math.min(100,Math.round(o.score))):null
  const estado=o.estado_curadoria??(o.status==='monitorando'?'monitorar':null)
  const criterios=o.criterios_curadoria??{}
  const chaves=[...CRITERIO_ORDEM,...Object.keys(criterios).filter(k=>!CRITERIO_ORDEM.includes(k))]
  const linhas=chaves.map(k=>criterioTexto(k,criterios[k])).filter((x):x is string=>!!x)
  const extras:string[]=[]
  if(typeof o.score_minimo==='number')extras.push('mín. p/ publicar '+fmtNum(o.score_minimo))
  if(typeof o.desconto_min_categoria==='number')extras.push('desconto mín. da categoria '+fmtNum(o.desconto_min_categoria)+'%')
  const tooltip=[
    score!=null?'Score '+score+'/100'+(typeof o.score_minimo==='number'?' (mínimo p/ publicar: '+fmtNum(o.score_minimo)+')':''):'',
    estado?'Estado: '+(ESTADO_LABEL[estado]??humanizar(estado)).replace(/^\S+ /,''):'',
    o.faixa_curadoria?'Faixa: '+humanizar(o.faixa_curadoria):'',
    o.prioridade_curadoria?'Prioridade: '+(PRIORIDADE_LABEL[o.prioridade_curadoria]??humanizar(o.prioridade_curadoria)).replace(/^\S+ /,''):'',
    ...linhas,
    typeof o.desconto_min_categoria==='number'?'Desconto mínimo da categoria: '+fmtNum(o.desconto_min_categoria)+'%':'',
  ].filter(Boolean).join('\n')
  return {score,estado,linhas,extras,tooltip}
}

export function CuradoriaChips({o}:{o:CuradoriaComercial}){
  const {score,estado,tooltip}=curadoriaInfo(o)
  const faixa=o.faixa_curadoria&&o.faixa_curadoria!==estado?o.faixa_curadoria:null
  const prioridade=o.prioridade_curadoria&&o.prioridade_curadoria!=='normal'?o.prioridade_curadoria:null
  return <>
    {score!=null&&<span className="kw-chip score" title={tooltip||undefined}>score {score}/100</span>}
    {estado&&<span className={'kw-chip estado-'+estado} title={tooltip||undefined}>{ESTADO_LABEL[estado]??humanizar(estado)}</span>}
    {faixa&&<span className="kw-chip faixa" title={tooltip||undefined}>{humanizar(faixa)}</span>}
    {prioridade&&<span className={'kw-chip prioridade-'+prioridade} title={tooltip||undefined}>{PRIORIDADE_LABEL[prioridade]??humanizar(prioridade)}</span>}
  </>
}

export function CuradoriaDetalhe({o}:{o:CuradoriaComercial}){
  const {linhas,extras,tooltip}=curadoriaInfo(o)
  const partes=[...linhas,...extras]
  if(partes.length===0)return null
  return <span className="kw-curadoria-detalhe" title={tooltip||undefined}>{partes.join(' · ')}</span>
}

export function OfertaLinha({o,extra}:{o:Oferta;extra?:React.ReactNode}){
  return <div className="kw-oferta">
    {o.tem_imagem&&<img src={'/api/kw-auto/image/'+o.id} alt="" width={64} height={64}/>}
    <div style={{flex:1,minWidth:0}}><b>{o.titulo}</b><br/>
    <span>{o.preco_antigo&&<s>{o.preco_antigo}</s>} <span className="kw-preco">{o.preco}</span>{o.desconto>0&&<> <span className="kw-off">-{o.desconto}%</span></>} · nota {o.nota??'-'} · {o.vendidos??'-'} vendidos</span><br/>
    <span style={{display:'inline-flex',gap:6,flexWrap:'wrap',marginTop:5}}><span className="kw-chip">🛒 {LOJA[o.loja]??o.loja}</span>{o.categoria&&<span className="kw-chip">{o.categoria}</span>}<CuradoriaChips o={o}/>{o.cupom?<span className="kw-chip cupom">🎟️ {o.cupom}</span>:o.cupom_afiliado?<span className="kw-chip cupom">🎟️ Cupom Afiliado</span>:null}{o.ganhos_extras_pct?<span className="kw-chip">ganhos extras {o.ganhos_extras_pct}%</span>:null}{o.fonte_grupo?<span className="kw-chip cupom">👥 grupo · {o.fonte_grupo}</span>:o.fonte_hub&&<span className="kw-chip">hub</span>}</span>
    <CuradoriaDetalhe o={o}/>
    {o.link&&<><br/><a href={o.link} target="_blank" rel="noreferrer">{o.link}</a></>}
    </div>
    {extra}
  </div>
}
