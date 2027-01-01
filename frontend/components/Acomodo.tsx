'use client'

/** Los platillos sumados de Comandas: Plancha de un lado y Guisados del día del otro. */
import { PlatilloComanda } from '../lib/bloques'

export const LADOS = [
  { plancha: true, titulo: '🔥 Plancha', estacion: 'Plancha', corto: 'la plancha', vacio: 'Nada de plancha.' },
  { plancha: false, titulo: '🍲 Guisados del día', estacion: 'Guisados del día', corto: 'los guisados', vacio: 'Ningún guisado.' },
] as const

export const suma = (platillos: PlatilloComanda[]) => platillos.reduce((s, p) => s + p.total, 0)

/** Un platillo con su total y sus guarniciones: Pechuga en crema 6 = 3 con arroz, 1 con espagueti, 2 con frijoles. */
export function Platillo({ p }: { p: PlatilloComanda }) {
  return (
    <section className="bg-white rounded-2xl border-2 border-stone-200 p-4">
      <h3 className="flex items-baseline justify-between gap-3 pb-2 border-b-2 border-stone-200">
        <span className="text-2xl font-bold min-w-0">{p.platillo}</span>
        <span className="shrink-0 text-3xl font-black text-orange-700">{p.total}</span>
      </h3>
      <ul className="mt-1">
        {p.guarniciones.map(g => (
          <li key={g.conQue} className="py-1.5 text-2xl text-stone-900 border-b border-stone-100 last:border-0">
            <span className="inline-block min-w-12 font-black text-orange-700">{g.cantidad}</span> {g.conQue}
            {/* En letra chica, de quién es cada una: para ubicar cuál falta */}
            {g.quienes.length > 0 && <span className="block pl-12 text-sm leading-snug text-stone-500">{g.quienes.join(' · ')}</span>}
          </li>
        ))}
      </ul>
      {/* Muslo o pierna, cuando alguien lo pidió: cuántos de cada pieza */}
      {p.piezas.length > 0 && (
        <p className="mt-2 px-3 py-2 rounded-xl bg-orange-50 border border-orange-200 text-xl text-stone-900 flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span className="text-base font-bold text-stone-600">🍗 Pieza:</span>
          {p.piezas.map(x => (
            <span key={x.pieza}><strong className="font-black text-orange-700">{x.cantidad}</strong> {x.pieza}</span>
          ))}
        </p>
      )}
      {p.notas.length > 0 && (
        <ul className="mt-2 space-y-1">
          {p.notas.map((n, i) => <li key={i} className="text-base font-semibold text-amber-800">⚠️ {n}</li>)}
        </ul>
      )}
    </section>
  )
}

/** Plancha a la izquierda y guisados del día a la derecha. `accion`: los botones de ese lado ("Ya pedí la plancha"). */
export function DosLados({ lados }: { lados: { titulo: string; vacio: string; platillos: PlatilloComanda[]; accion?: React.ReactNode }[] }) {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
      {lados.map(lado => (
        <div key={lado.titulo} className="space-y-3">
          <h2 className="px-1 text-3xl font-black">
            {lado.titulo} <span className="text-lg font-semibold text-stone-500">· {suma(lado.platillos)}</span>
          </h2>
          {lado.platillos.length > 0 && lado.accion}
          {lado.platillos.length === 0
            ? <p className="px-4 py-8 text-center text-base text-stone-500 bg-white rounded-2xl border border-dashed border-stone-300">{lado.vacio}</p>
            : lado.platillos.map(p => <Platillo key={p.platillo} p={p} />)}
        </div>
      ))}
    </div>
  )
}
