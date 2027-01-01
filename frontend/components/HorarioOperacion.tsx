'use client'

/**
 * El horario de operación: qué días y entre qué horas el sistema lee los chats y anota pedidos. Lo elige la dueña.
 * Fuera de ese horario los mensajes no se leen (se leen al abrir, al conectar o con "Releer chats de hoy").
 */
import { useState } from 'react'
import { llamarApi } from '../lib/api'
import { horaBonita } from '../lib/sedes'
import { Tarjeta, estiloBoton } from './ui'

export interface Horario { dias: number[]; inicio: string; fin: string }

const DIAS = [
  { n: 1, corto: 'Lun', largo: 'Lunes' }, { n: 2, corto: 'Mar', largo: 'Martes' }, { n: 3, corto: 'Mié', largo: 'Miércoles' },
  { n: 4, corto: 'Jue', largo: 'Jueves' }, { n: 5, corto: 'Vie', largo: 'Viernes' }, { n: 6, corto: 'Sáb', largo: 'Sábado' },
  { n: 7, corto: 'Dom', largo: 'Domingo' },
]
const campo = 'px-3 py-2.5 rounded-xl bg-white border border-stone-300 text-lg text-stone-900 focus:outline-none focus:border-orange-500'

export function HorarioOperacion({ horario, avisar, alGuardar }: {
  horario: Horario
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  alGuardar: () => void
}) {
  const [dias, setDias] = useState<number[]>(horario.dias)
  const [inicio, setInicio] = useState(horario.inicio)
  const [fin, setFin] = useState(horario.fin)
  const [guardando, setGuardando] = useState(false)

  const igual = inicio === horario.inicio && fin === horario.fin && [...dias].sort().join() === [...horario.dias].sort().join()
  const problema = dias.length === 0 ? 'Elige al menos un día.' : !inicio || !fin ? 'Pon la hora en que abre y la hora en que cierra.'
    : inicio >= fin ? 'La hora de cierre debe ser después de la de apertura.' : null
  const alternar = (n: number) => setDias(d => (d.includes(n) ? d.filter(x => x !== n) : [...d, n]))

  async function guardar() {
    if (problema) return
    setGuardando(true)
    try {
      await llamarApi('/api/v1/admin/whatsapp/horario', { metodo: 'PUT', cuerpo: { dias, inicio, fin } })
      avisar(`Horario guardado: abre a las ${horaBonita(inicio)} y cierra a las ${horaBonita(fin)}`)
      alGuardar()
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo guardar el horario', 'error')
    } finally {
      setGuardando(false)
    }
  }

  return (
    <Tarjeta className="mt-4">
      <h2 className="text-xl font-bold">🕘 Horario de operación</h2>
      <p className="mt-1 text-base text-stone-600">
        Los días y las horas en que el sistema lee los chats y anota pedidos. Fuera de este horario no anota nada: lo que
        llegue antes de abrir se lee con &quot;Releer chats de hoy&quot; o al conectar el WhatsApp.
      </p>

      <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Días en que se trabaja">
        {DIAS.map(d => {
          const activo = dias.includes(d.n)
          return (
            <button key={d.n} type="button" onClick={() => alternar(d.n)} aria-pressed={activo} aria-label={d.largo}
              className={`px-4 py-2.5 rounded-xl border-2 text-lg font-bold transition-colors ${
                activo ? 'bg-orange-600 border-orange-600 text-white' : 'bg-white border-stone-300 text-stone-500 hover:bg-stone-50'}`}>
              {d.corto}
            </button>
          )
        })}
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-4">
        <label className="block">
          <span className="block text-base font-semibold text-stone-700">Abre a las</span>
          <input type="time" value={inicio} onChange={e => setInicio(e.target.value)} className={campo} />
        </label>
        <label className="block">
          <span className="block text-base font-semibold text-stone-700">Cierra a las</span>
          <input type="time" value={fin} onChange={e => setFin(e.target.value)} className={campo} />
        </label>
        <button onClick={guardar} disabled={guardando || igual || !!problema} className={estiloBoton.principal}>
          {guardando ? 'Guardando…' : 'Guardar horario'}
        </button>
        {!igual && (
          <button onClick={() => { setDias(horario.dias); setInicio(horario.inicio); setFin(horario.fin) }} disabled={guardando} className={estiloBoton.secundario}>
            Dejarlo como estaba
          </button>
        )}
      </div>
      {problema && <p className="mt-2 text-base font-semibold text-red-800">{problema}</p>}
    </Tarjeta>
  )
}
