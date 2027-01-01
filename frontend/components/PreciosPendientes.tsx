'use client'
/**
 * "🧾 Ponles precio" (30/11, pedido de Jesús): lo que se aceptó con un toque en la hora pico (algo que no estaba en el
 * menú, ver `FueraDelMenu`) se anotó con el precio de la comida del día, de mientras. Aquí, YA AL CIERRE (fuera del
 * horario de atención; en servicio no sale nada), el panel pregunta cómo se llama y cuánto cuesta. Al guardar, el
 * backend corrige el platillo y los pedidos que lo llevan (`POST /whatsapp/fuera-del-menu/precios`).
 * Empieza plegado en un renglón; si no se le pone precio hoy, vuelve a salir al cierre siguiente.
 */
import { useCallback, useEffect, useState } from 'react'
import { llamarApi } from '../lib/api'

interface Pendiente { platillo_id: string; nombre: string; precio: number; fecha: string; pedidos: number }
interface Respuesta { pendientes: Pendiente[]; al_cierre: boolean }

const SEGUNDOS_ENTRE_VUELTAS = 60

export function PreciosPendientes() {
  const [datos, setDatos] = useState<Respuesta>({ pendientes: [], al_cierre: false })
  const [abierto, setAbierto] = useState(false)
  const [nota, setNota] = useState<{ texto: string; error: boolean } | null>(null)

  const consultar = useCallback(async () => {
    try { setDatos(await llamarApi<Respuesta>('/api/v1/admin/whatsapp/fuera-del-menu/precios')) } catch { /* en la siguiente vuelta */ }
  }, [])
  useEffect(() => {
    const primera = setTimeout(consultar, 0)
    const vuelta = setInterval(consultar, SEGUNDOS_ENTRE_VUELTAS * 1000)
    return () => { clearTimeout(primera); clearInterval(vuelta) }
  }, [consultar])

  const avisar = (texto: string, error = false) => {
    setNota({ texto, error })
    setTimeout(() => setNota(n => (n?.texto === texto ? null : n)), 8000)
  }

  const hay = datos.al_cierre && datos.pendientes.length > 0
  if (!hay && !nota) return null
  const n = datos.pendientes.length

  return (
    <div className="mb-3 space-y-1">
      {nota && (
        <p role="status" className={`px-3 py-1 rounded-lg text-sm font-semibold ${nota.error ? 'bg-red-100 text-red-900 border border-red-300' : 'bg-green-100 text-green-900 border border-green-300'}`}>
          {nota.texto}
        </p>
      )}
      {hay && (
        <div className="rounded-xl border-2 border-amber-400 bg-amber-50 px-3 py-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <p className="min-w-0 flex-1 basis-64 text-sm text-stone-900">
              🧾 <strong>{n === 1 ? 'Hoy se aceptó 1 platillo' : `Se aceptaron ${n} platillos`} que no {n === 1 ? 'estaba' : 'estaban'} en el menú.</strong>{' '}
              Se {n === 1 ? 'anotó' : 'anotaron'} con el precio de la comida del día: {n === 1 ? 'ponle' : 'ponles'} su precio.
            </p>
            <button type="button" onClick={() => setAbierto(a => !a)}
              className="px-3 py-1 rounded-lg bg-amber-500 text-sm font-bold text-white hover:bg-amber-600">
              {abierto ? 'Cerrar' : '🧾 Poner precios'}
            </button>
          </div>
          {abierto && (
            <div className="mt-2 space-y-2">
              {datos.pendientes.map(p => (
                <Renglon key={p.platillo_id} pendiente={p}
                  alGuardar={texto => { avisar(texto); consultar() }} alFallar={texto => avisar(texto, true)} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function Renglon({ pendiente: p, alGuardar, alFallar }: { pendiente: Pendiente; alGuardar: (t: string) => void; alFallar: (t: string) => void }) {
  const [nombre, setNombre] = useState(p.nombre)
  const [precio, setPrecio] = useState(String(p.precio))
  const [enLaCarta, setEnLaCarta] = useState(true)
  const [guardando, setGuardando] = useState(false)
  const listo = nombre.trim() && Number(precio) > 0

  async function guardar() {
    if (!listo || guardando) return
    setGuardando(true)
    try {
      const r = await llamarApi<{ pedidos_corregidos: number }>('/api/v1/admin/whatsapp/fuera-del-menu/precios',
        { metodo: 'POST', cuerpo: { platillo_id: p.platillo_id, nombre: nombre.trim(), precio: Number(precio), en_la_carta: enLaCarta } })
      alGuardar(`✅ ${nombre.trim()} quedó en $${Number(precio)}${r.pedidos_corregidos ? ` (${r.pedidos_corregidos === 1 ? 'se corrigió 1 pedido' : `se corrigieron ${r.pedidos_corregidos} pedidos`})` : ''}.`)
    } catch (e) {
      alFallar(e instanceof Error ? e.message : 'No se pudo guardar el precio')
    } finally {
      setGuardando(false)
    }
  }

  return (
    <div className="flex flex-wrap items-end gap-x-3 gap-y-2 rounded-lg border border-amber-200 bg-white p-2">
      <label className="min-w-0 flex-1 basis-56">
        <span className="block text-xs font-bold text-stone-600">Platillo{p.pedidos ? ` · en ${p.pedidos === 1 ? '1 pedido' : `${p.pedidos} pedidos`}` : ''}</span>
        <input value={nombre} onChange={e => setNombre(e.target.value)} maxLength={120}
          className="mt-0.5 w-full rounded-lg border border-stone-300 px-2 py-1 text-base font-semibold text-stone-900" />
      </label>
      <label>
        <span className="block text-xs font-bold text-stone-600">Precio $</span>
        <input inputMode="decimal" value={precio} onChange={e => setPrecio(e.target.value.replace(/[^0-9.]/g, ''))}
          aria-label={`Precio de ${p.nombre}`} className="mt-0.5 w-24 rounded-lg border border-stone-300 px-2 py-1 text-base font-bold text-stone-900" />
      </label>
      <label className="flex items-center gap-1.5 pb-1.5 text-sm text-stone-800">
        <input type="checkbox" checked={enLaCarta} onChange={e => setEnLaCarta(e.target.checked)} className="size-4" />
        Dejarlo en la carta
      </label>
      <button type="button" onClick={guardar} disabled={!listo || guardando}
        className="rounded-lg bg-green-600 px-3 py-1.5 text-sm font-bold text-white hover:bg-green-700 disabled:opacity-60">
        {guardando ? 'Guardando…' : 'Guardar'}
      </button>
    </div>
  )
}
