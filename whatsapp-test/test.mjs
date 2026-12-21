import { existsSync, readFileSync } from 'node:fs'
import { protectSession } from './session.mjs'
import { downloadImage } from './image.mjs'

import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys'
import pino from 'pino'
import qrcode from 'qrcode-terminal'

const AUTH_DIR = 'auth-promo'

const SAMPLE_MESSAGE = `🔥 [DEMO] Air Fryer Digital 5L 220v com Wi-Fi

💸 De R$ 699,90 por R$ 349,90 (-50%)
🏪 Demo

🛒 https://example.com/produto-demo-1`

function promoMessage() {
  const file = process.env.PROMO_MESSAGE_FILE
  if (file && existsSync(file)) {
    return readFileSync(file, 'utf8').trim()
  }
  return SAMPLE_MESSAGE
}

async function connect() {
  protectSession(AUTH_DIR)
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR)
  const { version } = await fetchLatestBaileysVersion()
  const sock = makeWASocket({
    version,
    auth: state,
    logger: pino({ level: 'silent' }),
    printQRInTerminal: false,
  })
  sock.ev.on('creds.update', saveCreds)
  let pairingRequested = false
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Timeout esperando o QR ser escaneado (2 min). Rode de novo.')), 120000)
    sock.ev.on('connection.update', async (update) => {
      const { connection, lastDisconnect, qr } = update
      if (qr && process.env.WA_PAIR_PHONE && !state.creds.registered) {
        if (!pairingRequested) {
          pairingRequested = true
          try {
            const phone = process.env.WA_PAIR_PHONE.replace(/\D/g, '')
            const code = await sock.requestPairingCode(phone)
            console.log('\nCodigo de pareamento: ' + code)
            console.log('Digite o codigo no WhatsApp do celular.')
          } catch (error) {
            clearTimeout(timer)
            reject(new Error('Falha ao solicitar codigo de pareamento.'))
          }
        }
      } else if (qr) {
        console.clear()
        console.log('\nEscaneie o QR abaixo DENTRO do WhatsApp (nao com a camera/scanner do celular):\n')
        qrcode.generate(qr, { small: true })
        console.log('\nWhatsApp > Aparelhos conectados > Conectar aparelho.')
        console.log('Se este QR expirar, um novo aparece sozinho. Nao copie o texto do QR.\n')
      }
      if (connection === 'open') {
        clearTimeout(timer)
        console.log(`[ok] Conectado como ${sock.user?.id ?? 'numero desconhecido'}`)
        resolve()
      }
      if (connection === 'close') {
        const statusCode = lastDisconnect?.error?.output?.statusCode
        clearTimeout(timer)
        if (statusCode === DisconnectReason.loggedOut) {
          reject(new Error('Sessao encerrada (\"desconectar aparelho\"). Apague a pasta auth-promo e rode de novo.'))
        } else {
          reject(new Error(`Conexao fechada antes de abrir (status ${statusCode}). Rode de novo.`))
        }
      }
    })
  })
  return sock
}

function sortedGroups(groups) {
  return Object.values(groups).sort((a, b) => (a.subject || '').localeCompare(b.subject || ''))
}

function printGroups(groups) {
  if (groups.length === 0) {
    console.log('\nNenhum grupo encontrado para este numero.')
    console.log('Adicione o numero conectado como membro do grupo de teste e rode de novo.')
    return
  }
  console.log('\nGrupos (copie o nome ou o id ...@g.us):')
  groups.forEach((g, i) => {
    console.log(`${i + 1}. ${g.subject}  |  ${g.id}  |  ${g.participants?.length ?? '?'} participantes`)
  })
}

async function main() {
  const mode = process.argv[2] ?? 'list'
  const target = (mode === 'send-image' ? (process.argv[3] ?? '') : process.argv.slice(3).join(' ')).trim()
  const sock = await connect()
  try {
    const groups = sortedGroups(await sock.groupFetchAllParticipating())
    if (mode === 'list') {
      printGroups(groups)
    } else if (mode === 'join') {
      const code = target.split('/').filter(Boolean).pop()?.split(/[?#]/)[0] ?? ''
      if (!code) {
        throw new Error('Informe o link ou codigo: npm run join -- "https://chat.whatsapp.com/CODIGO"')
      }
      const info = await sock.groupGetInviteInfo(code).catch(() => undefined)
      if (info) {
        console.log(`Convite valido: grupo "${info.subject}" (${info.id}), ${info.participants?.length ?? '?'} participantes. Entrando...`)
      }
      const groupId = await sock.groupAcceptInvite(code)
      console.log(`\n[ok] Numero conectado entrou no grupo: ${groupId}`)
      const meta = await sock.groupMetadata(groupId).catch(() => undefined)
      if (meta) {
        console.log(`Grupo "${meta.subject}" | ${meta.id} | ${meta.participants?.length ?? '?'} participantes`)
      }
      console.log('\nAgora rode: npm run send -- "' + (meta?.subject ?? groupId) + '"')
    } else if (mode === 'send' || mode === 'send-image') {
      if (!target) {
        printGroups(groups)
        throw new Error('Informe o grupo: npm run send -- "Nome do Grupo" ou o id ...@g.us')
      }
      const byId = groups.find((g) => g.id === target)
      const matches = byId ? [byId] : groups.filter((g) => (g.subject || '').toLowerCase().includes(target.toLowerCase()))
      if (matches.length === 0) {
        printGroups(groups)
        throw new Error(`Grupo "${target}" nao encontrado para este numero.`)
      }
      if (matches.length > 1) {
        printGroups(matches)
        throw new Error('Mais de um grupo combina. Use o id ...@g.us exato.')
      }
      const group = matches[0]
      const text = promoMessage()
      if (mode === 'send-image') {
        const imageUrl = process.argv[4] ?? ''
        if (!imageUrl) {
          throw new Error('Informe a URL da imagem: node test.mjs send-image <grupo> <url-da-imagem>')
        }
        const image = await downloadImage(imageUrl)
        await sock.sendMessage(group.id, { image, caption: text })
        console.log('[ok] Imagem enviada')
      } else {
        await sock.sendMessage(group.id, { text })
        console.log(`\n[ok] Mensagem de teste enviada para "${group.subject}" (${group.id})`)
      }
    } else {
      throw new Error(`Modo desconhecido: ${mode}. Use "list", "join", "send" ou "send-image".`)
    }
  } finally {
    sock.end(undefined)
  }
}

main().catch((err) => {
  console.error(`\n[erro] falha no teste do WhatsApp`)
  console.error('Detalhes:', err?.message ?? 'Erro desconhecido')
  process.exit(1)
})


