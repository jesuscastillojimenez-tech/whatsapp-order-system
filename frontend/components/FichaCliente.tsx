'use client'

import { useState } from 'react'
import { Costumbre, FichaCliente, fichaFinal, guardarCorreccion } from '../lib/fichas'
import { Sede, esPorConfirmar, horaBonita } from '../lib/sedes'
import { estiloBoton } from './ui'

const claseCampo = 'w-full px-3 py-2.5 rounded-xl bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200'

type Formulario = { lugar_sede_id: string; hora: string; sopa: string; arroz: string; lo_de_siempre: string; indicaciones: string }

const delFormulario = (c: Costumbre): Formulario => ({
  lugar_sede_id: c.lugar_sede_id ?? '', hora: c.hora ?? '', sopa: c.sopa ?? '', arroz: c.arroz ?? '', lo_de_siempre: c.lo_de_siempre ?? '',
  indicaciones: c.indicaciones ?? '',
})

/**
 * Ficha de costumbre de un cliente: lo que dedujo el sistema (con su evidencia) y lo que la dueña corrige.
 * Solo se guarda como corrección lo que es distinto de lo deducido; lo de la dueña manda en el bot.
 */
export function VentanaFicha({ ficha, sedes, alCerrar, avisar }: {
  ficha: FichaCliente
  sedes: Sede[]
  alCerrar: (cambio: boolean) => void
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
}) {
  const deducida = ficha.costumbre ?? {}
  const [form, setForm] = useState<Formulario>(() => delFormulario(fichaFinal(ficha)))
  const [guardando, setGuardando] = useState(false)
  const lugares = sedes.filter(s => s.activa && !esPorConfirmar(s)).sort((a, b) => a.nombre.localeCompare(b.nombre, 'es'))
  const nombreDeSede = (id?: string | null) => sedes.find(s => s.id === id)?.nombre
  const cambiar = (campo: keyof Formulario) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setForm(f => ({ ...f, [campo]: e.target.value }))

  async function guardar() {
    setGuardando(true)
    const original = delFormulario(deducida)
    const correccion: Costumbre = {}
    for (const campo of Object.keys(form) as (keyof Formulario)[]) {
      if (form[campo] !== original[campo]) correccion[campo] = form[campo] || null
    }
    if (correccion.lugar_sede_id) correccion.lugar = nombreDeSede(correccion.lugar_sede_id) ?? null
    const ok = await guardarCorreccion(ficha.id, correccion)
    setGuardando(false)
    avisar(ok ? 'Ficha guardada: el bot la usa desde el siguiente mensaje' : 'No se pudo guardar la ficha', ok ? 'ok' : 'error')
    if (ok) alCerrar(true)
  }

  async function quitarCorreccion() {
    setGuardando(true)
    const ok = await guardarCorreccion(ficha.id, null)
    setGuardando(false)
    avisar(ok ? 'Se quitó la corrección' : 'No se pudo cambiar', ok ? 'ok' : 'error')
    if (ok) alCerrar(true)
  }

  const deducidoTexto = (campo: keyof Formulario) => {
    if (campo === 'indicaciones') return 'esto solo lo escribes tú'
    const v = deducida[campo]
    if (!v) return 'no está claro'
    return campo === 'lugar_sede_id' ? nombreDeSede(v) ?? deducida.lugar ?? v : campo === 'hora' ? horaBonita(v) : v
  }

  const campo = (titulo: string, nombre: keyof Formulario, control: React.ReactNode) => (
    <label className="block space-y-1">
      <span className="flex items-baseline justify-between gap-2 text-base font-semibold text-stone-700">
        {titulo}
        <span className="text-sm font-normal text-stone-500">Deducido: {deducidoTexto(nombre)}</span>
      </span>
      {control}
    </label>
  )

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/40 p-0 sm:p-4" onClick={() => alCerrar(false)}>
      <div role="dialog" aria-modal="true" aria-label={`Ficha de ${ficha.nombre ?? 'cliente'}`}
        className="w-full sm:max-w-lg max-h-[92vh] overflow-y-auto bg-white rounded-t-2xl sm:rounded-2xl p-5 space-y-4"
        onClick={e => e.stopPropagation()}>
        <div>
          <h2 className="text-2xl font-bold">📋 {ficha.nombre?.trim() || 'Cliente'}</h2>
          <p className="text-base text-stone-600">Lo que acostumbra. El bot lo usa cuando el cliente no lo dice; lo que corrijas aquí manda.</p>
        </div>

        {deducida.evidencia?.length ? (
          <div className="p-3 rounded-xl bg-stone-50 border border-stone-200">
            <p className="text-sm font-bold text-stone-600">
              Lo que vio en sus pláticas{deducida.dias_leidos ? ` (${deducida.dias_leidos} días con pedido)` : ''}:
            </p>
            <ul className="mt-1 text-sm text-stone-700 list-disc pl-5">{deducida.evidencia.map(e => <li key={e}>{e}</li>)}</ul>
          </div>
        ) : (
          <p className="p-3 rounded-xl bg-stone-50 border border-stone-200 text-sm text-stone-600">
            Todavía no hay costumbre deducida: se calcula la primera vez del día que el cliente escribe.
          </p>
        )}

        <div className="space-y-3">
          {campo('Lugar', 'lugar_sede_id', (
            <select value={form.lugar_sede_id} onChange={cambiar('lugar_sede_id')} className={claseCampo}>
              <option value="">— Sin lugar fijo —</option>
              {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
            </select>
          ))}
          {campo('Hora de entrega', 'hora', <input type="time" value={form.hora} onChange={cambiar('hora')} className={claseCampo} />)}
          <div className="grid grid-cols-2 gap-3">
            {campo('Sopa', 'sopa', (
              <select value={form.sopa} onChange={cambiar('sopa')} className={claseCampo}>
                <option value="">— Varía —</option>
                <option value="Consomé">Consomé</option>
                <option value="Sopa">Sopa</option>
              </select>
            ))}
            {campo('Arroz', 'arroz', (
              <select value={form.arroz} onChange={cambiar('arroz')} className={claseCampo}>
                <option value="">— Varía —</option>
                <option value="Arroz">Arroz</option>
                <option value="Espagueti">Espagueti</option>
                <option value="Frijoles">Frijoles</option>
              </select>
            ))}
          </div>
          {campo('"Lo de siempre"', 'lo_de_siempre', (
            <input value={form.lo_de_siempre} onChange={cambiar('lo_de_siempre')} placeholder="Ej. 2 comidas, una sin arroz" className={claseCampo} />
          ))}
          {campo('📝 Indicaciones fijas', 'indicaciones', (
            <textarea value={form.indicaciones} onChange={cambiar('indicaciones')} rows={3} maxLength={400}
              placeholder="Ej. Siempre pide pechuga asada sola, sin sopa, arroz ni agua" className={claseCampo} />
          ))}
        </div>

        <div className="flex flex-wrap justify-between gap-2 pt-1">
          {ficha.costumbre_duena ? (
            <button onClick={quitarCorreccion} disabled={guardando} className={estiloBoton.secundario}>Quitar mi corrección</button>
          ) : <span />}
          <div className="flex gap-2">
            <button onClick={() => alCerrar(false)} disabled={guardando} className={estiloBoton.secundario}>Cancelar</button>
            <button onClick={guardar} disabled={guardando} className={estiloBoton.principal}>{guardando ? 'Guardando…' : 'Guardar'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}
