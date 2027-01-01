'use client'

/**
 * Órdenes de voz: el botón 🎤 del encabezado. Se toca, se dice qué se quiere ver ("ACME y papelería", "agrega
 * Biblioteca", "qué falta", "qué pidió Sara") y la orden se cumple EN LA PANTALLA, sin abrir ninguna ventana:
 * - Un lugar o varios → quedan marcados en Empaque (o en Comandas, si ahí se está o se dijo "en comandas").
 * - Una persona → se busca en Hoy. · "Abre comandas" → cambia de pantalla.
 * Solo sale una franja delgada bajo el encabezado que dice qué se escuchó y qué se hizo, y se quita sola.
 *
 * - La voz la convierte en texto el propio navegador (Chrome o Edge): no cuesta. Necesita internet y que el panel esté
 *   abierto en la misma laptop del sistema (el navegador solo presta el micrófono en direcciones seguras).
 * - La orden se entiende con reglas (`lib/voz.ts`), sin inteligencia artificial: tampoco cuesta.
 * - Solo cambia lo que se VE (qué está marcado): ninguna orden de voz marca como pedido o empacado, ni cancela nada.
 * - Si el dictado falla o no se entendió, en la misma franja se puede escribir la orden.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { usePathname, useRouter } from 'next/navigation'
import { supabase } from '../lib/supabase'
import { hoyLocal, useSesion } from '../lib/sesion'
import { PedidoBloque, selectPedido } from '../lib/bloques'
import { cargarSedes } from '../lib/sedes'
import { leerMarcados, pedirBusquedaEnHoy, ponerMarcados } from '../lib/marcados'
import { EJEMPLOS_DE_VOZ, OrdenDeVoz, ordenDeVoz } from '../lib/voz'

/** Dónde se dibuja la franja: una capa del marco, fuera del encabezado. */
export const CAPA_DE_VOZ = 'capa-de-voz'

// Lo mínimo del dictado del navegador (no viene en los tipos de TypeScript)
interface Dictado {
  lang: string
  interimResults: boolean
  continuous: boolean
  maxAlternatives: number
  start(): void
  abort(): void
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
}
type CreaDictado = new () => Dictado

function creaDictado(): CreaDictado | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as { SpeechRecognition?: CreaDictado; webkitSpeechRecognition?: CreaDictado }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

const ERRORES: Record<string, string> = {
  'not-allowed': 'El navegador no tiene permiso para usar el micrófono. Toca el candado junto a la dirección de la página y permite el micrófono.',
  'service-not-allowed': 'Este navegador no deja dictar aquí. Usa Chrome o Edge en la laptop del sistema, o escribe la orden.',
  'audio-capture': 'No encontré ningún micrófono en este aparato. Escribe la orden.',
  network: 'El dictado necesita internet y ahorita no hay. Escribe la orden.',
  'no-speech': 'No escuché nada. Toca 🎤 y habla fuerte y cerca del micrófono.',
}

type Fase = 'reposo' | 'oyendo' | 'buscando'
/** Lo que dice la franja: `ok` = se hizo (se quita sola); `aviso` = no se pudo o no se entendió (se queda, con dónde escribir). */
interface Nota { tono: 'ok' | 'aviso'; texto: string; detalle?: string[] }

const SEGUNDOS_A_LA_VISTA = 6
// Una respuesta con renglones ("cuántos faltan para Notaría y de quién") se queda más tiempo, para alcanzar a leerla
const SEGUNDOS_CON_DETALLE = 25

export function BotonDeVoz() {
  const { perfil } = useSesion()
  const router = useRouter()
  const ruta = usePathname()
  const [fase, setFase] = useState<Fase>('reposo')
  const [oido, setOido] = useState('')
  const [nota, setNota] = useState<Nota | null>(null)
  const [escrito, setEscrito] = useState('')
  const dictado = useRef<Dictado | null>(null)

  const callar = useCallback(() => {
    const d = dictado.current
    dictado.current = null
    if (d) { d.onresult = null; d.onerror = null; d.onend = null; try { d.abort() } catch { /* ya estaba apagado */ } }
  }, [])

  const avisar = useCallback((texto: string) => { setNota({ tono: 'aviso', texto }); setFase('reposo') }, [])

  /** Hace en la pantalla lo que pidió la orden. */
  const cumplir = useCallback((orden: OrdenDeVoz) => {
    if (orden.tipo === 'no') return avisar('No entendí qué quieres ver. Dilo con el nombre del lugar o de la persona.')
    if (orden.tipo === 'aviso') return avisar(orden.texto)
    if (orden.tipo === 'ir') {
      router.push(orden.ruta)
    } else if (orden.tipo === 'buscar') {
      pedirBusquedaEnHoy(orden.texto)
      if (ruta !== '/dashboard') router.push('/dashboard')
    } else {
      const hoy = hoyLocal(perfil.zona_horaria)
      const ahora = leerMarcados(orden.pantalla, hoy)
      const nuevo = orden.modo === 'solo' ? { claves: orden.claves, todos: orden.todos }
        : orden.modo === 'agregar' ? { claves: [...ahora.claves, ...orden.claves], todos: ahora.todos }
          // Quitar: si estaba en "todos", se deja marcado todo lo demás
          : { claves: (ahora.todos ? orden.universo ?? [] : ahora.claves).filter(c => !orden.claves.includes(c)), todos: false }
      ponerMarcados(orden.pantalla, hoy, nuevo)
      if (ruta !== `/${orden.pantalla}`) router.push(`/${orden.pantalla}`)
    }
    setNota({ tono: 'ok', texto: orden.entendido, detalle: orden.tipo === 'marcar' && orden.detalle?.length ? orden.detalle : undefined })
    setEscrito('')
    setFase('reposo')
  }, [avisar, perfil.zona_horaria, router, ruta])

  /** Lee los pedidos de hoy y cumple la orden. `opciones`: lo que el dictado cree que se dijo, lo más probable primero. */
  const atender = useCallback(async (opciones: string[]) => {
    const dichas = opciones.map(o => o.trim()).filter(Boolean)
    if (!dichas.length) return
    setOido(dichas[0])
    setNota(null)
    setFase('buscando')
    const [{ data, error }, lugares] = await Promise.all([
      supabase.from('pedidos').select(selectPedido(false)).eq('fecha_operacion', hoyLocal(perfil.zona_horaria)).neq('estado', 'CANCELADO').order('folio'),
      cargarSedes(),
    ])
    if (error || !data) return avisar('No pude leer los pedidos. Revisa el internet y vuelve a intentar.')
    const pedidos = data as unknown as PedidoBloque[]
    const donde = ruta === '/empaque' ? 'empaque' : ruta === '/comandas' ? 'comandas' : null
    // Se prueba cada opción del dictado: gana la primera que sí se entiende
    let elegida: OrdenDeVoz = { tipo: 'no' }
    for (const dicha of dichas) {
      elegida = ordenDeVoz(dicha, pedidos, lugares.sedes, perfil.zona_horaria, donde)
      if (elegida.tipo !== 'no') { setOido(dicha); break }
    }
    cumplir(elegida)
  }, [avisar, cumplir, perfil.zona_horaria, ruta])

  const escuchar = useCallback(() => {
    callar()
    setOido(''); setNota(null); setEscrito('')
    const Crea = creaDictado()
    if (!Crea) return avisar(ERRORES['service-not-allowed'])
    const d = new Crea()
    d.lang = 'es-MX'
    d.interimResults = true
    d.continuous = false
    d.maxAlternatives = 4
    let finales: string[] | null = null
    let fallo = ''
    d.onresult = e => {
      const ultimo = e.results[e.results.length - 1]
      setOido(Array.from(e.results).map(r => r[0].transcript).join(' ').trim())
      if (ultimo.isFinal) finales = Array.from(ultimo).map(a => a.transcript)
    }
    d.onerror = e => { fallo = e.error }
    d.onend = () => {
      dictado.current = null
      if (finales) atender(finales)
      else avisar(ERRORES[fallo] ?? ERRORES['no-speech'])
    }
    dictado.current = d
    setFase('oyendo')
    try { d.start() } catch { avisar(ERRORES['service-not-allowed']) }
  }, [callar, atender, avisar])

  const cancelar = useCallback(() => { callar(); setFase('reposo'); setNota(null); setOido('') }, [callar])

  // Lo que sí se hizo se quita solo a los pocos segundos; un aviso se queda hasta cerrarlo o dar otra orden
  useEffect(() => {
    if (nota?.tono !== 'ok') return
    const reloj = setTimeout(() => setNota(null), (nota.detalle ? SEGUNDOS_CON_DETALLE : SEGUNDOS_A_LA_VISTA) * 1000)
    return () => clearTimeout(reloj)
  }, [nota])
  // Escape apaga el micrófono y quita la franja; al salir de la pantalla se apaga el micrófono
  useEffect(() => {
    if (fase === 'reposo' && !nota) return
    const tecla = (e: KeyboardEvent) => { if (e.key === 'Escape') cancelar() }
    window.addEventListener('keydown', tecla)
    return () => window.removeEventListener('keydown', tecla)
  }, [fase, nota, cancelar])
  useEffect(() => callar, [callar])

  const aLaVista = fase !== 'reposo' || !!nota
  const capa = aLaVista && typeof document !== 'undefined' ? document.getElementById(CAPA_DE_VOZ) : null

  // Una franja delgada bajo el encabezado: no tapa la pantalla ni hay que cerrarla
  const franja = (
    <div className="fixed inset-x-0 top-20 sm:top-32 z-40 flex justify-center px-3 pointer-events-none">
      <div role="status" aria-live="polite"
        className={`pointer-events-auto max-w-3xl rounded-2xl border-2 shadow-lg px-4 py-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 ${
          nota?.tono === 'aviso' ? 'bg-amber-50 border-amber-300 text-amber-900' : nota ? 'bg-green-50 border-green-300 text-green-900' : 'bg-white border-orange-300 text-stone-900'}`}>
        {fase === 'oyendo' && <p className="text-lg font-bold">🎤 Te escucho…{oido && <span className="font-normal"> “{oido}”</span>}</p>}
        {fase === 'buscando' && <p className="text-lg font-bold">⏳ “{oido}”</p>}
        {fase === 'reposo' && nota && (
          <p className="text-lg font-bold min-w-0">
            {nota.tono === 'ok' ? '✅' : '⚠️'} {nota.texto}
            {oido && <span className="block text-sm font-normal">Escuché: “{oido}”</span>}
          </p>
        )}
        {fase === 'reposo' && nota?.tono === 'aviso' && (
          <form className="flex-1 min-w-[14rem] flex gap-2" onSubmit={e => { e.preventDefault(); atender([escrito]) }}>
            <input value={escrito} onChange={e => setEscrito(e.target.value)} placeholder={`Escríbela: ${EJEMPLOS_DE_VOZ[0]}`} aria-label="Escribir la orden"
              className="flex-1 min-w-0 px-3 py-1.5 rounded-xl bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500" />
            <button type="submit" disabled={!escrito.trim()} className="px-3 py-1.5 rounded-xl border border-stone-300 bg-white text-base font-bold text-stone-900 hover:bg-stone-50 disabled:opacity-50">Ver</button>
          </form>
        )}
        <button type="button" onClick={cancelar} aria-label="Quitar este aviso" className="shrink-0 px-2 py-1 rounded-lg text-base font-bold hover:bg-black/5">✕</button>
        {fase === 'reposo' && nota?.tono === 'aviso' && (
          <p className="basis-full text-sm">Puedes decir: {EJEMPLOS_DE_VOZ.map(ej => `“${ej}”`).join(' · ')}</p>
        )}
        {/* La respuesta renglón por renglón: qué falta pedir a cocina, de qué lugar y de quién */}
        {fase === 'reposo' && nota?.detalle && (
          <ul className="basis-full text-base leading-snug">
            {nota.detalle.map((renglon, n) => <li key={n}>{renglon}</li>)}
          </ul>
        )}
      </div>
    </div>
  )

  return (
    <>
      <button type="button" onClick={fase === 'oyendo' ? cancelar : escuchar} aria-pressed={fase === 'oyendo'}
        title={fase === 'oyendo' ? 'Te escucho: toca para cancelar' : 'Dile al sistema qué quieres ver: se marca en la pantalla'}
        className={`px-4 py-2 rounded-xl text-base font-bold text-white ${fase === 'oyendo' ? 'alerta-viva bg-red-600' : 'bg-orange-600 hover:bg-orange-700'}`}>
        🎤 <span className="hidden sm:inline">{fase === 'oyendo' ? 'Te escucho…' : 'Hablar'}</span>
      </button>
      {capa ? createPortal(franja, capa) : null}
    </>
  )
}
