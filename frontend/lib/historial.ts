/**
 * Historial de ventas (semana, mes o fechas a elegir), con los pedidos guardados en Supabase.
 * Solo hay pedidos desde que el sistema empezó a anotarlos (13/11/2026); las pláticas viejas de WhatsApp no son pedidos.
 */
import { supabase } from './supabase'
import { guisadoCorto } from './bloques'
import { LUGAR_POR_CONFIRMAR } from './sedes'

export interface PedidoHistorial {
  id: string
  folio: number | null
  fecha_operacion: string // "2026-11-16"
  total: number
  estado_pago: string
  cliente_nombre: string | null
  cliente_telefono: string | null
  cliente_id: string | null
  sedes_entrega: { nombre: string } | null
  pedido_paquetes: { cantidad: number }[]
  items_pedido: { cantidad: number; pedido_paquete_id: string | null; platillos: { nombre: string; categoria: string | null } | null }[]
}

const SELECT = `id, folio, fecha_operacion, total, estado_pago, cliente_nombre, cliente_telefono, cliente_id,
  sedes_entrega ( nombre ), pedido_paquetes ( cantidad ),
  items_pedido ( cantidad, pedido_paquete_id, platillos ( nombre, categoria ) )`

// --- Fechas "AAAA-MM-DD" (sin horas: la base ya guarda el día del negocio) ---

const aFecha = (iso: string) => new Date(`${iso}T12:00:00Z`)
const aISO = (d: Date) => d.toISOString().slice(0, 10)
export const sumarDias = (iso: string, n: number) => { const d = aFecha(iso); d.setUTCDate(d.getUTCDate() + n); return aISO(d) }

export type Rango = 'semana' | 'semana_pasada' | 'mes' | 'mes_pasado'
export const RANGOS: { id: Rango; nombre: string }[] = [
  { id: 'semana', nombre: 'Esta semana' },
  { id: 'semana_pasada', nombre: 'Semana pasada' },
  { id: 'mes', nombre: 'Este mes' },
  { id: 'mes_pasado', nombre: 'Mes pasado' },
]

/** Desde y hasta (incluidos) de cada rango; la semana empieza en lunes. */
export function fechasDe(rango: Rango, hoy: string): { desde: string; hasta: string } {
  const d = aFecha(hoy)
  const lunes = sumarDias(hoy, -((d.getUTCDay() + 6) % 7))
  const primeroDelMes = `${hoy.slice(0, 8)}01`
  switch (rango) {
    case 'semana': return { desde: lunes, hasta: hoy }
    case 'semana_pasada': return { desde: sumarDias(lunes, -7), hasta: sumarDias(lunes, -1) }
    case 'mes': return { desde: primeroDelMes, hasta: hoy }
    case 'mes_pasado': {
      const finAnterior = sumarDias(primeroDelMes, -1)
      return { desde: `${finAnterior.slice(0, 8)}01`, hasta: finAnterior }
    }
  }
}

/** Todos los pedidos no cancelados del rango (de 1000 en 1000: la base no da más por consulta). */
export async function cargarPedidos(desde: string, hasta: string): Promise<PedidoHistorial[]> {
  const todos: PedidoHistorial[] = []
  for (let desdeFila = 0; ; desdeFila += 1000) {
    const { data, error } = await supabase.from('pedidos').select(SELECT)
      .gte('fecha_operacion', desde).lte('fecha_operacion', hasta).neq('estado', 'CANCELADO')
      .order('fecha_operacion').order('folio').range(desdeFila, desdeFila + 999)
    if (error) throw new Error(error.message)
    const filas = (data as unknown as PedidoHistorial[]) || []
    todos.push(...filas)
    if (filas.length < 1000) return todos
  }
}

// --- Resumen (función pura) ---

export interface Fila { nombre: string; pedidos: number; vendido: number; cantidad: number }

export interface Resumen {
  vendido: number
  pedidos: number
  comidas: number
  promedio: number
  porCobrar: number
  porDia: { fecha: string; pedidos: number; vendido: number }[]
  porLugar: Fila[]
  guisados: Fila[]
  carta: Fila[]
  clientes: Fila[]
}

const esExtra = (nombre: string) => /\bextras?\b/i.test(nombre)

function sumar(mapa: Map<string, Fila>, nombre: string, cambio: Partial<Fila>) {
  const f = mapa.get(nombre) ?? { nombre, pedidos: 0, vendido: 0, cantidad: 0 }
  f.pedidos += cambio.pedidos ?? 0
  f.vendido += cambio.vendido ?? 0
  f.cantidad += cambio.cantidad ?? 0
  mapa.set(nombre, f)
}

export function resumir(pedidos: PedidoHistorial[], desde: string, hasta: string): Resumen {
  const dias = new Map<string, { fecha: string; pedidos: number; vendido: number }>()
  for (let f = desde; f <= hasta; f = sumarDias(f, 1)) dias.set(f, { fecha: f, pedidos: 0, vendido: 0 })
  const lugares = new Map<string, Fila>(), guisados = new Map<string, Fila>(), carta = new Map<string, Fila>()
  const clientes = new Map<string, Fila & { clave: string }>()
  let vendido = 0, porCobrar = 0, comidas = 0

  for (const p of pedidos) {
    const total = Number(p.total || 0)
    vendido += total
    if (p.estado_pago !== 'PAGADO') porCobrar += total
    const dia = dias.get(p.fecha_operacion)
    if (dia) { dia.pedidos += 1; dia.vendido += total }

    const lugar = p.sedes_entrega?.nombre && p.sedes_entrega.nombre !== LUGAR_POR_CONFIRMAR ? p.sedes_entrega.nombre : 'Sin lugar'
    sumar(lugares, lugar, { pedidos: 1, vendido: total })

    comidas += p.pedido_paquetes.reduce((s, pp) => s + (pp.cantidad || 0), 0)
    for (const i of p.items_pedido) {
      const nombre = i.platillos?.nombre
      if (!nombre || esExtra(nombre)) continue
      const categoria = (i.platillos?.categoria || '').toUpperCase()
      if (categoria === 'GUISADO') sumar(guisados, guisadoCorto(nombre, []), { cantidad: i.cantidad })
      else if (categoria === 'CARTA') { sumar(carta, nombre, { cantidad: i.cantidad }); comidas += i.cantidad }
    }

    const clave = p.cliente_id || p.cliente_telefono || `pedido-${p.id}`
    const c = clientes.get(clave) ?? { clave, nombre: p.cliente_nombre?.trim() || 'Sin nombre', pedidos: 0, vendido: 0, cantidad: 0 }
    if (p.cliente_nombre?.trim()) c.nombre = p.cliente_nombre.trim() // El nombre más reciente
    c.pedidos += 1
    c.vendido += total
    clientes.set(clave, c)
  }

  const porVenta = (a: Fila, b: Fila) => b.vendido - a.vendido || b.pedidos - a.pedidos || a.nombre.localeCompare(b.nombre, 'es')
  const porCantidad = (a: Fila, b: Fila) => b.cantidad - a.cantidad || a.nombre.localeCompare(b.nombre, 'es')
  return {
    vendido, pedidos: pedidos.length, comidas, porCobrar,
    promedio: pedidos.length ? vendido / pedidos.length : 0,
    porDia: [...dias.values()],
    porLugar: [...lugares.values()].sort(porVenta),
    guisados: [...guisados.values()].sort(porCantidad).slice(0, 10),
    carta: [...carta.values()].sort(porCantidad).slice(0, 10),
    clientes: [...clientes.values()].sort((a, b) => b.pedidos - a.pedidos || b.vendido - a.vendido).slice(0, 10),
  }
}
