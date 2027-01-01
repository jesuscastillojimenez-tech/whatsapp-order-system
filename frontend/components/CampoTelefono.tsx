'use client'

/**
 * El número de un cliente, para escribirlo o corregirlo a mano: cuando WhatsApp lo mandó sin número pero ya se sabe
 * quién es, o cuando quedó con un número equivocado. Bastan los 10 dígitos. Todo lo del cliente (su plática, su ficha
 * y sus pedidos) pasa a ese número. Si el número ya es de otro cliente, pregunta antes de juntarlos.
 */
import { useState } from 'react'
import { llamarApi } from '../lib/api'

interface Respuesta { confirmar?: boolean; telefono: string; nombre?: string | null; total_pedidos?: number; pedidos_unidos?: number }

export function CampoTelefono({ actual, avisar, alGuardar }: {
  actual: string // Como está hoy: "lid:…" (sin número) o su número
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  alGuardar: () => void
}) {
  const sinNumero = actual.startsWith('lid:')
  const [escrito, setEscrito] = useState(sinNumero ? '' : actual)
  const [guardando, setGuardando] = useState(false)
  const [otro, setOtro] = useState<Respuesta | null>(null) // Ese número ya es de otro cliente: falta confirmar

  const digitos = escrito.replace(/\D/g, '')
  const cambio = digitos.length >= 10 && digitos !== actual.replace(/\D/g, '')

  async function guardar(juntar: boolean) {
    setGuardando(true)
    try {
      const r = await llamarApi<Respuesta>('/api/v1/admin/whatsapp/telefono', { metodo: 'POST', cuerpo: { actual, nuevo: escrito, juntar } })
      if (r.confirmar) { setOtro(r); return }
      setOtro(null)
      avisar(`Número guardado: +${r.telefono}`)
      alGuardar()
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo guardar el número', 'error')
    } finally {
      setGuardando(false)
    }
  }

  return (
    <div className="space-y-2">
      <span className="flex gap-2">
        <input value={escrito} onChange={e => { setEscrito(e.target.value); setOtro(null) }} type="tel" inputMode="tel" aria-label="Teléfono del cliente"
          placeholder={sinNumero ? 'Sin número: escribe sus 10 dígitos' : 'Teléfono'}
          onKeyDown={e => { if (e.key === 'Enter' && cambio && !guardando) guardar(false) }}
          className="w-full min-w-0 px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500" />
        <button type="button" onClick={() => guardar(false)} disabled={!cambio || guardando}
          className="px-4 py-2 rounded-lg text-base font-semibold border border-stone-300 bg-white hover:bg-stone-50 disabled:opacity-40">
          {guardando ? 'Guardando…' : 'Guardar'}
        </button>
      </span>
      {otro && (
        <div className="p-3 rounded-lg bg-amber-50 border border-amber-300 text-base text-amber-900">
          <p>
            Ese número ya es de <strong>{otro.nombre || 'otro cliente'}</strong>
            {otro.total_pedidos ? ` (${otro.total_pedidos} ${otro.total_pedidos === 1 ? 'pedido' : 'pedidos'})` : ''}. ¿Es la misma persona?
            Si dices que sí, se juntan sus pedidos y su ficha.
          </p>
          <span className="mt-2 flex flex-wrap gap-2">
            <button type="button" onClick={() => guardar(true)} disabled={guardando} className="px-4 py-2 rounded-lg text-base font-bold text-white bg-orange-600 hover:bg-orange-700 disabled:opacity-50">
              Sí, es la misma
            </button>
            <button type="button" onClick={() => setOtro(null)} disabled={guardando} className="px-4 py-2 rounded-lg text-base font-semibold border border-stone-300 bg-white hover:bg-stone-50">
              No
            </button>
          </span>
        </div>
      )}
    </div>
  )
}
