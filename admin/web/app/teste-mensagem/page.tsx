'use client'
import {useState} from 'react'
import {Shell} from '@/components/shell'
import {useModulos} from '@/components/modulos'
import '../automacao/automation.css'

function formatar(texto:string){
  const partes=texto.split(/(\*[^*]+\*|~[^~]+~)/g)
  return partes.map((p,i)=>{
    if(p.startsWith('*')&&p.endsWith('*'))return <strong key={i}>{p.slice(1,-1)}</strong>
    if(p.startsWith('~')&&p.endsWith('~'))return <s key={i}>{p.slice(1,-1)}</s>
    return <span key={i} style={{color:'#e9edef'}}>{p}</span>
  })
}

export default function TesteMensagem(){
  const {dados}=useModulos()
  const [titulo,setTitulo]=useState('Fone Bluetooth Exemplo com Cancelamento de Ruído')
  const [de,setDe]=useState('299,90')
  const [por,setPor]=useState('149,90')
  const [extra,setExtra]=useState('💳 3x de R$ 49,97 sem juros')
  const [cupom,setCupom]=useState('🎟️ Cupom: *EXEMPLO10*')
  const [entrega,setEntrega]=useState('🎄 Chega antes do Natal (confira seu CEP)')
  const [link,setLink]=useState('https://meli.la/exemplo')
  const [imagem,setImagem]=useState('')
  const linhas=[`🚨 ${titulo}`,'',`❌ ~de R$ ${de}~ | 🔥 *por R$ ${por}* 🔥`,
    extra,cupom,entrega,'',`🔗 ${link}`].filter(l=>l!==undefined)
  const mensagem=linhas.join('\n')
  const ultimo=dados?.ultimo_teste
  const bolha=(texto:string,img?:string|null,hora?:string)=>(
    <div style={{background:'#005c4b',color:'#e9edef',borderRadius:'0 10px 10px 10px',
      padding:10,maxWidth:380,boxShadow:'0 1px 2px rgba(0,0,0,.4)',marginBottom:16}}>
      {img
        ? <img src={img} alt="" style={{width:'100%',aspectRatio:'1',objectFit:'contain',background:'#fff',borderRadius:8}}/>
        : <div style={{width:'100%',aspectRatio:'1',background:'#fff',color:'#667781',
            borderRadius:8,display:'grid',placeItems:'center',textAlign:'center',padding:16}}>
            Foto do produto<br/>(quadrada 1080×1080)</div>}
      <p style={{whiteSpace:'pre-wrap',wordBreak:'break-word',margin:'8px 4px 2px',fontSize:16,lineHeight:1.5,color:'#e9edef'}}>
        {formatar(texto)}</p>
      <p style={{textAlign:'right',fontSize:11,color:'#aebac1',margin:'2px 4px 0'}}>
        {hora||new Date().toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'})} ✓✓</p>
    </div>)
  const campo=(rotulo:string,valor:string,set:(v:string)=>void)=>(
    <label style={{display:'block',marginBottom:10}}>{rotulo}
      <input value={valor} onChange={e=>set(e.target.value)}
        style={{display:'block',width:'100%',marginTop:4,padding:'8px 10px',border:'1px solid #ccc',borderRadius:8}}/>
    </label>)
  return <Shell admin={dados?.admin} modulo="Teste mensagem" data={dados}>
    <h1>Teste de mensagem</h1>
    <p>Edita os campos e vê como a oferta vai aparecer no WhatsApp, sem mandar nada pro grupo.</p>
    <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(300px,1fr))',gap:24,alignItems:'start'}}>
      <section>
        {campo('Título',titulo,setTitulo)}
        {campo('Preço antigo (de)',de,setDe)}
        {campo('Preço novo (por)',por,setPor)}
        {campo('Parcelamento / Pix (apaga pra sumir)',extra,setExtra)}
        {campo('Cupom (apaga pra sumir)',cupom,setCupom)}
        {campo('Entrega (apaga pra sumir)',entrega,setEntrega)}
        {campo('Link',link,setLink)}
        {campo('URL da imagem (opcional)',imagem,setImagem)}
      </section>
      <section aria-label="Prévia no WhatsApp"
        style={{background:'#0b141a',borderRadius:16,padding:16,minHeight:420}}>
        <p style={{color:'#e9edef',fontWeight:600,margin:'0 0 12px'}}>KW PROMOS 👑💜</p>
        {ultimo&&<><p style={{color:'#aebac1',fontSize:12,margin:'0 0 6px'}}>
          Último “Testar sem enviar”{ultimo.quando?` · ${new Date(ultimo.quando*1000).toLocaleString('pt-BR')}`:''}</p>
          {bolha(ultimo.texto,ultimo.imagem)}</>}
        <p style={{color:'#aebac1',fontSize:12,margin:'0 0 6px'}}>Prévia editável</p>
        {bolha(mensagem,imagem||null)}
      </section>
    </div>
  </Shell>
}
