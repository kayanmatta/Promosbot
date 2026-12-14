import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('../image_download.py', import.meta.url))

// A URL não entra na linha de comando. A política HTTP é compartilhada com os coletores.
export function downloadImage(url, limit = 5242880, seconds = 45) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 16777216 ||
      !Number.isInteger(seconds) || seconds < 1 || seconds > 300 ||
      typeof url !== 'string' || Buffer.byteLength(url) > 8192) {
    return Promise.reject(new Error('Parâmetros de imagem inválidos'))
  }
  return new Promise((resolve, reject) => {
    const python = process.env.PROMO_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
    const child = spawn(python, ['-E', '-s', '-B', script, String(limit), String(seconds)], {
      stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true, timeout: seconds * 1000,
      env: { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot }
    })
    const chunks = []
    let size = 0
    const fail = () => {
      child.kill()
      reject(new Error('Download da imagem recusado'))
    }
    child.on('error', fail)
    child.stdin.on('error', fail)
    child.stdout.on('error', fail)
    child.stdout.on('data', chunk => {
      size += chunk.length
      if (size > limit) return fail()
      chunks.push(chunk)
    })
    child.on('close', code => {
      if (code === 0 && size > 0 && size <= limit) resolve(Buffer.concat(chunks))
      else reject(new Error('Imagem indisponível'))
    })
    child.stdin.end(url)
  })
}
