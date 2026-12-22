'use client'
import {useEffect,useRef,useState} from 'react'
import {Activity, ChevronRight, ClipboardCheck, Eye, Layers3, LayoutDashboard, LockKeyhole, LogOut, Menu, Power, RotateCcw, PackageSearch, Radar, Search, Settings, ShieldCheck, TicketPercent, MessageSquareText, Users, X, type LucideIcon} from 'lucide-react'
import {Brand} from '@/components/brand'
import {post} from '@/lib/utils'

const modules:[LucideIcon,string][] = [
  [ClipboardCheck,"Curadoria"],[Users,"Grupos WhatsApp"],
  [Layers3,"Esteira"],[Activity,"Indicadores"]
]

export function Shell({children,admin,discovery=false,radar=false,automation=false,modulo,data}:{children:React.ReactNode;admin?:string;discovery?:boolean;radar?:boolean;automation?:boolean;modulo?:string;data:unknown}){
  const [logoutError,setLogoutError]=useState(false)
  const menu=useRef<HTMLDialogElement>(null)
  useEffect(()=>{
    const expire=()=>window.location.replace("/login")
    const timer=setTimeout(expire,1800000)
    const restore=(event:PageTransitionEvent)=>{if(event.persisted)window.location.reload()}
    window.addEventListener("pageshow",restore)
    return ()=>{clearTimeout(timer);window.removeEventListener("pageshow",restore)}
  },[data])
  async function sistema(acao:string){
    const texto=acao==="reiniciar"?"Reiniciar o painel? Ele volta sozinho em alguns segundos.":"Desligar tudo? O painel e o bot param. Pra ligar de novo, dois cliques no KW-Admin.pyw no PC."
    if(!window.confirm(texto))return
    try{await post("/api/kw-auto/sistema",{acao})}catch{}
    if(acao==="reiniciar"){setTimeout(()=>window.location.reload(),8000)}
  }
  async function logout(){
    try {
      const res=await post("/api/logout",{})
      if(res.ok||res.status===401){window.location.replace("/login");return}
    }catch{}
    setLogoutError(true)
  }
  const navigation=<><Brand/><nav><a href="/" aria-current={discovery||radar||automation||modulo?undefined:"page"}><LayoutDashboard/>Visão geral</a>
    <a href="/descoberta" aria-current={discovery?"page":undefined}><Search/>Descoberta</a>
    <a href="/radar" aria-current={radar?"page":undefined}><Radar/>Radar de Ofertas</a>
    <a href="/automacao" aria-current={automation?"page":undefined}><Activity/>Automação V23</a>
    <a href="/cupons" aria-current={modulo==="Cupons"?"page":undefined}><TicketPercent/>Cupons</a>
    <a href="/encomenda" aria-current={modulo==="Busca sob encomenda"?"page":undefined}><PackageSearch/>Busca sob encomenda</a>
    <a href="/teste-mensagem" aria-current={modulo==="Teste mensagem"?"page":undefined}><MessageSquareText/>Teste mensagem</a>
    <a href="/configuracoes" aria-current={modulo==="Configurações"?"page":undefined}><Settings/>Configurações</a>
    <h3>Próximos módulos</h3>{modules.map(([Icon,name])=><div key={name}><Icon/>{name}<LockKeyhole className="ml-auto opacity-60" size={13}/></div>)}</nav>
    <div className="sidefoot"><p><ShieldCheck size={16}/> Acesso privado</p><button onClick={()=>sistema("reiniciar")}><RotateCcw size={18}/> Reiniciar painel</button><button onClick={()=>sistema("desligar")}><Power size={18}/> Desligar tudo</button><button onClick={logout}><LogOut size={18}/> Sair do painel</button></div></>
  return <div className="shell">
    <aside>{navigation}</aside>
    <dialog className="menu" ref={menu} aria-label="Navegação"><button className="close" onClick={()=>menu.current?.close()} aria-label="Fechar menu"><X/></button>{navigation}</dialog>
    <div className="workspace"><header className="top">
      <button className="mobile" onClick={()=>menu.current?.showModal()} aria-label="Abrir menu"><Menu/></button>
      <span className="crumb">Administração <ChevronRight size={15}/> <b>{modulo||(automation?"Automação":radar?"Radar":discovery?"Descoberta":"Visão geral")}</b></span>
      <span className="read"><Eye size={15}/> {radar?"Entrada privada":discovery?"Catálogo privado":"Somente leitura"}</span>
      <span className="avatar">{admin?.[0].toUpperCase()||<ShieldCheck size={16}/>}</span>
      <span className="username">{admin}</span>
    </header>
    <main className="content">
      {logoutError&&<p role="alert">Falha ao encerrar sessão. Tente sair novamente.</p>}
      {children}
    </main></div>
  </div>
}
