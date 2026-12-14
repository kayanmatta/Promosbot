import { chmodSync, lstatSync, mkdirSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

export function protectSession(dir) {
  if (process.platform === 'win32') return
  process.umask(0o077)
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  if (!lstatSync(dir).isDirectory()) throw new Error('Diretório inválido')
  chmodSync(dir, 0o700)
  for (const name of readdirSync(dir)) {
    const file = join(dir, name)
    if (!lstatSync(file).isFile()) throw new Error('Arquivo de sessão inválido')
    chmodSync(file, 0o600)
  }
}
