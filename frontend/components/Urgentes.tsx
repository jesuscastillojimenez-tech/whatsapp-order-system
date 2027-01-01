'use client'

/**
 * Pedidos de última hora: SOLO los pedidos nuevos que entraron cuando faltaban 45 minutos o menos para que saliera su
 * lugar y todavía no se piden a cocina (ya no avisa por lo que "se olvidó marcar" de un bloque que se está empacando).
 * Sale arriba de Hoy, Comandas y Empaque para que no haya que buscarlo; "Ya lo pedí" lo quita.
 *
 * Mientras NADIE lo ha visto en este aparato avisa fuerte: una franja roja que parpadea y se queda pegada arriba aunque
 * se baje por la pantalla ("Amelia pidió 1 Chilaquiles para LMN · sale en 36 min"), el timbre tres veces, el título de la
 * pestaña del navegador parpadeando y el botón de su lugar parpadeando (eso lo pinta cada pantalla con `useUrgentes`).
 * "👀 Enterado" lo calma: deja de parpadear y de sonar, y se queda en la lista roja hasta que se pide a cocina.
 */
import { useEffect, useRef, useState } from 'react'
import { PedidoBloque, Urgente, quienPide } from '../lib/bloques'
import { Sede, horaBonita, lugarCorto } from '../lib/sedes'
import { ponerEstado } from '../lib/estados'
import { marcarVistos, useUrgentes } from '../lib/urgentes'
import { guardarSonido, sonidoEncendido, timbrar } from '../lib/sonido'

const cuandoSale = (u: Urgente) => {
  const hora = u.bloque.hora ? horaBonita(u.bloque.hora) : null
  return u.faltan === null ? 'sin hora de salida'
    : u.faltan <= 0 ? `ya pasó su hora (${hora})`
      : u.faltan <= 59 ? `sale en ${u.faltan} min (${hora})` : `sale a las ${hora}`
}

export function Urgentes({ pedidos, sedes, zona, avisar, recargar }: {
  pedidos: PedidoBloque[]
  sedes: Sede[]
  zona: string
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  recargar: () => void
}) {
  const { lista, sinVer } = useUrgentes(pedidos, sedes, zona)
  // El sonido va encendido salvo que en este aparato lo hayan apagado
  const [sonido, setSonido] = useState(() => sonidoEncendido())

  // Pita solo cuando aparece uno que no estaba (no cada vez que la pantalla se actualiza)
  const conocidos = useRef<Set<string> | null>(null)
  useEffect(() => {
    const ids = new Set(sinVer.map(u => u.pedido.id))
    const hayNuevo = conocidos.current !== null && [...ids].some(id => !conocidos.current!.has(id))
    conocidos.current = ids
    // El mismo timbre suave de los pedidos nuevos (si acaba de sonar por ese mismo pedido, no suena doble)
    if (hayNuevo && sonido) timbrar(3)
  }, [sinVer, sonido])

  // Mientras hay alguno sin ver, el título de la pestaña del navegador parpadea (se nota aunque estén en otra pestaña)
  const haySinVer = sinVer.length > 0
  useEffect(() => {
    if (!haySinVer) return
    const original = document.title
    let encendido = false
    const parpadeo = setInterval(() => {
      encendido = !encendido
      document.title = encendido ? '🚨 PEDIDO DE ÚLTIMA HORA' : original
    }, 1000)
    return () => { clearInterval(parpadeo); document.title = original }
  }, [haySinVer])

  function cambiarSonido() {
    const nuevo = !sonido
    setSonido(nuevo)
    guardarSonido(nuevo)
    if (nuevo) timbrar(3, true) // Así se oye cómo suena
  }

  async function yaLoPedi(u: Urgente, quien: string) {
    marcarVistos([u.pedido.id])
    const n = await ponerEstado(u.itemIds, 'PEDIDO', 'PENDIENTE')
    avisar(n === null ? 'No se pudo guardar' : `Lo de ${quien} quedó como pedido a cocina`, n === null ? 'error' : 'ok')
    recargar()
  }

  if (lista.length === 0) return null

  return (
    <>
      {sinVer.length > 0 && (
        // La franja que no se puede no ver: pegada arriba y parpadeando hasta que alguien toca "Enterado"
        <div role="alert" className="alerta-viva sticky top-[4.5rem] sm:top-[7.75rem] z-20 mb-3 px-4 py-3 rounded-2xl text-white shadow-lg flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            <p className="text-sm font-black tracking-wide">🚨 {sinVer.length === 1 ? 'PEDIDO DE ÚLTIMA HORA' : `${sinVer.length} PEDIDOS DE ÚLTIMA HORA`}</p>
            {sinVer.slice(0, 3).map(u => (
              <p key={u.pedido.id} className="text-xl font-bold leading-tight">
                {quienPide(u.pedido)} · 📍 {lugarCorto(u.bloque.sedeNombre)} · {cuandoSale(u)}
                <span className="block text-lg font-semibold">{u.lineas.join(' · ')}</span>
              </p>
            ))}
            {sinVer.length > 3 && <p className="text-base font-semibold">y {sinVer.length - 3} más abajo</p>}
          </div>
          <button type="button" onClick={() => marcarVistos(sinVer.map(u => u.pedido.id))}
            className="shrink-0 px-5 py-3 rounded-xl bg-white text-lg font-black text-red-800 hover:bg-red-50">
            👀 Enterado
          </button>
        </div>
      )}

      <section className="mb-4 p-4 rounded-2xl bg-red-50 border-2 border-red-400">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-bold text-red-900">
            🚨 {lista.length === 1 ? 'Un pedido de última hora' : `${lista.length} pedidos de última hora`}: falta pedirlos a cocina
          </h2>
          <button type="button" onClick={cambiarSonido} aria-pressed={sonido}
            className="px-3 py-1.5 rounded-xl border border-red-300 bg-white text-sm font-semibold text-red-900 hover:bg-red-100">
            {sonido ? '🔔 Con sonido' : '🔕 Sin sonido'}
          </button>
        </div>
        <ul className="space-y-2">
          {lista.map(u => {
            const quien = quienPide(u.pedido)
            const nadieLoHaVisto = sinVer.includes(u)
            return (
              <li key={u.pedido.id} className={`p-3 rounded-xl bg-white border flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${nadieLoHaVisto ? 'border-red-500 aro-vivo' : 'border-red-200'}`}>
                <div className="min-w-0">
                  <p className="text-lg font-bold">
                    📍 {lugarCorto(u.bloque.sedeNombre)} · <span className={u.faltan !== null && u.faltan <= 15 ? 'text-red-700' : ''}>{cuandoSale(u)}</span>
                  </p>
                  <p className="text-lg text-stone-900">
                    <strong>{quien}:</strong> {u.lineas.join(' · ')}
                  </p>
                </div>
                <button type="button" onClick={() => yaLoPedi(u, quien)}
                  className="shrink-0 px-5 py-3 rounded-xl text-base font-bold text-white bg-orange-600 hover:bg-orange-700">
                  ✅ Ya lo pedí
                </button>
              </li>
            )
          })}
        </ul>
      </section>
    </>
  )
}
