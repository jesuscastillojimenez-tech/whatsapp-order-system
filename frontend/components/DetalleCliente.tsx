'use client'

/**
 * Lo que se abre bajo cada cliente en la pantalla Clientes:
 * - 📝 Indicaciones fijas: lo que la dueña sabe de ese cliente y quiere que el sistema tome en cuenta SIEMPRE que pida
 *   ("Siempre pide pechuga asada sola, sin sopa, arroz ni agua"). El bot las lee en cada pedido suyo.
 * - 📜 Historial: los pedidos que ha hecho y cuándo, en clave, como en la hoja del día.
 */
import { useEffect, useState } from 'react'
import { Cliente, PedidoDelHistorial, guardarIndicaciones, historialDelCliente } from '../lib/clientes'
import { claveDelPedido } from '../lib/bloques'
import { Sede, esPorConfirmar } from '../lib/sedes'
import { estiloBoton } from './ui'

const fechaBonita = (iso: string) => {
  const texto = new Date(`${iso}T12:00:00`).toLocaleDateString('es-MX', { weekday: 'long', day: 'numeric', month: 'long' })
  return texto.charAt(0).toUpperCase() + texto.slice(1)
}

export function DetalleCliente({ cliente, sedes, avisar, alGuardar }: {
  cliente: Cliente
  sedes: Sede[]
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  alGuardar: () => void
}) {
  const guardadas = cliente.costumbre_duena?.indicaciones ?? ''
  const [texto, setTexto] = useState(guardadas)
  const [guardando, setGuardando] = useState(false)
  const [historial, setHistorial] = useState<PedidoDelHistorial[] | null | undefined>(undefined)

  useEffect(() => {
    let activo = true
    historialDelCliente(cliente.id).then(h => { if (activo) setHistorial(h) })
    return () => { activo = false }
  }, [cliente.id])

  async function guardar() {
    setGuardando(true)
    const ok = await guardarIndicaciones(cliente.id, texto)
    setGuardando(false)
    avisar(ok ? (texto.trim() ? 'Indicaciones guardadas: el sistema las usa desde su siguiente pedido' : 'Se quitaron las indicaciones') : 'No se pudieron guardar las indicaciones', ok ? 'ok' : 'error')
    if (ok) alGuardar()
  }

  const lugarDe = (p: PedidoDelHistorial) => {
    const sede = sedes.find(s => s.id === p.sede_id)
    return sede && !esPorConfirmar(sede) ? sede.nombre : null
  }
  const dias = historial ? [...new Set(historial.map(p => p.fecha_operacion))] : []

  return (
    <div className="mt-1 p-3 rounded-xl bg-stone-50 border border-stone-200 space-y-4">
      <section className="space-y-2">
        <h3 className="text-base font-bold text-stone-800">📝 Indicaciones fijas de este cliente</h3>
        <p className="text-sm text-stone-600">Lo que el sistema debe tomar en cuenta siempre que pida. Si un día el cliente pide algo distinto, ese día manda lo que pidió.</p>
        <textarea value={texto} onChange={e => setTexto(e.target.value)} rows={2} maxLength={400} aria-label={`Indicaciones fijas de ${cliente.nombre ?? 'cliente'}`}
          placeholder="Ej. Siempre pide pechuga asada sola, sin sopa, arroz ni agua"
          className="w-full px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500" />
        <div className="flex flex-wrap gap-2">
          <button onClick={guardar} disabled={guardando || texto.trim() === guardadas.trim()} className={estiloBoton.principal}>
            {guardando ? 'Guardando…' : 'Guardar indicaciones'}
          </button>
          {guardadas && (
            <button onClick={() => setTexto('')} disabled={guardando || !texto} className={estiloBoton.secundario}>Borrar el texto</button>
          )}
        </div>
      </section>

      <section className="space-y-2">
        <h3 className="text-base font-bold text-stone-800">
          📜 Sus pedidos{historial ? ` · ${historial.length}${historial.length >= 60 ? ' más recientes' : ''} en ${dias.length} ${dias.length === 1 ? 'día' : 'días'}` : ''}
        </h3>
        {historial === undefined ? (
          <p className="text-sm text-stone-500">Cargando…</p>
        ) : historial === null ? (
          <p className="text-sm text-red-800">No se pudo cargar su historial. Revisa el internet.</p>
        ) : historial.length === 0 ? (
          <p className="text-sm text-stone-500">Todavía no tiene pedidos anotados.</p>
        ) : (
          <ul className="max-h-96 overflow-y-auto rounded-lg bg-white border border-stone-200 divide-y divide-stone-100">
            {dias.map(dia => (
              <li key={dia} className="px-3 py-2">
                <p className="text-sm font-bold text-stone-600">{fechaBonita(dia)}</p>
                {historial.filter(p => p.fecha_operacion === dia).map(p => (
                  <div key={p.id} className="mt-0.5">
                    <p className="text-sm text-stone-500">Pedido #{p.folio}{lugarDe(p) ? ` · ${lugarDe(p)}` : ''}</p>
                    <ul>
                      {claveDelPedido(p).map(l => (
                        <li key={l.clave} className="text-base text-stone-900">
                          {l.para && <strong>{l.para}: </strong>}{l.cantidad > 1 && <strong>{l.cantidad} × </strong>}{l.texto}
                          {l.nota && <span className="text-sm text-amber-800"> · {l.nota}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
