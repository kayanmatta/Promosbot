// Worker persistente do WhatsApp (Baileys). Mantém uma conexão aberta e recebe pedidos por stdin
// (uma linha JSON por pedido) e responde por stdout (uma linha JSON por resposta).
// Não é oficial: use número dedicado e volume baixo. A sessão precisa estar pareada antes
// (rode "node test.mjs list" e escaneie o QR).
import { existsSync } from 'node:fs'
import { protectSession } from './session.mjs'
import { downloadImage } from './image.mjs'
import { join } from 'node:path'
import readline from 'node:readline'

import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  proto,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys'
import pino from 'pino'

const AUTH_DIR = 'auth-promo'
const logger = pino({ level: 'silent' })
let sock = null
let ready = false
let stopping = false
// Buffer por grupo autorizado: mensagens ao vivo + historico sincronizado.
// Sem isso, a sincronizacao inicial (messaging-history.set) era descartada e
// a captura so via o que caia durante a janelinha de escuta.
const couponBuffer = new Map() // group -> Map(message_id -> item)
let couponListenerSocket = null
let couponListeners = []
let lastHistoryAt = 0
let historyOnDemandBlockedUntil = 0 // bad-request: nao insistir a cada ciclo
let historyErrorLogged = ''
let historyEvents = 0
// Confirmacoes (SERVER_ACK+) chegam depois, via messages.update.
const ackWaiters = new Map() // message_id -> resolve(status)
const ackSeen = new Map() // message_id -> status ja recebido

const emit = (obj) => process.stdout.write(JSON.stringify(obj) + '\n')
const diag = (msg) => process.stderr.write(`[worker] ${msg}\n`)
// Espera a linha sair antes de encerrar; sem isso o pipe pode perder a mensagem.
const exitAfter = (code) => process.stdout.write('', () => process.exit(code))
const fatal = (err) => {
  const status = err?.output?.statusCode ?? err?.statusCode ?? err?.status
  const category = status === 401 ? 'auth_401' : status === 403 ? 'blocked_403'
    : status === 429 ? 'rate_limited_429' : err?.name === 'TimeoutError'
      ? 'timeout' : err?.code === 'ENOTFOUND' || err?.code === 'ECONNREFUSED'
        ? 'network_unavailable' : 'worker_error'
  emit({ event: 'error', category })
  exitAfter(1)
}
async function connect() {
  emit({ event: 'stage', stage: 'session_check' })
  if (!existsSync(join(AUTH_DIR, 'creds.json'))) {
    emit({ event: 'error', category: 'session_missing' })
    exitAfter(2)
    return
  }
  protectSession(AUTH_DIR)
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  emit({ event: 'stage', stage: 'version_fetch' })
  const { version } = await fetchLatestBaileysVersion()
  emit({ event: 'stage', stage: 'socket_connect' })
  sock = makeWASocket({
    version, auth: state, logger, printQRInTerminal: false,
    // Historico recente na conexao (sem baixar o historico inteiro):
    // e dele que saem os cupons que cairam com o admin fechado.
    syncFullHistory: false,
    shouldSyncHistoryMessage: () => true,
  })
  sock.ev.on('creds.update', saveCreds)
  {
    // Sempre escutando: rememberCouponMessage filtra pelos grupos
    // autorizados do momento, entao grupo que entra depois via
    // set-allowed ja acumula no buffer sem reconectar.
    couponListenerSocket = sock
    const onUpsert = (event) => {
      if (!['notify', 'append'].includes(event?.type)) return
      for (const item of event.messages || []) {
        // Eco da propria mensagem no grupo confirma o envio mesmo
        // sem ACK do servidor (incerta manual era um porre, 22/12).
        if (item?.key?.fromMe && item?.key?.id) {
          ackSeen.set(item.key.id, 2)
          const resolve = ackWaiters.get(item.key.id)
          if (resolve) { ackWaiters.delete(item.key.id); resolve(2) }
        }
        try { rememberCouponMessage(item, 'live') } catch (err) { diag(`ao vivo ignorou mensagem: ${err?.message || err}`) } }
    }
    const onHistory = (event) => {
      historyEvents += 1
      lastHistoryAt = Date.now()
      for (const item of event?.messages || []) { try { rememberCouponMessage(item, 'history') } catch (err) { diag(`historico ignorou mensagem: ${err?.message || err}`) } }
      for (const chat of event?.chats || []) {
        for (const entry of chat?.messages || []) {
          try { rememberCouponMessage(entry?.message || entry, 'history') } catch (err) { diag(`historico ignorou chat: ${err?.message || err}`) }
        }
      }
    }
    couponListeners = [['messages.upsert', onUpsert], ['messaging-history.set', onHistory]]
    for (const [name, fn] of couponListeners) sock.ev.on(name, fn)
  }
  sock.ev.on('messages.update', (updates) => {
    for (const { key, update } of updates || []) {
      if (!key?.id || update?.status == null) continue
      // So confirma SERVER_ACK+ (2+) ou erro (0). PENDING (1) nao resolve a
      // espera: era isso que marcava envio bom como incerto em segundos.
      if (update.status !== 0 && update.status < 2) continue
      ackSeen.set(key.id, update.status)
      const resolve = ackWaiters.get(key.id)
      if (resolve) { ackWaiters.delete(key.id); resolve(update.status) }
    }
  })
  sock.ev.on('connection.update', (update) => {
    const { connection, lastDisconnect } = update
    if (connection === 'open') {
      ready = true
      diag('conectado')
      emit({ event: 'ready' })
    }
    if (connection === 'close') {
      ready = false
      if (couponListenerSocket === sock) {
        for (const [name, fn] of couponListeners) couponListenerSocket.ev.off(name, fn)
        couponListenerSocket = null
        couponListeners = []
      }
      const code = lastDisconnect?.error?.output?.statusCode
      if (code === DisconnectReason.loggedOut) {
        emit({ event: 'error', category: 'session_logged_out' })
        exitAfter(2)
        return
      }
      if (code === DisconnectReason.connectionReplaced) {
        // Outro processo abriu a mesma sessao. Reconectar aqui so
        // substitui de volta e os dois se derrubam em loop: encerra e
        // deixa o servico unico avisar com backoff.
        diag('conexao substituida por outro processo; encerrando sem reconectar')
        emit({ event: 'error', category: 'session_replaced' })
        exitAfter(2)
        return
      }
      if (!stopping) {
        diag(`conexão caiu (status ${code}); reconectando em 5s`)
        const velho = sock
        setTimeout(() => { try { velho?.end(undefined) } catch {} process.on('unhandledRejection', (err) => diag(`rejeicao nao tratada: ${err?.message || err}`))
process.on('uncaughtException', (err) => { diag(`excecao nao tratada: ${err?.stack || err}`); exitAfter(1) })
connect().catch(fatal) }, 5000)
      }
    }
  })
}

async function waitReady(ms) {
  const deadline = Date.now() + ms
  while (!ready && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 500))
  }
  return ready
}

const TARGET_RE = /^\d[\d-]*@g\.us$/
const allowedTargets = new Set(JSON.parse(process.env.PROMO_ALLOWED_TARGETS || "[]"))
const allowedCouponGroups = new Set(JSON.parse(process.env.PROMO_COUPON_ALLOWED_GROUPS || "[]"))

// Troca as listas no worker vivo (servico unico): sem reconectar, sem
// perder o buffer dos grupos que continuam autorizados.
function replaceAllowed(set, values) {
  const next = new Set((Array.isArray(values) ? values : [])
    .filter((id) => typeof id === 'string' && TARGET_RE.test(id)))
  set.clear()
  for (const id of next) set.add(id)
  return set.size
}

function messageText(message) {
  let current = message
  for (let depth = 0; current && depth < 6; depth += 1) {
    if (typeof current.conversation === 'string') return current.conversation
    if (typeof current.extendedTextMessage?.text === 'string') return current.extendedTextMessage.text
    for (const key of ['imageMessage', 'videoMessage', 'documentMessage']) {
      if (typeof current[key]?.caption === 'string') return current[key].caption
    }
    current = current.ephemeralMessage?.message
      || current.viewOnceMessage?.message
      || current.viewOnceMessageV2?.message
      || current.documentWithCaptionMessage?.message
  }
  return ''
}

function timestampSeconds(value) {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) return Math.floor(value)
  if (value && typeof value.toNumber === 'function') {
    const seconds = value.toNumber()
    return Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : null
  }
  return null
}


function rememberCouponMessage(item, source) {
  const key = item?.key
  if (!key?.remoteJid || !allowedCouponGroups.has(key.remoteJid)) return false
  const capturedAt = timestampSeconds(item.messageTimestamp)
  if (capturedAt == null) return false
  const id = typeof key.id === 'string' && key.id ? key.id : `${capturedAt}:${messageText(item.message).slice(0, 40)}`
  let byId = couponBuffer.get(key.remoteJid)
  if (!byId) { byId = new Map(); couponBuffer.set(key.remoteJid, byId) }
  if (byId.has(id)) return false
  byId.set(id, {
    group: key.remoteJid, message_id: id, text: messageText(item.message),
    captured_at: capturedAt, from_me: Boolean(key.fromMe), source,
    key: { remoteJid: key.remoteJid, id: key.id, fromMe: Boolean(key.fromMe),
           participant: key.participant },
  })
  if (byId.size > 500) {
    const sorted = [...byId.values()].sort((a, b) => a.captured_at - b.captured_at)
    for (const old of sorted.slice(0, byId.size - 500)) byId.delete(old.message_id)
  }
  return true
}

function couponMessagesFor(group, sinceSeconds, windowSeconds) {
  const floor = Math.max(sinceSeconds || 0, Math.floor(Date.now() / 1000) - windowSeconds)
  return [...(couponBuffer.get(group)?.values() || [])]
    .filter((m) => !m.from_me && m.text && m.captured_at > floor)
    .sort((a, b) => a.captured_at - b.captured_at)
}

async function waitHistoryQuiet(maxMs) {
  // A sincronizacao inicial chega em blocos logo apos conectar; espera
  // aquietar (2,5s sem bloco novo) ou o teto, o que vier primeiro.
  const deadline = Date.now() + maxMs
  while (Date.now() < deadline) {
    if (historyEvents > 0 && Date.now() - lastHistoryAt >= 2500) return
    await new Promise((r) => setTimeout(r, 250))
  }
}

async function fetchOlderHistory(group, wantTotal, windowSeconds) {
  // fetchMessageHistory (max 50/chamada) pede ao celular mensagens ANTERIORES
  // a ancora (a mais antiga conhecida do grupo); a resposta chega assincrona
  // em messaging-history.set (ON_DEMAND). Sem ancora conhecida nao ha como
  // pedir: devolve anchor_missing e quem chama usa so a sincronizacao.
  let pages = 0
  let anchorMissing = false
  const floor = Math.floor(Date.now() / 1000) - windowSeconds
  while (pages < 2) {
    const known = [...(couponBuffer.get(group)?.values() || [])]
      .sort((a, b) => a.captured_at - b.captured_at)
    if (known.length >= wantTotal) break
    const oldest = known[0]
    if (!oldest?.key?.id || oldest.captured_at <= floor) {
      anchorMissing = !oldest?.key?.id
      break
    }
    const before = couponBuffer.get(group)?.size || 0
    const eventsBefore = historyEvents
    try {
      await Promise.race([
        sock.fetchMessageHistory(50, oldest.key, oldest.captured_at * 1000),
        new Promise((_, reject) => setTimeout(
          () => reject(new Error('fetchMessageHistory timeout 8s')), 8000)),
      ])
    } catch (err) {
      // Degrada para buffer/escuta: bloqueia novas tentativas por
      // 30min e loga uma vez por causa, sem spam a cada ciclo/grupo.
      historyOnDemandBlockedUntil = Date.now() + 30 * 60000
      const causa = String(err?.message || err)
      if (historyErrorLogged !== causa) {
        historyErrorLogged = causa
        diag(`historico sob demanda indisponivel (${causa}); usando buffer/escuta e tentando de novo em 30min`)
      }
      break
    }
    pages += 1
    const deadline = Date.now() + 10000
    while (Date.now() < deadline) {
      if (historyEvents > eventsBefore && Date.now() - lastHistoryAt >= 1500) break
      await new Promise((r) => setTimeout(r, 250))
    }
    if ((couponBuffer.get(group)?.size || 0) <= before) break
  }
  return { pages, anchor_missing: anchorMissing }
}

async function handle(req) {
  if (req.cmd === 'exit') {
    stopping = true
    sock?.end(undefined)
    exitAfter(0)
    return null
  }
  if (req.cmd === 'ping') {
    return { ok: true, ready, targets: allowedTargets.size,
             coupon_groups: allowedCouponGroups.size }
  }
  if (req.cmd === 'set-allowed') {
    if (Array.isArray(req.targets)) replaceAllowed(allowedTargets, req.targets)
    if (Array.isArray(req.coupon_groups)) {
      replaceAllowed(allowedCouponGroups, req.coupon_groups)
      for (const group of [...couponBuffer.keys()]) {
        if (!allowedCouponGroups.has(group)) couponBuffer.delete(group)
      }
    }
    diag(`listas atualizadas sem reconectar: ${allowedTargets.size} destino(s), ${allowedCouponGroups.size} grupo(s) de captura`)
    return { ok: true, targets: allowedTargets.size,
             coupon_groups: allowedCouponGroups.size }
  }
  if (req.cmd === 'coupon-groups' || req.cmd === 'coupon-listen' || req.cmd === 'coupon-history') {
    if (!ready && !(await waitReady(60000))) {
      return { ok: false, error: 'WhatsApp desconectado' }
    }
    if (req.cmd === 'coupon-groups') {
      const groups = await sock.groupFetchAllParticipating()
      return {
        ok: true,
        groups: Object.entries(groups || {}).map(([id, group]) => ({
          id,
          name: typeof group?.subject === 'string' ? group.subject : '',
        })),
      }
    }
    const requested = Array.isArray(req.groups) ? req.groups : []
    const selected = [...new Set(requested)].filter((id) =>
      typeof id === 'string' && TARGET_RE.test(id) && allowedCouponGroups.has(id))
    if (!selected.length || selected.length !== new Set(requested).size) {
      return { ok: false, error: 'grupos não autorizados' }
    }
    const activeSocket = sock
    const wantHistory = req.cmd === 'coupon-history' && req.historico !== false
    const windowSeconds = Math.min(7 * 86400, Math.max(3600, Number(req.janela_horas) * 3600 || 48 * 3600))
    const limit = Math.min(200, Math.max(10, Number(req.limite) || 100))
    const since = (req.desde && typeof req.desde === 'object') ? req.desde : {}
    const stats = {}
    if (wantHistory) {
      // Orcamento fechado: historico nao pode passar do timeout do
      // pedido (120s) e matar o worker; o que nao couber vem no
      // proximo ciclo, do buffer.
      const prazo = Date.now() + 30000 // por grupo: send preempta entre grupos
      await waitHistoryQuiet(8000)
      for (const group of selected) {
        if (Date.now() < historyOnDemandBlockedUntil) { stats[group] = { pages: 0, anchor_missing: false, historico_bloqueado: true }; continue }
        if (Date.now() > prazo) { stats[group] = { pages: 0, anchor_missing: false, sem_tempo: true }; continue }
        stats[group] = await fetchOlderHistory(group, limit, windowSeconds)
      }
    }
    const duration = Math.min(120000, Math.max(0, Number(req.duration_ms) || 0))
    if (duration > 0) await new Promise((resolve) => setTimeout(resolve, duration))
    const messages = []
    const porGrupo = {}
    for (const group of selected) {
      const items = couponMessagesFor(group, Number(since[group]) || 0, windowSeconds).slice(-limit)
      porGrupo[group] = {
        mensagens: items.length,
        historico: items.filter((m) => m.source === 'history').length,
        ao_vivo: items.filter((m) => m.source === 'live').length,
        paginas_historico: stats[group]?.pages || 0,
        sem_ancora: Boolean(stats[group]?.anchor_missing),
      }
      for (const m of items) {
        messages.push({ group: m.group, message_id: m.message_id, text: m.text,
                        captured_at: m.captured_at, source: m.source })
      }
    }
    messages.sort((a, b) => a.captured_at - b.captured_at)
    if (!ready || sock !== activeSocket) {
      return { ok: false, partial: true, error: 'conexão interrompida durante captura', messages, por_grupo: porGrupo }
    }
    return { ok: true, messages, por_grupo: porGrupo, eventos_historico: historyEvents }
  }
  if (req.cmd !== 'send') return { ok: false, error: 'comando desconhecido' }
  if (!TARGET_RE.test(req.to || '')) return { ok: false, permanent: true, error: 'destino inválido' }
  if (!allowedTargets.has(req.to)) return { ok: false, permanent: true, error: 'grupo não autorizado' }
  if (!req.text) return { ok: false, permanent: true, error: 'mensagem vazia' }
  if (!ready && !(await waitReady(60000))) {
    return { ok: false, error: 'WhatsApp desconectado (timeout ao reconectar)' }
  }
  // Uma exceção após sendMessage pode significar perda da confirmação.
  let content = { text: req.text, linkPreview: null }
  if (req.imageUrl) {
    try {
      const image = await downloadImage(req.imageUrl, req.imageLimit, req.imageSeconds)
      content = { image, caption: req.text }
    } catch {
      diag('Imagem indisponível antes do envio. Usando texto.')
    }
  }
  const sent = await sock.sendMessage(req.to, content)
  const message_id = sent?.key?.id
  const status = proto.WebMessageInfo.Status
  const confirmed = [status.SERVER_ACK, status.DELIVERY_ACK, status.READ, status.PLAYED]
  if (!message_id) {
    return { ok: false, uncertain: true, message_id, error: 'sem confirmação' }
  }
  // sendMessage volta com status PENDING; a confirmacao do servidor vem
  // depois em messages.update. Esperar o ACK antes de responder/fechar,
  // senao a mensagem pode cair junto com o socket.
  let finalStatus = ackSeen.get(message_id) ?? sent.status
  if (!confirmed.includes(finalStatus)) {
    finalStatus = await new Promise((resolve) => {
      const timer = setTimeout(() => { ackWaiters.delete(message_id); resolve(null) }, 30000)
      ackWaiters.set(message_id, (st) => { clearTimeout(timer); resolve(st) })
      const seen = ackSeen.get(message_id)
      if (seen != null && confirmed.includes(seen)) {
        clearTimeout(timer); ackWaiters.delete(message_id); resolve(seen)
      }
    })
  }
  if (finalStatus == null || !confirmed.includes(finalStatus)) {
    return { ok: false, uncertain: true, message_id, error: 'sem confirmação do servidor (ACK)' }
  }
  return { ok: true, message_id }
}

// Pedidos são processados um de cada vez, na ordem de chegada.
let chain = Promise.resolve()
readline.createInterface({ input: process.stdin }).on('line', (line) => {
  chain = chain.then(async () => {
    let req
    try {
      req = JSON.parse(line)
    } catch {
      emit({ id: null, ok: false, error: 'JSON inválido' })
      return
    }
    try {
      const result = await handle(req)
      if (result !== null) emit({ id: req.id, ...result })
    } catch (err) {
      emit({ id: req.id, ok: false, uncertain: true, error: 'falha interna do WhatsApp' })
    }
  })
})
process.stdin.on('end', () => {
  chain.then(() => {
    stopping = true
    sock?.end(undefined)
    exitAfter(0)
  })
})

process.on('unhandledRejection', (err) => diag(`rejeicao nao tratada: ${err?.message || err}`))
process.on('uncaughtException', (err) => { diag(`excecao nao tratada: ${err?.stack || err}`); exitAfter(1) })
connect().catch(fatal)
