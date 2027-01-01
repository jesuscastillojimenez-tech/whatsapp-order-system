'use client'
/**
 * "🍽️ Pidió algo que NO está en el menú" (27/11, caso Andrés Molina: "chilaquiles verdes con chuleta" no estaba en el
 * menú de hoy ni en la carta y el pedido no se anotó). Esos pedidos nunca se ignoran: sale este aviso en TODAS las
 * pantallas y la dueña decide.
 *
 * Desde el 30/11 (pedido de Jesús) es un renglón CHICO con dos botones y nada más: la franja grande y la ventana para
 * poner nombre y precio estorbaban y atrasaban en la hora pico.
 * - ✅ Aceptar: un toque, sin preguntar nada. El platillo se anota como lo propone el backend (`sugerencia`): si ya
 *   existe, con su precio; si es nuevo, con el precio de la comida del día de mientras. El backend lo da de alta y
 *   vuelve a leer el chat: el pedido queda anotado completo. El nombre y el precio de lo nuevo se preguntan al cierre,
 *   ya sin prisa (`PreciosPendientes`).
 * - ✖ Rechazar: el aviso se quita. Al cliente no se le escribe nada: eso lo hace ella por WhatsApp.
 * - Un chat que no se pudo anotar por otra cosa (no dijo el guisado, nota de voz) solo trae 👀 Enterado.
 * Lo pide al backend cada 10 s (`GET /whatsapp/fuera-del-menu`).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { llamarApi } from '../lib/api'
import { useSesion } from '../lib/sesion'
import { lugarCorto } from '../lib/sedes'
import { sonidoEncendido, timbrar } from '../lib/sonido'

interface Aviso {
  clave: string
  telefono: string
  nombre: string | null
  lugar: string | null
  hora: string | null
  escribio: string | null
  platillos: string[]
  motivo: string | null
  folio: number | null
  // `pendiente`: platillo nuevo; se anota con un precio de mientras y al cierre se pregunta el bueno (PreciosPendientes)
  sugerencia: { nombre: string; como: 'dia' | 'carta'; precio: number | null; pendiente?: boolean }
}
interface Respuesta { avisos: Aviso[]; precio_comida: number | null }

const SEGUNDOS_ENTRE_VUELTAS = 10
const A_LA_VEZ = 3 // Cuántos avisos se ven; los demás aparecen al decidir estos

function horaLocal(iso: string | null, zona: string) {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d.toLocaleTimeString('es-MX', { hour: 'numeric', minute: '2-digit', timeZone: zona })
}

export function FueraDelMenu() {
  const { perfil } = useSesion()
  const zona = perfil.zona_horaria
  const [datos, setDatos] = useState<Respuesta>({ avisos: [], precio_comida: null })
  const [anotando, setAnotando] = useState<Set<string>>(new Set())  // Avisos aceptados que el backend está anotando
  const [nota, setNota] = useState<{ texto: string; error: boolean } | null>(null)
  const conocidos = useRef<Set<string> | null>(null)

  const consultar = useCallback(async () => {
    try { setDatos(await llamarApi<Respuesta>('/api/v1/admin/whatsapp/fuera-del-menu')) } catch { /* sin internet: en la siguiente vuelta */ }
  }, [])
  useEffect(() => {
    const primera = setTimeout(consultar, 0)
    const vuelta = setInterval(consultar, SEGUNDOS_ENTRE_VUELTAS * 1000)
    return () => { clearTimeout(primera); clearInterval(vuelta) }
  }, [consultar])

  // Suena cuando aparece uno que este aparato no había visto
  useEffect(() => {
    const claves = new Set(datos.avisos.map(a => a.clave))
    const hayNuevo = conocidos.current !== null && [...claves].some(k => !conocidos.current!.has(k))
    conocidos.current = claves
    if (hayNuevo && sonidoEncendido()) timbrar(3)
  }, [datos])

  // Mientras haya alguno, el título de la pestaña parpadea (se nota aunque estén en otra pestaña)
  const hay = datos.avisos.length > 0
  useEffect(() => {
    if (!hay) return
    const original = document.title
    let encendido = false
    const parpadeo = setInterval(() => {
      encendido = !encendido
      document.title = encendido ? '🍽️ NO ESTÁ EN EL MENÚ' : original
    }, 1000)
    return () => { clearInterval(parpadeo); document.title = original }
  }, [hay])

  const avisar = (texto: string, error = false) => {
    setNota({ texto, error })
    setTimeout(() => setNota(n => (n?.texto === texto ? null : n)), error ? 10000 : 6000)
  }
  const quien = (a: Aviso) => a.nombre || `+${a.telefono.replace(/^lid:/, '')}`

  /** Un toque: se anota como lo propone el backend, sin preguntar nada. */
  async function aceptar(a: Aviso) {
    if (anotando.has(a.clave)) return
    setAnotando(s => new Set(s).add(a.clave))
    try {
      const { nombre, como, precio, pendiente } = a.sugerencia
      const r = await llamarApi<{ accion: string; folio: number | null; motivo: string | null; hecho: string }>(
        '/api/v1/admin/whatsapp/fuera-del-menu/aceptar',
        { metodo: 'POST', cuerpo: { clave: a.clave, telefono: a.telefono, nombre, como, precio: como === 'carta' ? precio : null, pendiente: !!pendiente } })
      avisar(r.folio && r.accion !== 'no_se_cambia'
        ? `✅ ${quien(a)}: pedido anotado (#${r.folio}) con ${nombre}.`
        : `✅ ${nombre} ya está en el menú, pero el pedido de ${quien(a)} no se pudo anotar solo${r.motivo ? ` (${r.motivo})` : ''}: anótalo en Hoy.`,
        !(r.folio && r.accion !== 'no_se_cambia'))
      setDatos(d => ({ ...d, avisos: d.avisos.filter(x => x.clave !== a.clave) }))
      consultar()
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo aceptar', true)
    } finally {
      setAnotando(s => { const n = new Set(s); n.delete(a.clave); return n })
    }
  }

  /** Rechazar (o "Enterado", si no había platillo que aceptar): el aviso se quita. */
  async function quitar(a: Aviso, visto: boolean) {
    try {
      await llamarApi('/api/v1/admin/whatsapp/fuera-del-menu/rechazar', { metodo: 'POST', cuerpo: { clave: a.clave, visto } })
      setDatos(d => ({ ...d, avisos: d.avisos.filter(x => x.clave !== a.clave) }))
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo quitar el aviso', true)
    }
  }

  if (!hay && !nota) return null

  const boton = 'px-3 py-1 rounded-lg text-sm font-bold disabled:opacity-60'
  return (
    <div className="sticky top-[4.5rem] sm:top-[7.75rem] z-[25] mb-2 space-y-1">
      {nota && (
        <p role="status" className={`px-3 py-1 rounded-lg text-sm font-semibold shadow ${nota.error ? 'bg-red-100 text-red-900 border border-red-300' : 'bg-green-100 text-green-900 border border-green-300'}`}>
          {nota.texto}
        </p>
      )}
      {datos.avisos.slice(0, A_LA_VEZ).map(a => {
        const ocupado = anotando.has(a.clave)
        return (
          <div key={a.clave} role="alert"
            className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border-2 border-red-500 bg-red-50 px-3 py-1.5 shadow">
            <p className="min-w-0 flex-1 basis-64 text-sm leading-snug text-stone-900" title={a.escribio ? `Escribió: «${a.escribio}»` : undefined}>
              🍽️ <strong>{quien(a)}</strong>
              {a.lugar && <> · 📍 {lugarCorto(a.lugar)}</>}
              {horaLocal(a.hora, zona) && <span className="text-stone-600"> · {horaLocal(a.hora, zona)}</span>}
              {a.platillos.length
                ? <> pidió <strong className="text-red-700">{a.platillos.join(', ')}</strong> <span className="text-stone-600">(no está en el menú)</span></>
                : <> · no se pudo anotar: <span className="text-red-700">{a.motivo}</span></>}
            </p>
            <span className="flex shrink-0 items-center gap-1.5">
              {a.platillos.length ? <>
                <button type="button" onClick={() => aceptar(a)} disabled={ocupado}
                  title={a.sugerencia.pendiente ? 'Se anota ya. El precio se pregunta al cierre.' : 'Se anota ya, con el precio que tiene en el menú.'}
                  className={`${boton} bg-green-600 text-white hover:bg-green-700`}>
                  {ocupado ? 'Anotando…' : '✅ Aceptar'}
                </button>
                <button type="button" onClick={() => quitar(a, false)} disabled={ocupado}
                  className={`${boton} border border-red-400 bg-white text-red-700 hover:bg-red-100`}>✖ Rechazar</button>
              </> : (
                <button type="button" onClick={() => quitar(a, true)}
                  className={`${boton} border border-stone-400 bg-white text-stone-800 hover:bg-stone-100`}>👀 Enterado</button>
              )}
            </span>
          </div>
        )
      })}
      {datos.avisos.length > A_LA_VEZ && (
        <p className="px-3 text-xs font-semibold text-red-800">y {datos.avisos.length - A_LA_VEZ} más (aparecen al decidir estos)</p>
      )}
    </div>
  )
}
