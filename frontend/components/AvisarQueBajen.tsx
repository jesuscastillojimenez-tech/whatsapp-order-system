'use client'
/**
 * Empaque → "📣 Avisar que bajen" (pedido de Jesús, 27/11): con los lugares marcados, un toque manda el mensaje fijo y
 * corto "¡Hola! Ya puedes bajar por tu pedido 🛵" a cada cliente que pidió HOY en esos lugares (uno por chat). El
 * sistema no manda nada más ni por su cuenta: solo esto y solo cuando se toca. Antes de mandar pide un "Sí".
 * A quien ya se le avisó hoy no se le repite; si a todos ya se les avisó, el botón ofrece avisar otra vez.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { llamarApi } from '../lib/api'
import { PedidoBloque, quienPide } from '../lib/bloques'

export const TEXTO_AVISO = '¡Hola! Ya puedes bajar por tu pedido 🛵'

/** {pedido_id: "13:05"}: a quién ya se le avisó hoy. Se vuelve a preguntar cada 15 s y al mandar. */
export function useAvisados() {
  const [avisados, setAvisados] = useState<Record<string, string>>({})
  const consultar = useCallback(async () => {
    try { setAvisados(await llamarApi<Record<string, string>>('/api/v1/admin/whatsapp/avisados-hoy')) } catch { /* sin internet: en la siguiente vuelta */ }
  }, [])
  useEffect(() => {
    const primera = setTimeout(consultar, 0)
    const vuelta = setInterval(consultar, 15000)
    return () => { clearTimeout(primera); clearInterval(vuelta) }
  }, [consultar])
  return { avisados, consultar }
}

type Lugar = { nombre: string; pedidos: PedidoBloque[] }

/** Un renglón por chat (de quién es el chat) con sus pedidos de esos lugares. */
function porChat(lugares: Lugar[], cuenta: (p: PedidoBloque) => boolean) {
  const chats = new Map<string, { quien: string; lugar: string; ids: string[] }>()
  for (const l of lugares) for (const p of l.pedidos) {
    if (!p.cliente_telefono || !cuenta(p)) continue
    const c = chats.get(p.cliente_telefono) ?? { quien: quienPide(p), lugar: l.nombre, ids: [] }
    c.ids.push(p.id)
    chats.set(p.cliente_telefono, c)
  }
  return [...chats.values()]
}

export function AvisarQueBajen({ lugares, avisados, alMandar, avisar }: {
  lugares: Lugar[]
  avisados: Record<string, string>
  alMandar: () => void
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
}) {
  const [preguntando, setPreguntando] = useState(false)
  const [mandando, setMandando] = useState(false)

  // Los que faltan por avisar; si ya se les avisó a todos, se ofrece avisar otra vez a todos
  const { chats, otraVez } = useMemo(() => {
    const faltan = porChat(lugares, p => !avisados[p.id])
    return faltan.length ? { chats: faltan, otraVez: false } : { chats: porChat(lugares, () => true), otraVez: true }
  }, [lugares, avisados])

  if (lugares.length === 0 || chats.length === 0) return null
  const nombres = lugares.map(l => l.nombre).join(', ')
  const clientes = `${chats.length} ${chats.length === 1 ? 'cliente' : 'clientes'}`

  async function mandar() {
    if (mandando) return
    setMandando(true)
    try {
      const r = await llamarApi<{ chats: number; segundos: number }>('/api/v1/admin/whatsapp/avisar-que-bajen', {
        metodo: 'POST', cuerpo: { pedido_ids: chats.flatMap(c => c.ids), repetir: otraVez },
      })
      avisar(r.chats === 0 ? 'No había a quién avisarle' : `📣 Avisando a ${r.chats} ${r.chats === 1 ? 'cliente' : 'clientes'} de ${nombres}${r.segundos > 5 ? ' (van de uno en uno)' : ''}`)
      setPreguntando(false)
      // Las marcas "📣 Avisado" aparecen conforme se mandan
      for (const s of [3, 15, 40, 90]) setTimeout(alMandar, s * 1000)
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo mandar el aviso', 'error')
    } finally {
      setMandando(false)
    }
  }

  if (!preguntando) {
    return (
      <button type="button" onClick={() => setPreguntando(true)}
        title={`Mandar "${TEXTO_AVISO}" a los clientes de hoy de ${nombres}`}
        className="px-3 py-1.5 rounded-xl border-2 border-sky-600 bg-sky-50 text-base font-bold text-sky-900 hover:bg-sky-100">
        📣 {otraVez ? 'Avisar otra vez que bajen' : 'Avisar que bajen'} ({chats.length})
      </button>
    )
  }

  return (
    <div role="alertdialog" aria-label="Avisar que bajen por su pedido" className="w-full p-3 rounded-2xl bg-sky-50 border-2 border-sky-500 space-y-2">
      <p className="text-base font-bold text-sky-950">
        ¿Mandar «{TEXTO_AVISO}» a {clientes} de {nombres}?
      </p>
      <details className="text-base text-sky-900">
        <summary className="cursor-pointer font-semibold">Ver a quién</summary>
        <ul className="mt-1 columns-2 sm:columns-3">
          {chats.map(c => <li key={c.ids[0]}>{c.quien}{lugares.length > 1 && <span className="text-sm text-sky-700"> · {c.lugar}</span>}</li>)}
        </ul>
      </details>
      <p className="flex flex-wrap gap-2">
        <button type="button" onClick={mandar} disabled={mandando}
          className="px-4 py-2 rounded-xl bg-sky-700 text-base font-bold text-white hover:bg-sky-800 disabled:opacity-50">
          {mandando ? 'Mandando…' : '📣 Sí, avisar'}
        </button>
        <button type="button" onClick={() => setPreguntando(false)}
          className="px-4 py-2 rounded-xl border border-sky-300 bg-white text-base font-bold text-sky-900 hover:bg-sky-100">
          No
        </button>
      </p>
    </div>
  )
}
