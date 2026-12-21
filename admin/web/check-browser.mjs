import { chromium } from 'playwright-core'
import { mkdirSync, readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
const [password, otp, port, demoImages] = JSON.parse(readFileSync(0, 'utf8'))
const origin = 'https://127.0.0.1:'+port
const radar=process.argv.includes('--radar')
const directory = radar?'../.screenshots/radar/':demoImages?'../.screenshots/':'../.screenshots/api-first/'
mkdirSync(directory, {recursive:true})
const browser = await chromium.launch({channel:'msedge', headless:true,
  args:['--disable-background-networking','--disable-sync','--no-first-run']})
const page = await browser.newPage({ignoreHTTPSErrors:true, viewport:{width:1440,height:980}})
page.setDefaultTimeout(9000)
const errors=[]
page.on('pageerror', e=>errors.push(e.name))
page.on('console', m=>{if(m.type()==='error') errors.push(m.text().slice(0,75))})
page.on('response', r=>{if(r.status()>=400) console.log(new URL(r.url()).pathname, r.status())})
await page.route('**/*', r=>new URL(r.request().url()).origin===origin?r.continue():r.abort())
// Os testes são offline. Só a demonstração explícita libera até quatro GETs.
let images=0
await page.route(origin+'/api/images/**', r=>{
  if(demoImages && images<4){images++;return r.continue()}
  return r.fulfill({status:204})
})
try {
  await page.goto(origin+(radar?'/radar':''), {waitUntil:'networkidle'})
  assert.equal(page.url(), origin+'/login')
  await page.screenshot({path:directory+'login.png'})
  await page.fill('#username','kayan')
  await page.fill('#password',password)
  await page.fill('#code',otp)
  await page.getByRole('button',{name:'Entrar no painel'}).click()
  await page.waitForURL(origin+'/')
  if(radar){
    await page.getByRole('link',{name:'Radar de Ofertas'}).click()
    await page.getByText('Seu Radar está vazio').waitFor()
    await page.getByRole('button',{name:'Nova oportunidade'}).click()
    await page.fill('[name=nome]','Panela inox · teste local')
    await page.fill('[name=preco]','95,90')
    await page.selectOption('[name=categoria]','Panelas')
    await page.getByText('Salvar para revisão').click()
    await page.locator('.r-row').waitFor()
    assert.match(await page.locator('.r-row').innerText(),/95,90/)
    await page.locator('.r-row').click()
    await page.fill('[name=preco]','89,99')
    for(const width of [1440,1024,768,390,375,320]){
      await page.setViewportSize({width,height:850})
      assert.ok(await page.evaluate(()=>[document.documentElement,document.querySelector('dialog[open]')].every(el=>el.scrollWidth<=el.clientWidth)),String(width))
      if([1440,390].includes(width))await page.screenshot({path:directory+'ficha-'+width+'.png'})
    }
    await page.getByText('Salvar alterações').click()
    await page.getByText(/89,99/).first().waitFor()
    await page.reload()
    await page.locator('.r-row').waitFor()
    assert.match(await page.locator('.r-row').innerText(),/89,99/)
    await page.screenshot({path:directory+'lista.png'})
    await page.locator('.r-row').click()
    for(const [field,value] of Object.entries({
      anuncio:'42', original:'https://shopee.com.br/product/7/42', afiliado:'https://s.shopee.com.br/test',
      observado:'2026-01-01T10:00', vendedor:'Loja local', variante:'20cm',
      comprovante_loja:'Documento local da loja', prova_comercial:'Comparação documentada no ensaio',
      prova_afiliado:'Emissão documentada no ensaio'
    })) await page.fill('[name='+field+']',value)
    for(const [field,value] of Object.entries({condicao:'novo',natureza:'real',disponibilidade:'disponivel'}))
      await page.selectOption('[name='+field+']',value)
    await page.getByText('Salvar alterações').click()
    await page.locator('dialog[open]').waitFor({state:'hidden'})
    await page.reload()
    await page.locator('.r-row').click()
    await page.getByLabel('Destino',{exact:true}).selectOption('simulado')
    await page.getByRole('button',{name:'Preparar prévia'}).click()
    assert.match(await page.getByLabel('Prévia do piloto').inputValue(),/89,99/)
    await page.getByLabel(/Confirmo a oferta real/).check()
    await page.getByText('Aprovar versão salva').click()
    await page.getByText('Versão aprovada por dez minutos.').waitFor()
    await page.getByLabel('Preço normal reconferido').fill('89,99')
    await page.getByLabel('Variante reconferida').fill('20cm')
    await page.getByLabel('Evidência da reconferência').fill('Conferência local sintética')
    await page.getByLabel(/Conferi agora estoque/).check()
    await page.getByText('Reservar no simulador').click()
    await page.getByText('Reserva simulada registrada.').waitFor()
    await page.getByText('Registrar resultado incerto').click()
    await page.getByText('Resultado incerto registrado.').waitFor()
    await page.locator('dialog').evaluate(d=>d.close())
    console.log('Radar privado, cadastro, edição, persistência e seis larguras OK')
  }else{
  await page.locator('tbody tr').first().waitFor()
  console.log('Anúncios na página',await page.locator('tbody tr').count())
  await page.screenshot({path:directory+'dashboard.png',fullPage:true})
  await page.locator('tbody button').first().click()
  await page.locator('dialog.detail').waitFor()
  await page.screenshot({path:directory+'detalhes.png'})
  await page.keyboard.press('Escape')
  const next=page.getByLabel('Próxima página')
  if(await next.isEnabled()){
    await next.click()
    await page.locator('tbody tr').first().waitFor()
    assert.match(await page.locator('footer').innerText(),/9–/)
  }
  await page.getByLabel('Buscar produto ou ID').fill('nenhum-candidato-zzz-990')
  await page.getByText('Nenhum anúncio encontrado.').waitFor()
  await page.getByText('Limpar filtros').click()
  await page.locator('tbody tr').first().waitFor()
  for(const width of [1440,1024,768,390,375,320]){
    await page.setViewportSize({width,height:850})
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width))
    if(width===390) await page.screenshot({path:directory+'mobile.png',fullPage:true})
  }
  // Substituição efêmera após as capturas reais, sem gravar no relatório.
  const marker = '<b data-kw-check>Teste de título</b>'
  const sample = await page.evaluate(async()=> (await fetch('/api/candidates')).json())
  sample.itens[0].nome = marker
  await page.route(origin+'/api/candidates**', route=>route.fulfill({json:sample}), {times:1})
  await page.reload()
  await page.getByText(marker, {exact:true}).first().waitFor()
  assert.equal(await page.locator('[data-kw-check]').count(),0)
  await page.setViewportSize({width:1440,height:980})
  await page.getByRole('link',{name:'Descoberta'}).click()
  await page.locator('.cardset article').first().waitFor({timeout:20000})
  console.log(await page.locator('.results strong').innerText())
  if(demoImages){
    await page.waitForLoadState('networkidle')
    console.log('Pedidos de imagens',images,'Carregadas',await page.locator('.picture img').evaluateAll(
      nodes=>nodes.filter(n=>n.naturalWidth>0).length))
  }
  await page.screenshot({path:directory+'descoberta.png'})
  await page.getByRole('button',{name:'Saúde da API'}).click()
  const health=page.getByRole('dialog',{name:'Saúde da API'})
  await health.getByText('Descoberta automática desativada').waitFor()
  await health.getByRole('progressbar').waitFor()
  await health.locator('summary').first().click()
  assert.equal(await health.locator('.ops-tags span').count(),36)
  for(const width of [1440,390,320]){
    await page.setViewportSize({width,height:910})
    assert.ok(await health.evaluate(e=>e.scrollWidth<=e.clientWidth))
    await page.screenshot({path:directory+'saude-'+width+'.png'})
  }
  const poll=await page.waitForResponse(r=>r.url()===origin+'/api/discovery/health'&&r.ok(),{timeout:12000})
  const stats=await poll.json()
  assert.equal(stats.total,108)
  assert.equal(stats.interval,30)
  assert.equal(stats.strategy,'adaptive')
  await health.getByText('Estratégia adaptativa').waitFor()
  console.log('Saúde da API, atualização local e responsividade OK',stats.size,stats.completed)
  await page.keyboard.press('Escape')
  await page.setViewportSize({width:1440,height:980})
  const byPrice = page.getByLabel('Ordenação')
  async function prices(descending, change) {
    const pending=page.waitForResponse(r=>r.url().startsWith(origin+'/api/discovery?')&&
      r.url().includes('sort=preco')&&r.url().includes('descending='+descending)&&r.ok(),{timeout:20000})
    await change()
    const {itens}=await (await pending).json()
    assert.ok(itens.length>1)
    assert.ok(itens.slice(1).every((r,i)=>descending?r.preco<=itens[i].preco:r.preco>=itens[i].preco))
    await page.locator('.cardset article').first().waitFor()
  }
  await prices(false,()=>byPrice.selectOption('preco_asc'))
  await prices(true,()=>byPrice.selectOption('preco'))
  await page.getByRole('button',{name:'Ver detalhes',exact:true}).first().click()
  await page.getByText('Possíveis equivalentes').waitFor()
  await page.getByRole('link',{name:/Abrir anúncio/}).waitFor()
  await page.keyboard.press('Escape')
  const query=page.getByLabel('Pesquisar no catálogo')
  await query.fill('Fone de Ouvido Bluetooth 5.0')
  const phone=page.locator('.cardset article').filter({hasText:'Fone de Ouvido Bluetooth 5.0'}).first()
  await phone.getByText('Ver detalhes').click()
  const original=await page.locator('.offer-detail a').getAttribute('href')
  await page.locator('.similar').first().click()
  await page.getByText('Pontuações comerciais').waitFor()
  assert.notEqual(await page.locator('.offer-detail a').getAttribute('href'),original)
  await page.screenshot({path:directory+'equivalentes.png'})
  await page.keyboard.press('Escape')
  await page.locator('.api-health').waitFor()
  for (const name of ['Auditoria de rejeitados','Campanhas de afiliados','Lojas relevantes','Populares','Em validação','Oportunidades qualificadas']){
    const pending=page.waitForResponse(r=>r.url().startsWith(origin+'/api/discovery?')&&r.ok())
    await page.getByRole('button',{name,exact:true}).click()
    const data=await (await pending).json()
    console.log(name,data.total)
    if(name==='Auditoria de rejeitados')assert.ok(data.itens.every(r=>r.decisao==='rejeitados'))
    if(name==='Em validação')assert.ok(data.itens.every(r=>r.decisao!=='rejeitados'))
  }
  assert.equal(await page.getByText('Catálogo complementar').count(),0)
  await page.getByRole('button',{name:'Populares',exact:true}).click()
  await page.locator('.cardset article').first().waitFor()
  assert.equal(await byPrice.inputValue(),'vendas')
  const result=await page.evaluate(async()=> (await fetch('/api/discovery?market=shopee&view=popular&size=48')).json())
  const sales=result.itens.map(item=>item.vendas??-1)
  assert.ok(sales.slice(1).every((v,i)=>v<=sales[i]))
  console.log('Vendas',sales.slice(0,6))
  await page.screenshot({path:directory+'populares.png'})
  await page.getByRole('button',{name:'Recentes da API',exact:true}).click()
  await page.locator('.cardset article').first().waitFor()
  await page.getByLabel('Tabela',{exact:true}).click()
  await page.locator('td .badge').first().waitFor({timeout:20000})
  const second=page.waitForResponse(r=>r.url().startsWith(origin+'/api/discovery?')&&
    new URL(r.url()).searchParams.get('page')==='2'&&r.ok(), {timeout:20000})
  await page.getByLabel('Próxima página').click()
  await second
  await page.getByText(/Página 2 de/).waitFor()
  await page.locator('tbody button').first().waitFor()
  await page.screenshot({path:directory+'tabela.png'})
  await page.locator('tbody button').first().click()
  await page.getByText('Pontuações comerciais').waitFor({timeout:20000})
  await page.screenshot({path:directory+'ficha.png'})
  await page.keyboard.press('Escape')
  await page.getByRole('button',{name:'Filtros',exact:true}).click()
  await page.getByRole('button',{name:'Consultar fontes'}).click()
  for(const width of [1440,1024,768,390,375,320]){
    await page.setViewportSize({width,height:850})
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width))
    if(width===390) await page.screenshot({path:directory+'descoberta-mobile.png',fullPage:true})
  }
  }
  await page.getByLabel('Abrir menu').click()
  await page.getByText('Sair do painel').filter({visible:true}).click()
  await page.waitForURL(origin+'/login')
  console.log('Login, detalhes, paginação, busca, larguras e logout OK')
} finally {
  console.log('Erros do navegador',errors.slice(0,4))
  await page.context().close()
  await browser.close()
}
assert.equal(errors.length,0)
