'use client'

import { useEffect, useMemo, useState } from 'react'
import { hoyLocal, useSesion } from '../../../../lib/sesion'
import { useVentas } from '../../../../lib/ventas'
import { Fila, PedidoHistorial, RANGOS, Rango, cargarPedidos, fechasDe, resumir } from '../../../../lib/historial'
import { FormularioCandado } from '../../../../components/Candado'
import { Dato, Encabezado, Tarjeta, Vacio, estiloBoton } from '../../../../components/ui'

const pesos = (n: number) => `$${Math.round(n).toLocaleString('es-MX')}`
const fechaCorta = (iso: string) => new Intl.DateTimeFormat('es-MX', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short' })
  .format(new Date(`${iso}T12:00:00Z`))
const claseFecha = 'px-3 py-2.5 rounded-xl bg-white border border-stone-300 text-base'

/** Barras horizontales de una sola serie: el valor va escrito a la derecha y el detalle sale al pasar el cursor. */
function Barras({ filas, valor, texto, detalle }: {
  filas: { nombre: string; tenue?: boolean }[]
  valor: (i: number) => number
  texto: (i: number) => string
  detalle: (i: number) => string
}) {
  const maximo = Math.max(1, ...filas.map((_, i) => valor(i)))
  return (
    <ul className="space-y-1.5">
      {filas.map((f, i) => (
        <li key={f.nombre} title={detalle(i)} className="grid grid-cols-[minmax(7rem,12rem)_1fr_auto] items-center gap-3 py-0.5">
          <span className={`text-base truncate ${f.tenue ? 'text-stone-400' : 'text-stone-800'}`}>{f.nombre}</span>
          <span className="h-3 rounded-full bg-stone-100" aria-hidden="true">
            <span className="block h-3 rounded-full bg-orange-500" style={{ width: `${(valor(i) / maximo) * 100}%` }} />
          </span>
          <span className={`text-base font-semibold tabular-nums text-right ${f.tenue ? 'text-stone-400' : 'text-stone-900'}`}>{texto(i)}</span>
        </li>
      ))}
    </ul>
  )
}

const listaDe = (filas: Fila[], por: 'vendido' | 'cantidad' | 'pedidos') => ({
  filas,
  valor: (i: number) => filas[i][por],
  texto: (i: number) => (por === 'vendido' ? pesos(filas[i].vendido) : `${filas[i][por]}`),
})

export default function PantallaHistorial() {
  const { perfil } = useSesion()
  const ventas = useVentas()
  const hoy = hoyLocal(perfil.zona_horaria)
  const [rango, setRango] = useState<Rango | 'fechas'>('semana')
  const [fechas, setFechas] = useState(() => fechasDe('semana', hoy))
  // Lo cargado se guarda con sus fechas: si no coinciden con las elegidas, se está cargando
  const [cargado, setCargado] = useState<{ clave: string; pedidos?: PedidoHistorial[]; error?: string } | null>(null)
  const clave = `${fechas.desde}|${fechas.hasta}`
  const pedidos = cargado?.clave === clave ? cargado.pedidos ?? null : null
  const error = cargado?.clave === clave ? cargado.error ?? null : null

  function elegir(r: Rango) {
    setRango(r)
    setFechas(fechasDe(r, hoy))
  }

  useEffect(() => {
    if (!ventas.abiertas || fechas.desde > fechas.hasta) return
    let activo = true
    cargarPedidos(fechas.desde, fechas.hasta)
      .then(d => { if (activo) setCargado({ clave: `${fechas.desde}|${fechas.hasta}`, pedidos: d }) })
      .catch(e => { if (activo) setCargado({ clave: `${fechas.desde}|${fechas.hasta}`, error: e instanceof Error ? e.message : 'No se pudo cargar el historial' }) })
    return () => { activo = false }
  }, [ventas.abiertas, fechas])

  const r = useMemo(() => (pedidos ? resumir(pedidos, fechas.desde, fechas.hasta) : null), [pedidos, fechas])

  if (!ventas.abiertas) {
    return (
      <>
        <Encabezado titulo="Historial" descripcion="Ventas por semana o por mes." />
        <Tarjeta className="max-w-md"><FormularioCandado abrir={ventas.abrir} titulo="Historial con contraseña" /></Tarjeta>
      </>
    )
  }

  const dias = r?.porDia.filter(d => d.fecha <= hoy) ?? []

  return (
    <>
      <Encabezado titulo="Historial" descripcion="Ventas por semana o por mes, con los pedidos que anotó el sistema.">
        <button onClick={ventas.cerrar} className={estiloBoton.secundario}>🔒 Ocultar</button>
      </Encabezado>

      {/* Filtros en una sola fila, arriba de todo */}
      <section className="mb-4 flex flex-wrap items-center gap-2">
        {RANGOS.map(x => (
          <button key={x.id} onClick={() => elegir(x.id)} aria-pressed={rango === x.id}
            className={`px-4 py-2.5 rounded-xl text-base font-semibold border ${rango === x.id ? 'bg-orange-600 border-orange-600 text-white' : 'bg-white border-stone-300 text-stone-700'}`}>
            {x.nombre}
          </button>
        ))}
        <span className="flex items-center gap-2 ml-auto">
          <input type="date" aria-label="Desde" value={fechas.desde} max={hoy} className={claseFecha}
            onChange={e => { setRango('fechas'); setFechas(f => ({ ...f, desde: e.target.value })) }} />
          <span className="text-stone-500">a</span>
          <input type="date" aria-label="Hasta" value={fechas.hasta} max={hoy} className={claseFecha}
            onChange={e => { setRango('fechas'); setFechas(f => ({ ...f, hasta: e.target.value })) }} />
        </span>
      </section>

      {fechas.desde > fechas.hasta ? (
        <p className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-base text-amber-900">La fecha de inicio va después de la final.</p>
      ) : error ? (
        <p className="p-4 rounded-2xl bg-red-50 border border-red-200 text-base text-red-800">No se pudo cargar el historial: {error}</p>
      ) : !r ? (
        <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>
      ) : r.pedidos === 0 ? (
        <Vacio icono="📊" titulo="Sin pedidos en estas fechas" texto="El sistema anota pedidos desde el 13 de noviembre." />
      ) : (
        <div className="space-y-4">
          <section className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <Dato etiqueta="Vendido" valor={pesos(r.vendido)} detalle={r.porCobrar ? `Falta cobrar ${pesos(r.porCobrar)}` : 'Todo cobrado'} />
            <Dato etiqueta="Pedidos" valor={r.pedidos} detalle={`${r.comidas} comidas`} />
            <Dato etiqueta="Promedio por pedido" valor={pesos(r.promedio)} />
            <Dato etiqueta="Promedio por día con venta" valor={pesos(r.vendido / Math.max(1, dias.filter(d => d.pedidos).length))}
              detalle={`${dias.filter(d => d.pedidos).length} días con pedidos`} />
          </section>

          <Tarjeta>
            <h2 className="text-xl font-bold mb-3">Vendido por día</h2>
            <Barras
              filas={dias.map(d => ({ nombre: fechaCorta(d.fecha), tenue: d.pedidos === 0 }))}
              valor={i => dias[i].vendido}
              texto={i => (dias[i].pedidos ? pesos(dias[i].vendido) : '—')}
              detalle={i => `${fechaCorta(dias[i].fecha)}: ${dias[i].pedidos} pedidos, ${pesos(dias[i].vendido)}`}
            />
          </Tarjeta>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Tarjeta>
              <h2 className="text-xl font-bold mb-3">Por lugar</h2>
              <Barras {...listaDe(r.porLugar, 'vendido')}
                detalle={i => `${r.porLugar[i].nombre}: ${r.porLugar[i].pedidos} pedidos, ${pesos(r.porLugar[i].vendido)}`} />
            </Tarjeta>
            <Tarjeta>
              <h2 className="text-xl font-bold mb-3">Clientes que más piden</h2>
              <Barras {...listaDe(r.clientes, 'pedidos')}
                detalle={i => `${r.clientes[i].nombre}: ${r.clientes[i].pedidos} pedidos, ${pesos(r.clientes[i].vendido)}`} />
            </Tarjeta>
            <Tarjeta>
              <h2 className="text-xl font-bold mb-3">🍲 Guisados más pedidos</h2>
              {r.guisados.length ? (
                <Barras {...listaDe(r.guisados, 'cantidad')} detalle={i => `${r.guisados[i].nombre}: ${r.guisados[i].cantidad} porciones`} />
              ) : <p className="text-base text-stone-500">Sin guisados en estas fechas.</p>}
            </Tarjeta>
            <Tarjeta>
              <h2 className="text-xl font-bold mb-3">🔥 Carta más pedida</h2>
              {r.carta.length ? (
                <Barras {...listaDe(r.carta, 'cantidad')} detalle={i => `${r.carta[i].nombre}: ${r.carta[i].cantidad}`} />
              ) : <p className="text-base text-stone-500">Sin platillos de la carta en estas fechas.</p>}
            </Tarjeta>
          </div>
        </div>
      )}
    </>
  )
}
