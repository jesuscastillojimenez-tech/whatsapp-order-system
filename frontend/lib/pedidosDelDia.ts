'use client'

import { useCallback, useEffect, useState } from 'react'
import { supabase } from './supabase'
import { hoyLocal } from './sesion'
import { PedidoBloque, recordarPlatillos, selectPedido } from './bloques'
import { baseConHoraDePedido, baseSinHoraDePedido } from './estados'
import { Sede, cargarSedes } from './sedes'

/** Cada cuántos segundos vuelve a preguntar la pantalla por los pedidos de hoy (además del aviso en tiempo real). */
export const SEGUNDOS_ENTRE_VUELTAS = 8

/** Pedidos de hoy (sin los cancelados) y los lugares, al día: se actualizan solos, sin recargar la página. */
export function usePedidosDelDia(zona: string, canal: string) {
  const hoy = hoyLocal(zona)
  const [pedidos, setPedidos] = useState<PedidoBloque[]>([])
  const [sedes, setSedes] = useState<Sede[]>([])
  const [conHorario, setConHorario] = useState(true)
  const [cargando, setCargando] = useState(true)

  const consultar = useCallback(async () => {
    const pedir = (conHora: boolean) =>
      supabase.from('pedidos').select(selectPedido(conHora)).eq('fecha_operacion', hoy).neq('estado', 'CANCELADO').order('folio')
    const [primero, lugares] = await Promise.all([pedir(baseConHoraDePedido()), cargarSedes()])
    let { data, error } = primero
    if (error && baseConHoraDePedido() && /pedido_cocina_at/.test(error.message)) {
      // La base todavía no tiene la hora en que se pidió a cocina (migración 12): se sigue sin ella
      baseSinHoraDePedido();
      ({ data, error } = await pedir(false))
    }
    if (error) console.error('Error al cargar pedidos:', error)
    const delDia = (data as unknown as PedidoBloque[]) || []
    // Con los platillos de hoy se decide cómo se abrevia cada guisado ("Pollo oriental") en todas las pantallas
    recordarPlatillos(delDia)
    return { pedidos: delDia, ...lugares }
  }, [hoy])

  const recargar = useCallback(async () => {
    const d = await consultar()
    setPedidos(d.pedidos)
    setSedes(d.sedes)
    setConHorario(d.conHorario)
    setCargando(false)
  }, [consultar])

  useEffect(() => {
    let activo = true
    // Lo último que se pintó: si una consulta trae exactamente lo mismo, la pantalla no se vuelve a dibujar
    let pintado = ''
    const actualizar = () => {
      consultar().then(d => {
        if (!activo) return
        const firma = JSON.stringify([d.pedidos, d.sedes, d.conHorario])
        if (firma !== pintado) {
          pintado = firma
          setPedidos(d.pedidos); setSedes(d.sedes); setConHorario(d.conHorario)
        }
        setCargando(false)
      }).catch(() => { /* Sin internet un momento: se reintenta en la siguiente vuelta */ })
    }
    actualizar()
    // Las pantallas se actualizan SOLAS cada pocos segundos, sin F5. El aviso en tiempo real de la base (abajo) es más
    // rápido cuando llega, pero en el local no siempre llega: esto no depende de él
    const cadaRato = setInterval(actualizar, SEGUNDOS_ENTRE_VUELTAS * 1000)
    // Un toque ("Ya lo pedí" de un bloque) cambia muchos platillos y llega un aviso por cada uno: se recarga una vez
    let espera: ReturnType<typeof setTimeout> | null = null
    const alCambiar = () => {
      if (espera) clearTimeout(espera)
      espera = setTimeout(actualizar, 250)
    }
    const suscripcion = supabase
      .channel(canal)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'pedidos' }, alCambiar)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'items_pedido' }, alCambiar)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'clientes' }, alCambiar)
      .subscribe()
    window.addEventListener('focus', actualizar)
    return () => {
      activo = false
      clearInterval(cadaRato)
      if (espera) clearTimeout(espera)
      supabase.removeChannel(suscripcion)
      window.removeEventListener('focus', actualizar)
    }
  }, [consultar, canal])

  return { pedidos, sedes, conHorario, cargando, recargar }
}

// El agua va de cajón: que el cliente no la haya dicho no es un aviso (24/11: 13 de 67 pedidos lo traían y estorbaba).
// Lo que SÍ pidió del agua se queda ("pidió agua de horchata y no está en el menú", "sin agua").
const AVISO_DE_AGUA = /^(?:no\s+(?:dijo|eligi[oó]|especific[oó]|indic[oó]|mencion[oó])|falta(?:\s+saber)?)\s.*\b(?:aguas?|sabor)\b/i
// Lo que el cliente no dijo de la sopa o la guarnición: se revisa en Hoy; en Empaque la clave ya dice "sin sopa"
const AVISO_DE_SOPA_O_ARROZ = /^no\s+dijo\s+(?:la\s+|el\s+|si\s+quiere\s+)?(?:sopa|consom|arroz|espag|guarnici)|^no\s+qued[oó]\s+anotad/i

/**
 * Los avisos "⚠ Revisar: …" de un pedido que se muestran, uno por renglón, ya sin los del agua. `enEmpaque`: tampoco
 * los de "no dijo sopa / arroz" (decisión de Jesús, 24/11: en Empaque estorban; se resuelven en Hoy).
 */
export function avisosParaMostrar(notas: string | null, enEmpaque = false): string[] {
  if (!notas) return []
  return notas.split('\n').filter(linea => linea.includes('⚠')).flatMap(linea => {
    const m = linea.match(/^(.*?⚠\s*Revisar:)\s*(.*)$/)
    if (!m) return [linea.trim()]
    const resto = m[2].split(';').map(s => s.trim())
      .filter(s => s && !AVISO_DE_AGUA.test(s) && !(enEmpaque && AVISO_DE_SOPA_O_ARROZ.test(s)))
    return resto.length ? [`${m[1]} ${resto.join('; ')}`] : []
  })
}

/** ¿El pedido tiene algo que la dueña debe revisar? ("📋 Como siempre: …" solo informa; lo del agua no cuenta). */
export const tieneRevisar = (notas: string | null) => avisosParaMostrar(notas).length > 0

/**
 * Quita lo del lugar ("no dijo el lugar", "lugar por confirmar: …", "lugar ACME" de costumbre) cuando ya se asignó uno.
 * Las notas traen una línea por tipo: "⚠ Revisar: a; b" y "📋 Como siempre: c; d".
 */
export function sinAvisoDeLugar(notas: string | null): string | null {
  if (!notas) return null
  const lineas = notas.split('\n').map(linea => {
    const m = linea.match(/^(⚠\s*Revisar:|📋\s*Como siempre:)\s*(.*)$/)
    if (!m) return linea.trim() || null
    const resto = m[2].split(';').map(s => s.trim()).filter(s => s && !/lugar/i.test(s))
    return resto.length ? `${m[1]} ${resto.join('; ')}` : null
  })
  return lineas.filter(Boolean).join('\n') || null
}

/** Asigna el lugar a un pedido y lo recuerda en el cliente (la próxima vez el bot ya lo sabe). */
export async function asignarLugar(pedido: PedidoBloque, sedeId: string): Promise<boolean> {
  const { error } = await supabase.from('pedidos')
    .update({ sede_id: sedeId, notas: sinAvisoDeLugar(pedido.notas) }).eq('id', pedido.id)
  if (error) return false
  if (pedido.cliente_id) {
    const { recordarLugar } = await import('./clientes')
    await recordarLugar(pedido.cliente_id, sedeId)
  }
  return true
}

/** Corrige el nombre del cliente en el pedido y en su ficha. */
export async function cambiarNombre(pedido: PedidoBloque, nombre: string): Promise<boolean> {
  const limpio = nombre.trim()
  if (!limpio) return false
  const { error } = await supabase.from('pedidos').update({ cliente_nombre: limpio }).eq('id', pedido.id)
  if (error) return false
  if (pedido.cliente_id) {
    const { guardarNombreDelCliente } = await import('./clientes')
    await guardarNombreDelCliente(pedido.cliente_id, limpio)
  }
  return true
}
