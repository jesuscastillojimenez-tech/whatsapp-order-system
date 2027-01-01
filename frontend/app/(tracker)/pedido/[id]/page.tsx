'use client'

import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'
import { supabase } from '../../../../lib/supabase'

interface Seguimiento {
  folio: number | null
  estado: string
  total: number
  estado_pago: string
  hora_entrega_programada: string | null
  sede: string
  negocio: string
  paquetes: { cantidad: number; nombre: string; detalle: string[] }[]
  items: { cantidad: number; nombre: string }[]
}

const PASOS = [
  { estado: 'RECIBIDO', titulo: 'Recibido' },
  { estado: 'PREPARANDO', titulo: 'En cocina' },
  { estado: 'LISTO', titulo: 'Listo' },
  { estado: 'ENTREGADO', titulo: 'Entregado' },
]

function indicePaso(estado: string): number {
  if (estado === 'EN_CAMINO') return 2
  const i = PASOS.findIndex(p => p.estado === estado)
  return i === -1 ? 0 : i
}

export default function TrackerCliente() {
  const params = useParams()
  const pedidoId = params.id as string
  const [pedido, setPedido] = useState<Seguimiento | null>(null)
  const [noExiste, setNoExiste] = useState(false)

  const consultar = useCallback(
    () => supabase.rpc('obtener_seguimiento', { p_pedido_id: pedidoId }),
    [pedidoId]
  )

  useEffect(() => {
    let activo = true
    const cargarPedido = () => {
      consultar().then(({ data, error }) => {
        if (!activo) return
        if (error || !data) setNoExiste(true)
        else setPedido(data as Seguimiento)
      })
    }
    cargarPedido()
    // El cliente no tiene sesión: consultamos cada 15 s en lugar de escuchar en tiempo real
    const intervalo = setInterval(cargarPedido, 15000)
    return () => { activo = false; clearInterval(intervalo) }
  }, [consultar])

  if (noExiste && !pedido) {
    return <div className="min-h-screen flex items-center justify-center bg-neutral-50 text-neutral-500 p-6 text-center">No encontramos este pedido. Revisa el link que te mandamos por WhatsApp.</div>
  }
  if (!pedido) {
    return <div className="min-h-screen flex items-center justify-center bg-neutral-50 text-neutral-500">Buscando tu pedido...</div>
  }

  const cancelado = pedido.estado === 'CANCELADO'
  const paso = indicePaso(pedido.estado)
  const hora = pedido.hora_entrega_programada
    ? new Date(pedido.hora_entrega_programada).toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit' })
    : null

  return (
    <div className="min-h-screen bg-neutral-100 text-neutral-900 p-4 flex flex-col items-center">
      <div className="w-full max-w-md bg-white p-6 rounded-2xl shadow-lg border border-neutral-200 mt-6">
        <h1 className="text-2xl font-black text-center text-indigo-600 mb-1">{pedido.negocio}</h1>
        <p className="text-center text-neutral-400 font-medium mb-8 text-sm">Pedido #{pedido.folio}</p>

        {cancelado ? (
          <div className="bg-rose-50 text-rose-700 p-4 rounded-xl text-center font-bold text-sm mb-6">Este pedido fue cancelado.</div>
        ) : (
          <div className="flex justify-between mb-8">
            {PASOS.map((p, i) => (
              <div key={p.estado} className="flex flex-col items-center flex-1">
                <div className={`w-8 h-8 rounded-full flex items-center justify-center font-bold mb-2 shadow text-sm transition-colors duration-500 ${
                  i <= paso ? (i === PASOS.length - 1 ? 'bg-green-500 text-white' : 'bg-indigo-500 text-white') : 'bg-neutral-200 text-neutral-500'
                }`}>{i + 1}</div>
                <span className={`text-xs font-bold ${i <= paso ? 'text-indigo-600' : 'text-neutral-400'}`}>{p.titulo}</span>
              </div>
            ))}
          </div>
        )}

        <div className="bg-neutral-50 p-4 rounded-xl mb-6 border border-neutral-100 space-y-2 text-sm">
          <h3 className="font-bold text-neutral-700 border-b border-neutral-200 pb-2">Resumen de tu orden</h3>
          {pedido.paquetes.map((pq, i) => (
            <div key={`p${i}`}>
              <span className="font-semibold text-indigo-500">{pq.cantidad}x</span> {pq.nombre}
              <p className="text-xs text-neutral-500 ml-6">{pq.detalle.join(' · ')}</p>
            </div>
          ))}
          {pedido.items.map((it, i) => (
            <div key={`i${i}`}><span className="font-semibold text-indigo-500">{it.cantidad}x</span> {it.nombre}</div>
          ))}
          <div className="pt-2 border-t border-neutral-200 text-neutral-600">
            <p>📍 {pedido.sede} · {hora ? `🕑 ${hora}` : 'Lo antes posible'}</p>
            <p className="font-bold text-neutral-800">Total: ${Number(pedido.total).toFixed(2)} {pedido.estado_pago === 'PAGADO' && '· Pagado ✔'}</p>
          </div>
        </div>

        {pedido.estado === 'ENTREGADO' && (
          <div className="bg-green-100 text-green-700 p-4 rounded-xl text-center font-bold text-sm">¡Tu pedido fue entregado! ¡Buen provecho!</div>
        )}
      </div>
    </div>
  )
}
