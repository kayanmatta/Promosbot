import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export const cn = (...values: ClassValue[]) => twMerge(clsx(values))

export function post(path: "/api/login" | "/api/logout"|"/api/kw-auto/sistema" | "/api/discovery/search" | "/api/radar" | "/api/radar/interpret" | "/api/radar/batch" | "/api/radar/archive" | "/api/radar/pilot", body: object) {
  return fetch(path, {method:"POST", credentials:"same-origin", headers:{
    "Content-Type":"application/json","X-KW-Request":"admin"
  }, body:JSON.stringify(body), signal: AbortSignal.timeout(12000)})
}
