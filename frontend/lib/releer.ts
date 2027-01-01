import { llamarApi } from './api'

/**
 * Vuelve a pasar por el cuaderno todos los chats de hoy (sin duplicar pedidos). Sirve, por ejemplo, después de cargar
 * el menú del día si ya habían llegado pedidos: sin menú solo se puede anotar la carta. Devuelve el texto para avisar.
 */
export async function releerChatsDeHoy(): Promise<{ ok: boolean; texto: string }> {
  try {
    const r = await llamarApi<{ mensajes: number }>('/api/v1/admin/whatsapp/releer-hoy', { metodo: 'POST' })
    return { ok: true, texto: `Leyendo otra vez ${r.mensajes} mensajes de hoy: los pedidos aparecen en uno o dos minutos` }
  } catch (e) {
    return { ok: false, texto: e instanceof Error ? e.message : 'No se pudieron releer los chats' }
  }
}
