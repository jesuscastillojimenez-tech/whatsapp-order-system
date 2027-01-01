'use client'

/**
 * El aviso de PEDIDO NUEVO, en cualquier pantalla del panel (va dentro del marco común): cada pocos segundos pregunta
 * por los pedidos de hoy y, cuando entra uno que este aparato no conocía, suena el timbre tres veces y sale un cuadro
 * verde que parpadea con quién pidió, a dónde va y qué pidió. Se quita solo a los 5 segundos (26/11) o al tocar
 * "👀 Enterado".
 *
 * - La primera vez del día en un aparato no avisa de lo que ya había: toma eso como punto de partida.
 * - Lo que el aparato ya conoce y lo que falta por ver se recuerda por día (localStorage): cambiar de pantalla o
 *   recargar no repite avisos ni los pierde.
 * - Si el sistema rehízo el pedido de un cliente porque cambió su comida (el anterior se canceló), dice "Cambió su
 *   pedido" en vez de "Pedido nuevo".
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { supabase } from '../lib/supabase'
import { hoyLocal, useSesion } from '../lib/sesion'
import { PedidoBloque, horaDe, partesDelPedido, quienPide, selectPedido } from '../lib/bloques'
import { SEGUNDOS_ENTRE_VUELTAS } from '../lib/pedidosDelDia'
import { horaBonita, horaHHMM, lugarCorto, LUGAR_POR_CONFIRMAR } from '../lib/sedes'
import { guardarSonido, prepararSonido, sonidoEncendido, timbrar } from '../lib/sonido'

type PedidoConLugar = PedidoBloque & { sedes_entrega?: { nombre: string; hora_entrega: string | null } | null }

interface Memoria {
  dia: string
  conocidos: Record<string, string> // id del pedido → teléfono (o código) de quien lo pidió
  sinVer: string[] // Los nuevos que nadie ha visto en este aparato
  cambiados: string[] // De esos, los que son el pedido rehecho de un cliente que ya tenía uno
}

const CLAVE = 'cocina:pedidos-conocidos'
/** Cuánto se queda a la vista el aviso antes de quitarse solo */
const SEGUNDOS_A_LA_VISTA = 5

function leerMemoria(dia: string): Memoria | null {
  try {
    const m = JSON.parse(localStorage.getItem(CLAVE) || 'null') as Memoria | null
    return m && m.dia === dia && m.conocidos && Array.isArray(m.sinVer) ? { ...m, cambiados: m.cambiados ?? [] } : null
  } catch {
    return null
  }
}

function guardarMemoria(m: Memoria) {
  try { localStorage.setItem(CLAVE, JSON.stringify(m)) } catch { /* no se recuerda: avisará de nuevo al recargar */ }
}

/**
 * Qué cambia al llegar la lista de pedidos de hoy. `memoria` null = primera vez del día en este aparato: todo lo que
 * hay se da por conocido y no se avisa. Función pura (se puede probar sin navegador).
 */
export function revisarNuevos(memoria: Memoria | null, dia: string, pedidos: { id: string; cliente_telefono: string | null }[]): { memoria: Memoria; nuevos: string[] } {
  const vivos = new Set(pedidos.map(p => p.id))
  if (!memoria) {
    return { memoria: { dia, conocidos: Object.fromEntries(pedidos.map(p => [p.id, p.cliente_telefono ?? ''])), sinVer: [], cambiados: [] }, nuevos: [] }
  }
  const nuevos = pedidos.filter(p => !(p.id in memoria.conocidos))
  // Un cliente que ya tenía pedido y ese pedido ya no está (se canceló al rehacerlo): cambió su pedido
  const yaNoEstan = new Set(Object.entries(memoria.conocidos).filter(([id]) => !vivos.has(id)).map(([, tel]) => tel).filter(Boolean))
  const cambiados = nuevos.filter(p => p.cliente_telefono && yaNoEstan.has(p.cliente_telefono)).map(p => p.id)
  return {
    memoria: {
      dia,
      conocidos: { ...memoria.conocidos, ...Object.fromEntries(nuevos.map(p => [p.id, p.cliente_telefono ?? ''])) },
      // Lo que se canceló mientras nadie lo veía ya no hace falta avisarlo
      sinVer: [...memoria.sinVer, ...nuevos.map(p => p.id)].filter(id => vivos.has(id)),
      cambiados: [...memoria.cambiados, ...cambiados].filter(id => vivos.has(id)),
    },
    nuevos: nuevos.map(p => p.id),
  }
}

export function NuevosPedidos() {
  const { perfil } = useSesion()
  const zona = perfil.zona_horaria
  const [pedidos, setPedidos] = useState<PedidoConLugar[]>([])
  const [memoria, setMemoria] = useState<Memoria | null>(null)
  const [sonido, setSonido] = useState(() => sonidoEncendido())
  const memoriaActual = useRef<Memoria | null>(null)

  // El primer toque en la pantalla deja listo el sonido para todo lo que llegue después
  useEffect(() => prepararSonido(), [])

  useEffect(() => {
    let activo = true
    const revisar = async () => {
      const dia = hoyLocal(zona)
      const { data, error } = await supabase.from('pedidos')
        .select(`${selectPedido(false)}, sedes_entrega ( nombre, hora_entrega )`)
        .eq('fecha_operacion', dia).neq('estado', 'CANCELADO').order('folio')
      if (!activo || error || !data) return // Sin internet un momento: se reintenta en la siguiente vuelta
      const lista = data as unknown as PedidoConLugar[]
      const antes = memoriaActual.current?.dia === dia ? memoriaActual.current : leerMemoria(dia)
      const { memoria: nueva, nuevos } = revisarNuevos(antes, dia, lista)
      memoriaActual.current = nueva
      guardarMemoria(nueva)
      setPedidos(lista)
      setMemoria(nueva)
      if (nuevos.length) timbrar(3)
    }
    revisar()
    const cadaRato = setInterval(revisar, SEGUNDOS_ENTRE_VUELTAS * 1000)
    return () => { activo = false; clearInterval(cadaRato) }
  }, [zona])

  const porVer = useMemo(
    () => (memoria ? pedidos.filter(p => memoria.sinVer.includes(p.id)) : []),
    [pedidos, memoria])

  // Mientras hay alguno sin ver, el título de la pestaña del navegador también avisa
  const hay = porVer.length > 0
  useEffect(() => {
    if (!hay) return
    const original = document.title
    let encendido = false
    const parpadeo = setInterval(() => {
      encendido = !encendido
      document.title = encendido ? '🔔 PEDIDO NUEVO' : original
    }, 1000)
    return () => { clearInterval(parpadeo); document.title = original }
  }, [hay])

  function enterado() {
    if (!memoriaActual.current) return
    const nueva = { ...memoriaActual.current, sinVer: [], cambiados: [] }
    memoriaActual.current = nueva
    guardarMemoria(nueva)
    setMemoria(nueva)
  }

  // 26/11 (pedido de Jesús): el aviso se quita solo a los 5 segundos, como si se tocara "Enterado". Si entra otro
  // pedido mientras se ve, los 5 segundos vuelven a empezar.
  const queSeVe = porVer.map(p => p.id).join(',')
  useEffect(() => {
    if (!queSeVe) return
    const quitar = setTimeout(() => {
      if (!memoriaActual.current) return
      const nueva = { ...memoriaActual.current, sinVer: [], cambiados: [] }
      memoriaActual.current = nueva
      guardarMemoria(nueva)
      setMemoria(nueva)
    }, SEGUNDOS_A_LA_VISTA * 1000)
    return () => clearTimeout(quitar)
  }, [queSeVe])

  function cambiarSonido() {
    const nuevo = !sonido
    setSonido(nuevo)
    guardarSonido(nuevo)
    if (nuevo) timbrar(3, true) // Así se oye cómo suena
  }

  if (!hay || !memoria) return null

  return (
    // Una barra a lo ancho, pegada abajo: se ve en cualquier pantalla y casi no tapa lo que se está trabajando
    <aside role="alert" aria-label="Pedidos nuevos"
      className="aviso-nuevo fixed z-40 bottom-16 sm:bottom-0 inset-x-0 max-h-[45vh] overflow-y-auto px-4 py-2.5 text-white shadow-2xl flex flex-wrap items-center gap-x-4 gap-y-2">
      <p className="shrink-0 text-lg font-black tracking-wide">🔔 {porVer.length === 1 ? 'PEDIDO NUEVO' : `${porVer.length} PEDIDOS NUEVOS`}</p>
      <ul className="flex-1 min-w-[16rem] flex flex-wrap gap-2">
        {porVer.slice(-4).reverse().map(p => {
          const sede = p.sedes_entrega
          const sinLugar = !sede || sede.nombre === LUGAR_POR_CONFIRMAR
          const sale = horaDe(p.hora_entrega_programada, zona) ?? horaHHMM(sede?.hora_entrega ?? null)
          return (
            <li key={p.id} className="px-3 py-1.5 rounded-xl bg-white/15 leading-snug">
              <p className="text-lg font-bold leading-tight">
                {memoria.cambiados.includes(p.id) && <span className="mr-1 px-1.5 py-0.5 rounded-md bg-white text-sm font-black text-green-900">🔁 Cambió su pedido</span>}
                {quienPide(p)}
                <span className="font-semibold"> · 📍 {sinLugar ? 'falta saber a dónde va' : lugarCorto(sede.nombre)}{sale && !sinLugar ? ` · sale ${horaBonita(sale)}` : ''}</span>
              </p>
              {partesDelPedido(p).map(parte => (
                <p key={parte.clave} className="text-base">
                  {parte.desde && <strong>{parte.persona}: </strong>}
                  {parte.lineas.map(l => `${l.cantidad > 1 ? `${l.cantidad} × ` : ''}${l.texto}`).join(' · ')}
                </p>
              ))}
            </li>
          )
        })}
        {porVer.length > 4 && <li className="self-center text-base font-semibold">y {porVer.length - 4} más</li>}
      </ul>
      <div className="shrink-0 flex items-center gap-2">
        <button type="button" onClick={cambiarSonido} aria-pressed={sonido} title={sonido ? 'Apagar el timbre en este aparato' : 'Encender el timbre en este aparato'}
          className="px-3 py-2.5 rounded-xl bg-white/20 text-base font-bold hover:bg-white/30">
          {sonido ? '🔔 Con timbre' : '🔕 Sin timbre'}
        </button>
        <button type="button" onClick={enterado} className="px-6 py-2.5 rounded-xl bg-white text-lg font-black text-green-900 hover:bg-green-50">
          👀 Enterado
        </button>
      </div>
    </aside>
  )
}
