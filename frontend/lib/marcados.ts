'use client'

/**
 * Qué lugares (Empaque) o bloques hora + lugar (Comandas) están MARCADOS en este aparato. Al abrir la pantalla no hay
 * nada marcado: la dueña elige qué quiere ver. Lo que marca se guarda por pantalla y por día en localStorage, así que
 * cambiar de pestaña, recargar o la actualización en vivo no le desmarcan nada: solo se quita lo que ella quita.
 * Las órdenes de voz ("enséñame ACME y papelería") marcan aquí mismo, con `ponerMarcados`.
 */
import { useCallback, useEffect, useState } from 'react'

export type PantallaConMarcas = 'empaque' | 'comandas'
/** `todos`: se ve todo ("Todos los lugares" / "Todo lo que falta") sin marcar uno por uno. */
export interface Marcados { claves: string[]; todos: boolean }

const PREFIJO = 'cocina:marcados:'
const EVENTO = 'cocina:marcados'
const NADA: Marcados = { claves: [], todos: false }

export function leerMarcados(pantalla: PantallaConMarcas, fecha: string): Marcados {
  try {
    const g = JSON.parse(localStorage.getItem(`${PREFIJO}${pantalla}:${fecha}`) || 'null')
    if (!g || typeof g !== 'object') return NADA
    return { claves: Array.isArray(g.claves) ? g.claves.filter((c: unknown): c is string => typeof c === 'string') : [], todos: g.todos === true }
  } catch {
    return NADA
  }
}

function guardar(pantalla: PantallaConMarcas, fecha: string, m: Marcados) {
  try {
    const clave = `${PREFIJO}${pantalla}:${fecha}`
    localStorage.setItem(clave, JSON.stringify(m))
    // Lo de días anteriores ya no sirve
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i)
      if (k?.startsWith(`${PREFIJO}${pantalla}:`) && k !== clave) localStorage.removeItem(k)
    }
  } catch {}
}

/** Marca desde fuera de la pantalla (las órdenes de voz): se guarda y, si la pantalla está abierta, cambia al momento. */
export function ponerMarcados(pantalla: PantallaConMarcas, fecha: string, m: Marcados) {
  guardar(pantalla, fecha, { claves: [...new Set(m.claves)], todos: m.todos })
  try { window.dispatchEvent(new CustomEvent(EVENTO, { detail: { pantalla } })) } catch {}
}

export function useMarcados(pantalla: PantallaConMarcas, fecha: string) {
  // Se lee al crear el estado, igual que useBloquesAbiertos: el panel solo se pinta en el navegador, tras la sesión
  const [estado, setEstado] = useState(() => ({ fecha, ...leerMarcados(pantalla, fecha) }))
  // Si el panel quedó abierto de un día para otro, se empieza con lo del día nuevo
  if (estado.fecha !== fecha) setEstado({ fecha, ...leerMarcados(pantalla, fecha) })

  useEffect(() => { guardar(pantalla, estado.fecha, { claves: estado.claves, todos: estado.todos }) }, [pantalla, estado])

  // Una orden de voz marcó algo para esta pantalla
  useEffect(() => {
    const alMarcar = (e: Event) => {
      if ((e as CustomEvent<{ pantalla?: string }>).detail?.pantalla === pantalla) setEstado({ fecha, ...leerMarcados(pantalla, fecha) })
    }
    window.addEventListener(EVENTO, alMarcar)
    return () => window.removeEventListener(EVENTO, alMarcar)
  }, [pantalla, fecha])

  const poner = useCallback((cambio: (m: Marcados) => Marcados) => {
    setEstado(prev => ({ fecha: prev.fecha, ...cambio({ claves: prev.claves, todos: prev.todos }) }))
  }, [])

  /** Tocar uno: lo marca o lo desmarca. Desde "todos", tocar uno deja solo ese. */
  const alternar = useCallback((clave: string) => poner(m => (
    m.todos ? { todos: false, claves: [clave] }
      : { todos: false, claves: m.claves.includes(clave) ? m.claves.filter(c => c !== clave) : [...m.claves, clave] }
  )), [poner])
  const marcar = useCallback((claves: string[]) => poner(m => ({ todos: m.todos, claves: [...new Set([...m.claves, ...claves])] })), [poner])
  const soloEstos = useCallback((claves: string[]) => poner(() => ({ todos: false, claves: [...new Set(claves)] })), [poner])
  const verTodos = useCallback((todos: boolean) => poner(m => ({ todos, claves: m.claves })), [poner])
  const desmarcarTodo = useCallback(() => poner(() => NADA), [poner])
  /** Quita esos de la vista (un lugar que ya quedó empacado o ya salió). `todas`: las que hay, por si estaba en "todos". */
  const quitar = useCallback((claves: string[], todas: string[]) => poner(m => (
    { todos: false, claves: (m.todos ? todas : m.claves).filter(c => !claves.includes(c)) }
  )), [poner])

  return { claves: estado.claves, todos: estado.todos, alternar, marcar, soloEstos, verTodos, desmarcarTodo, quitar }
}

// --- Cómo estaba cada platillo antes de tacharlo en Empaque ---

const PREFIJO_ANTES = 'cocina:antes-de-tachar:'
type Antes = Record<string, 'PENDIENTE' | 'PEDIDO'>

/**
 * Al tachar una comida en Empaque se apunta si ya se había pedido a cocina o no, para que al DESTACHARLA regrese a
 * donde estaba: lo que nunca se pidió vuelve a "falta pedir" y sale otra vez en Comandas. Por aparato y día; de lo que
 * no hay apunte (se tachó en otro aparato) se toma "falta pedir", que es lo que no deja un pedido sin pedir.
 */
export function estadoAntesDeTachar(fecha: string): Antes {
  try {
    const g = JSON.parse(localStorage.getItem(PREFIJO_ANTES + fecha) || '{}')
    return g && typeof g === 'object' ? g : {}
  } catch {
    return {}
  }
}

export function recordarAntesDeTachar(fecha: string, ids: string[], estado: 'PENDIENTE' | 'PEDIDO') {
  try {
    const antes = estadoAntesDeTachar(fecha)
    for (const id of ids) antes[id] = estado
    localStorage.setItem(PREFIJO_ANTES + fecha, JSON.stringify(antes))
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i)
      if (k?.startsWith(PREFIJO_ANTES) && k !== PREFIJO_ANTES + fecha) localStorage.removeItem(k)
    }
  } catch {}
}

// --- Buscar en Hoy desde una orden de voz ("qué pidió Sara") ---

const CLAVE_BUSCAR = 'cocina:buscar-en-hoy'
const EVENTO_BUSCAR = 'cocina:buscar-en-hoy'

/** Deja escrito qué buscar en Hoy: si Hoy está abierta lo busca al momento; si no, al abrirla. */
export function pedirBusquedaEnHoy(texto: string) {
  try { sessionStorage.setItem(CLAVE_BUSCAR, texto) } catch {}
  try { window.dispatchEvent(new CustomEvent(EVENTO_BUSCAR)) } catch {}
}

/** Lo que una orden de voz pidió buscar (se toma una sola vez). '' si no hay nada. */
export function tomarBusquedaEnHoy(): string {
  try {
    const texto = sessionStorage.getItem(CLAVE_BUSCAR) || ''
    sessionStorage.removeItem(CLAVE_BUSCAR)
    return texto
  } catch {
    return ''
  }
}

/** Avisa a Hoy cuando una orden de voz pide buscar algo estando ya en esa pantalla. */
export function alPedirBusquedaEnHoy(hacer: (texto: string) => void): () => void {
  const alPedir = () => { const texto = tomarBusquedaEnHoy(); if (texto) hacer(texto) }
  window.addEventListener(EVENTO_BUSCAR, alPedir)
  return () => window.removeEventListener(EVENTO_BUSCAR, alPedir)
}
