'use client'

/**
 * Pedidos de última hora, para avisar fuerte: cuáles hay ahora y cuáles NADIE ha visto todavía en este aparato.
 * Los que nadie ha visto hacen parpadear la franja roja de arriba y el botón de su lugar, y suenan; se quedan así
 * hasta que alguien toca "Enterado" o "Ya lo pedí". Lo de "visto" se recuerda por aparato y por día.
 */
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { PedidoBloque, Urgente, horaDe, urgentes } from './bloques'
import { Sede } from './sedes'

const CLAVE = 'cocina:ultima-hora-vistos'
const VACIO: string[] = []
const hoyDelAparato = () => new Date().toLocaleDateString('en-CA')

// Lo visto vive fuera de los componentes: la franja y los botones de los lugares leen lo mismo y cambian juntos
let vistos: string[] = VACIO
let cargado = false
const oyentes = new Set<() => void>()

function leer(): string[] {
  if (!cargado) {
    cargado = true
    try {
      const guardado = JSON.parse(localStorage.getItem(CLAVE) || 'null')
      vistos = guardado && guardado.dia === hoyDelAparato() && Array.isArray(guardado.ids) ? guardado.ids : VACIO
    } catch { vistos = VACIO }
  }
  return vistos
}

/** Alguien ya vio esos pedidos de última hora: dejan de parpadear y de sonar (siguen en la lista hasta pedirlos). */
export function marcarVistos(ids: string[]) {
  const nuevos = ids.filter(id => !leer().includes(id))
  if (!nuevos.length) return
  vistos = [...leer(), ...nuevos]
  try { localStorage.setItem(CLAVE, JSON.stringify({ dia: hoyDelAparato(), ids: vistos })) } catch { /* no se recuerda */ }
  oyentes.forEach(avisar => avisar())
}

function suscribir(avisar: () => void) {
  oyentes.add(avisar)
  return () => { oyentes.delete(avisar) }
}

const ahoraEn = (zona: string) => horaDe(new Date().toISOString(), zona) ?? '00:00'

export interface AvisoDeUltimaHora {
  lista: Urgente[] // Todos los pedidos de última hora que falta pedir a cocina
  sinVer: Urgente[] // Los que nadie ha visto en este aparato: son los que parpadean y suenan
  lugaresSinVer: Set<string> // Los lugares (id de la sede) con alguno sin ver
  bloquesSinVer: Set<string> // Los bloques hora + lugar (su clave) con alguno sin ver
  pedidos: Set<string> // Los pedidos (id) que son de última hora, vistos o no
}

export function useUrgentes(pedidos: PedidoBloque[], sedes: Sede[], zona: string): AvisoDeUltimaHora {
  // El reloj avanza solo: un pedido puede volverse "de última hora" sin que nada más cambie
  const [ahora, setAhora] = useState(() => ahoraEn(zona))
  useEffect(() => {
    const cadaRato = setInterval(() => setAhora(ahoraEn(zona)), 30_000)
    return () => clearInterval(cadaRato)
  }, [zona])
  const yaVistos = useSyncExternalStore(suscribir, leer, () => VACIO)
  return useMemo(() => {
    const lista = urgentes(pedidos, sedes, zona, ahora)
    const sinVer = lista.filter(u => !yaVistos.includes(u.pedido.id))
    return {
      lista, sinVer,
      lugaresSinVer: new Set(sinVer.map(u => u.bloque.sede?.id).filter((id): id is string => !!id)),
      bloquesSinVer: new Set(sinVer.map(u => u.bloque.clave)),
      pedidos: new Set(lista.map(u => u.pedido.id)),
    }
  }, [pedidos, sedes, zona, ahora, yaVistos])
}
