'use client'

/**
 * Una "hoja del cuaderno": todos los pedidos de un lugar, como los anota la dueña: un renglón por PERSONA con la clave
 * de cada comida ("L | A | Filete"). Si un chat pidió para varias personas, o a nombre de otra, cada una sale en su
 * renglón con la nota "📱 desde el número de …" (de quién es el chat), para poder rastrear el pedido.
 * El renglón se "tacha" cuando ya salió y se abre para corregirlo (nombre, lugar, hora, pago, regresar su estado).
 * Lo que hay que pedir a cocina se ve en Comandas y lo que se empaca, en Empaque.
 */
import Link from 'next/link'
import { useState } from 'react'
import { supabase } from '../lib/supabase'
import { llamarApi } from '../lib/api'
import { Bloque, ParteDelPedido, PedidoBloque, claveDelPedido, empacado, faltaPedir, horaDe, horaDelPedido, horaPropia, nombreCliente, partesDelPedido, sinNombre, sinNumero as esSinNumero, telefonoVisible, vaACocina, yaPedido } from '../lib/bloques'
import { Sede, horaBonita, isoDeHoy } from '../lib/sedes'
import { asignarLugar, avisosParaMostrar, cambiarNombre } from '../lib/pedidosDelDia'
import { estadoSinEntregar, ponerEstado } from '../lib/estados'
import { FichaCliente, fichaFinal, resumenFicha } from '../lib/fichas'
import { MensajeDeHoy, Platicas, mensajeParaBuscar, platicaDe } from '../lib/platicas'
import { horaLocal } from '../lib/sesion'
import { CampoTelefono } from './CampoTelefono'

type Avisar = (texto: string, tipo?: 'ok' | 'error') => void

const pesos = (n: number) => `$${n.toLocaleString('es-MX', { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`
const entregado = (p: PedidoBloque) => p.estado === 'ENTREGADO'
const comidasDe = (p: PedidoBloque) => claveDelPedido(p).filter(l => !l.texto.startsWith('+ ')).reduce((s, l) => s + l.cantidad, 0)

export { lugarCorto } from '../lib/sedes'

export function HojaLugar({ bloque, zona, hoy, lugares, fichas, platicas, ventasAbiertas, avisar, recargar, alVincular, alAbrirFicha, resultado = false }: {
  bloque: Bloque
  resultado?: boolean // true = son resultados de una búsqueda: solo los renglones (sin totales de cocina ni "ya salió todo")
  platicas?: Platicas // Lo que escribió hoy cada cliente: para reconocer el pedido y encontrar su chat en WhatsApp
  zona: string
  hoy: string
  lugares: Sede[]
  fichas: Record<string, FichaCliente>
  ventasAbiertas: boolean
  avisar: Avisar
  recargar: () => void
  alVincular: (p: PedidoBloque) => void
  alAbrirFicha: (clienteId: string) => void
}) {
  const [abierto, setAbierto] = useState<string | null>(null)
  const porSalir = bloque.pedidos.filter(p => !entregado(p))
  const yaSalieron = bloque.pedidos.filter(entregado)
  const comidas = porSalir.reduce((s, p) => s + comidasDe(p), 0)
  const total = bloque.pedidos.reduce((s, p) => s + Number(p.total || 0), 0)

  async function marcarEntregado(p: PedidoBloque, si: boolean) {
    // Al "destachar" regresa a como iba
    const estado = si ? 'ENTREGADO' : estadoSinEntregar(p)
    const { error } = await supabase.from('pedidos').update({ estado }).eq('id', p.id)
    if (error) avisar('No se pudo guardar', 'error')
    recargar()
  }

  return (
    <section className={`rounded-2xl border-2 bg-white overflow-hidden ${bloque.porConfirmar ? 'border-red-300' : 'border-stone-200'}`}>
      <header className={`px-4 py-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 ${bloque.porConfirmar ? 'bg-red-50' : 'bg-stone-50'}`}>
        <div>
          <h2 className="text-2xl font-bold">
            {bloque.porConfirmar ? '⚠ Falta saber a dónde van' : <>📍 {bloque.sedeNombre}</>}
          </h2>
          <p className="text-base text-stone-600">
            {bloque.porConfirmar
              ? 'Elige el lugar de cada uno. Se queda guardado para la próxima vez que pida ese cliente.'
              : <>Sale a las <strong className="text-stone-900">{bloque.hora ? horaBonita(bloque.hora) : '(sin hora: ponla en Lugares)'}</strong></>}
          </p>
        </div>
        <p className="text-base text-stone-700 text-right">
          <strong className="text-stone-900">{porSalir.length}</strong> por salir · {comidas} {comidas === 1 ? 'comida' : 'comidas'}
          {yaSalieron.length > 0 && <> · {yaSalieron.length} ya {yaSalieron.length === 1 ? 'salió' : 'salieron'}</>}
          {ventasAbiertas && <> · {pesos(total)}</>}
        </p>
      </header>

      <ul className="divide-y divide-stone-100">
        {[...porSalir, ...yaSalieron].flatMap(p => {
          // Un renglón por persona; lo que es de todo el pedido (avisos, lugar, lo que escribió) va solo en el primero
          const partes = partesDelPedido(p)
          return partes.map((parte, n) => (
            <Renglon
              key={parte.clave} pedido={p} parte={parte} primera={n === 0} juntoCon={partes.filter(x => x !== parte).map(x => x.persona)}
              zona={zona} hoy={hoy} lugares={lugares} porConfirmar={bloque.porConfirmar} horaHoja={bloque.hora}
              ficha={p.cliente_id ? fichas[p.cliente_id] : undefined} abierto={abierto === parte.clave}
              mensajes={platicaDe(platicas, p.cliente_telefono)} resultado={resultado}
              alAbrir={() => setAbierto(abierto === parte.clave ? null : parte.clave)}
              alEntregar={si => marcarEntregado(p, si)} avisar={avisar} recargar={recargar}
              alVincular={() => alVincular(p)} alAbrirFicha={alAbrirFicha}
            />
          ))
        })}
      </ul>
    </section>
  )
}

function Renglon({ pedido: p, parte, primera, juntoCon, zona, hoy, lugares, porConfirmar, horaHoja, ficha, abierto, mensajes, resultado, alAbrir, alEntregar, avisar, recargar, alVincular, alAbrirFicha }: {
  pedido: PedidoBloque
  parte: ParteDelPedido // Las comidas de UNA persona de ese pedido
  primera: boolean // El primer renglón del pedido: lleva lo que es de todo el pedido (avisos, lugar)
  juntoCon: string[] // Las otras personas del mismo pedido (mismo chat, mismo folio)
  mensajes: MensajeDeHoy[]
  resultado: boolean
  zona: string
  hoy: string
  lugares: Sede[]
  porConfirmar: boolean
  horaHoja: string | null
  ficha?: FichaCliente
  abierto: boolean
  alAbrir: () => void
  alEntregar: (si: boolean) => void
  avisar: Avisar
  recargar: () => void
  alVincular: () => void
  alAbrirFicha: (clienteId: string) => void
}) {
  const salio = entregado(p)
  const pidio = horaDelPedido(p, zona)
  const otraHora = horaPropia(p, horaHoja, zona)
  const revisar = avisosParaMostrar(p.notas) // Sin los avisos del agua: va de cajón
  const costumbre = (p.notas ?? '').split('\n').filter(l => l.trim() && !l.includes('⚠'))
  const sinNumero = esSinNumero(p)
  // Lo que escribió, para reconocerlo: siempre en una búsqueda y, en la hoja, solo si falta saber quién es
  const pista = primera && (resultado || sinNumero || sinNombre(p)) ? mensajeParaBuscar(mensajes) : null
  const quien = parte.persona

  async function ponerLugar(sedeId: string) {
    if (!sedeId) return
    const ok = await asignarLugar(p, sedeId)
    avisar(ok ? `${nombreCliente(p)}: lugar guardado (se recordará para este cliente)` : 'No se pudo guardar el lugar', ok ? 'ok' : 'error')
    recargar()
  }

  return (
    <li className={salio ? 'bg-stone-50' : ''}>
      <div className="px-3 sm:px-4 py-2.5 flex items-start gap-3">
        <input
          type="checkbox" checked={salio} onChange={e => alEntregar(e.target.checked)}
          aria-label={salio ? `Quitar la marca de entregado a ${quien}` : `Marcar entregado el pedido de ${quien}`}
          title={juntoCon.length ? `Es el mismo pedido #${p.folio} que el de ${juntoCon.join(', ')}: se marcan juntos` : salio ? 'Ya salió (toca para quitar la marca)' : 'Tócalo cuando ya salió'}
          className="mt-1 h-7 w-7 shrink-0 accent-green-600 cursor-pointer"
        />
        <button type="button" onClick={alAbrir} aria-expanded={abierto} className="flex-1 min-w-0 text-left grid grid-cols-1 sm:grid-cols-[minmax(8rem,13rem)_1fr_auto] gap-x-4 gap-y-0.5 items-start">
          <span className="min-w-0">
            <span className={`block text-lg font-bold truncate ${salio ? 'line-through text-stone-400' : quien !== 'Sin nombre' ? 'text-stone-900' : 'text-stone-400 italic'}`}>
              {quien}
            </span>
            {parte.desde && <span className="block text-sm font-semibold text-sky-800">📱 desde el número de {parte.desde}</span>}
            {otraHora && !salio && (
              <span className="inline-block my-0.5 px-2 py-0.5 rounded-md bg-sky-100 border border-sky-300 text-sm font-bold text-sky-900">🕑 a las {horaBonita(otraHora)}</span>
            )}
            <span className="block text-xs text-stone-500">
              #{p.folio}{pidio && <> · pidió {horaBonita(pidio)}</>}{sinNumero && <span className="font-bold text-sky-700"> · sin número</span>}
              {juntoCon.length > 0 && <> · mismo pedido que {juntoCon.join(', ')}</>}
            </span>
          </span>
          <span className={`min-w-0 text-lg ${salio ? 'line-through text-stone-400' : 'text-stone-900'}`}>
            {parte.lineas.map((l, i) => (
              <span key={i} className="block">
                {l.cantidad > 1 && <strong>{l.cantidad} × </strong>}{l.texto}
                {l.nota && <span className="text-sm font-semibold text-amber-800"> · {l.nota}</span>}
              </span>
            ))}
          </span>
          {salio && (
            <span className="justify-self-start sm:justify-self-end shrink-0 px-2.5 py-0.5 rounded-full border text-sm font-bold bg-stone-100 text-stone-500 border-stone-300">
              Ya salió
            </span>
          )}
        </button>
      </div>

      {pista && !abierto && (
        <p className="px-3 sm:px-4 pb-2 pl-14 text-sm text-stone-600 line-clamp-2">
          💬 Escribió{pista.ts ? ` a las ${horaLocal(pista.ts, zona)}` : ''}: <span className="italic select-all">“{pista.texto}”</span>
        </p>
      )}

      {primera && (revisar.length > 0 || porConfirmar || (resultado && sinNumero)) && !salio && (
        <div className="px-3 sm:px-4 pb-2.5 pl-14 flex flex-wrap items-center gap-2">
          {revisar.map(l => (
            <span key={l} className="px-2 py-1 rounded-lg bg-red-50 border border-red-200 text-sm font-semibold text-red-900">{l}</span>
          ))}
          {porConfirmar && (
            <select defaultValue="" onChange={e => ponerLugar(e.target.value)} aria-label={`Lugar del pedido de ${nombreCliente(p)}`}
              className="px-3 py-2 rounded-lg border-2 border-red-300 bg-white text-base font-semibold">
              <option value="" disabled>📍 ¿A dónde va?</option>
              {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
            </select>
          )}
          {resultado && sinNumero && (
            <button type="button" onClick={alVincular} title="WhatsApp lo mandó sin número: elige quién es en tus contactos"
              className="px-3 py-2 rounded-lg border-2 border-sky-300 bg-white text-base font-semibold text-sky-800 hover:bg-sky-50">
              🔗 ¿Quién es?
            </button>
          )}
        </div>
      )}

      {abierto && (
        <Detalle pedido={p} zona={zona} hoy={hoy} lugares={lugares} ficha={ficha} costumbre={costumbre} mensajes={mensajes} avisar={avisar} recargar={recargar}
          alVincular={alVincular} alAbrirFicha={alAbrirFicha} ponerLugar={ponerLugar} />
      )}
    </li>
  )
}

const campo = 'px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500'
const boton = 'px-4 py-2 rounded-lg text-base font-semibold border border-stone-300 bg-white hover:bg-stone-50'

function Detalle({ pedido: p, zona, hoy, lugares, ficha, costumbre, mensajes, avisar, recargar, alVincular, alAbrirFicha, ponerLugar }: {
  pedido: PedidoBloque
  mensajes: MensajeDeHoy[]
  zona: string
  hoy: string
  lugares: Sede[]
  ficha?: FichaCliente
  costumbre: string[]
  avisar: Avisar
  recargar: () => void
  alVincular: () => void
  alAbrirFicha: (clienteId: string) => void
  ponerLugar: (sedeId: string) => void
}) {
  const [nombre, setNombre] = useState(nombreCliente(p) === 'Sin nombre' ? '' : nombreCliente(p))
  const [hora, setHora] = useState(horaDe(p.hora_entrega_programada, zona) ?? '')
  const [confirmando, setConfirmando] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const tel = telefonoVisible(p.cliente_telefono)
  const sinNumero = esSinNumero(p)

  async function guardarNombre() {
    if (!nombre.trim() || nombre.trim() === nombreCliente(p)) return
    const ok = await cambiarNombre(p, nombre)
    avisar(ok ? 'Nombre guardado' : 'No se pudo guardar el nombre', ok ? 'ok' : 'error')
    recargar()
  }

  async function guardarHora() {
    const nueva = hora ? isoDeHoy(hoy, hora, zona) : null
    const { error } = await supabase.from('pedidos').update({ hora_entrega_programada: nueva }).eq('id', p.id)
    avisar(error ? 'No se pudo guardar la hora' : hora ? `Sale a las ${horaBonita(hora)}` : 'Sale a la hora de su lugar', error ? 'error' : 'ok')
    recargar()
  }

  // En qué va lo que se cocina de este pedido (lo marca la dueña en Comandas y en Empaque)
  const deCocina = p.items_pedido.filter(vaACocina)
  const cuenta = (lista: typeof deCocina) => lista.reduce((s, i) => s + i.cantidad, 0)
  const porPedir = cuenta(deCocina.filter(faltaPedir)), pedidas = cuenta(deCocina.filter(yaPedido)), empacadas = cuenta(deCocina.filter(empacado))
  const pagado = p.estado_pago === 'PAGADO'

  async function cambiarPago() {
    const { error } = await supabase.from('pedidos').update({ estado_pago: pagado ? 'PENDIENTE' : 'PAGADO' }).eq('id', p.id)
    avisar(error ? 'No se pudo guardar el pago' : pagado ? 'Quedó como no pagado' : 'Quedó como pagado', error ? 'error' : 'ok')
    recargar()
  }

  async function regresarAFaltaPedir() {
    const n = await ponerEstado(deCocina.filter(i => !faltaPedir(i)).map(i => i.id), 'PENDIENTE')
    avisar(n === null ? 'No se pudo regresar' : 'Regresó a "falta pedir a cocina"', n === null ? 'error' : 'ok')
    recargar()
  }

  async function cancelar() {
    setOcupado(true)
    try {
      await llamarApi(`/api/v1/admin/pedidos/${p.id}/cancelar`, { metodo: 'POST' })
      avisar(`Pedido #${p.folio} cancelado`)
    } catch (e) {
      avisar(e instanceof Error ? e.message : 'No se pudo cancelar', 'error')
    }
    setOcupado(false)
    setConfirmando(false)
    recargar()
  }

  return (
    <div className="mx-3 sm:mx-4 mb-3 ml-14 p-3 rounded-xl bg-stone-50 border border-stone-200 space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <label className="block">
          <span className="block text-sm font-semibold text-stone-600 mb-1">Nombre</span>
          <span className="flex gap-2">
            <input value={nombre} onChange={e => setNombre(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') guardarNombre() }} className={`${campo} w-full min-w-0`} />
            <button onClick={guardarNombre} className={boton}>Guardar</button>
          </span>
        </label>
        <label className="block">
          <span className="block text-sm font-semibold text-stone-600 mb-1">Lugar</span>
          <select value={p.sede_id && lugares.some(s => s.id === p.sede_id) ? p.sede_id : ''} onChange={e => ponerLugar(e.target.value)} className={`${campo} w-full`}>
            <option value="" disabled>Elegir lugar…</option>
            {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="block text-sm font-semibold text-stone-600 mb-1">Hora de salida (vacía = la de su lugar)</span>
          <span className="flex gap-2">
            <input type="time" value={hora} onChange={e => setHora(e.target.value)} className={`${campo} w-full min-w-0`} />
            <button onClick={guardarHora} className={boton}>Guardar</button>
          </span>
        </label>
        {p.cliente_telefono && (
          <div>
            <span className="block text-sm font-semibold text-stone-600 mb-1">Teléfono {sinNumero ? '(no llegó: escríbelo)' : '(corrígelo si está mal)'}</span>
            <CampoTelefono key={p.cliente_telefono} actual={p.cliente_telefono} avisar={avisar} alGuardar={recargar} />
          </div>
        )}
      </div>

      <p className="text-base text-stone-700">
        Total: <strong>{pesos(Number(p.total || 0))}</strong>
        {tel && <> · Tel. {tel}</>}
        {costumbre.map(l => <span key={l} className="block text-sm text-stone-500">{l}</span>)}
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <button onClick={cambiarPago} aria-pressed={pagado}
          className={`px-4 py-2 rounded-lg text-base font-bold border ${pagado ? 'bg-green-100 text-green-800 border-green-300' : 'bg-white text-stone-700 border-stone-300 hover:bg-stone-50'}`}>
          {pagado ? '✔ Pagado' : 'Marcar pagado'}
        </button>
        {deCocina.length > 0 && p.estado !== 'ENTREGADO' && (
          <span className="text-base text-stone-700">
            Cocina: {[porPedir ? `${porPedir} por pedir` : '', pedidas ? `${pedidas} ya pedidas` : '', empacadas ? `${empacadas} empacadas` : ''].filter(Boolean).join(' · ')}
          </span>
        )}
        {pedidas + empacadas > 0 && p.estado !== 'ENTREGADO' && (
          <button onClick={regresarAFaltaPedir} className={boton} title="Si se marcó por error como pedido a cocina o como empacado">
            ↩ Regresar a falta pedir
          </button>
        )}
      </div>

      {(sinNumero || mensajes.length > 0) && (
        <div className="p-3 rounded-lg bg-white border border-stone-200">
          {sinNumero && (
            <p className="mb-2 text-base text-sky-900">
              <strong>WhatsApp no mandó su número.</strong> Para encontrar su chat, busca en el WhatsApp del celular una frase de lo que
              escribió. Después toca <strong>🔗 Decir quién es</strong> (si lo tienes en tus contactos), escribe su número arriba o
              ponle aquí su nombre y su lugar: quedan guardados para la próxima vez que pida.
            </p>
          )}
          {mensajes.length > 0 ? (
            <>
              <p className="text-sm font-semibold text-stone-600 mb-1">💬 Lo que se escribió hoy en su chat</p>
              <ul className="space-y-1 max-h-60 overflow-y-auto">
                {mensajes.map((m, i) => (
                  <li key={i} className={`text-base ${m.rol === 'duena' ? 'text-stone-500' : 'text-stone-900'}`}>
                    <span className="text-xs text-stone-500">{horaLocal(m.ts, zona) ?? ''} </span>
                    {m.rol === 'duena' ? <span className="font-semibold">Tú: </span> : null}
                    <span className={m.rol === 'cliente' ? 'select-all' : ''}>{m.texto}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-sm text-stone-500">No hay mensajes de hoy guardados de este chat (puede ser un pedido anotado a mano).</p>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {tel && (
          <a href={`https://wa.me/${tel}`} target="_blank" rel="noreferrer" className="px-4 py-2 rounded-lg text-base font-bold text-white bg-green-600 hover:bg-green-700">
            Abrir su chat
          </a>
        )}
        {sinNumero && (
          <button onClick={alVincular} className={`${boton} text-sky-800`} title="WhatsApp lo mandó sin número: elige quién es en tus contactos">
            🔗 Decir quién es
          </button>
        )}
        {ficha && p.cliente_id && (
          <button onClick={() => alAbrirFicha(p.cliente_id!)} className={boton} title={resumenFicha(fichaFinal(ficha), () => undefined) || undefined}>
            📋 Lo que acostumbra
          </button>
        )}
        <Link href={`/dashboard/nuevo-pedido?${new URLSearchParams({ ...(p.cliente_telefono ? { telefono: p.cliente_telefono } : {}), ...(p.cliente_nombre ? { nombre: p.cliente_nombre } : {}) }).toString()}`} className={boton}>
          📝 Anotarle otro pedido
        </Link>
        {p.estado !== 'ENTREGADO' && (confirmando ? (
          <span className="flex flex-wrap items-center gap-2 px-3 py-1.5 rounded-lg bg-red-50 border border-red-200">
            <span className="text-base font-semibold text-red-900">¿Cancelar el pedido #{p.folio}?</span>
            <button onClick={cancelar} disabled={ocupado} className="px-4 py-2 rounded-lg text-base font-bold text-white bg-red-600 hover:bg-red-700 disabled:opacity-50">
              {ocupado ? 'Cancelando…' : 'Sí, cancelar'}
            </button>
            <button onClick={() => setConfirmando(false)} disabled={ocupado} className={boton}>No</button>
          </span>
        ) : (
          <button onClick={() => setConfirmando(true)} className="px-4 py-2 rounded-lg text-base font-semibold text-red-700 border border-red-200 bg-white hover:bg-red-50">
            Cancelar pedido
          </button>
        ))}
      </div>
    </div>
  )
}
