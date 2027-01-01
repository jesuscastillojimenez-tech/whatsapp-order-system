/**
 * La lista de clientes: a dónde y a qué hora se le manda a cada uno. Es lo que el sistema usa cuando el cliente no lo
 * dice en su mensaje. El lugar vive en `clientes.sede_habitual_id`; si la dueña lo había corregido en su ficha
 * (`costumbre_duena.lugar_sede_id`), esa corrección manda sobre lo demás, así que se cambian los dos juntos.
 */
import { supabase } from './supabase'
import { PedidoBloque, selectPedido } from './bloques'
import { Costumbre } from './fichas'
import { sinAvisoDeLugar } from './pedidosDelDia'
import { isoDeHoy } from './sedes'

export interface Cliente {
  id: string
  nombre: string | null
  telefono: string
  sede_habitual_id: string | null
  total_pedidos: number
  ultimo_pedido_at: string | null
  costumbre: Costumbre | null
  costumbre_duena: Costumbre | null
}

export async function cargarClientes(): Promise<Cliente[]> {
  const { data, error } = await supabase.from('clientes')
    .select('id, nombre, telefono, sede_habitual_id, total_pedidos, ultimo_pedido_at, costumbre, costumbre_duena')
    .gt('total_pedidos', 0).order('nombre')
  if (error) console.error('Error al cargar clientes:', error)
  return (data as Cliente[]) || []
}

/** El lugar que el sistema usa para este cliente: el que corrigió la dueña en su ficha o, si no, el de siempre. */
export const lugarDe = (c: Pick<Cliente, 'sede_habitual_id' | 'costumbre_duena'>) => c.costumbre_duena?.lugar_sede_id || c.sede_habitual_id

/** Guarda el lugar de un cliente para las próximas veces (sin tocar sus pedidos). */
export async function recordarLugar(clienteId: string, sedeId: string): Promise<boolean> {
  const { data } = await supabase.from('clientes').select('costumbre_duena').eq('id', clienteId).limit(1)
  const deLaDuena = (data?.[0]?.costumbre_duena as Costumbre | null) ?? null
  // Queda en dos lugares: su lugar de siempre y "lo puso la dueña" (costumbre_duena), que manda sobre lo que el sistema
  // deduzca de sus pláticas anteriores. Así el lugar asignado no se regresa solo.
  const resto = Object.fromEntries(Object.entries(deLaDuena ?? {}).filter(([k, v]) => k !== 'lugar' && v !== null && v !== ''))
  const { error } = await supabase.from('clientes')
    .update({ sede_habitual_id: sedeId, costumbre_duena: { ...resto, lugar_sede_id: sedeId } }).eq('id', clienteId)
  if (!error) return true
  // Sin la migración 11 no existe costumbre_duena: se guarda al menos su lugar de siempre
  const { error: otro } = await supabase.from('clientes').update({ sede_habitual_id: sedeId }).eq('id', clienteId)
  return !otro
}

/** Cambia el lugar del cliente y también el de sus pedidos de hoy que todavía no salen. Devuelve cuántos pedidos movió, o null si falló. */
export async function cambiarLugarDelCliente(clienteId: string, sedeId: string, hoy: string): Promise<number | null> {
  if (!(await recordarLugar(clienteId, sedeId))) return null
  const { data } = await supabase.from('pedidos').select('id, notas, sede_id')
    .eq('cliente_id', clienteId).eq('fecha_operacion', hoy).not('estado', 'in', '(ENTREGADO,CANCELADO)')
  const porMover = ((data as { id: string; notas: string | null; sede_id: string | null }[]) || []).filter(p => p.sede_id !== sedeId)
  let movidos = 0
  for (const p of porMover) {
    const { error } = await supabase.from('pedidos').update({ sede_id: sedeId, notas: sinAvisoDeLugar(p.notas) }).eq('id', p.id)
    if (error) console.error('No se pudo mover el pedido', p.id, error)
    else movidos++
  }
  return movidos === porMover.length ? movidos : null
}

/** Avisa a las pantallas abiertas (Hoy, Cocina, Empaque) que vuelvan a leer los pedidos de hoy de este cliente. */
async function avisarPantallas(clienteId: string, hoy: string) {
  await supabase.from('pedidos').update({ cliente_id: clienteId }).eq('cliente_id', clienteId).eq('fecha_operacion', hoy)
}

/**
 * La hora a la que se le manda siempre ("14:00"); vacía = la de su lugar (o la que el sistema vio que acostumbra).
 * También cambia la hora de sus pedidos de hoy que todavía no salen.
 */
export async function guardarHoraDelCliente(c: Pick<Cliente, 'id' | 'costumbre_duena'>, hora: string, hoy: string, zona: string): Promise<boolean> {
  const resto = Object.fromEntries(Object.entries(c.costumbre_duena ?? {}).filter(([k, v]) => k !== 'hora' && v !== null && v !== ''))
  const nueva = hora ? { ...resto, hora } : resto
  const { error } = await supabase.from('clientes').update({ costumbre_duena: Object.keys(nueva).length ? nueva : null }).eq('id', c.id)
  if (error) return false
  await supabase.from('pedidos').update({ hora_entrega_programada: hora ? isoDeHoy(hoy, hora, zona) : null })
    .eq('cliente_id', c.id).eq('fecha_operacion', hoy).not('estado', 'in', '(ENTREGADO,CANCELADO)')
  return true
}

/**
 * El nombre del cliente como lo conoce la dueña. Queda marcado como suyo (`costumbre_duena.nombre`) para que el sistema
 * no lo cambie por el nombre de perfil de WhatsApp en su siguiente pedido, y se ve de inmediato en sus pedidos de hoy.
 */
export async function guardarNombreDelCliente(clienteId: string, nombre: string, hoy?: string): Promise<boolean> {
  const limpio = nombre.trim()
  const { data } = await supabase.from('clientes').select('costumbre_duena').eq('id', clienteId).limit(1)
  const deLaDuena = (data?.[0]?.costumbre_duena as Costumbre | null) ?? {}
  const { error } = await supabase.from('clientes').update({ nombre: limpio, costumbre_duena: { ...deLaDuena, nombre: limpio } }).eq('id', clienteId)
  if (error) {
    const { error: otro } = await supabase.from('clientes').update({ nombre: limpio }).eq('id', clienteId)
    if (otro) return false
  }
  if (hoy) await avisarPantallas(clienteId, hoy)
  return true
}

/**
 * Las indicaciones fijas de un cliente, escritas por la dueña ("Siempre pide pechuga asada sola, sin sopa, arroz ni
 * agua"). Van en su ficha (`costumbre_duena.indicaciones`): el bot las lee cada vez que ese cliente pide. Vacío = quitarlas.
 */
export async function guardarIndicaciones(clienteId: string, texto: string): Promise<boolean> {
  const { data, error: alLeer } = await supabase.from('clientes').select('costumbre_duena').eq('id', clienteId).limit(1)
  if (alLeer) return false
  const resto = Object.fromEntries(Object.entries((data?.[0]?.costumbre_duena as Costumbre | null) ?? {}).filter(([k, v]) => k !== 'indicaciones' && v !== null && v !== ''))
  const limpio = texto.trim()
  const nueva = limpio ? { ...resto, indicaciones: limpio } : resto
  const { error } = await supabase.from('clientes').update({ costumbre_duena: Object.keys(nueva).length ? nueva : null }).eq('id', clienteId)
  return !error
}

/** Un pedido anterior del cliente, con el día en que lo hizo. */
export type PedidoDelHistorial = PedidoBloque & { fecha_operacion: string }

/** Los pedidos que ha hecho un cliente (sin los cancelados), del más reciente al más viejo. null si falló. */
export async function historialDelCliente(clienteId: string, cuantos = 60): Promise<PedidoDelHistorial[] | null> {
  const { data, error } = await supabase.from('pedidos').select(`fecha_operacion, ${selectPedido(false)}`)
    .eq('cliente_id', clienteId).neq('estado', 'CANCELADO')
    .order('fecha_operacion', { ascending: false }).order('folio', { ascending: false }).limit(cuantos)
  if (error) { console.error('Error al cargar el historial del cliente:', error); return null }
  return (data as unknown as PedidoDelHistorial[]) || []
}
