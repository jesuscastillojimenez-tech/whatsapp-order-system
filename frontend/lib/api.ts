import { supabase } from './supabase'

const CONFIGURADA = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/$/, '')

/**
 * Dónde está el backend. Si el panel se abre desde otro aparato de la misma red (el celular con el WiFi
 * del local: http://192.168.x.x:3000) y la URL configurada es "localhost", el backend está en esa misma
 * computadora, puerto 8000.
 */
function apiBase(): string {
  if (typeof window === 'undefined' || !/\/\/(localhost|127\.0\.0\.1)(:|\/|$)/.test(CONFIGURADA)) return CONFIGURADA
  const { protocol, hostname } = window.location
  if (hostname === 'localhost' || hostname === '127.0.0.1') return CONFIGURADA
  return `${protocol}//${hostname}:${new URL(CONFIGURADA).port || '8000'}`
}

export const API_BASE = apiBase()

/** Llama al backend FastAPI con el JWT de la sesión actual. */
export async function llamarApi<T = unknown>(ruta: string, opciones: { metodo?: string; cuerpo?: unknown } = {}): Promise<T> {
  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  const res = await fetch(`${API_BASE}${ruta}`, {
    method: opciones.metodo ?? 'GET',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: opciones.cuerpo === undefined ? undefined : JSON.stringify(opciones.cuerpo),
  })
  const json = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(json.detail || `Error ${res.status} del servidor`)
  return json as T
}
