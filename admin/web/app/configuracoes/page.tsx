'use client'
import {RefreshCw} from 'lucide-react'
import {Shell} from '@/components/shell'
import {KwCfg,useKwMotor} from '@/components/kw-motor'
import '../automacao/automation.css'

export default function Configuracoes(){
  const {kw,cfg,setCfg,msg,setMsg,load,post}=useKwMotor()
  async function salvar(){
    if(!cfg)return
    const r=await post('/api/kw-auto/config',cfg)
    setMsg(r?.erro?String(r.erro):'Ajustes salvos.')
    void load()
  }
  const num=(campo:keyof KwCfg)=>(e:React.ChangeEvent<HTMLInputElement>)=>setCfg(c=>c?{...c,[campo]:Number(e.target.value)}:c)
  const sim=(campo:keyof KwCfg)=>(e:React.ChangeEvent<HTMLSelectElement>)=>setCfg(c=>c?{...c,[campo]:e.target.value==='true'}:c)
  return <Shell modulo="Configurações" admin={kw?.admin} data={kw}>
    <div className="heading"><div><h1>Configurações de postagem</h1>
      <p>Ritmo, filtros, fontes, entrega e modo campanha do motor.</p></div>
      <button type="button" className="automation-refresh" onClick={()=>void load()}><RefreshCw size={16}/> Atualizar</button></div>
    <section className="panel automation-panel automation-preview">
      {msg&&<p role="alert">{msg}</p>}
      {!kw?<p>Carregando motor…</p>:<>
      {cfg&&<><h2>Ajustes do motor</h2><div className="kw-grade">
        <label>Intervalo (min, 0,5 = 30s p/ teste)<input type="number" min={0.5} step={0.5} value={cfg.intervalo_minutos} onChange={num('intervalo_minutos')}/></label>
        <label>Começa às (h)<input type="number" min={0} max={23} value={cfg.hora_inicio} onChange={num('hora_inicio')}/></label>
        <label>Termina às (h)<input type="number" min={1} max={24} value={cfg.hora_fim} onChange={num('hora_fim')}/></label>
        <label>Desconto mínimo %<input type="number" min={0} max={90} value={cfg.desconto_min} onChange={num('desconto_min')}/></label>
        <label>Nota mínima<input type="number" min={0} max={5} step={0.1} value={cfg.nota_min} onChange={num('nota_min')}/></label>
        <label>Vendidos mínimos<input type="number" min={0} value={cfg.vendidos_min} onChange={num('vendidos_min')}/></label>
        <label>Limite por dia (0=sem)<input type="number" min={0} value={cfg.limite_dia} onChange={num('limite_dia')}/></label>
        <label>Só marcas de qualidade<select value={String(cfg.exigir_qualidade)} onChange={sim('exigir_qualidade')}><option value="true">Sim</option><option value="false">Não, aceita genéricos</option></select></label>
        <label>Fontes da busca<select value={cfg.fontes_busca??'cinco_abas'} onChange={e=>setCfg(c=>c?{...c,fontes_busca:e.target.value}:c)}><option value="cinco_abas">Só as 5 abas (hub + ofertas)</option><option value="completa">Completa (catálogo, Amazon, Shopee)</option></select></label>
        <label>Cupons (buscar, testar e anunciar)<select value={String(cfg.cupons_ativos??true)} onChange={sim('cupons_ativos')}><option value="true">Sim</option><option value="false">Não, pausado</option></select></label>
        <label>Captar Amazon<select value={String(cfg.usar_amazon)} onChange={sim('usar_amazon')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Captar Shopee<select value={String(cfg.usar_shopee)} onChange={sim('usar_shopee')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Ofertas dos grupos (fonte principal)<select value={String(cfg.usar_ofertas_grupo)} onChange={sim('usar_ofertas_grupo')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Busca própria só como complemento<select value={String(cfg.busca_propria_complemento)} onChange={sim('busca_propria_complemento')}><option value="true">Sim, grupos primeiro</option><option value="false">Não, buscar sempre</option></select></label>
        <label>Só produtos que chegam antes do Natal<select value={String(cfg.so_entrega_antes_limite)} onChange={sim('so_entrega_antes_limite')}><option value="false">Não</option><option value="true">Sim, só com prazo comprovado</option></select></label>
        <label>Entrega até (data limite)<input type="date" value={cfg.entrega_limite??''} onChange={e=>setCfg(c=>c?{...c,entrega_limite:e.target.value}:c)}/></label>
      </div>
      <h2>Modo campanha {kw.campanha?.vigente?'· VIGENTE ('+kw.campanha.intervalo_efetivo+' min)':''}</h2>
      <div className="kw-grade">
        <label>Ligar agora<select value={String(cfg.campanha_ativa)} onChange={sim('campanha_ativa')}><option value="false">Não</option><option value="true">Sim</option></select></label>
        <label>Nome da campanha<input type="text" maxLength={60} value={cfg.campanha_nome??''} onChange={e=>setCfg(c=>c?{...c,campanha_nome:e.target.value}:c)}/></label>
        <label>Começa em (data)<input type="date" value={cfg.campanha_inicio??''} onChange={e=>setCfg(c=>c?{...c,campanha_inicio:e.target.value}:c)}/></label>
        <label>Termina em (data)<input type="date" value={cfg.campanha_fim??''} onChange={e=>setCfg(c=>c?{...c,campanha_fim:e.target.value}:c)}/></label>
        <label>Intervalo da campanha (min, mín. 3)<input type="number" min={3} value={cfg.campanha_intervalo_minutos} onChange={num('campanha_intervalo_minutos')}/></label>
        <label>Avisos de cupom no grupo<select value={String(cfg.campanha_avisos)} onChange={sim('campanha_avisos')}><option value="true">Sim</option><option value="false">Não</option></select></label>
        <label>Aviso no máximo a cada (min)<input type="number" min={5} value={cfg.campanha_aviso_intervalo_minutos} onChange={num('campanha_aviso_intervalo_minutos')}/></label>
        <label>Cupom novo forte: % mínimo<input type="number" min={0} max={90} value={cfg.campanha_aviso_desconto_min} onChange={num('campanha_aviso_desconto_min')}/></label>
        <label>Cupom novo forte: R$ mínimo<input type="number" min={0} value={cfg.campanha_aviso_valor_min} onChange={num('campanha_aviso_valor_min')}/></label>
      </div>
      <p><button type="button" className="automation-refresh" onClick={salvar}>💾 Salvar ajustes</button></p></>}
      <h2>Buscas configuradas</h2>
      <p>Um termo por linha. Apague o que não quiser mais buscar (ex.: fone bluetooth) e salve. Vale na próxima busca, sem mexer no .env.</p>
      {cfg&&<><label style={{display:'block'}}>Termos de busca<textarea rows={8} style={{width:'100%'}} value={(cfg.buscas_editadas??kw.buscas).join('\n')} onChange={e=>setCfg(c=>c?{...c,buscas_editadas:e.target.value.split('\n')}:c)}/></label>
      <p><button type="button" className="automation-refresh" onClick={salvar}>💾 Salvar buscas</button></p></>}
      </>}
    </section>
  </Shell>
}
