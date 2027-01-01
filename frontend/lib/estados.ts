/**
 * En qué va cada platillo que se cocina. Lo marca la dueña desde el panel (las cocineras no usan el sistema):
 * PENDIENTE = falta pedirlo a cocina → PEDIDO = ya se pidió → LISTO = ya está en su bolsa.
 * Cualquier paso se puede regresar si se marcó por error.
 */
import { supabase } from './supabase'
import { PedidoBloque } from './bloques'

export type EstadoPlatillo = 'PENDIENTE' | 'PEDIDO' | 'LISTO'

// La hora en que se pidió a cocina vive en una columna nueva (migración 12). Sin ella todo funciona igual, solo que
// "Ya pedido" no puede decir a qué hora se pidió cada tanda.
let hayHoraDePedido = true
/** El panel ya vio que la base no tiene la columna de la hora (ver `usePedidosDelDia`). */
export const baseSinHoraDePedido = () => { hayHoraDePedido = false }
export const baseConHoraDePedido = () => hayHoraDePedido

const DE_A = 80

/**
 * Pone el estado a esos platillos. `soloDesde`: solo cambia los que siguen en ese estado (si otra pantalla ya los
 * movió, no los pisa). Regresa cuántos cambió, o null si falló.
 */
export async function ponerEstado(ids: string[], estado: EstadoPlatillo, soloDesde?: EstadoPlatillo): Promise<number | null> {
  let cambiados = 0
  const ahora = new Date().toISOString()
  for (let k = 0; k < ids.length; k += DE_A) {
    const grupo = ids.slice(k, k + DE_A)
    const guardar = (conHora: boolean) => {
      const cambios: Record<string, string | null> = { estado_preparacion: estado }
      if (conHora && estado === 'PEDIDO') cambios.pedido_cocina_at = ahora
      if (conHora && estado === 'PENDIENTE') cambios.pedido_cocina_at = null
      let consulta = supabase.from('items_pedido').update(cambios).in('id', grupo)
      if (soloDesde) consulta = consulta.eq('estado_preparacion', soloDesde)
      return consulta.select('id')
    }
    let r = await guardar(hayHoraDePedido && estado !== 'LISTO')
    if (r.error && hayHoraDePedido && /pedido_cocina_at/.test(r.error.message)) {
      baseSinHoraDePedido()
      r = await guardar(false)
    }
    if (r.error) return null
    cambiados += r.data?.length ?? 0
  }
  return cambiados
}

/** El estado del pedido cuando NO está entregado, según sus platillos (igual que lo calcula la base). */
export function estadoSinEntregar(p: PedidoBloque): 'LISTO' | 'PREPARANDO' | 'RECIBIDO' {
  const listos = p.items_pedido.filter(i => i.estado_preparacion === 'LISTO').length
  return listos === p.items_pedido.length && listos > 0 ? 'LISTO' : listos > 0 ? 'PREPARANDO' : 'RECIBIDO'
}

/** Marca que esos pedidos ya salieron (o lo quita). Regresa false si falló. */
export async function marcarSalida(pedidos: PedidoBloque[], salio: boolean): Promise<boolean> {
  if (salio) {
    const { error } = await supabase.from('pedidos').update({ estado: 'ENTREGADO' }).in('id', pedidos.map(p => p.id))
    return !error
  }
  for (const p of pedidos) {
    const { error } = await supabase.from('pedidos').update({ estado: estadoSinEntregar(p) }).eq('id', p.id)
    if (error) return false
  }
  return true
}
