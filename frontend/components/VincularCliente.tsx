'use client'

import { useEffect, useState } from 'react'
import { llamarApi } from '../lib/api'
import { estiloBoton } from './ui'

interface Contacto { telefono: string; nombre: string }

/**
 * "¿Quién es?": un cliente llegó solo con su código de WhatsApp (LID), sin número. La dueña busca en sus contactos y
 * elige quién es; desde ahí el sistema lo reconoce siempre (su nombre de contacto, su lugar, su plática y sus pedidos).
 */
export function VentanaVincular({ lid, nombre, alCerrar, avisar }: {
  lid: string
  nombre: string | null
  alCerrar: (cambio: boolean) => void
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
}) {
  const [buscar, setBuscar] = useState(nombre?.trim() || '')
  const [resultados, setResultados] = useState<Contacto[] | null>(null)
  const [vinculando, setVinculando] = useState<string | null>(null)

  useEffect(() => {
    let activo = true
    const texto = buscar.trim()
    const t = setTimeout(() => {
      if (texto.length < 2) { if (activo) setResultados([]); return }
      llamarApi<{ contactos: Contacto[] }>(`/api/v1/admin/whatsapp/contactos?buscar=${encodeURIComponent(texto)}`)
        .then(r => { if (activo) setResultados(r.contactos) })
        .catch(() => { if (activo) setResultados([]) })
    }, 300)
    return () => { activo = false; clearTimeout(t) }
  }, [buscar])

  async function elegir(c: Contacto) {
    setVinculando(c.telefono)
    try {
      const r = await llamarApi<{ pedidos_unidos: number }>('/api/v1/admin/whatsapp/vincular', { metodo: 'POST', cuerpo: { lid, telefono: c.telefono } })
      avisar(`Listo: es ${c.nombre}. El sistema ya lo reconoce${r.pedidos_unidos ? ` (${r.pedidos_unidos} pedidos unidos)` : ''}.`)
      alCerrar(true)
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo vincular', 'error')
      setVinculando(null)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-0 sm:p-4" onClick={() => alCerrar(false)}>
      <div role="dialog" aria-modal="true" aria-label="¿Quién es este cliente?"
        className="w-full sm:max-w-lg max-h-[90vh] overflow-y-auto bg-white rounded-t-2xl sm:rounded-2xl p-5 space-y-4" onClick={e => e.stopPropagation()}>
        <div>
          <h2 className="text-2xl font-bold">🔗 ¿Quién es?</h2>
          <p className="text-base text-stone-600">
            WhatsApp mandó a este cliente sin su número. Búscalo en tus contactos y elígelo: desde ahora el sistema lo reconoce siempre.
          </p>
        </div>
        <input
          autoFocus value={buscar} onChange={e => setBuscar(e.target.value)} placeholder="Nombre como lo tienes guardado"
          aria-label="Buscar contacto"
          className="w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
        />
        {resultados === null ? (
          <p className="text-base text-stone-500">Buscando…</p>
        ) : resultados.length === 0 ? (
          <p className="text-base text-stone-500">{buscar.trim().length < 2 ? 'Escribe su nombre.' : 'No hay contactos con ese nombre. Prueba con otra palabra (ej. su lugar: "ACME").'}</p>
        ) : (
          <ul className="divide-y divide-stone-100 border border-stone-200 rounded-xl">
            {resultados.map(c => (
              <li key={c.telefono}>
                <button onClick={() => elegir(c)} disabled={!!vinculando}
                  className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left hover:bg-orange-50 disabled:opacity-50">
                  <span className="text-lg font-semibold">{c.nombre}</span>
                  <span className="text-sm text-stone-500">{vinculando === c.telefono ? 'Vinculando…' : `…${c.telefono.slice(-4)}`}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex justify-end">
          <button onClick={() => alCerrar(false)} disabled={!!vinculando} className={estiloBoton.secundario}>Cancelar</button>
        </div>
      </div>
    </div>
  )
}
