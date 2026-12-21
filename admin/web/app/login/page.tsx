"use client"

import {useState, type FormEvent} from "react"
import {ArrowRight, Eye, EyeOff, KeyRound, LockKeyhole, ShieldCheck, UserRound} from "lucide-react"
import {Brand} from "@/components/brand"
import {Button} from "@/components/ui/button"
import {post} from "@/lib/utils"

export default function Login() {
  const [busy,setBusy] = useState(false)
  const [visible,setVisible] = useState(false)
  const [error,setError] = useState("")
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const form = e.currentTarget
    setBusy(true)
    setError("")
    try {
      const response = await post("/api/login", Object.fromEntries(new FormData(form)))
      if (response.ok) {form.reset(); window.location.replace("/"); return}
      setError(response.status===429 ? "Muitas tentativas. Aguarde dez minutos." :
        response.status>=500 ? "Serviço indisponível. Tente novamente." : "Confira usuário, senha e o código atual.")
    } catch {setError("Não foi possível conectar ao serviço local.")}
    setBusy(false)
  }
  return <main className="login">
    <section className="splash"><Brand/>
      <div className="art" aria-hidden="true"><i/><i/><i/><img alt="" src="/brand/kw.webp" width="460" height="361"/></div>
      <p><ShieldCheck size={17}/> Ambiente privado da KW Promos</p>
    </section>
    <section className="enter">
      <form onSubmit={submit}>
        <div className="seal"><LockKeyhole size={24}/></div>
        <h1>Acesso administrativo</h1>
        <p>Entre com sua conta e o código do autenticador.</p>
        <label htmlFor="username">Usuário</label>
        <div className="field"><UserRound/><input id="username" name="username" autoComplete="username" placeholder="Seu usuário" maxLength={32} required/></div>
        <label htmlFor="password">Senha</label>
        <div className="field"><KeyRound/><input id="password" name="password" type={visible?"text":"password"} autoComplete="current-password" placeholder="Sua senha" maxLength={128} required/>
          <Button type="button" variant="ghost" size="icon" aria-label={visible?"Ocultar senha":"Mostrar senha"} onClick={()=>setVisible(!visible)}>{visible?<EyeOff/>:<Eye/>}</Button></div>
        <label htmlFor="code">Código de verificação</label>
        <div className="field"><ShieldCheck/><input id="code" name="code" autoComplete="one-time-code" inputMode="numeric" placeholder="6 dígitos" pattern="[0-9]{6}" maxLength={6} required/></div>
        {error && <p role="alert">{error}</p>}
        <Button type="submit" disabled={busy} className="mt-7 w-full h-12">{busy?"Verificando…":"Entrar no painel"}<ArrowRight size={18}/></Button>
      </form>
    </section>
  </main>
}
