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

const emit = (obj) => process.stdout.write(JSON.stringify(obj) + '\n')
const diag = (msg) => process.stderr.write(`[worker] ${msg}\n`)
// Espera a linha sair antes de encerrar; sem isso o pipe pode perder a mensagem.
const exitAfter = (code) => process.stdout.write('', () => process.exit(code))
const fatal = (err) => {
  emit({ event: 'error', error: 'falha interna do WhatsApp' })
  exitAfter(1)
}

async function connect() {
  if (!existsSync(join(AUTH_DIR, 'creds.json'))) {
    emit({ event: 'error', error: 'sessão não pareada: rode "node test.mjs list" e escaneie o QR' })
    exitAfter(2)
    return
  }
  protectSession(AUTH_DIR)
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  const { version } = await fetchLatestBaileysVersion()
  sock = makeWASocket({ version, auth: state, logger, printQRInTerminal: false })
  sock.ev.on('creds.update', saveCreds)
  sock.ev.on('connection.update', (update) => {
    const { connection, lastDisconnect } = update
    if (connection === 'open') {
      ready = true
      diag('conectado')
      emit({ event: 'ready' })
    }
    if (connection === 'close') {
      ready = false
      const code = lastDisconnect?.error?.output?.statusCode
      if (code === DisconnectReason.loggedOut) {
        emit({ event: 'error', error: 'sessão encerrada no celular; repareie com "node test.mjs list"' })
        exitAfter(2)
        return
      }
      if (!stopping) {
        diag(`conexão caiu (status ${code}); reconectando em 5s`)
        setTimeout(() => connect().catch(fatal), 5000)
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

const TARGET_RE = /^(\d[\d-]*@g\.us|\d+@s\.whatsapp\.net)$/

async function handle(req) {
  if (req.cmd === 'exit') {
    stopping = true
    sock?.end(undefined)
    exitAfter(0)
    return null
  }
  if (req.cmd !== 'send') return { ok: false, error: 'comando desconhecido' }
  if (!TARGET_RE.test(req.to || '')) return { ok: false, permanent: true, error: 'destino inválido' }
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
  if (!message_id || sent.status == null || !confirmed.includes(sent.status)) {
    return { ok: false, uncertain: true, message_id, error: 'sem confirmação' }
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

connect().catch(fatal)
