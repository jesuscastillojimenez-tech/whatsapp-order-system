import { supabase } from './supabase'

export interface Sede {
  id: string
  nombre: string
  activa: boolean
  hora_entrega: string | null // "13:15" (o "13:15:00" como lo guarda la base)
  orden: number | null
}

/** Lugar interno para pedidos sin lugar claro (lo crea el bot; nunca se ofrece a nadie). */
export const LUGAR_POR_CONFIRMAR = '⚠ Lugar por confirmar'

export const esPorConfirmar = (sede?: { nombre: string } | null) => !sede || sede.nombre === LUGAR_POR_CONFIRMAR

/**
 * Lugares con su hora de entrega. Si la base todavía no tiene las columnas de horario
 * (migración 10 sin aplicar), regresa los lugares sin hora y `conHorario: false`.
 */
export async function cargarSedes(): Promise<{ sedes: Sede[]; conHorario: boolean }> {
  const conHora = await supabase.from('sedes_entrega').select('id, nombre, activa, hora_entrega, orden')
  if (!conHora.error) return { sedes: (conHora.data as Sede[]) || [], conHorario: true }
  const sinHora = await supabase.from('sedes_entrega').select('id, nombre, activa')
  const sedes = ((sinHora.data as Omit<Sede, 'hora_entrega' | 'orden'>[]) || []).map(s => ({ ...s, hora_entrega: null, orden: null }))
  return { sedes, conHorario: false }
}

/** Nombre corto del lugar para botones y avisos: "LMN - Foro Verde - Local 14 (QRS)" → "LMN". */
export const lugarCorto = (nombre: string) => nombre.split(/\s+-\s+|\(/)[0].trim() || nombre

/** "13:15:00" → "13:15" */
export const horaHHMM = (hora: string | null | undefined): string | null => (hora ? hora.slice(0, 5) : null)

/** El momento "ese día a las HH:MM" en la zona del negocio, en formato ISO (para guardar una hora de entrega). */
export function isoDeHoy(fecha: string, hhmm: string, zona: string): string {
  const comoUtc = new Date(`${fecha}T${hhmm}:00Z`)
  const enZona = new Date(comoUtc.toLocaleString('en-US', { timeZone: zona }))
  const enUtc = new Date(comoUtc.toLocaleString('en-US', { timeZone: 'UTC' }))
  return new Date(comoUtc.getTime() + (enUtc.getTime() - enZona.getTime())).toISOString()
}

/** "13:15" → "1:15 pm" (como se dice en la cocina). */
export function horaBonita(hhmm: string | null): string {
  if (!hhmm) return 'Sin hora'
  const [h, m] = hhmm.split(':').map(Number)
  const sufijo = h >= 12 ? 'pm' : 'am'
  const h12 = h % 12 === 0 ? 12 : h % 12
  return `${h12}:${String(m).padStart(2, '0')} ${sufijo}`
}
