'use client'

/**
 * El menú del día, rápido: en esta cocina cada día solo cambian los 2 o 3 guisados, la sopa del día y el agua.
 * Aquí se escribe solo eso. Lo demás (consomé, arroz, espagueti, extras) se queda como estaba el último día, y la
 * carta no se toca nunca. Un nombre que ya existe se vuelve a usar; uno nuevo se da de alta solo.
 * Un guisado que se hace en la plancha por cómo se llama ("Chilaquiles verdes con chuleta", "Pollo asado", "Pescado
 * empanizado") queda solo del lado de Plancha en Comandas, sin tener que tocar el botón 🔥 Plancha.
 */
import { useMemo, useState } from 'react'
import { supabase } from '../lib/supabase'
import { esDePlanchaPorNombre, esEstacionPlancha, mismoGuisado } from '../lib/bloques'
import { Tarjeta, estiloBoton } from './ui'

interface PlatilloDia { id: string; nombre: string; categoria: string; estacion_id?: string | null }
interface FilaMenu { id: string; platillo_id: string; porciones_vendidas: number }
type Campo = 'g1' | 'g2' | 'g3' | 'sopa' | 'agua'

const igual = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()
const limpio = (t: string) => { const s = t.replace(/\s+/g, ' ').trim(); return s.charAt(0).toUpperCase() + s.slice(1) }
const esConsome = (p: PlatilloDia) => p.categoria === 'SOPA' && /consom/i.test(p.nombre)
// Lo que cambia cada día; lo demás del menú es fijo
const cambia = (p: PlatilloDia) => p.categoria === 'GUISADO' || p.categoria === 'BEBIDA_DIA' || (p.categoria === 'SOPA' && !esConsome(p))
const claseCampo = 'w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg text-stone-900 focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200'

export function MenuRapido({ fecha, restauranteId, platillos, menu, estaciones, avisar, alTerminar }: {
  fecha: string
  restauranteId: string
  platillos: PlatilloDia[]            // Todos los platillos del día que existen (no la carta)
  menu: Record<string, FilaMenu>      // Lo que ya está en el menú de esa fecha, por platillo
  estaciones: { id: string; nombre: string }[]
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  alTerminar: () => void
}) {
  const [escrito, setEscrito] = useState<Partial<Record<Campo, string>>>({})
  const [guardando, setGuardando] = useState(false)

  const porId = useMemo(() => new Map(platillos.map(p => [p.id, p])), [platillos])
  // Lo que ya está cargado para ese día sale escrito, para corregirlo
  const deHoy = useMemo(() => {
    const enMenu = Object.keys(menu).map(id => porId.get(id)).filter((p): p is PlatilloDia => !!p)
    const guisados = enMenu.filter(p => p.categoria === 'GUISADO').map(p => p.nombre)
    return {
      g1: guisados[0] ?? '', g2: guisados[1] ?? '', g3: guisados[2] ?? '',
      sopa: enMenu.find(p => p.categoria === 'SOPA' && !esConsome(p))?.nombre ?? '',
      agua: enMenu.find(p => p.categoria === 'BEBIDA_DIA')?.nombre ?? '',
    }
  }, [menu, porId])
  const valor = (c: Campo) => escrito[c] ?? deHoy[c]
  const poner = (c: Campo, v: string) => setEscrito(e => ({ ...e, [c]: v }))
  const conocidos = (categoria: string) => platillos.filter(p => p.categoria === categoria && !esConsome(p)).map(p => p.nombre)

  const plancha = estaciones.find(e => esEstacionPlancha(e.nombre))
  /** ¿Ese guisado sale del lado de Plancha? Porque ya está marcado así o por cómo se llama. */
  const vaAPlancha = (nombre: string) => {
    if (!plancha || !nombre.trim()) return false
    const ya = platillos.find(p => p.categoria === 'GUISADO' && igual(p.nombre) === igual(nombre))
    return ya?.estacion_id === plancha.id || esDePlanchaPorNombre(nombre)
  }

  async function asegurar(nombre: string, categoria: string): Promise<string | null> {
    const dePlancha = categoria === 'GUISADO' && !!plancha && esDePlanchaPorNombre(nombre)
    // Un guisado que YA está en el menú de ese día escrito de otra forma ("Pollo oriental (pollo en cuadritos…)" y
    // "Pollo estilo oriental con brócoli") es el mismo: no se da de alta otro (24/11: quedaron dos y partieron los pedidos)
    const yaVaHoy = categoria === 'GUISADO'
      ? Object.keys(menu).map(id => porId.get(id)).find(p => p?.categoria === 'GUISADO' && mismoGuisado(p.nombre, nombre))
      : undefined
    const ya = yaVaHoy ?? platillos.find(p => p.categoria === categoria && igual(p.nombre) === igual(nombre))
    if (ya) {
      // Un guisado que ya existía y se hace en la plancha: se pasa a Plancha si no lo estaba
      if (dePlancha && ya.estacion_id !== plancha!.id) await supabase.from('platillos').update({ estacion_id: plancha!.id }).eq('id', ya.id)
      return ya.id
    }
    const estacion = dePlancha ? plancha : estaciones.find(e => !esEstacionPlancha(e.nombre)) ?? estaciones[0]
    if (!estacion) return null
    const { data, error } = await supabase.from('platillos')
      .insert({ restaurante_id: restauranteId, estacion_id: estacion.id, nombre: limpio(nombre), categoria, precio: 0, vendible_solo: false, del_dia: true })
      .select('id').single()
    return error || !data ? null : (data.id as string)
  }

  async function guardar(e: React.FormEvent) {
    e.preventDefault()
    const guisados = [valor('g1'), valor('g2'), valor('g3')].map(limpio).filter(Boolean)
    const sopa = limpio(valor('sopa')), agua = limpio(valor('agua'))
    if (guisados.length === 0) { avisar('Escribe al menos un guisado de hoy', 'error'); return }
    setGuardando(true)
    try {
      // 1. De dónde sale lo fijo: de lo que ya hay ese día o, si está vacío, del último día con menú
      let base = Object.keys(menu)
      if (base.length === 0) {
        const { data: anterior } = await supabase.from('menu_dia').select('fecha').lt('fecha', fecha).order('fecha', { ascending: false }).limit(1)
        const fechaAnterior = anterior?.[0]?.fecha
        if (fechaAnterior) {
          const { data: filas } = await supabase.from('menu_dia').select('platillo_id').eq('fecha', fechaAnterior)
          base = (filas ?? []).map(f => f.platillo_id as string)
        }
      }
      const deLaBase = base.map(id => porId.get(id)).filter((p): p is PlatilloDia => !!p)
      const quiero = new Set(deLaBase.filter(p => !cambia(p)).map(p => p.id))
      // 2. Lo de hoy: los guisados escritos y, si se escribieron, la sopa y el agua (vacío = se quedan las que había)
      const pedir: [string, string][] = [...guisados.map(g => [g, 'GUISADO'] as [string, string])]
      if (sopa) pedir.push([sopa, 'SOPA']); else deLaBase.filter(p => p.categoria === 'SOPA' && !esConsome(p)).forEach(p => quiero.add(p.id))
      if (agua) pedir.push([agua, 'BEBIDA_DIA']); else deLaBase.filter(p => p.categoria === 'BEBIDA_DIA').forEach(p => quiero.add(p.id))
      for (const [nombre, categoria] of pedir) {
        const id = await asegurar(nombre, categoria)
        if (!id) { avisar(`No se pudo guardar "${nombre}"`, 'error'); return }
        quiero.add(id)
      }
      // 3. Fuera lo de ese día que ya no va. Lo que ya tiene pedidos no se quita: se queda y se avisa
      const sobran = Object.values(menu).filter(f => !quiero.has(f.platillo_id) && porId.get(f.platillo_id) && cambia(porId.get(f.platillo_id)!))
      const conVentas = sobran.filter(f => f.porciones_vendidas > 0)
      const quitar = sobran.filter(f => f.porciones_vendidas === 0).map(f => f.id)
      if (quitar.length) {
        const { error } = await supabase.from('menu_dia').delete().in('id', quitar)
        if (error) { avisar('No se pudo quitar lo que ya no va', 'error'); return }
      }
      // 4. Lo que falta
      const faltan = [...quiero].filter(id => !menu[id]).map(id => ({ restaurante_id: restauranteId, fecha, platillo_id: id, porciones_totales: null }))
      if (faltan.length) {
        const { error } = await supabase.from('menu_dia').insert(faltan)
        if (error) { avisar('No se pudo guardar el menú', 'error'); return }
      }
      setEscrito({})
      avisar(conVentas.length
        ? `Menú guardado. ${conVentas.map(f => porId.get(f.platillo_id)?.nombre).join(', ')} ya tenía pedidos y se quedó: márcalo "Se acabó" si ya no hay.`
        : `Menú guardado: ${guisados.length} ${guisados.length === 1 ? 'guisado' : 'guisados'}${sopa ? `, ${sopa}` : ''}${agua ? `, ${agua}` : ''}. Lo demás quedó igual.`)
      alTerminar()
    } finally {
      setGuardando(false)
    }
  }

  const campo = (c: Campo, etiqueta: string, ejemplo: string, lista: string) => (
    <label className="block space-y-1">
      <span className="text-base font-semibold text-stone-700">{etiqueta}</span>
      <input value={valor(c)} onChange={e => poner(c, e.target.value)} placeholder={ejemplo} list={lista} autoComplete="off" className={claseCampo} />
      {lista === 'guisados-conocidos' && vaAPlancha(valor(c)) && (
        <span className="block text-sm font-bold text-orange-700">🔥 Se hace en la plancha: sale del lado de Plancha</span>
      )}
    </label>
  )

  return (
    <Tarjeta className="mb-6 border-orange-300">
      <form onSubmit={guardar} className="space-y-3">
        <div>
          <h2 className="text-xl font-bold">🍲 Lo que cambia hoy</h2>
          <p className="text-base text-stone-600">
            Escribe solo los guisados, la sopa y el agua de hoy. El consomé, el arroz, el espagueti, los extras y la carta se quedan igual.
            Si un guisado se hace en la plancha y no sale el aviso 🔥, márcalo abajo con el botón 🔥 Plancha.
          </p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {campo('g1', 'Guisado 1', 'Pechuga en crema de poblano', 'guisados-conocidos')}
          {campo('g2', 'Guisado 2', 'Costilla en salsa verde', 'guisados-conocidos')}
          {campo('g3', 'Guisado 3 (si hay)', 'Tortitas de ejote', 'guisados-conocidos')}
          {campo('sopa', 'Sopa de hoy (además del consomé)', 'Sopa de fideo', 'sopas-conocidas')}
          {campo('agua', 'Agua de hoy', 'Agua de limón', 'aguas-conocidas')}
          <div className="flex items-end">
            <button type="submit" disabled={guardando} className={`w-full ${estiloBoton.principal}`}>{guardando ? 'Guardando…' : 'Guardar el menú de hoy'}</button>
          </div>
        </div>
        <datalist id="guisados-conocidos">{conocidos('GUISADO').map(n => <option key={n} value={n} />)}</datalist>
        <datalist id="sopas-conocidas">{conocidos('SOPA').map(n => <option key={n} value={n} />)}</datalist>
        <datalist id="aguas-conocidas">{conocidos('BEBIDA_DIA').map(n => <option key={n} value={n} />)}</datalist>
      </form>
    </Tarjeta>
  )
}
