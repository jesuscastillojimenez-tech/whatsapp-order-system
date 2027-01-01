'use client'

/**
 * Recuadro chico de Empaque: cuántas porciones lleva HOY cada guisado del día (y, plegado, lo de la carta), para ver
 * de un vistazo cómo va el abasto. Cuenta todo el día, también lo que ya salió, y se actualiza solo con cada pedido.
 * En pantalla ancha va a la derecha y se queda a la vista al bajar; en el celular va arriba, en una franja.
 */
import { useMemo } from 'react'
import { Cuenta, PedidoBloque, llevaHoy } from '../lib/bloques'

const total = (cuentas: Cuenta[]) => cuentas.reduce((s, c) => s + c.cantidad, 0)

function Lista({ cuentas }: { cuentas: Cuenta[] }) {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 lg:block">
      {cuentas.map(c => (
        <li key={c.nombre} className="flex items-baseline justify-between gap-2 lg:py-1 lg:border-b lg:border-stone-100 lg:last:border-0">
          <span className="min-w-0 text-base font-semibold text-stone-800 leading-tight">{c.nombre}</span>
          <strong className="shrink-0 text-xl font-black text-orange-700">{c.cantidad}</strong>
        </li>
      ))}
    </ul>
  )
}

/** `fijo`: se queda a la vista él solo al bajar. false cuando va dentro de un recuadro que ya se queda fijo (Empaque). */
export function LlevaHoy({ pedidos, className = '', fijo = true }: { pedidos: PedidoBloque[]; className?: string; fijo?: boolean }) {
  const { delDia, carta } = useMemo(() => llevaHoy(pedidos), [pedidos])
  if (delDia.length + carta.length === 0) return null
  return (
    <aside aria-label="Cuánto lleva hoy de cada guisado"
      className={`px-3 py-2.5 rounded-2xl bg-white border-2 border-stone-200 ${fijo ? 'lg:sticky lg:top-32 lg:max-h-[calc(100vh-9rem)] lg:overflow-y-auto' : ''} ${className}`}>
      <h2 className="flex items-baseline justify-between gap-2 pb-1 mb-1 border-b-2 border-stone-200">
        <span className="text-base font-black text-stone-900">🍲 Lleva hoy</span>
        <span className="text-sm font-semibold text-stone-500">{total(delDia)} guisados</span>
      </h2>
      {delDia.length > 0
        ? <Lista cuentas={delDia} />
        : <p className="text-sm text-stone-500">Todavía ningún guisado del día.</p>}
      {carta.length > 0 && (
        <details className="mt-2 pt-1 border-t-2 border-stone-200">
          <summary className="cursor-pointer text-sm font-bold text-stone-600">🔥 A la carta · {total(carta)}</summary>
          <div className="mt-1"><Lista cuentas={carta} /></div>
        </details>
      )}
    </aside>
  )
}
