'use client'

/**
 * Empaque: las hojas de los lugares, como en el cuaderno, lado a lado. Arriba están los lugares en el orden en que
 * salen. Al abrir NO hay ninguno marcado: la dueña marca (con un toque o con una orden de voz) los que quiere ver, y lo
 * marcado se queda aunque cambie de pestaña o recargue, hasta que ella lo desmarca (`lib/marcados.ts`).
 * De cada lugar sale lo que va en las bolsas ya sumado y, abajo, un renglón por persona con todas sus comidas (del día
 * y de la carta) y sus extras.
 * Cada comida se tacha con un toque al empacarla (otro toque la destacha).
 * Lo que ya salió (marcado aquí o en Hoy) NO se esconde: queda al pie de la hoja de su lugar, tachado, con "↩ Regresar".
 * "🚚 Ya salió (N)" junta todo lo salido del día, por lugar, y también lo regresa (un pedido o todo el lugar).
 * Los lugares van en orden de los que MÁS piden hoy (no por hora de salida).
 * En el recuadro fijo de la derecha (arriba de "Lleva hoy") sale un cuadrito de cocina por cada lugar marcado
 * (Comandas en chico): lo que falta pedir de ese lugar, con "Ya pedí la plancha / los guisados", y lo ya pedido. Se
 * queda a la vista al bajar. La suma de varios lugares juntos y la comanda impresa siguen en Comandas.
 * A la derecha, un recuadro chico con cuántas porciones lleva hoy cada guisado (todo el día), para cuidar el abasto.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { hoyLocal, useSesion } from '../../../lib/sesion'
import { useRouter } from 'next/navigation'
import { estadoAntesDeTachar, pedirBusquedaEnHoy, recordarAntesDeTachar, useMarcados } from '../../../lib/marcados'
import { Cuenta, ItemPedido, LineaComida, LineaDeCocina, PedidoBloque, RenglonDeEmpaque, SIN_ARROZ, SIN_SOPA, agruparPorLugar, claveDelPedido, coincide, enOrdenDeEmpaque, faltaPedir, gruposDeEmpaque, horaPropia, lineasDeCocina, nombreCliente, quienPide, resumenDeEmpaque, sinNumero, sopasDelDia, vaAPlancha, yaPedido } from '../../../lib/bloques'
import { LADOS } from '../../../components/Acomodo'
import { esPorConfirmar, horaBonita, lugarCorto } from '../../../lib/sedes'
import { marcarSalida, ponerEstado } from '../../../lib/estados'
import { asignarLugar, avisosParaMostrar, cambiarNombre, usePedidosDelDia } from '../../../lib/pedidosDelDia'
import { CampoTelefono } from '../../../components/CampoTelefono'
import { Encabezado, LeyendaClave, Vacio, estiloBoton, useAviso } from '../../../components/ui'
import { Urgentes } from '../../../components/Urgentes'
import { useUrgentes } from '../../../lib/urgentes'
import { LlevaHoy } from '../../../components/LlevaHoy'
import { AvisarQueBajen, useAvisados } from '../../../components/AvisarQueBajen'
import { BotonComidasExtras } from '../../../components/ComidasExtras'

const plural = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`

/** "🥣 Sopas: 8 Consomé · 5 Sopa de caracol", en una línea. */
function Renglon({ icono, titulo, cuentas }: { icono: string; titulo: string; cuentas: Cuenta[] }) {
  if (cuentas.length === 0) return null
  return (
    <li className="flex flex-wrap items-baseline gap-x-3">
      <span className="font-bold text-stone-600">{icono} {titulo}:</span>
      {cuentas.map(c => (
        <span key={c.nombre} className="text-stone-900"><strong className="font-black text-orange-700">{c.cantidad}</strong> {c.nombre}</span>
      ))}
    </li>
  )
}

/** Lo de cocina de UN lugar, por lado (plancha o guisados): lo que falta pedir y lo ya pedido que aún no se empaca. */
interface LadoDeCocina {
  plancha: boolean
  titulo: string
  corto: string
  falta: LineaDeCocina[]
  idsFalta: string[]
  pedido: LineaDeCocina[]
  idsPedido: string[]
}

const suma = (lineas: LineaDeCocina[]) => lineas.reduce((s, l) => s + l.cantidad, 0)

function cocinaDe(porSalir: PedidoBloque[]): LadoDeCocina[] {
  const ids = (plancha: boolean, cuenta: (i: ItemPedido) => boolean) =>
    porSalir.flatMap(p => p.items_pedido.filter(i => cuenta(i) && vaAPlancha(i) === plancha).map(i => i.id))
  return LADOS.map(l => ({
    plancha: l.plancha, titulo: l.titulo, corto: l.corto,
    falta: lineasDeCocina(porSalir, l.plancha, faltaPedir), idsFalta: ids(l.plancha, faltaPedir),
    pedido: lineasDeCocina(porSalir, l.plancha, yaPedido), idsPedido: ids(l.plancha, yaPedido),
  }))
}

/**
 * La clave de una comida, siempre igual: sopa │ guarnición │ platillo ("L │ A │ Pollo oriental"). Lo que no lleva sale
 * en chico ("sin sopa", "sin arroz"), sin preguntas.
 */
function Clave({ sopa, guarnicion, platillo, tenue }: { sopa: string; guarnicion: string; platillo: string; tenue?: boolean }) {
  const letra = (texto: string) => (texto === SIN_SOPA || texto === SIN_ARROZ ? 'text-[0.875em] text-stone-500' : 'font-black')
  const raya = <span className={tenue ? 'text-stone-300' : 'text-stone-400'}> │ </span>
  return <><span className={letra(sopa)}>{sopa}</span>{raya}<span className={letra(guarnicion)}>{guarnicion}</span>{raya}<span className="font-semibold">{platillo}</span></>
}

/**
 * "2  L │ A │ Longaniza": un renglón por cada comida distinta, con lo que cambió el cliente abajo, en rojo ("sin
 * ensalada · espagueti en vez de ensalada") y, en letra chica, de quién es cada una.
 */
function LineasDeCocina({ lineas, tenue }: { lineas: LineaDeCocina[]; tenue?: boolean }) {
  return (
    <ul className="space-y-0.5">
      {lineas.map(l => (
        <li key={l.clave} className={`text-base leading-snug ${tenue ? 'text-stone-600' : 'text-stone-900'}`}>
          <strong className={`font-black ${tenue ? '' : 'text-orange-700'}`}>{l.cantidad}</strong>{' '}
          <Clave sopa={l.sopa} guarnicion={l.guarnicion} platillo={l.platillo} tenue={tenue} />
          {l.cocina.length > 0 && <span className={`block pl-5 text-sm font-bold ${tenue ? 'text-stone-600' : 'text-red-700'}`}>{l.cocina.join(' · ')}</span>}
          {l.quienes.length > 0 && <span className="block pl-5 text-xs text-stone-500">{l.quienes.join(' · ')}</span>}
        </li>
      ))}
    </ul>
  )
}

/**
 * El cuadrito de cocina de UN lugar marcado. Va en el recuadro fijo de la derecha de Empaque (el mismo de "Lleva hoy"),
 * que se queda a la vista al bajar por las hojas: qué falta pedir a cocina de ese lugar (con "Ya pedí…") y qué ya se
 * pidió y falta empacar. Es Comandas en chico, para no ir y venir entre las dos pantallas en la hora pico: si entra un
 * pedido nuevo de ese lugar después de marcar, vuelve a salir aquí solo lo nuevo.
 */
function CuadroDeCocina({ lugar, lados, ocupado, alPedir, alRegresar }: {
  lugar: string
  lados: LadoDeCocina[]
  ocupado: boolean
  alPedir: (lado: LadoDeCocina) => void
  alRegresar: (lado: LadoDeCocina) => void
}) {
  const faltan = lados.reduce((s, l) => s + suma(l.falta), 0), pedidas = lados.reduce((s, l) => s + suma(l.pedido), 0)
  if (faltan + pedidas === 0) return null
  return (
    <section aria-label={`Cocina de ${lugar}`} className={`rounded-2xl bg-white border-2 overflow-hidden ${faltan > 0 ? 'border-amber-400' : 'border-stone-200'}`}>
      <h3 className="px-3 py-1.5 bg-stone-800 text-base font-black text-white leading-tight">📍 {lugar}</h3>
      {faltan > 0 ? (
        <div className="px-3 py-2 bg-amber-50 border-b border-amber-200 space-y-2">
          <p className="text-sm font-black uppercase tracking-wide text-amber-900">🧾 Falta pedir a cocina · {faltan}</p>
          {lados.filter(l => l.falta.length > 0).map(l => (
            <div key={l.titulo}>
              <p className="text-sm font-bold text-stone-700">{l.titulo} · {suma(l.falta)}</p>
              <LineasDeCocina lineas={l.falta} />
              <button type="button" onClick={() => alPedir(l)} disabled={ocupado}
                className="mt-1 px-3 py-1.5 rounded-xl bg-orange-600 hover:bg-orange-700 text-sm font-bold text-white disabled:opacity-50">
                ✅ Ya pedí {l.corto} ({suma(l.falta)})
              </button>
            </div>
          ))}
        </div>
      ) : (
        <p className="px-3 py-1.5 bg-green-50 text-sm font-bold text-green-800">✓ Nada por pedir a cocina</p>
      )}
      {pedidas > 0 && (
        <details className="px-3 py-1.5 bg-sky-50">
          <summary className="cursor-pointer text-sm font-bold text-sky-900">📋 Ya pedido a cocina · {pedidas} · toca para ver</summary>
          {lados.filter(l => l.pedido.length > 0).map(l => (
            <div key={l.titulo} className="mt-1">
              <p className="text-sm font-bold text-stone-700">{l.titulo} · {suma(l.pedido)}</p>
              <LineasDeCocina lineas={l.pedido} tenue />
              <button type="button" onClick={() => alRegresar(l)} disabled={ocupado}
                className="mt-1 px-2.5 py-1 rounded-lg border border-stone-300 bg-white text-xs font-bold text-stone-800 hover:bg-stone-50 disabled:opacity-50">
                ↩ Regresar a falta pedir
              </button>
            </div>
          ))}
        </details>
      )}
    </section>
  )
}

/**
 * Corregir desde Empaque a quien hizo el pedido, sin ir a Hoy: su nombre, a dónde va y su teléfono (cuando WhatsApp lo
 * mandó sin número o quedó con uno equivocado). El nombre y el lugar se guardan también en su ficha, para la próxima vez.
 */
function Corregir({ pedido: p, lugares, avisar, recargar, ponerLugar, alCerrar }: {
  pedido: PedidoBloque
  lugares: { id: string; nombre: string }[]
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
  recargar: () => void
  ponerLugar: (sedeId: string) => void
  alCerrar: () => void
}) {
  const [nombre, setNombre] = useState(nombreCliente(p) === 'Sin nombre' ? '' : nombreCliente(p))
  const [guardando, setGuardando] = useState(false)
  const cambioElNombre = !!nombre.trim() && nombre.trim() !== nombreCliente(p)

  async function guardarNombre() {
    if (!cambioElNombre || guardando) return
    setGuardando(true)
    const ok = await cambiarNombre(p, nombre)
    setGuardando(false)
    avisar(ok ? 'Nombre guardado' : 'No se pudo guardar el nombre', ok ? 'ok' : 'error')
    recargar()
  }

  const campo = 'w-full min-w-0 px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500'
  const etiqueta = 'block text-sm font-semibold text-stone-600 mb-0.5'
  return (
    <div className="col-span-2 mt-1.5 p-2 rounded-xl bg-sky-50 border border-sky-300 space-y-2">
      <label className="block">
        <span className={etiqueta}>Nombre de quien pidió</span>
        <span className="flex gap-2">
          <input value={nombre} onChange={e => setNombre(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') guardarNombre() }} className={campo} />
          <button type="button" onClick={guardarNombre} disabled={!cambioElNombre || guardando}
            className="px-4 py-2 rounded-lg text-base font-semibold border border-stone-300 bg-white hover:bg-stone-50 disabled:opacity-40">Guardar</button>
        </span>
      </label>
      <label className="block">
        <span className={etiqueta}>A dónde va (al cambiarlo, el pedido pasa a la hoja de ese lugar)</span>
        <select value={p.sede_id && lugares.some(s => s.id === p.sede_id) ? p.sede_id : ''} onChange={e => ponerLugar(e.target.value)} className={campo}>
          <option value="" disabled>📍 Elegir lugar…</option>
          {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
        </select>
      </label>
      {p.cliente_telefono && (
        <div>
          <span className={etiqueta}>Teléfono {sinNumero(p) ? '(WhatsApp no lo mandó: escríbelo)' : '(corrígelo si está mal)'}</span>
          <CampoTelefono actual={p.cliente_telefono} avisar={avisar} alGuardar={recargar} />
        </div>
      )}
      <button type="button" onClick={alCerrar} className="px-3 py-1.5 rounded-lg border border-stone-300 bg-white text-sm font-bold text-stone-800 hover:bg-stone-50">Cerrar</button>
    </div>
  )
}

/** Un pedido encontrado con el buscador: en qué hoja está y cómo va. */
interface Hallado { pedido: PedidoBloque; hoja: string; lugar: string; estado: 'salio' | 'empacado' | 'falta' }

/**
 * 🔎 Buscador chico de Empaque (30/11, pedido de Jesús): para cuando no se halla un cliente o un pedido entre las hojas.
 * Es un cuadrito en el encabezado; los resultados salen flotando debajo, sin mover la pantalla. Busca en los pedidos de
 * hoy (también los que ya salieron) por nombre, teléfono, número de pedido, lugar, comida o nota. Al tocar uno se marca
 * su lugar y el renglón se ilumina. Si no está, ofrece buscarlo en Hoy, que también busca en los chats sin pedido.
 */
function Buscador({ hallar, alElegir, alBuscarEnHoy }: {
  hallar: (texto: string) => Hallado[]; alElegir: (h: Hallado) => void; alBuscarEnHoy: (texto: string) => void
}) {
  const [texto, setTexto] = useState('')
  const buscando = texto.trim().length >= 2
  const hallados = buscando ? hallar(texto) : []
  const MAXIMO = 8
  return (
    <div className="relative">
      <input value={texto} onChange={e => setTexto(e.target.value)} type="search" aria-label="Buscar un pedido de hoy"
        placeholder="🔎 Buscar pedido" onKeyDown={e => { if (e.key === 'Escape') setTexto('') }}
        className="w-40 focus:w-56 transition-[width] px-3 py-2 rounded-xl border border-stone-300 bg-white text-base text-stone-900 placeholder:text-stone-400" />
      {buscando && (
        <div className="absolute right-0 top-full z-30 mt-1 w-[24rem] max-w-[92vw] max-h-[70vh] overflow-y-auto rounded-xl border border-stone-300 bg-white p-1 shadow-xl">
          {hallados.slice(0, MAXIMO).map(h => {
            const p = h.pedido
            return (
              <button key={p.id} type="button" onClick={() => { alElegir(h); setTexto('') }}
                className="block w-full rounded-lg px-2 py-1.5 text-left hover:bg-orange-50">
                <span className="block text-base font-bold leading-tight text-stone-900">
                  {nombreCliente(p)} <span className="font-normal text-stone-500">· #{p.folio} · 📍 {h.lugar}</span>
                </span>
                <span className="block truncate text-sm text-stone-600">
                  {claveDelPedido(p).map(l => `${l.cantidad > 1 ? `${l.cantidad}× ` : ''}${l.para ? `${l.para}: ` : ''}${l.texto}`).join(' · ')}
                </span>
                <span className={`text-xs font-bold ${h.estado === 'falta' ? 'text-orange-700' : 'text-green-700'}`}>
                  {h.estado === 'salio' ? '🚚 Ya salió' : h.estado === 'empacado' ? '✓ Ya empacado' : 'Falta empacar'}
                </span>
              </button>
            )
          })}
          {hallados.length > MAXIMO && <p className="px-2 py-1 text-xs text-stone-500">y {hallados.length - MAXIMO} más: escribe otra palabra</p>}
          {hallados.length === 0 && (
            <div className="px-2 py-1.5">
              <p className="text-sm text-stone-700">Ningún pedido de hoy dice eso.</p>
              <button type="button" onClick={() => alBuscarEnHoy(texto.trim())} className="mt-1 text-sm font-bold text-orange-700 underline">
                Buscarlo en Hoy (también en los chats)
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function PantallaEmpaque() {
  const router = useRouter()
  const { perfil } = useSesion()
  const zona = perfil.zona_horaria
  const { pedidos, sedes, cargando, recargar } = usePedidosDelDia(zona, 'kds_empaque')
  // Los lugares que la dueña marcó para ver (ninguno al abrir). Se recuerdan en este aparato todo el día: cambiar de
  // pestaña no los desmarca; una hoja solo se quita cuando ella la desmarca
  const hoy = hoyLocal(zona)
  const marcados = useMarcados('empaque', hoy)
  const todos = marcados.todos
  const [tocando, setTocando] = useState<string[]>([])
  // Lo último que se marcó como "ya salió", para poder deshacerlo al momento
  const [ultimo, setUltimo] = useState<{ pedidos: PedidoBloque[]; texto: string; claves: string[] } | null>(null)
  // El renglón que se está corrigiendo aquí mismo (nombre, lugar o teléfono de quien pidió)
  const [corrigiendo, setCorrigiendo] = useState<string | null>(null)
  const { avisar, aviso } = useAviso()
  // Pedidos de última hora que nadie ha visto: el botón de su lugar parpadea
  const ultimaHora = useUrgentes(pedidos, sedes, zona)
  // Ver lo que ya salió (para revisarlo o regresarlo a su hoja si se marcó por error)
  const [verSalidos, setVerSalidos] = useState(false)
  const [regresando, setRegresando] = useState(false)
  // A quién ya se le avisó hoy por WhatsApp que baje por su pedido (botón "📣 Avisar que bajen")
  const { avisados, consultar: consultarAvisados } = useAvisados()

  const lugares = useMemo(() => sedes.filter(s => s.activa && !esPorConfirmar(s)).sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')), [sedes])

  // Una hoja por lugar con lo que le falta salir (los botones conservan los lugares que ya salieron completos)
  const hojas = useMemo(
    () => agruparPorLugar(pedidos, sedes, zona).map(h => {
      const porSalir = enOrdenDeEmpaque(h.pedidos.filter(p => p.estado !== 'ENTREGADO'))
      // Le falta empacar: tiene algún pedido sin salir con una comida sin tachar (o que no trae nada que tachar)
      const falta = porSalir.some(p => {
        const comidas = claveDelPedido(p).filter(l => l.itemIds.length > 0)
        return comidas.length === 0 || comidas.some(l => l.estado !== 'empacado')
      })
      return { ...h, porSalir, falta, resumen: resumenDeEmpaque(porSalir), salidos: h.pedidos.filter(p => p.estado === 'ENTREGADO'), cocina: cocinaDe(porSalir) }
    })
      // Primero los lugares que MÁS piden hoy (no por hora): así los grandes (ACME, Kiosko, Notaría, LMN) quedan juntos
      // arriba y los de uno o dos pedidos al final. Lo que no tiene lugar sigue yendo primero; si empatan, el que sale antes
      .sort((a, b) => Number(b.porConfirmar) - Number(a.porConfirmar) || b.pedidos.length - a.pedidos.length
        || (a.hora ?? '99:99').localeCompare(b.hora ?? '99:99') || a.sedeNombre.localeCompare(b.sedeNombre, 'es')),
    [pedidos, sedes, zona])
  // Marcar desde aquí lo que se pidió a cocina (igual que en Comandas), sin salir de Empaque
  const [pidiendo, setPidiendo] = useState(false)

  // Para que SE NOTE al empacar (25/11): el renglón de la persona recién empacada se ilumina y se desliza hacia afuera
  // (`saliendo`) antes de bajar a "Ya empacados", donde llega con un destello verde (`llegando`)
  const [saliendo, setSaliendo] = useState<string[]>([])
  const [llegando, setLlegando] = useState<string[]>([])
  const destello = (clave: string) => {
    setLlegando(prev => [...prev, clave])
    setTimeout(() => setLlegando(prev => prev.filter(k => k !== clave)), 2500)
  }

  // Un lugar que queda TODO empacado se quita solo de la vista (pedido de Jesús, 25/11): su hoja se ilumina un momento
  // (`terminando`) y se desmarca; queda un aviso para marcar que ya salió o volver a verlo. Solo al PASAR de "le falta"
  // a "todo empacado": si después se vuelve a marcar a mano, se queda a la vista
  const [terminando, setTerminando] = useState<string[]>([])
  const [terminado, setTerminado] = useState<{ claves: string[]; texto: string } | null>(null)
  const leFaltaba = useRef<Map<string, boolean> | null>(null)
  const { todos: verTodo, claves: clavesMarcadas, quitar: quitarLugares } = marcados
  useEffect(() => {
    if (cargando) return
    const antes = leFaltaba.current
    leFaltaba.current = new Map(hojas.map(h => [h.clave, h.falta]))
    if (!antes) return
    const listas = hojas.filter(h => antes.get(h.clave) === true && !h.falta && h.porSalir.length > 0
      && (verTodo || clavesMarcadas.includes(h.clave)))
    if (listas.length === 0) return
    const claves = listas.map(h => h.clave)
    const texto = listas.map(h => (h.porConfirmar ? 'los pedidos sin lugar' : lugarCorto(h.sedeNombre))).join(' y ')
    setTimeout(() => setTerminando(prev => [...new Set([...prev, ...claves])]), 0)
    // Los temporizadores no se cancelan si la pantalla se vuelve a dibujar: la hoja se quita de todos modos
    const todas = hojas.filter(h => h.porSalir.length + h.salidos.length > 0).map(h => h.clave)
    setTimeout(() => {
      quitarLugares(claves, todas)
      setTerminando(prev => prev.filter(k => !claves.includes(k)))
      setTerminado({ claves, texto })
    }, 2000)
  }, [hojas, cargando, verTodo, clavesMarcadas, quitarLugares])

  async function yaPedi(lado: LadoDeCocina, lugar: string) {
    if (!lado.idsFalta.length || pidiendo) return
    setPidiendo(true)
    const n = await ponerEstado(lado.idsFalta, 'PEDIDO', 'PENDIENTE')
    setPidiendo(false)
    avisar(n === null ? 'No se pudo guardar. Revisa el internet y vuelve a tocar.' : `Quedó como pedido a cocina: ${lado.corto} de ${lugar} (${suma(lado.falta)})`, n === null ? 'error' : 'ok')
    recargar()
  }

  async function regresarAFaltaPedir(lado: LadoDeCocina, lugar: string) {
    if (!lado.idsPedido.length || pidiendo) return
    setPidiendo(true)
    const n = await ponerEstado(lado.idsPedido, 'PENDIENTE', 'PEDIDO')
    setPidiendo(false)
    avisar(n === null ? 'No se pudo regresar. Revisa el internet y vuelve a tocar.' : `Regresó a "falta pedir": ${lado.corto} de ${lugar}`, n === null ? 'error' : 'ok')
    recargar()
  }
  const porSalir = hojas.reduce((s, h) => s + h.porSalir.length, 0)
  const yaSalieron = hojas.reduce((s, h) => s + h.salidos.length, 0)

  // Buscador: los pedidos de hoy que dicen eso, en cualquier hoja (también los que ya salieron)
  const hallar = (texto: string): Hallado[] => hojas.flatMap(h => {
    const lugar = h.porConfirmar ? 'Sin lugar' : lugarCorto(h.sedeNombre)
    return h.pedidos.filter(p => coincide(p, texto, h.porConfirmar ? 'sin lugar por acomodar' : h.sedeNombre)).map(p => {
      const comidas = claveDelPedido(p).filter(l => l.itemIds.length > 0)
      const estado: Hallado['estado'] = p.estado === 'ENTREGADO' ? 'salio' : comidas.length > 0 && comidas.every(l => l.estado === 'empacado') ? 'empacado' : 'falta'
      return { pedido: p, hoja: h.clave, lugar, estado }
    })
  })
  // Al elegir uno se marca su lugar (sin quitar los que ya se veían) y su renglón se ilumina y queda a la vista
  function verHallado(h: Hallado) {
    setVerSalidos(false)
    if (!todos) marcados.marcar([h.hoja])
    if (h.estado === 'salio') {
      avisar(`El pedido #${h.pedido.folio} de ${nombreCliente(h.pedido)} ya salió: está al pie de la hoja de ${h.lugar}, en "Ya salieron".`)
      return
    }
    const renglones = [0, 1, 2, 3, 4, 5].map(i => `${h.pedido.id}|${i}`)
    renglones.forEach(destello)
    setTimeout(() => document.getElementById(`renglon-${renglones[0]}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 250)
  }

  const activas = todos ? hojas : hojas.filter(h => marcados.claves.includes(h.clave))
  const algoMarcado = todos || activas.length > 0
  const lesFalta = hojas.filter(h => h.falta)
  // Un lugar se sigue viendo aunque ya haya salido todo: lo salido queda abajo, tachado, para poder regresarlo
  // Los pedidos que NO se sabe a dónde van salen siempre, aunque no se haya marcado nada: hay que acomodarlos
  const aLaVista = hojas.filter(h => (activas.includes(h) && h.porSalir.length + h.salidos.length > 0) || (h.porConfirmar && h.porSalir.length > 0))

  /**
   * Tacha (o destacha) una comida. `renglon`: la clave del renglón de esa persona; `efecto`: 'sale' si con esta comida
   * la persona queda toda empacada (su renglón baja a "Ya empacados"), 'regresa' si al destachar vuelve arriba.
   */
  async function tachar(l: LineaComida, renglon?: string, efecto?: 'sale' | 'regresa' | null) {
    setTocando(prev => [...prev, l.clave])
    // Desde ya: en cuanto la base confirme, el renglón se anima donde está en vez de brincar de golpe
    if (renglon && efecto === 'sale') setSaliendo(prev => [...prev, renglon])
    let n: number | null
    if (l.estado === 'empacado') {
      // Destachar la regresa a como estaba antes de tacharla: "ya pedida" si se había pedido a cocina; si no (o no se
      // sabe), a "falta pedir", para que vuelva a salir en Comandas y no se quede sin pedir
      const antes = estadoAntesDeTachar(hoy)
      const aPedido = l.itemIds.filter(id => antes[id] === 'PEDIDO'), aPendiente = l.itemIds.filter(id => antes[id] !== 'PEDIDO')
      const [a, b] = await Promise.all([aPedido.length ? ponerEstado(aPedido, 'PEDIDO') : 0, aPendiente.length ? ponerEstado(aPendiente, 'PENDIENTE') : 0])
      n = a === null || b === null ? null : a + b
    } else {
      recordarAntesDeTachar(hoy, l.itemIds, l.estado === 'pedido' ? 'PEDIDO' : 'PENDIENTE')
      n = await ponerEstado(l.itemIds, 'LISTO')
    }
    if (n === null) avisar('No se pudo guardar. Revisa el internet y vuelve a tocar.', 'error')
    setTocando(prev => prev.filter(k => k !== l.clave))
    await recargar()
    if (!renglon || !efecto) return
    if (efecto === 'regresa' || n === null) {
      setSaliendo(prev => prev.filter(k => k !== renglon))
      if (n !== null) destello(renglon)
      return
    }
    // Ya está tachado en pantalla: se desliza hacia afuera y luego aparece abajo, en "Ya empacados", con su destello
    setTimeout(() => {
      setSaliendo(prev => prev.filter(k => k !== renglon))
      destello(renglon)
    }, 900)
  }

  /** `clave`: la hoja desde la que se marcó; se ilumina en verde y se quita sola de la vista, igual que al empacar todo. */
  async function salioTodo(lista: PedidoBloque[], lugar: string, clave?: string) {
    const ok = await marcarSalida(lista, true)
    if (ok) {
      setUltimo({ pedidos: lista, texto: `${plural(lista.length, 'pedido', 'pedidos')} de ${lugar}`, claves: clave ? [clave] : [] })
      if (clave) {
        const todas = hojas.filter(h => h.porSalir.length + h.salidos.length > 0).map(h => h.clave)
        setTerminando(prev => [...prev, clave])
        setTimeout(() => {
          marcados.quitar([clave], todas)
          setTerminando(prev => prev.filter(k => k !== clave))
        }, 2000)
      }
    } else avisar('No se pudo guardar', 'error')
    recargar()
  }

  async function deshacerSalida() {
    if (!ultimo) return
    const ok = await marcarSalida(ultimo.pedidos, false)
    avisar(ok ? `Regresaron a la hoja: ${ultimo.texto}` : 'No se pudo regresar', ok ? 'ok' : 'error')
    // Lo regresado se vuelve a ver: su lugar queda marcado otra vez
    if (ok && ultimo.claves.length) marcados.marcar(ultimo.claves)
    setUltimo(null)
    recargar()
  }

  /** Regresa a su hoja pedidos que ya se habían marcado como salidos (quedan como estaban: lo tachado sigue tachado). */
  async function regresarALaHoja(lista: PedidoBloque[], texto: string) {
    if (!lista.length || regresando) return
    setRegresando(true)
    const ok = await marcarSalida(lista, false)
    setRegresando(false)
    avisar(ok ? `Regresó a la hoja: ${texto}` : 'No se pudo regresar. Revisa el internet y vuelve a tocar.', ok ? 'ok' : 'error')
    setUltimo(null)
    // Si ya no queda nada salido, se vuelve a las hojas
    if (ok && lista.length >= yaSalieron) setVerSalidos(false)
    // Lo regresado se ve en su hoja: ese lugar queda marcado
    if (ok) marcados.marcar(hojas.filter(h => h.salidos.some(p => lista.includes(p))).map(h => h.clave))
    recargar()
  }

  async function ponerLugar(p: PedidoBloque, sedeId: string) {
    if (!sedeId) return
    const ok = await asignarLugar(p, sedeId)
    avisar(ok ? 'Lugar asignado' : 'No se pudo asignar el lugar', ok ? 'ok' : 'error')
    recargar()
  }

  /**
   * Un pedido: un renglón por PERSONA (de quién es cada comida) y, a la derecha, sus comidas (para tachar) y sus extras.
   * Si se pidió desde el número de otra persona sale la nota "📱 desde el número de …", para rastrearlo.
   */
  const pedido = ({ pedido: p, parte, primera, otroPedido }: RenglonDeEmpaque, horaHoja: string | null, sinLugar: boolean) => {
    // `primera`: lo que es de todo el pedido (lugar, avisos) va solo en su primer renglón
    const lineas = parte.lineas
    const deCocina = lineas.filter(l => l.itemIds.length > 0)
    const todoHecho = deCocina.length > 0 && deCocina.every(l => l.estado === 'empacado')
    const quien = parte.persona === 'Sin nombre' ? quienPide(p) : parte.persona
    const otraHora = horaPropia(p, horaHoja, zona)
    // Sin los avisos del agua ni los de "no dijo sopa / arroz": esos se revisan en Hoy; aquí la clave dice "sin sopa"
    const revisar = avisosParaMostrar(p.notas, true)
    const saleAhora = saliendo.includes(parte.clave) // Recién empacado: todavía se ve arriba, deslizándose hacia afuera
    const renglon = (
      // Un renglón del cuaderno: el nombre a la izquierda y su clave a la derecha. No se parte entre dos columnas
      <li key={parte.clave} id={`renglon-${parte.clave}`} className={`break-inside-avoid px-3 py-1.5 border-b border-stone-200 grid grid-cols-[minmax(0,8rem)_minmax(0,1fr)] gap-x-2 ${
        todoHecho && saleAhora ? 'renglon-saliendo' : llegando.includes(parte.clave) ? 'renglon-llegando' : todoHecho ? 'bg-stone-50' : ''}`}>
        <div className="min-w-0">
          <p title={quien} className={`text-xl font-black leading-tight line-clamp-2 ${todoHecho ? 'line-through text-stone-400' : 'text-stone-900'}`}>{quien}</p>
          {primera && otroPedido && <p className="text-sm font-black text-violet-800">➕ Otro pedido suyo · #{p.folio}</p>}
          {primera && ultimaHora.pedidos.has(p.id) && <p className="text-sm font-black text-red-700">🚨 Pedido de última hora</p>}
          {primera && !todoHecho && sinNumero(p) && <p className="text-sm font-bold text-sky-800">📵 Sin número</p>}
          {primera && (
            // Corregir aquí mismo a quien pidió: su nombre, a dónde va o su teléfono (antes había que ir a Hoy)
            <button type="button" onClick={() => setCorrigiendo(corrigiendo === parte.clave ? null : parte.clave)} aria-expanded={corrigiendo === parte.clave}
              title="Corregir el nombre, el lugar o el teléfono de quien pidió"
              className={`mt-0.5 px-1.5 py-0.5 rounded-md border text-xs font-bold ${corrigiendo === parte.clave ? 'border-sky-500 bg-sky-100 text-sky-900' : 'border-stone-300 bg-white text-stone-600 hover:bg-stone-50'}`}>
              ✏️ Corregir
            </button>
          )}
          {parte.desde && <p className="text-sm font-semibold text-sky-800">📱 desde el número de {parte.desde}</p>}
          {otraHora && <p className="text-sm font-bold text-sky-800">🕑 a las {horaBonita(otraHora)}</p>}
          {p.estado_pago === 'PAGADO' && <p className="text-sm font-bold text-green-700">✔ Pagado</p>}
          {primera && avisados[p.id] && <p className="text-sm font-bold text-sky-800">📣 Avisado {horaBonita(avisados[p.id])}</p>}
          {primera && sinLugar && (
            <select defaultValue="" onChange={e => ponerLugar(p, e.target.value)} aria-label={`Lugar del pedido de ${nombreCliente(p)}`}
              className="mt-1 w-full px-2 py-1.5 rounded-lg border border-red-300 bg-white text-base font-semibold">
              <option value="" disabled>📍 ¿A dónde va?</option>
              {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
            </select>
          )}
        </div>
        <div className="min-w-0">
          <ul>
            {lineas.map(l => {
              const hecho = l.estado === 'empacado'
              const texto = (
                <span className={`text-xl leading-snug ${hecho ? 'line-through text-stone-400' : 'text-stone-900'}`}>
                  {l.cantidad > 1 && <strong>{l.cantidad} × </strong>}
                  {l.sopa !== null && l.guarnicion !== null
                    ? <Clave sopa={l.sopa} guarnicion={l.guarnicion} platillo={l.platillo ?? l.texto.split(' | ').pop() ?? l.texto} tenue={hecho} />
                    : l.texto}
                  {!hecho && l.nota && <span className="text-base font-semibold text-amber-800"> · {l.nota}</span>}
                  {l.estado === 'sin_pedir' && l.seCocina && <span className="text-base font-semibold text-amber-700"> · ⏳ sin pedir a cocina</span>}
                </span>
              )
              return l.itemIds.length === 0 ? (
                // Una comida a la que le falta el guisado: no hay qué tachar. (Los extras sí llevan su palomita)
                <li key={l.clave} className="py-0.5 pl-7">{texto}</li>
              ) : (
                <li key={l.clave} className={tocando.includes(l.clave) ? 'opacity-40' : ''}>
                  <label className="flex items-start gap-2 py-0.5 cursor-pointer rounded-lg hover:bg-orange-50">
                    <input type="checkbox" checked={hecho} disabled={tocando.includes(l.clave)}
                      onChange={() => tachar(l, parte.clave,
                        // Con esta comida la persona queda toda empacada → baja; si estaba toda empacada y se destacha → regresa
                        !hecho && deCocina.every(x => x === l || x.estado === 'empacado') ? 'sale' : hecho && todoHecho ? 'regresa' : null)}
                      aria-label={`${hecho ? 'Quitar la marca de empacado' : 'Marcar empacado'}: ${quien}, ${l.texto}`}
                      className="h-6 w-6 mt-1 shrink-0 accent-green-600 cursor-pointer" />
                    {texto}
                  </label>
                </li>
              )
            })}
          </ul>
          {primera && !todoHecho && revisar.map(l => <p key={l} className="text-sm font-semibold text-red-800">{l}</p>)}
        </div>
        {corrigiendo === parte.clave && (
          <Corregir key={`${p.id}|${p.cliente_telefono}|${p.sede_id}`} pedido={p} lugares={lugares} avisar={avisar} recargar={recargar}
            ponerLugar={sedeId => ponerLugar(p, sedeId)} alCerrar={() => setCorrigiendo(null)} />
        )}
      </li>
    )
    // Mientras se desliza hacia afuera sigue contando como pendiente, para que no brinque de lugar a media animación
    return { hecho: todoHecho && !saleAhora, renglon }
  }

  /**
   * Los renglones de una hoja, juntos POR PLATILLO (25/11: "todos los de tortitas, luego los del bistec, los tacos
   * juntos"): primero los guisados del día y luego la carta, cada grupo con su letrero. Arriba lo que falta empacar y,
   * debajo de una rayita, lo que ya está tachado (24/11); al destachar, el renglón regresa a su grupo.
   */
  const renglonesDe = (porSalirDelLugar: PedidoBloque[], horaHoja: string | null, sinLugar: boolean) => {
    const grupos = gruposDeEmpaque(porSalirDelLugar).map(g => ({ ...g, hechas: g.renglones.map(r => pedido(r, horaHoja, sinLugar)) }))
    const hechos = grupos.flatMap(g => g.hechas.filter(r => r.hecho))
    return (
      <>
        {grupos.flatMap(g => {
          const faltan = g.hechas.filter(r => !r.hecho)
          if (faltan.length === 0) return []
          return [
            // El letrero del grupo no se queda solo al pie de una columna: va pegado a su primer renglón
            <li key={`grupo|${g.delDia}|${g.platillo}`} className="break-inside-avoid break-after-avoid px-3 py-0.5 bg-orange-50 border-b border-orange-200 text-sm font-black text-orange-900">
              {g.platillo === null ? '➕ Solo extras' : `${g.delDia ? '🍲' : '🔥'} ${g.platillo}`} · {faltan.length}
            </li>,
            ...faltan.map(r => r.renglon),
          ]
        })}
        {hechos.length > 0 && (
          <li key="ya-empacados" className="break-inside-avoid px-3 py-1 bg-green-50 border-b border-green-200 text-sm font-bold text-green-800">
            ✓ Ya empacados · {hechos.length}
          </li>
        )}
        {hechos.map(r => r.renglon)}
      </>
    )
  }

  return (
    <>
      <Encabezado titulo="Empaque" descripcion={porSalir === 0 ? 'No hay pedidos por salir.' : 'Marca los lugares que quieres ver (uno o varios) y ve tachando cada comida. Lo que marcas se queda aunque cambies de pestaña.'}>
        <Buscador hallar={hallar} alElegir={verHallado} alBuscarEnHoy={texto => { pedirBusquedaEnHoy(texto); router.push('/dashboard') }} />
        {(yaSalieron > 0 || verSalidos) && (
          <button onClick={() => setVerSalidos(v => !v)} aria-pressed={verSalidos} className={verSalidos ? estiloBoton.principal : estiloBoton.secundario}>
            {verSalidos ? '← Volver a lo que falta empacar' : `🚚 Ya salió (${yaSalieron})`}
          </button>
        )}
        <BotonComidasExtras zona={zona} negocio={perfil.negocio} avisar={avisar} />
        <button onClick={recargar} className={estiloBoton.secundario}>🔄 Actualizar</button>
      </Encabezado>

      <Urgentes pedidos={pedidos} sedes={sedes} zona={zona} avisar={avisar} recargar={recargar} />

      {ultimo && (
        <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 p-3 rounded-2xl bg-green-50 border border-green-300">
          <p className="text-base font-semibold text-green-900">🚚 Marcaste que ya salieron: {ultimo.texto}.</p>
          <span className="flex gap-2">
            <button onClick={deshacerSalida} className="px-4 py-2 rounded-xl border border-green-400 bg-white text-base font-bold text-green-900 hover:bg-green-100">↩ Deshacer</button>
            <button onClick={() => setUltimo(null)} className="px-3 py-2 rounded-xl text-base font-semibold text-green-900 hover:bg-green-100" aria-label="Quitar este aviso">✕</button>
          </span>
        </div>
      )}

      {terminado && (() => {
        // Lo que quedó empacado de esos lugares y todavía no se marca como salido
        const suyas = hojas.filter(h => terminado.claves.includes(h.clave))
        const porSalirDeEsos = suyas.flatMap(h => h.porSalir)
        return (
          <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 p-3 rounded-2xl bg-green-50 border-2 border-green-500">
            <p className="text-base font-bold text-green-900">✅ Ya está todo empacado de {terminado.texto}: se quitó de la vista.</p>
            <span className="flex flex-wrap gap-2">
              {porSalirDeEsos.length > 0 && !suyas.some(h => h.porConfirmar) && (
                <button onClick={() => { salioTodo(porSalirDeEsos, terminado.texto); setTerminado(null) }}
                  className="px-4 py-2 rounded-xl bg-green-700 text-base font-bold text-white hover:bg-green-800">🚚 Ya salió todo</button>
              )}
              <button onClick={() => { marcados.marcar(terminado.claves); setTerminado(null) }}
                className="px-4 py-2 rounded-xl border border-green-400 bg-white text-base font-bold text-green-900 hover:bg-green-100">👀 Volver a verlo</button>
              <button onClick={() => setTerminado(null)} className="px-3 py-2 rounded-xl text-base font-semibold text-green-900 hover:bg-green-100" aria-label="Quitar este aviso">✕</button>
            </span>
          </div>
        )
      })()}

      {cargando ? (
        <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>
      ) : hojas.length === 0 ? (
        <Vacio icono="🛍️" titulo="Nada por empacar" texto="Cuando entre un pedido aparece aquí, en la hoja de su lugar." />
      ) : verSalidos ? (
        yaSalieron === 0 ? (
          <Vacio icono="🚚" titulo="Todavía no ha salido nada" texto='Lo que marques con "Ya salió todo" aparece aquí y lo puedes regresar.' />
        ) : (
          <div className="space-y-6">
            <p className="text-base text-stone-600">Lo que ya marcaste como salido, por lugar. Si fue un error, regrésalo y vuelve a su hoja tal como estaba.</p>
            {hojas.filter(h => h.salidos.length > 0).map(h => {
              const lugar = h.porConfirmar ? 'los pedidos sin lugar' : lugarCorto(h.sedeNombre)
              return (
                <section key={h.clave} className="space-y-3">
                  <div className="px-4 py-3 rounded-2xl bg-stone-800 text-white flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-2xl font-black">
                      {h.porConfirmar ? '⚠ Sin lugar' : `📍 ${h.sedeNombre}`}
                      <span className="block text-base font-semibold text-stone-300">
                        {!h.porConfirmar && <>Salida {h.hora ? horaBonita(h.hora) : 'sin hora'} · </>}
                        {h.salidos.length === 1 ? '1 pedido ya salió' : `${h.salidos.length} pedidos ya salieron`}
                      </span>
                    </h2>
                    <button onClick={() => regresarALaHoja(h.salidos, `${plural(h.salidos.length, 'pedido', 'pedidos')} de ${lugar}`)} disabled={regresando}
                      className="px-4 py-2.5 rounded-xl bg-white text-base font-bold text-stone-900 hover:bg-stone-100 disabled:opacity-50">
                      ↩ Regresar todo lo de {lugar}
                    </button>
                  </div>
                  <ul className="bg-white rounded-2xl border-2 border-stone-200 overflow-hidden divide-y divide-stone-200">
                    {h.salidos.map(p => (
                      <li key={p.id} className="px-3 sm:px-4 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-xl font-bold text-stone-900 truncate">{quienPide(p)}</p>
                          <ul>
                            {claveDelPedido(p).map(l => (
                              <li key={l.clave} className="text-lg text-stone-600">
                                {l.para && <strong>{l.para}: </strong>}{l.cantidad > 1 && <strong>{l.cantidad} × </strong>}{l.texto}
                              </li>
                            ))}
                          </ul>
                        </div>
                        <button onClick={() => regresarALaHoja([p], `el pedido de ${quienPide(p)}`)} disabled={regresando}
                          className="shrink-0 self-start sm:self-center px-4 py-2 rounded-xl border-2 border-stone-300 bg-white text-base font-bold text-stone-900 hover:bg-stone-50 disabled:opacity-50">
                          ↩ Regresar a la hoja
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )
            })}
          </div>
        )
      ) : (
        // A la derecha (arriba en el celular), el recuadro fijo que se queda a la vista al bajar: primero lo que falta
        // pedir a cocina de cada lugar marcado (Comandas en chico) y luego lo que lleva hoy cada guisado
        <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_17rem] lg:gap-5 lg:items-start">
        <aside aria-label="Cocina de los lugares marcados y lo que lleva hoy"
          className="mb-5 lg:mb-0 lg:order-2 space-y-3 lg:sticky lg:top-32 lg:max-h-[calc(100vh-9rem)] lg:overflow-y-auto">
          {aLaVista.filter(h => h.porSalir.length > 0).map(h => {
            const lugar = h.porConfirmar ? 'Sin lugar' : lugarCorto(h.sedeNombre)
            return (
              <CuadroDeCocina key={h.clave} lugar={lugar} lados={h.cocina} ocupado={pidiendo}
                alPedir={l => yaPedi(l, lugar)} alRegresar={l => regresarAFaltaPedir(l, lugar)} />
            )
          })}
          <LlevaHoy pedidos={pedidos} fijo={false} />
        </aside>
        <div className="space-y-3 min-w-0">
          {/* Los lugares de hoy, en el orden en que salen: se marcan los que se van a empacar (uno o varios juntos) */}
          <nav aria-label="Lugares que se van a empacar" className="flex flex-wrap gap-2">
            {hojas.map(h => {
              const activo = activas.some(a => a.clave === h.clave)
              const faltan = h.porSalir.length
              const deUltimaHora = !!h.sede && ultimaHora.lugaresSinVer.has(h.sede.id)
              return (
                <button key={h.clave} type="button" onClick={() => marcados.alternar(h.clave)} aria-pressed={activo}
                  className={`px-4 py-2.5 rounded-xl border-2 text-left leading-tight transition-colors ${deUltimaHora ? 'aro-vivo ' : ''}${
                    activo ? 'bg-orange-600 border-orange-600 text-white'
                      : faltan === 0 ? 'bg-stone-100 border-stone-200 text-stone-400 hover:bg-stone-200'
                        : !h.falta ? 'bg-green-50 border-green-300 text-green-900 hover:bg-green-100'
                          : h.porConfirmar ? 'bg-red-50 border-red-300 text-red-900 hover:bg-red-100'
                            : 'bg-white border-stone-300 text-stone-800 hover:bg-stone-50'}`}>
                  <span className="block text-sm font-semibold">{h.porConfirmar ? 'Sin lugar' : h.hora ? horaBonita(h.hora) : 'Sin hora'}</span>
                  <span className="block text-lg font-bold">{h.porConfirmar ? '⚠ Por acomodar' : lugarCorto(h.sedeNombre)}</span>
                  <span className="block text-sm font-semibold">{faltan === 0 ? '✓ Ya salió' : !h.falta ? `✓ Empacado · ${plural(faltan, 'pedido', 'pedidos')}` : plural(faltan, 'pedido', 'pedidos')}</span>
                  {deUltimaHora && <span className="block text-sm font-black">🚨 Pedido de última hora</span>}
                </button>
              )
            })}
            {hojas.length > 1 && (
              <button type="button" onClick={() => marcados.verTodos(!todos)} aria-pressed={todos}
                className={`px-4 py-2.5 rounded-xl border-2 text-left leading-tight transition-colors ${
                  todos ? 'bg-stone-800 border-stone-800 text-white' : 'bg-white border-stone-300 text-stone-800 hover:bg-stone-50'}`}>
                <span className="block text-sm font-semibold">Ver</span>
                <span className="block text-lg font-bold">Todos los lugares</span>
                <span className="block text-sm font-semibold">{plural(porSalir, 'pedido', 'pedidos')}</span>
              </button>
            )}
          </nav>

          {/* Atajos: marcar de un toque lo que falta por empacar, o quitar todas las marcas */}
          {(lesFalta.length > 0 || algoMarcado) && (
            <div className="flex flex-wrap items-center gap-2">
              {lesFalta.length > 0 && (
                <button type="button" onClick={() => marcados.soloEstos(lesFalta.map(h => h.clave))} className="px-5 py-3 rounded-xl border-2 border-yellow-500 bg-yellow-300 text-lg font-black text-stone-900 shadow-sm hover:bg-yellow-400">
                  ☑ Marcar los que faltan por empacar ({lesFalta.length})
                </button>
              )}
              {algoMarcado && (
                <button type="button" onClick={marcados.desmarcarTodo} className="px-5 py-3 rounded-xl border-2 border-green-700 bg-green-600 text-lg font-black text-white shadow-sm hover:bg-green-700">
                  ✕ Desmarcar todos
                </button>
              )}
              {/* Avisar por WhatsApp que bajen: solo a quien pidió hoy en los lugares marcados (también lo que ya salió:
                  el aviso se manda cuando el repartidor ya llegó). Los que no tienen lugar no cuentan */}
              <AvisarQueBajen avisados={avisados} avisar={avisar} alMandar={consultarAvisados}
                lugares={activas.filter(h => !h.porConfirmar && h.porSalir.length + h.salidos.length > 0)
                  .map(h => ({ nombre: lugarCorto(h.sedeNombre), pedidos: [...h.porSalir, ...h.salidos] }))} />
            </div>
          )}

          <LeyendaClave sopas={sopasDelDia(pedidos)} />

          {aLaVista.length === 0 && (
            <Vacio icono={porSalir === 0 ? '✅' : '👆'} titulo={porSalir === 0 ? 'Ya salió todo' : lesFalta.length ? 'Marca los lugares que quieres ver' : 'Ya está todo empacado'}
              texto={`${porSalir === 0 ? 'No queda nada por empacar.' : lesFalta.length ? 'Toca arriba uno o varios lugares, o dilo con 🎤 Hablar ("ACME y papelería"). Se quedan marcados aunque cambies de pestaña.' : 'Toca un lugar arriba para verlo o marcar que ya salió.'}${yaSalieron > 0 ? ' Si algo se marcó por error, toca "🚚 Ya salió" arriba para verlo y regresarlo.' : ''}`} />
          )}

          {/* Las hojas marcadas van LADO A LADO, como las páginas del cuaderno: una columna por lugar (en una pantalla
              angosta se acomodan una debajo de otra). Si un lugar queda con mucho espacio, su lista se reparte sola en
              dos o tres columnas, para ver todo sin bajar por la pantalla. */}
          <div className="grid gap-3 items-start" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 21rem), 1fr))' }}>
          {aLaVista.map(h => {
            const comidas = h.porSalir.flatMap(p => claveDelPedido(p)).filter(l => l.itemIds.length > 0 && l.seCocina)
            const total = comidas.reduce((s, l) => s + l.cantidad, 0)
            const empacadas = comidas.filter(l => l.estado === 'empacado').reduce((s, l) => s + l.cantidad, 0)
            const lugar = h.porConfirmar ? 'los pedidos sin lugar' : lugarCorto(h.sedeNombre)
            return (
              <section key={h.clave} className={`min-w-0 rounded-2xl border-2 bg-white overflow-hidden ${terminando.includes(h.clave) ? 'hoja-terminando border-green-600' : 'border-stone-300'}`}>
                <div className={`px-3 py-2 text-white flex flex-wrap items-center justify-between gap-2 ${h.porConfirmar ? 'bg-amber-700' : 'bg-stone-800'}`}>
                  <h2 className="min-w-0 text-xl font-black leading-tight">
                    {h.porConfirmar ? '⚠ Falta saber a dónde van' : `📍 ${lugarCorto(h.sedeNombre)}`}
                    <span className="block text-sm font-semibold text-stone-300">
                      {!h.porConfirmar && <>Sale {h.hora ? horaBonita(h.hora) : 'sin hora'} · </>}
                      {h.porSalir.length === 0 ? '✓ Ya salió todo' : <>{plural(h.porSalir.length, 'pedido', 'pedidos')} · {plural(total, 'comida', 'comidas')}{empacadas > 0 && <> · {empacadas} ya empacadas</>}</>}
                      {h.salidos.length > 0 && h.porSalir.length > 0 && <> · {h.salidos.length} ya {h.salidos.length === 1 ? 'salió' : 'salieron'}</>}
                    </span>
                  </h2>
                  {!h.porConfirmar && h.porSalir.length > 0 && (
                    <button onClick={() => salioTodo(h.porSalir, lugar, h.clave)} title={`Marcar que ya salió todo lo de ${lugar}`}
                      className="shrink-0 px-3 py-1.5 rounded-xl bg-white text-base font-bold text-stone-900 hover:bg-stone-100">
                      🚚 Ya salió todo
                    </button>
                  )}
                </div>

                {h.porSalir.length > 0 && (
                  <>
                    {/* Lo que va en las bolsas de este lugar, ya sumado */}
                    <ul className="px-3 py-1.5 bg-stone-50 border-b-2 border-stone-200 text-base flex flex-wrap gap-x-4 gap-y-0.5">
                      <Renglon icono="🥣" titulo="Sopas" cuentas={h.resumen.sopas} />
                      <Renglon icono="🍚" titulo="Guarnición" cuentas={h.resumen.guarniciones} />
                      <Renglon icono="🥤" titulo="Aguas" cuentas={h.resumen.aguas} />
                      <Renglon icono="➕" titulo="Extras" cuentas={h.resumen.extras} />
                    </ul>

                    {/* Un renglón por persona, juntos los que empiezan con el mismo platillo. La lista se reparte en
                        columnas cuando la hoja es ancha (un solo lugar marcado en una pantalla grande) */}
                    <ul className="[column-width:21rem] [column-gap:0] [column-rule:2px_solid_var(--color-stone-300)]">
                      {renglonesDe(h.porSalir, h.hora, h.porConfirmar)}
                    </ul>
                  </>
                )}

                {/* Lo que ya salió de este lugar (marcado aquí o en Hoy): plegado para no quitar espacio; se abre para
                    verlo tachado y regresarlo. Si del lugar ya salió todo, va abierto */}
                {h.salidos.length > 0 && (
                  <details open={h.porSalir.length === 0 ? true : undefined} className="bg-stone-50 border-t-2 border-dashed border-stone-300">
                    <summary className="px-3 py-1.5 cursor-pointer text-base font-bold text-stone-600">
                      🚚 Ya {h.salidos.length === 1 ? 'salió 1 pedido' : `salieron ${h.salidos.length} pedidos`} · toca para ver o regresar
                    </summary>
                    {h.salidos.length > 1 && (
                      <div className="px-3 pb-1.5">
                        <button onClick={() => regresarALaHoja(h.salidos, `${plural(h.salidos.length, 'pedido', 'pedidos')} de ${lugar}`)} disabled={regresando}
                          className="px-3 py-1.5 rounded-xl border border-stone-300 bg-white text-base font-bold text-stone-900 hover:bg-stone-100 disabled:opacity-50">
                          ↩ Regresar todos
                        </button>
                      </div>
                    )}
                    <ul className="divide-y divide-stone-200 border-t border-stone-200">
                      {h.salidos.map(p => (
                        <li key={p.id} className="px-3 py-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                          <p className="min-w-0 text-base text-stone-400">
                            <span className="font-bold line-through">{quienPide(p)}</span>
                            <span className="line-through"> · {claveDelPedido(p).map(l => `${l.para ? `${l.para}: ` : ''}${l.cantidad > 1 ? `${l.cantidad} × ` : ''}${l.texto}`).join(' · ')}</span>
                          </p>
                          <button onClick={() => regresarALaHoja([p], `el pedido de ${quienPide(p)}`)} disabled={regresando}
                            className="shrink-0 px-3 py-1 rounded-xl border border-stone-300 bg-white text-base font-bold text-stone-900 hover:bg-stone-100 disabled:opacity-50">
                            ↩ Regresar
                          </button>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </section>
            )
          })}
          </div>
        </div>
        </div>
      )}

      {aviso}
    </>
  )
}
