'use client'
import {useEffect,useState} from 'react'
import {CriteriosCuradoria,EstadoCuradoria,PrioridadeCuradoria} from '@/components/modulos'


export type KwOferta={id:number;posicao?:number|null;titulo:string;preco:string;preco_antigo:string;desconto:number;nota:number|null;vendidos:number|null;tem_imagem:boolean;categoria:string;prioridade:string;marca:string;score:number;estado_curadoria?:EstadoCuradoria|string|null;faixa_curadoria?:string|null;prioridade_curadoria?:PrioridadeCuradoria|string|null;score_minimo?:number|null;criterios_curadoria?:CriteriosCuradoria|null;desconto_min_categoria?:number|null;status?:string;cupom:string;link:string;loja:string;fonte_grupo?:string;chamada_grupo?:string;preco_pix?:boolean;entrega_ate?:string;chega_antes_natal?:boolean;fonte_encomenda?:string}
export type KwCfg={intervalo_minutos:number;hora_inicio:number;hora_fim:number;desconto_min:number;nota_min:number;vendidos_min:number;limite_dia:number;exigir_qualidade:boolean;usar_amazon:boolean;usar_shopee:boolean;testar_cupom:boolean;cupons_ativos:boolean;usar_hub:boolean;usar_ofertas_grupo:boolean;busca_propria_complemento:boolean;fontes_busca:string;so_entrega_antes_limite:boolean;entrega_limite:string;campanha_ativa:boolean;campanha_nome:string;campanha_inicio:string;campanha_fim:string;campanha_intervalo_minutos:number;campanha_hora_inicio:number|null;campanha_hora_fim:number|null;campanha_avisos:boolean;campanha_aviso_intervalo_minutos:number;campanha_aviso_desconto_min:number;campanha_aviso_valor_min:number;buscas_editadas:string[]|null}
export type KwEncomendaResultado={id:number;titulo:string;loja:string;preco:string;preco_antigo:string;preco_final_texto:string;cupom:string|null;motivos:string[];nota:number|null;vendidos:number|null;mensagem:string;oferta_id:number|null}
export type KwEncomenda={id:number;termo:string;relaxar:boolean;resultados:KwEncomendaResultado[]}|null
export type KwEstado={admin:string;status:{pendentes:number;fila:Record<string,number>;whatsapp_configurado:boolean;tag_amazon_configurada:boolean;shopee_feed_configurado:boolean};rodando:string|null;loop_ligado:boolean;ultimo_resultado:string;log:string[];buscas:string[];cfg:KwCfg;fila:KwOferta[];encomenda:KwEncomenda;campanha:{vigente:boolean;intervalo_efetivo:number;ultimo_aviso_em:number;inicio_anunciado:boolean}}


export const LOJA:Record<string,string>={mercadolivre:'Mercado Livre',amazon:'Amazon',shopee:'Shopee'}

/** Estado compartilhado do motor KW (Automação, Encomenda, Configurações).
    Uma fonte só: GET /api/kw-auto a cada 4s, mesmo comportamento de antes. */
export function useKwMotor(){
  const [kw,setKw]=useState<KwEstado|null>(null)
  const [cfg,setCfg]=useState<KwCfg|null>(null)
  const [msg,setMsg]=useState('')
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
  return {kw,cfg,setCfg,msg,setMsg,load,post,ocupado:!!kw?.rodando}
}
