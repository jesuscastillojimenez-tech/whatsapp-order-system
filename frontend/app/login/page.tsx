'use client'

import { Suspense, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { supabase } from '../../lib/supabase'

function FormularioLogin() {
  const router = useRouter()
  const parametros = useSearchParams()
  const [correo, setCorreo] = useState('')
  const [contrasena, setContrasena] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [cargando, setCargando] = useState(false)

  async function entrar(e: React.FormEvent) {
    e.preventDefault()
    setCargando(true)
    setError(null)
    const { error } = await supabase.auth.signInWithPassword({ email: correo.trim(), password: contrasena })
    setCargando(false)
    if (error) {
      setError('Correo o contraseña incorrectos')
      return
    }
    const siguiente = parametros.get('siguiente')
    router.replace(siguiente && siguiente.startsWith('/') && !siguiente.startsWith('//') ? siguiente : '/dashboard')
  }

  return (
    <form onSubmit={entrar} className="w-full max-w-sm bg-white border border-stone-200 rounded-3xl p-8 space-y-5 shadow-sm">
      <div className="text-center">
        <div className="mx-auto h-12 w-12 rounded-2xl bg-orange-600 flex items-center justify-center text-2xl">🔥</div>
        <h1 className="mt-3 text-3xl font-bold text-stone-900">CocinaEnOrden</h1>
        <p className="text-base text-stone-600">Entra con la cuenta de tu fonda</p>
      </div>
      <label className="block space-y-1.5">
        <span className="text-base font-semibold text-stone-700">Correo</span>
        <input
          type="email" required autoComplete="email" value={correo} onChange={e => setCorreo(e.target.value)}
          className="w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg text-stone-900 focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
        />
      </label>
      <label className="block space-y-1.5">
        <span className="text-base font-semibold text-stone-700">Contraseña</span>
        <input
          type="password" required autoComplete="current-password" value={contrasena} onChange={e => setContrasena(e.target.value)}
          className="w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg text-stone-900 focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200"
        />
      </label>
      {error && <p className="text-base text-red-700 font-semibold">{error}</p>}
      <button
        type="submit" disabled={cargando}
        className="w-full py-3.5 rounded-xl bg-orange-600 hover:bg-orange-700 disabled:opacity-50 text-white text-lg font-bold transition"
      >
        {cargando ? 'Entrando...' : 'Entrar'}
      </button>
    </form>
  )
}

export default function PaginaLogin() {
  return (
    <main className="min-h-screen flex items-center justify-center bg-stone-100 p-4">
      <Suspense>
        <FormularioLogin />
      </Suspense>
    </main>
  )
}
