'use client'

import { useState } from 'react'
import { estiloBoton } from './ui'

/** Formulario de la contraseña de ventas. `abrir` devuelve el error a mostrar, o null si se abrió. */
export function FormularioCandado({ abrir, alCancelar, titulo = 'Ventas con contraseña' }: {
  abrir: (clave: string) => Promise<string | null>
  alCancelar?: () => void
  titulo?: string
}) {
  const [clave, setClave] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [revisando, setRevisando] = useState(false)

  async function enviar(e: React.FormEvent) {
    e.preventDefault()
    setRevisando(true)
    const problema = await abrir(clave)
    setRevisando(false)
    if (problema) { setError(problema); setClave('') }
  }

  return (
    <form onSubmit={enviar} className="space-y-3">
      <div>
        <h2 className="text-2xl font-bold">🔒 {titulo}</h2>
        <p className="text-base text-stone-600">Escribe la contraseña para ver cuánto se ha vendido.</p>
      </div>
      <input
        type="password" autoFocus autoComplete="off" value={clave} onChange={e => { setClave(e.target.value); setError(null) }}
        aria-label="Contraseña de ventas" placeholder="Contraseña"
        className="w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
      />
      {error && <p role="alert" className="text-base font-semibold text-red-700">{error}</p>}
      <div className="flex justify-end gap-2">
        {alCancelar && <button type="button" onClick={alCancelar} className={estiloBoton.secundario}>Cancelar</button>}
        <button type="submit" disabled={!clave || revisando} className={estiloBoton.principal}>{revisando ? 'Revisando…' : 'Ver ventas'}</button>
      </div>
    </form>
  )
}

/** El mismo formulario en una ventana encima de la pantalla. */
export function VentanaCandado({ abrir, alCerrar }: { abrir: (clave: string) => Promise<string | null>; alCerrar: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-0 sm:p-4" onClick={alCerrar}>
      <div role="dialog" aria-modal="true" aria-label="Contraseña de ventas"
        className="w-full sm:max-w-md bg-white rounded-t-2xl sm:rounded-2xl p-5" onClick={e => e.stopPropagation()}>
        <FormularioCandado abrir={async c => { const r = await abrir(c); if (!r) alCerrar(); return r }} alCancelar={alCerrar} />
      </div>
    </div>
  )
}
