'use client'

import { useEffect, useState } from 'react'
import { llamarApi } from './api'

/** Un mensaje de hoy en el chat de un cliente: lo que escribió él o lo que le contestó la dueña. */
export interface MensajeDeHoy { rol: 'cliente' | 'duena'; texto: string; ts: string | null }

/** Por teléfono (o código "lid:…" si WhatsApp no mandó el número): lo que se escribió hoy en ese chat. */
export type Platicas = Record<string, MensajeDeHoy[]>

const NO_ES_TEXTO = /^\[(nota de voz|foto, archivo o sticker)\]$/

/**
 * Lo que se escribió hoy en cada chat. Sirve para buscar un pedido por lo que dijo el cliente y para encontrar su chat
 * en el WhatsApp del celular cuando el pedido llegó sin número o sin nombre. Se vuelve a pedir cuando cambia `senal`
 * (ej. cuántos pedidos hay) y cada minuto. Si el backend todavía no lo tiene, queda vacío y Hoy sigue igual.
 */
export function usePlaticasDeHoy(senal: number | string): Platicas {
  const [platicas, setPlaticas] = useState<Platicas>({})
  useEffect(() => {
    let activo = true
    const cargar = () => {
      llamarApi<Platicas>('/api/v1/admin/whatsapp/platicas-hoy')
        .then(d => { if (activo && d && typeof d === 'object' && !Array.isArray(d)) setPlaticas(d) })
        .catch(() => {})
    }
    cargar()
    const cadaMinuto = setInterval(cargar, 60_000)
    return () => { activo = false; clearInterval(cadaMinuto) }
  }, [senal])
  return platicas
}

/** Los mensajes de hoy del chat de ese pedido (vacío si no hay o si se anotó a mano). */
export const platicaDe = (platicas: Platicas | undefined, telefono: string | null | undefined): MensajeDeHoy[] =>
  (telefono && platicas?.[telefono]) || []

/** Todo lo que escribió el cliente hoy, junto (para buscar en él). */
export const escritoPor = (mensajes: MensajeDeHoy[]) => mensajes.filter(m => m.rol === 'cliente').map(m => m.texto).join(' ')

/**
 * El mensaje del cliente que mejor sirve para encontrar su chat en WhatsApp: el más largo que sí es texto (un saludo
 * corto lo escriben todos; "2 de milanesa con arroz para Kiosko" solo uno).
 */
export function mensajeParaBuscar(mensajes: MensajeDeHoy[]): MensajeDeHoy | null {
  const escritos = mensajes.filter(m => m.rol === 'cliente' && !NO_ES_TEXTO.test(m.texto.trim()))
  if (!escritos.length) return null
  return escritos.reduce((mejor, m) => (m.texto.length > mejor.texto.length ? m : mejor))
}
