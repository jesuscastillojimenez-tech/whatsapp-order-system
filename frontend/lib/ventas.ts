'use client'

/**
 * Candado de las ventas (total del día e historial). La contraseña la revisa el backend (PANEL_CLAVE_VENTAS en
 * backend/.env); aquí solo se recuerda en este aparato que ya se abrió, hasta cerrar el navegador o hasta mañana.
 */
import { useCallback, useState } from 'react'
import { llamarApi } from './api'

const CLAVE = 'cocina:ventas-abiertas'
const hoyLocalISO = () => new Date().toLocaleDateString('en-CA') // "2026-11-16"

function leer(): boolean {
  try { return sessionStorage.getItem(CLAVE) === hoyLocalISO() } catch { return false }
}

export function useVentas() {
  // Igual que el tema en Marco: se lee al crear el estado (el panel solo se pinta en el navegador, tras la sesión)
  const [abiertas, setAbiertas] = useState(leer)

  const abrir = useCallback(async (clave: string): Promise<string | null> => {
    try {
      await llamarApi('/api/v1/admin/ventas/abrir', { metodo: 'POST', cuerpo: { clave } })
      try { sessionStorage.setItem(CLAVE, hoyLocalISO()) } catch {}
      setAbiertas(true)
      return null
    } catch (e) {
      return e instanceof Error ? e.message : 'No se pudo revisar la contraseña'
    }
  }, [])

  const cerrar = useCallback(() => {
    try { sessionStorage.removeItem(CLAVE) } catch {}
    setAbiertas(false)
  }, [])

  return { abiertas, abrir, cerrar }
}
