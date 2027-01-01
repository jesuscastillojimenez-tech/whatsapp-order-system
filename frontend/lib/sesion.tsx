'use client'

import { createContext, useContext, useEffect, useState } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import type { Session } from '@supabase/supabase-js'
import { supabase } from './supabase'

export interface Perfil {
  restaurante_id: string
  rol: 'ADMIN' | 'COCINERO' | 'REPARTIDOR' | string
  negocio: string
  zona_horaria: string
}

interface ValorSesion {
  sesion: Session
  perfil: Perfil
  cerrarSesion: () => Promise<void>
}

const ContextoSesion = createContext<ValorSesion | null>(null)

export function useSesion(): ValorSesion {
  const valor = useContext(ContextoSesion)
  if (!valor) throw new Error('useSesion debe usarse dentro de <Protegido>')
  return valor
}

/** Envuelve las pantallas del personal: sin sesión manda a /login. */
export function Protegido({ children }: { children: React.ReactNode }) {
  const router = useRouter()
  const ruta = usePathname()
  const [sesion, setSesion] = useState<Session | null>(null)
  const [perfil, setPerfil] = useState<Perfil | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let activo = true

    async function cargar(s: Session | null) {
      if (!s) {
        router.replace(`/login?siguiente=${encodeURIComponent(ruta)}`)
        return
      }
      const { data, error } = await supabase
        .from('perfiles_usuarios')
        .select('restaurante_id, rol, restaurantes ( nombre, zona_horaria )')
        .eq('user_id', s.user.id)
        .limit(1)
        .maybeSingle()
      if (!activo) return
      if (error || !data) {
        setError('Tu usuario no tiene un negocio asignado. Pide al administrador que te dé acceso.')
        return
      }
      const negocio = data.restaurantes as unknown as { nombre: string; zona_horaria: string } | null
      setSesion(s)
      setPerfil({
        restaurante_id: data.restaurante_id,
        rol: String(data.rol).toUpperCase(),
        negocio: negocio?.nombre ?? 'Mi negocio',
        zona_horaria: negocio?.zona_horaria ?? 'America/Mexico_City',
      })
    }

    supabase.auth.getSession().then(({ data }) => cargar(data.session))
    const { data: suscripcion } = supabase.auth.onAuthStateChange((_evento, s) => {
      if (!s) router.replace('/login')
      else setSesion(s)
    })
    return () => {
      activo = false
      suscripcion.subscription.unsubscribe()
    }
  }, [router, ruta])

  if (error) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center gap-4 bg-stone-100 text-stone-800 text-lg p-6 text-center">
        <p>{error}</p>
        <button onClick={() => supabase.auth.signOut()} className="px-5 py-3 rounded-xl bg-white border border-stone-300 text-base font-semibold">
          Cerrar sesión
        </button>
      </div>
    )
  }

  if (!sesion || !perfil) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-100">
        <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" />
      </div>
    )
  }

  return (
    <ContextoSesion.Provider value={{ sesion, perfil, cerrarSesion: async () => { await supabase.auth.signOut() } }}>
      {children}
    </ContextoSesion.Provider>
  )
}

/** Fecha de hoy (YYYY-MM-DD) en la zona horaria del negocio. */
export function hoyLocal(zonaHoraria: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: zonaHoraria }).format(new Date())
}

export function horaLocal(iso: string | null | undefined, zonaHoraria: string): string | null {
  if (!iso) return null
  return new Date(iso).toLocaleTimeString('es-MX', { timeZone: zonaHoraria, hour: '2-digit', minute: '2-digit' })
}
