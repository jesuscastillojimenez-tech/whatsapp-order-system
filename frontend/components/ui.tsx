'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

/** Título de cada pantalla, con explicación corta y botones a la derecha. */
export function Encabezado({ titulo, descripcion, children }: { titulo: string; descripcion?: string; children?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
      <div>
        <h1 className="text-3xl font-bold text-stone-900">{titulo}</h1>
        {descripcion && <p className="mt-1 text-base text-stone-600">{descripcion}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  )
}

/** Número grande con su etiqueta (pedidos de hoy, vendido, etc.). */
export function Dato({ etiqueta, valor, detalle, tono = 'normal' }: {
  etiqueta: string
  valor: React.ReactNode
  detalle?: string
  tono?: 'normal' | 'bien' | 'alerta' | 'mal'
}) {
  const colores = { normal: 'text-stone-900', bien: 'text-green-700', alerta: 'text-amber-700', mal: 'text-red-700' }
  return (
    <div className="bg-white rounded-2xl border border-stone-200 p-4">
      <p className="text-sm font-semibold text-stone-500">{etiqueta}</p>
      <p className={`mt-1 text-3xl font-bold ${colores[tono]}`}>{valor}</p>
      {detalle && <p className="mt-1 text-sm text-stone-500">{detalle}</p>}
    </div>
  )
}

/** Caja blanca para agrupar contenido. */
export function Tarjeta({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <section className={`bg-white rounded-2xl border border-stone-200 p-5 ${className}`}>{children}</section>
}

export function Vacio({ icono, titulo, texto }: { icono: string; titulo: string; texto: string }) {
  return (
    <div className="py-16 text-center bg-white rounded-2xl border border-dashed border-stone-300">
      <p className="text-5xl" aria-hidden="true">{icono}</p>
      <p className="mt-3 text-xl font-bold text-stone-700">{titulo}</p>
      <p className="mt-1 text-base text-stone-500">{texto}</p>
    </div>
  )
}

/**
 * Qué significa cada letra de la clave de los pedidos ("L | A | Filete"), igual que en el cuaderno: primero la sopa,
 * luego arroz o espagueti y al final el guisado. `sopas`: las letras de las sopas de hoy (cambian con el menú).
 */
export function LeyendaClave({ sopas }: { sopas?: [string, string][] }) {
  const deSopa: [string, string][] = sopas && sopas.length ? sopas : [['C', 'Consomé']]
  const letras: [string, string][] = [...deSopa, ['A', 'Arroz'], ['E', 'Espagueti'], ['F', 'Frijoles'], ['Ens', 'Ensalada']]
  const ejemplo = deSopa.find(([l]) => l !== 'C') ?? deSopa[0]
  // Cerrada: quien ya se la sabe no la necesita en cada pantalla; se abre con un toque
  return (
    <details className="text-base text-stone-700">
      <summary className="inline-block cursor-pointer px-3 py-1.5 rounded-xl border border-stone-300 bg-white text-sm font-semibold text-stone-600 hover:bg-stone-50">
        ❓ Cómo se lee la clave
      </summary>
      <p className="mt-2 px-4 py-2.5 rounded-2xl bg-white border border-stone-200 flex flex-wrap items-center gap-x-4 gap-y-1">
        {letras.map(([letra, nombre]) => (
          <span key={letra}><strong className="text-stone-900">{letra}</strong> = {nombre.toLowerCase()}</span>
        ))}
        <span className="text-stone-500">Ejemplo: <strong className="text-stone-900">{ejemplo[0]} | A | Filete</strong> = {ejemplo[1].toLowerCase()}, arroz y filete</span>
      </p>
    </details>
  )
}

export const estiloBoton = {
  principal: 'px-5 py-3 rounded-xl text-base font-bold text-white bg-orange-600 hover:bg-orange-700 disabled:opacity-50 transition-colors',
  secundario: 'px-5 py-3 rounded-xl text-base font-semibold text-stone-700 bg-white border border-stone-300 hover:bg-stone-50 disabled:opacity-50 transition-colors',
  peligro: 'px-5 py-3 rounded-xl text-base font-semibold text-red-700 bg-white border border-red-200 hover:bg-red-50 disabled:opacity-50 transition-colors',
}

/** Mensaje flotante que se quita solo. */
export function useAviso() {
  const [aviso, setAviso] = useState<{ texto: string; tipo: 'ok' | 'error' } | null>(null)
  const temporizador = useRef<ReturnType<typeof setTimeout> | null>(null)

  const avisar = useCallback((texto: string, tipo: 'ok' | 'error' = 'ok') => {
    if (temporizador.current) clearTimeout(temporizador.current)
    setAviso({ texto, tipo })
    temporizador.current = setTimeout(() => setAviso(null), 4000)
  }, [])

  useEffect(() => () => { if (temporizador.current) clearTimeout(temporizador.current) }, [])

  const elemento = aviso ? (
    <div
      role="status"
      className={`fixed z-50 bottom-24 sm:bottom-6 inset-x-4 sm:inset-x-auto sm:right-6 px-5 py-4 rounded-2xl text-base font-semibold shadow-lg border ${
        aviso.tipo === 'error' ? 'bg-red-50 border-red-200 text-red-800' : 'bg-green-50 border-green-200 text-green-800'
      }`}
    >
      {aviso.texto}
    </div>
  ) : null

  return { avisar, aviso: elemento }
}

/** Interruptor de encendido/apagado grande y fácil de tocar. */
export function Interruptor({ encendido, onCambiar, etiqueta }: { encendido: boolean; onCambiar: () => void; etiqueta: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={encendido}
      aria-label={etiqueta}
      onClick={onCambiar}
      className={`relative h-8 w-14 shrink-0 rounded-full transition-colors ${encendido ? 'bg-green-600' : 'bg-stone-300'}`}
    >
      <span className={`absolute top-1 h-6 w-6 rounded-full bg-[#ffffff] shadow transition-all ${encendido ? 'left-7' : 'left-1'}`} />
    </button>
  )
}
