'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { llamarApi } from '../lib/api'
import { horaLocal } from '../lib/sesion'

interface ClienteEnEspera {
  telefono: string
  nombre: string | null
  motivo: 'lugar_nuevo' | 'contestaste_tu'
  lugar: string | null
  ultimo_mensaje: string | null
  hasta: string
}

/** Clientes con los que el bot está callado y esperan que la dueña les conteste. */
export function EnEspera({ zona, esAdmin, avisar }: {
  zona: string
  esAdmin: boolean
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
}) {
  const [lista, setLista] = useState<ClienteEnEspera[]>([])

  const consultar = useCallback(() => llamarApi<ClienteEnEspera[]>('/api/v1/admin/whatsapp/en-espera'), [])

  useEffect(() => {
    let activo = true
    const recargar = () => { consultar().then(d => { if (activo) setLista(d) }).catch(() => {}) }
    recargar()
    const intervalo = setInterval(recargar, 30000) // conversaciones no avisa en tiempo real
    return () => { activo = false; clearInterval(intervalo) }
  }, [consultar])

  async function decidir(c: ClienteEnEspera, llegamos: boolean) {
    const accion = llegamos ? 'si-llegamos' : 'no-llegamos'
    try {
      await llamarApi(`/api/v1/admin/whatsapp/en-espera/${encodeURIComponent(c.telefono)}/${accion}`, { metodo: 'POST' })
      setLista(prev => prev.filter(x => x.telefono !== c.telefono))
      avisar(llegamos
        ? `${c.lugar} quedó en tu lista. El bot le manda su pedido a ${c.nombre || c.telefono} para que lo confirme.`
        : `Se le avisa a ${c.nombre || c.telefono} que no llegan a ${c.lugar}.`)
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo', 'error')
    }
  }

  async function reanudar(c: ClienteEnEspera) {
    try {
      await llamarApi(`/api/v1/admin/whatsapp/en-espera/${encodeURIComponent(c.telefono)}/reanudar`, { metodo: 'POST' })
      setLista(prev => prev.filter(x => x.telefono !== c.telefono))
      avisar(`El bot vuelve a atender a ${c.nombre || c.telefono}`)
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo', 'error')
    }
  }

  if (lista.length === 0) return null

  return (
    <section className="mb-6 p-4 rounded-2xl bg-amber-50 border border-amber-200">
      <h2 className="text-xl font-bold text-amber-900">🙋 Te esperan ({lista.length})</h2>
      <p className="text-base text-amber-900 mb-3">
        El bot no les contesta, pero sí lee lo que escriben. Si tú tomas el pedido por WhatsApp, captúralo con 📝 para que llegue a cocina.
      </p>
      <ul className="space-y-2">
        {lista.map(c => (
          <li key={c.telefono} className="p-3 rounded-xl bg-white border border-amber-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="text-lg font-bold truncate">{c.nombre || `+${c.telefono}`}</p>
              <p className="text-base text-stone-700">
                {c.motivo === 'lugar_nuevo'
                  ? <>Pidió entrega en <strong>{c.lugar}</strong>, que no está en tu lista.</>
                  : 'Tú le contestaste; el bot se hizo a un lado.'}
              </p>
              {c.ultimo_mensaje && <p className="text-sm text-stone-500 truncate">“{c.ultimo_mensaje}”</p>}
              <p className="text-sm text-stone-500">El bot vuelve solo a las {horaLocal(c.hasta, zona)}</p>
            </div>
            <div className="flex flex-wrap gap-2 shrink-0">
              <a
                href={`https://wa.me/${c.telefono}`} target="_blank" rel="noreferrer"
                className="px-4 py-2 rounded-xl bg-green-600 hover:bg-green-700 text-white font-bold"
              >
                Abrir chat
              </a>
              {c.motivo === 'lugar_nuevo' && esAdmin && (
                <>
                  <button onClick={() => decidir(c, true)} className="px-4 py-2 rounded-xl bg-orange-600 hover:bg-orange-700 text-white font-bold">
                    ✅ Sí llegamos
                  </button>
                  <button onClick={() => decidir(c, false)} className="px-4 py-2 rounded-xl bg-white border border-stone-300 font-semibold">
                    ❌ No llegamos
                  </button>
                </>
              )}
              {esAdmin && (
                <Link
                  href={`/dashboard/nuevo-pedido?telefono=${encodeURIComponent(c.telefono)}${c.nombre ? `&nombre=${encodeURIComponent(c.nombre)}` : ''}${c.lugar ? `&lugar=${encodeURIComponent(c.lugar)}` : ''}`}
                  className="px-4 py-2 rounded-xl bg-white border border-stone-300 font-semibold"
                >
                  📝 Capturar pedido
                </Link>
              )}
              {c.motivo !== 'lugar_nuevo' && esAdmin && (
                <button onClick={() => reanudar(c)} className="px-4 py-2 rounded-xl bg-white border border-stone-300 font-semibold">
                  Que el bot siga
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
