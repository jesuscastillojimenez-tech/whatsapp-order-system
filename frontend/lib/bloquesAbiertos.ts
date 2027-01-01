'use client'

/**
 * Qué bloques (hora + lugar) de la pantalla Hoy están abiertos en este aparato. Solo se guarda lo que la dueña abrió o
 * cerró a mano, por día, en localStorage: así la actualización en vivo y la recarga no le cierran nada, y lo que eligió
 * manda sobre lo que se abre solo ("Lugar por confirmar", pedidos por revisar).
 */
import { useCallback, useEffect, useState } from 'react'

const PREFIJO = 'cocina:hoy-abiertos:'

/** Clave del bloque -> abierto. Solo los bloques que se tocaron a mano. */
type Elegidos = Record<string, boolean>

function leer(fecha: string): Elegidos {
  try {
    const guardado = JSON.parse(localStorage.getItem(PREFIJO + fecha) || '{}')
    return guardado && typeof guardado === 'object' ? guardado : {}
  } catch {
    return {}
  }
}

function guardar(fecha: string, elegidos: Elegidos) {
  try {
    localStorage.setItem(PREFIJO + fecha, JSON.stringify(elegidos))
    // Lo de días anteriores ya no sirve
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i)
      if (k?.startsWith(PREFIJO) && k !== PREFIJO + fecha) localStorage.removeItem(k)
    }
  } catch {}
}

export function useBloquesAbiertos(fecha: string) {
  // Se lee al crear el estado, igual que useVentas: el panel solo se pinta en el navegador, tras la sesión
  const [estado, setEstado] = useState(() => ({ fecha, elegidos: leer(fecha) }))
  // Si el panel quedó abierto de un día para otro, se empieza con lo del día nuevo
  if (estado.fecha !== fecha) setEstado({ fecha, elegidos: leer(fecha) })

  useEffect(() => { guardar(estado.fecha, estado.elegidos) }, [estado])

  const cambiar = useCallback((cambios: Elegidos) => {
    setEstado(prev => ({ fecha: prev.fecha, elegidos: { ...prev.elegidos, ...cambios } }))
  }, [])

  const estaAbierto = (clave: string, porDefecto: boolean) => estado.elegidos[clave] ?? porDefecto
  const alternar = (clave: string, porDefecto: boolean) => cambiar({ [clave]: !estaAbierto(clave, porDefecto) })
  const ponerTodos = (claves: string[], abierto: boolean) => cambiar(Object.fromEntries(claves.map(c => [c, abierto])))

  return { estaAbierto, alternar, ponerTodos }
}
