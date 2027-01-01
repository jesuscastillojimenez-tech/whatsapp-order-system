'use client'

import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { useSesion } from '../lib/sesion'
import { NuevosPedidos } from './NuevosPedidos'
import { FueraDelMenu } from './FueraDelMenu'
import { PreciosPendientes } from './PreciosPendientes'
import { BotonDeVoz, CAPA_DE_VOZ } from './Voz'

interface Seccion {
  ruta: string
  nombre: string
  corto: string // Para la barra del celular
  icono: string
  roles: string[]
}

/** Todas las pantallas del personal. Cada rol ve solo las suyas. */
export const SECCIONES: Seccion[] = [
  { ruta: '/dashboard', nombre: 'Hoy', corto: 'Hoy', icono: '🏠', roles: ['ADMIN'] },
  { ruta: '/comandas', nombre: 'Comandas', corto: 'Comandas', icono: '🧾', roles: ['ADMIN', 'COCINERO'] },
  { ruta: '/empaque', nombre: 'Empaque', corto: 'Empaque', icono: '🛍️', roles: ['ADMIN', 'REPARTIDOR'] },
  { ruta: '/dashboard/historial', nombre: 'Historial', corto: 'Historial', icono: '📊', roles: ['ADMIN'] },
  { ruta: '/dashboard/lugares', nombre: 'Lugares', corto: 'Lugares', icono: '📍', roles: ['ADMIN'] },
  { ruta: '/dashboard/clientes', nombre: 'Clientes', corto: 'Clientes', icono: '👥', roles: ['ADMIN'] },
  { ruta: '/dashboard/whatsapp', nombre: 'WhatsApp', corto: 'WhatsApp', icono: '💬', roles: ['ADMIN'] },
  { ruta: '/dashboard/menu-dia', nombre: 'Menú del día', corto: 'Menú', icono: '🍲', roles: ['ADMIN'] },
]

function seccionDe(ruta: string): Seccion | undefined {
  // La más específica primero: /dashboard/menu-dia antes que /dashboard
  return [...SECCIONES]
    .sort((a, b) => b.ruta.length - a.ruta.length)
    .find(s => ruta === s.ruta || ruta.startsWith(`${s.ruta}/`))
}

const CLAVE_TEMA = 'cocina:tema'

/** Claro u oscuro; se recuerda en este aparato. */
function useTema() {
  const [oscuro, setOscuro] = useState(() => {
    try { return localStorage.getItem(CLAVE_TEMA) === 'oscuro' } catch { return false }
  })
  const alternar = () => {
    setOscuro(v => {
      try { localStorage.setItem(CLAVE_TEMA, v ? 'claro' : 'oscuro') } catch {}
      return !v
    })
  }
  return { oscuro, alternar }
}

function fechaBonita(zona: string): string {
  const texto = new Intl.DateTimeFormat('es-MX', { timeZone: zona, weekday: 'long', day: 'numeric', month: 'long' }).format(new Date())
  return texto.charAt(0).toUpperCase() + texto.slice(1)
}

/** Encabezado + pestañas comunes a todas las pantallas del personal. */
export function Marco({ children }: { children: React.ReactNode }) {
  const { perfil, cerrarSesion } = useSesion()
  const ruta = usePathname()
  const router = useRouter()
  const { oscuro, alternar } = useTema()

  const conocido = SECCIONES.some(s => s.roles.includes(perfil.rol))
  const mias = SECCIONES.filter(s => (conocido ? s.roles.includes(perfil.rol) : ['/comandas', '/empaque'].includes(s.ruta)))
  const actual = seccionDe(ruta)
  const permitida = !actual || mias.some(s => s.ruta === actual.ruta)

  // Si alguien entra a una pantalla que no es de su rol, lo mandamos a la suya
  useEffect(() => {
    if (!permitida && mias[0]) router.replace(mias[0].ruta)
  }, [permitida, mias, router])

  return (
    <div className={`min-h-screen bg-stone-100 text-stone-900 ${oscuro ? 'oscuro' : ''}`}>
      <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-stone-200">
        <div className="max-w-6xl mx-auto px-4 py-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-10 w-10 shrink-0 rounded-xl bg-orange-600 flex items-center justify-center text-xl">🔥</div>
            <div className="min-w-0">
              <p className="font-bold text-lg leading-tight truncate">{perfil.negocio}</p>
              <p className="text-sm text-stone-500 truncate">{fechaBonita(perfil.zona_horaria)}</p>
            </div>
          </div>
          <div className="flex shrink-0 gap-2">
            {/* Órdenes de voz: se toca y se dice qué se quiere ver */}
            <BotonDeVoz />
            <button
              onClick={alternar}
              aria-label={oscuro ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
              title={oscuro ? 'Modo claro' : 'Modo oscuro'}
              className="px-3 py-2 rounded-xl text-base border border-stone-200 hover:bg-stone-100"
            >
              {oscuro ? '☀️' : '🌙'}
            </button>
            <button
              onClick={cerrarSesion}
              className="px-4 py-2 rounded-xl text-sm font-semibold text-stone-600 hover:bg-stone-100 border border-stone-200"
            >
              Salir
            </button>
          </div>
        </div>

        {/* Pestañas en computadora y tablet */}
        {mias.length > 1 && (
          <nav className="hidden sm:block max-w-6xl mx-auto px-4">
            <ul className="flex gap-1 -mb-px">
              {mias.map(s => {
                const activa = actual?.ruta === s.ruta
                return (
                  <li key={s.ruta}>
                    <Link
                      href={s.ruta}
                      aria-current={activa ? 'page' : undefined}
                      className={`flex items-center gap-2 px-4 py-3 text-base font-semibold border-b-4 transition-colors ${
                        activa ? 'border-orange-600 text-orange-700' : 'border-transparent text-stone-500 hover:text-stone-900'
                      }`}
                    >
                      <span aria-hidden="true">{s.icono}</span>
                      {s.nombre}
                    </Link>
                  </li>
                )
              })}
            </ul>
          </nav>
        )}
      </header>

      {/* Empaque usa todo el ancho de la pantalla: los lugares van lado a lado, como las hojas del cuaderno */}
      <main className={`${actual?.ruta === '/empaque' ? 'max-w-none' : 'max-w-6xl'} mx-auto px-4 py-6 pb-28 sm:pb-10`}>
        {/* Pidió algo que no está en el menú: en cualquier pantalla, hasta que se acepte o se rechace (27/11) */}
        {permitida && <FueraDelMenu />}
        {/* Al cierre: ponerle precio a lo que se aceptó con un toque en la hora pico (30/11) */}
        {permitida && <PreciosPendientes />}
        {permitida ? children : null}
      </main>

      {/* El aviso de pedido nuevo sale en cualquier pantalla */}
      <NuevosPedidos />

      {/* Aquí se dibuja la franja de las órdenes de voz (delgada, bajo el encabezado; ya no es una ventana) */}
      <div id={CAPA_DE_VOZ} />

      {/* Barra inferior en el celular, como en las apps */}
      {mias.length > 1 && (
        <nav className="sm:hidden fixed bottom-0 inset-x-0 z-30 bg-white border-t border-stone-200 pb-[env(safe-area-inset-bottom)]">
          <ul className="grid" style={{ gridTemplateColumns: `repeat(${mias.length}, minmax(0, 1fr))` }}>
            {mias.map(s => {
              const activa = actual?.ruta === s.ruta
              return (
                <li key={s.ruta}>
                  <Link
                    href={s.ruta}
                    aria-current={activa ? 'page' : undefined}
                    className={`flex flex-col items-center gap-0.5 py-2 text-xs font-semibold ${activa ? 'text-orange-700' : 'text-stone-500'}`}
                  >
                    <span className="text-2xl leading-none" aria-hidden="true">{s.icono}</span>
                    <span className="truncate max-w-full px-1">{s.corto}</span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </nav>
      )}
    </div>
  )
}
