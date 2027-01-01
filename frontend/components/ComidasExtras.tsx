'use client'

/**
 * "Comidas extras" (Empaque, 27/11, pedido de Jesús): en la hora pico la cocina prepara de más los guisados del día y
 * algunos platillos de la carta, con arroz, y la dueña lo anotaba a mano en un papelito ("pem / Arroz", "P. Rell. Arroz",
 * "milan / Arroz", "P Azad / arroz", "T. pollo / Arroz"). Aquí salen TODOS ya palomeados: ella quita los que no quiere,
 * ajusta cuántos y se imprime la comanda "COMIDAS EXTRAS" en la impresora de la laptop. No anota ningún pedido.
 */
import { useEffect, useMemo, useState } from 'react'
import { supabase } from '../lib/supabase'
import { hoyLocal } from '../lib/sesion'
import { guisadoCorto } from '../lib/bloques'
import { mandarALaImpresora } from '../lib/imprimir'
import { estiloBoton } from './ui'

/** Los de la carta que siempre se piden de más (el papelito de la dueña). */
const CARTA_DE_SIEMPRE = ['Pechuga empanizada', 'Pechuga rellena', 'Milanesa de res', 'Pechuga asada', 'Tacos dorados de pollo']
/** De la carta, lo que no es una comida para tener lista (no se ofrece en "Agregar otro"). */
const NO_ES_COMIDA = /cubierto|litro|orden de/i

interface Opcion { id: string; nombre: string; corto: string; carta: boolean; marcado: boolean; cantidad: number }

export function BotonComidasExtras({ zona, negocio, avisar }: { zona: string; negocio: string; avisar: (t: string, tipo?: 'ok' | 'error') => void }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <>
      <button onClick={() => setAbierto(true)} className={estiloBoton.secundario}>🍱 Comidas extras</button>
      {abierto && <VentanaComidasExtras zona={zona} negocio={negocio} avisar={avisar} alCerrar={() => setAbierto(false)} />}
    </>
  )
}

function VentanaComidasExtras({ zona, negocio, avisar, alCerrar }: {
  zona: string; negocio: string; avisar: (t: string, tipo?: 'ok' | 'error') => void; alCerrar: () => void
}) {
  const [opciones, setOpciones] = useState<Opcion[] | null>(null)
  const [otrasDeLaCarta, setOtrasDeLaCarta] = useState<{ id: string; nombre: string }[]>([])
  const [error, setError] = useState<string | null>(null)
  const [imprimiendo, setImprimiendo] = useState(false)

  useEffect(() => {
    let vivo = true
    ;(async () => {
      const [menu, carta] = await Promise.all([
        supabase.from('menu_dia').select('platillos ( id, nombre, categoria )').eq('fecha', hoyLocal(zona)),
        supabase.from('platillos').select('id, nombre, disponible').eq('categoria', 'CARTA'),
      ])
      if (!vivo) return
      if (menu.error || carta.error) { setError('No se pudo leer el menú. Revisa el internet y vuelve a abrir.'); return }
      const guisados = (menu.data ?? [])
        .map(f => f.platillos as unknown as { id: string; nombre: string; categoria: string } | null)
        .filter((p): p is { id: string; nombre: string; categoria: string } => !!p && p.categoria === 'GUISADO')
      const nombresGuisados = guisados.map(g => g.nombre)
      const deCarta = (carta.data ?? []) as { id: string; nombre: string; disponible: boolean }[]
      const siempre = CARTA_DE_SIEMPRE
        .map(n => deCarta.find(p => p.nombre.toLowerCase() === n.toLowerCase()))
        .filter((p): p is { id: string; nombre: string; disponible: boolean } => !!p)
      setOpciones([
        ...guisados.map(g => ({ id: g.id, nombre: g.nombre, corto: guisadoCorto(g.nombre, nombresGuisados), carta: false, marcado: true, cantidad: 1 })),
        ...siempre.map(p => ({ id: p.id, nombre: p.nombre, corto: p.nombre, carta: true, marcado: true, cantidad: 1 })),
      ])
      setOtrasDeLaCarta(deCarta
        .filter(p => p.disponible !== false && !NO_ES_COMIDA.test(p.nombre) && !siempre.some(s => s.id === p.id))
        .map(p => ({ id: p.id, nombre: p.nombre }))
        .sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')))
    })()
    return () => { vivo = false }
  }, [zona])

  const marcadas = useMemo(() => (opciones ?? []).filter(o => o.marcado && o.cantidad > 0), [opciones])
  const cambiar = (id: string, cambio: Partial<Opcion>) => setOpciones(os => os && os.map(o => (o.id === id ? { ...o, ...cambio } : o)))
  const todas = (marcado: boolean) => setOpciones(os => os && os.map(o => ({ ...o, marcado })))

  function agregar(id: string) {
    const p = otrasDeLaCarta.find(x => x.id === id)
    if (!p) return
    setOpciones(os => [...(os ?? []), { id: p.id, nombre: p.nombre, corto: p.nombre, carta: true, marcado: true, cantidad: 1 }])
    setOtrasDeLaCarta(ls => ls.filter(x => x.id !== id))
  }

  async function imprimir() {
    if (!marcadas.length) return
    setImprimiendo(true)
    const problema = await mandarALaImpresora([{
      titulo: '', estacion: 'Comidas extras',
      lineas: marcadas.map(o => ({ cantidad: o.cantidad, texto: o.corto, carta: o.carta, variantes: [{ cantidad: o.cantidad, con: 'con arroz', prep: null }] })),
    }], negocio)
    setImprimiendo(false)
    if (problema) { setError(`🖨 No se imprimió: ${problema}`); return }
    avisar(`🖨 Se imprimieron las comidas extras (${marcadas.reduce((s, o) => s + o.cantidad, 0)})`)
    alCerrar()
  }

  const fila = (o: Opcion) => (
    <li key={o.id} className={`flex items-center gap-3 px-3 py-2 rounded-xl border ${o.marcado ? 'border-green-300 bg-green-50' : 'border-stone-200 bg-white'}`}>
      <label className="flex flex-1 min-w-0 items-center gap-3 cursor-pointer">
        <input type="checkbox" checked={o.marcado} onChange={e => cambiar(o.id, { marcado: e.target.checked })}
          className="size-6 shrink-0 accent-green-600" />
        <span className={`text-lg font-semibold ${o.marcado ? 'text-stone-900' : 'text-stone-400 line-through'}`}>
          {o.corto} <span className="font-normal text-stone-500">con arroz</span>
        </span>
      </label>
      <span className="flex shrink-0 items-center gap-1">
        <button type="button" aria-label={`Uno menos de ${o.corto}`} disabled={!o.marcado || o.cantidad <= 1}
          onClick={() => cambiar(o.id, { cantidad: o.cantidad - 1 })}
          className="size-9 rounded-lg border border-stone-300 bg-white text-xl font-bold disabled:opacity-30">−</button>
        <span className="w-8 text-center text-xl font-black" aria-label="Cuántos">{o.cantidad}</span>
        <button type="button" aria-label={`Uno más de ${o.corto}`} disabled={!o.marcado}
          onClick={() => cambiar(o.id, { cantidad: o.cantidad + 1 })}
          className="size-9 rounded-lg border border-stone-300 bg-white text-xl font-bold disabled:opacity-30">+</button>
      </span>
    </li>
  )

  const guisados = (opciones ?? []).filter(o => !o.carta)
  const carta = (opciones ?? []).filter(o => o.carta)

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-0 sm:p-4" onClick={alCerrar}>
      <div role="dialog" aria-modal="true" aria-label="Comidas extras"
        className="w-full sm:max-w-lg max-h-[92vh] overflow-y-auto bg-white rounded-t-2xl sm:rounded-2xl p-5 space-y-4" onClick={e => e.stopPropagation()}>
        <div>
          <h2 className="text-2xl font-bold">🍱 Comidas extras</h2>
          <p className="text-base text-stone-600">Todas van con arroz. Quita la palomita a las que no quieras pedir y toca Imprimir.</p>
        </div>

        {error && <p role="alert" className="text-base font-semibold text-red-700">{error}</p>}
        {!opciones && !error && <p className="text-base text-stone-500">Cargando el menú de hoy…</p>}

        {opciones && (
          <>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => todas(true)} className="px-3 py-1.5 rounded-lg border border-stone-300 text-sm font-bold hover:bg-stone-50">☑ Marcar todas</button>
              <button type="button" onClick={() => todas(false)} className="px-3 py-1.5 rounded-lg border border-stone-300 text-sm font-bold hover:bg-stone-50">✕ Quitar todas</button>
            </div>

            <section className="space-y-2">
              <h3 className="text-sm font-bold uppercase text-stone-500">🍲 Guisados del día</h3>
              {guisados.length ? <ul className="space-y-2">{guisados.map(fila)}</ul>
                : <p className="text-base text-stone-500">Hoy no está cargado el menú del día.</p>}
            </section>

            <section className="space-y-2">
              <h3 className="text-sm font-bold uppercase text-stone-500">🔥 A la carta</h3>
              <ul className="space-y-2">{carta.map(fila)}</ul>
              {otrasDeLaCarta.length > 0 && (
                <select value="" onChange={e => agregar(e.target.value)} aria-label="Agregar otro platillo de la carta"
                  className="w-full px-3 py-2 rounded-xl border border-stone-300 bg-white text-base">
                  <option value="">＋ Agregar otro de la carta…</option>
                  {otrasDeLaCarta.map(p => <option key={p.id} value={p.id}>{p.nombre}</option>)}
                </select>
              )}
            </section>
          </>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={alCerrar} className={estiloBoton.secundario}>Cancelar</button>
          <button type="button" onClick={imprimir} disabled={!marcadas.length || imprimiendo} className={estiloBoton.principal}>
            {imprimiendo ? 'Imprimiendo…' : `🖨 Imprimir (${marcadas.reduce((s, o) => s + o.cantidad, 0)})`}
          </button>
        </div>
      </div>
    </div>
  )
}
