'use client'

/**
 * Comandas: lo que hay que pedir a cocina, ya sumado, para copiarlo al papel (o imprimirlo).
 * Arriba se eligen los bloques (hora + lugar) que se quieren mandar: al abrir NO hay ninguno marcado, y lo que se marca
 * (con un toque o con una orden de voz) se queda aunque se cambie de pestaña (`lib/marcados.ts`). Abajo sale Plancha (la carta y los guisados del
 * día que se hacen en la plancha) y Guisados del día, cada platillo con su total y sus guarniciones:
 * Pechuga en crema 6 = 3 con arroz, 1 con espagueti, 2 con frijoles.
 * Al tocar "Ya pedí la plancha / los guisados" eso se quita de la vista: desde ahí solo sale lo NUEVO que falta pedir.
 * Imprimir la comanda (🖨) hace lo mismo sola: lo impreso queda como ya pedido, sin tocar los dos botones. Abajo se
 * elige el ancho del rollo de la impresora (58 u 80 mm); se recuerda en cada aparato.
 * "Ya pedido" muestra lo que ya se mandó, por la hora en que se pidió, y lo regresa si fue un error.
 * "↩ Regresar lo ya pedido de un lugar" (27/11): un botón por lugar regresa TODO lo ya pedido de ese lugar a "falta
 * pedir" y lo deja marcado para volver a imprimirlo (se pidió por error o se perdió el papel); trae Deshacer.
 * Las cocineras no usan el sistema: aquí lo marca la dueña.
 */
import { useMemo, useState } from 'react'
import { hoyLocal, useSesion } from '../../../lib/sesion'
import { useMarcados } from '../../../lib/marcados'
import { Bloque, ItemPedido, PedidoBloque, agruparEnBloques, comandasPorPlatillo, faltaPedir, horaDe, lineasDeComanda, vaACocina, vaAPlancha } from '../../../lib/bloques'
import { horaBonita, lugarCorto } from '../../../lib/sedes'
import { ponerEstado } from '../../../lib/estados'
import { AnchoTicket, guardarAnchoDelTicket, mandarALaImpresora, useAnchoDelTicket } from '../../../lib/imprimir'
import { usePedidosDelDia } from '../../../lib/pedidosDelDia'
import { Encabezado, Vacio, estiloBoton, useAviso } from '../../../components/ui'
import { DosLados, LADOS, Platillo, suma } from '../../../components/Acomodo'
import { Urgentes } from '../../../components/Urgentes'
import { useUrgentes } from '../../../lib/urgentes'
import { BotonComidasExtras } from '../../../components/ComidasExtras'

const plural = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`
const porciones = (pedidos: PedidoBloque[], cuenta: (i: ItemPedido) => boolean) =>
  pedidos.reduce((s, p) => s + p.items_pedido.filter(cuenta).reduce((t, i) => t + i.cantidad, 0), 0)
const nombreDeBloque = (b: Bloque) => (b.porConfirmar ? 'Sin lugar' : `${b.hora ? `${horaBonita(b.hora)} ` : ''}${lugarCorto(b.sedeNombre)}`)
/** "A, B y C". */
const enLista = (nombres: string[]) => (nombres.length <= 1 ? nombres.join('') : `${nombres.slice(0, -1).join(', ')} y ${nombres[nombres.length - 1]}`)

/** Lo que ya se pidió a cocina en un mismo toque: a qué hora, de qué lado y de qué lugares. */
interface Tanda { clave: string; cuando: string; hora: string | null; plancha: boolean; lugares: string[]; ids: string[]; porRegresar: string[]; pedidos: PedidoBloque[] }

export default function PantallaComandas() {
  const { perfil } = useSesion()
  const zona = perfil.zona_horaria
  const { pedidos, sedes, cargando, recargar } = usePedidosDelDia(zona, 'kds_comandas')
  const { avisar, aviso } = useAviso()
  // Pedidos de última hora que nadie ha visto: el botón de su bloque parpadea
  const ultimaHora = useUrgentes(pedidos, sedes, zona)
  // Los bloques marcados (hora + lugar): ninguno al abrir. Se recuerdan en este aparato todo el día, aunque se cambie
  // de pestaña. `todos` = "Todo lo que falta", sin marcar bloque por bloque
  const elegidos = useMarcados('comandas', hoyLocal(zona))
  const todos = elegidos.todos
  const [verPedido, setVerPedido] = useState(false)
  // Lo último que se marcó como pedido, para poder deshacerlo al momento
  const [ultimo, setUltimo] = useState<{ ids: string[]; texto: string; impreso?: boolean } | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const ancho = useAnchoDelTicket()

  // Lo que ya salió no se pide ni se regresa
  const vivos = useMemo(() => pedidos.filter(p => p.estado !== 'ENTREGADO'), [pedidos])
  const conCocina = useMemo(
    () => agruparEnBloques(vivos, sedes, zona)
      .map(b => ({ ...b, faltan: porciones(b.pedidos, faltaPedir), pedidas: porciones(b.pedidos, i => vaACocina(i) && !faltaPedir(i)) }))
      .filter(b => b.faltan + b.pedidas > 0),
    [vivos, sedes, zona])
  // Solo se ofrecen los bloques a los que les FALTA pedir algo. Lo que ya se pidió o ya se tachó en Empaque no vuelve a
  // salir (para no pedirlo dos veces): un bloque sin nada pendiente se quita de aquí y queda en "📋 Ya pedido"
  const bloques = useMemo(() => conCocina.filter(b => b.faltan > 0), [conCocina])
  const terminados = conCocina.length - bloques.length
  const marcados = useMemo(() => (todos ? [] : bloques.filter(b => elegidos.claves.includes(b.clave))), [todos, bloques, elegidos.claves])
  const nadaMarcado = !todos && marcados.length === 0
  const seleccion = useMemo(() => (todos ? vivos : marcados.flatMap(b => b.pedidos)), [todos, marcados, vivos])
  const totalPorPedir = porciones(vivos, faltaPedir)
  const totalPedido = porciones(vivos, i => vaACocina(i) && !faltaPedir(i))

  const lados = LADOS.map(l => ({ ...l, platillos: comandasPorPlatillo(seleccion, l.plancha) }))
  const deQue = marcados.length ? enLista(marcados.map(nombreDeBloque)) : 'todos los lugares'

  // Lo ya pedido, junto por el momento en que se pidió y por lado (sin la hora, por bloque)
  const tandas = useMemo(() => {
    const porClave = new Map<string, Tanda>()
    for (const b of agruparEnBloques(vivos, sedes, zona)) {
      for (const p of b.pedidos) {
        for (const i of p.items_pedido) {
          if (!vaACocina(i) || faltaPedir(i)) continue
          const plancha = vaAPlancha(i)
          // Un toque de "Ya lo pedí" deja la misma hora exacta en todo lo que marcó
          const cuando = i.pedido_cocina_at ?? null
          const clave = `${cuando ?? `sin-hora|${b.clave}`}|${plancha}`
          const t = porClave.get(clave) ?? { clave, cuando: cuando ?? '', hora: horaDe(cuando, zona), plancha, lugares: [], ids: [], porRegresar: [], pedidos: [] }
          t.ids.push(i.id)
          if (i.estado_preparacion === 'PEDIDO') t.porRegresar.push(i.id)
          if (!t.lugares.includes(nombreDeBloque(b))) t.lugares.push(nombreDeBloque(b))
          if (!t.pedidos.includes(p)) t.pedidos.push(p)
          porClave.set(clave, t)
        }
      }
    }
    // Lo último que se pidió, arriba
    return [...porClave.values()].sort((a, b) => b.cuando.localeCompare(a.cuando) || Number(b.plancha) - Number(a.plancha))
  }, [vivos, sedes, zona])

  /** `impreso`: se marcó solo al mandar la comanda a imprimir (el aviso lo dice). */
  async function yaLoPedi(plancha: boolean, corto: string, impreso = false) {
    const ids = seleccion.flatMap(p => p.items_pedido.filter(i => faltaPedir(i) && vaAPlancha(i) === plancha).map(i => i.id))
    const cuantas = porciones(seleccion, i => faltaPedir(i) && vaAPlancha(i) === plancha)
    if (!ids.length) return
    setOcupado(true)
    const n = await ponerEstado(ids, 'PEDIDO', 'PENDIENTE')
    setOcupado(false)
    if (n === null) {
      avisar(impreso ? `La comanda se mandó a imprimir, pero no se pudo marcar como pedida. Toca "Ya pedí ${corto}".` : 'No se pudo guardar. Revisa el internet y vuelve a tocar.', 'error')
    } else setUltimo({ ids, texto: `${plural(cuantas, 'porción', 'porciones')} de ${corto} (${deQue})`, impreso })
    recargar()
  }

  // Lo ya pedido a cocina (que todavía no se empaca) de cada lugar, para regresarlo si se marcó por error (27/11)
  const conPedido = useMemo(() => conCocina
    .map(b => ({ b, ids: b.pedidos.flatMap(p => p.items_pedido.filter(i => vaACocina(i) && i.estado_preparacion === 'PEDIDO').map(i => i.id)) }))
    .filter(x => x.ids.length > 0)
    .map(x => ({ ...x, porciones: porciones(x.b.pedidos, i => x.ids.includes(i.id)) })), [conCocina])
  // Lo último que se regresó por lugar, para poder deshacerlo
  const [regresado, setRegresado] = useState<{ ids: string[]; texto: string } | null>(null)

  /** Regresa TODO lo ya pedido de un lugar (plancha y guisados) a "falta pedir" y deja ese lugar marcado para verlo. */
  async function regresarLugar(b: Bloque, ids: string[]) {
    setOcupado(true)
    const n = await ponerEstado(ids, 'PENDIENTE', 'PEDIDO')
    setOcupado(false)
    if (n === null) { avisar('No se pudo regresar. Revisa el internet y vuelve a tocar.', 'error'); return }
    if (!todos) elegidos.marcar([b.clave])
    setUltimo(null)
    setVerPedido(false)
    setRegresado({ ids, texto: nombreDeBloque(b) })
    recargar()
  }

  async function deshacerRegreso() {
    if (!regresado) return
    setOcupado(true)
    const n = await ponerEstado(regresado.ids, 'PEDIDO', 'PENDIENTE')
    setOcupado(false)
    avisar(n === null ? 'No se pudo deshacer' : `Quedó otra vez como ya pedido: ${regresado.texto}`, n === null ? 'error' : 'ok')
    setRegresado(null)
    recargar()
  }

  async function regresar(ids: string[], texto: string) {
    if (!ids.length) return
    setOcupado(true)
    const n = await ponerEstado(ids, 'PENDIENTE', 'PEDIDO')
    setOcupado(false)
    avisar(n === null ? 'No se pudo regresar' : `Regresó a "falta pedir": ${texto}`, n === null ? 'error' : 'ok')
    setUltimo(null)
    recargar()
  }

  async function imprimir(plancha: boolean, estacion: string, corto: string) {
    const comanda = { titulo: marcados.length ? enLista(marcados.map(nombreDeBloque)) : 'Todo lo que falta', estacion, lineas: lineasDeComanda(seleccion, plancha) }
    setOcupado(true)
    const error = await mandarALaImpresora([comanda], perfil.negocio)
    setOcupado(false)
    if (error) {
      avisar(`🖨 No se imprimió: ${error}`, 'error')
      return
    }
    // Lo que se imprime queda como ya pedido, sin tener que tocar también "Ya pedí…" (el aviso verde trae Deshacer).
    // Si no se imprimió, no se marca nada.
    yaLoPedi(plancha, corto, true)
  }

  return (
    <>
      <Encabezado
        titulo="Comandas"
        descripcion={totalPorPedir === 0
          ? (totalPedido ? 'Ya está pedido todo a cocina.' : 'Hoy no hay nada que pedir a cocina.')
          : `${plural(totalPorPedir, 'porción', 'porciones')} por pedir a cocina${totalPedido ? ` · ${totalPedido} ya pedidas` : ''}`}
      >
        <button onClick={() => setVerPedido(v => !v)} aria-pressed={verPedido} className={verPedido ? estiloBoton.principal : estiloBoton.secundario}>
          {verPedido ? '← Volver a lo que falta pedir' : `📋 Ya pedido (${totalPedido})`}
        </button>
        {/* El mismo botón que en Empaque (27/11, pedido de Jesús): imprimir las comidas que se preparan de más */}
        <BotonComidasExtras zona={zona} negocio={perfil.negocio} avisar={avisar} />
        <button onClick={recargar} className={estiloBoton.secundario}>🔄 Actualizar</button>
      </Encabezado>

      <Urgentes pedidos={pedidos} sedes={sedes} zona={zona} avisar={avisar} recargar={recargar} />

      {ultimo && (
        <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 p-3 rounded-2xl bg-green-50 border border-green-300">
          <p className="text-base font-semibold text-green-900">
            {ultimo.impreso ? '🖨 Se mandó a imprimir y quedó como pedido a cocina' : '✅ Quedó como pedido a cocina'}: {ultimo.texto}.
            {ultimo.impreso && <span className="font-normal"> Si no se imprimió, toca Deshacer.</span>}
          </p>
          <span className="flex gap-2">
            <button onClick={() => regresar(ultimo.ids, ultimo.texto)} disabled={ocupado} className="px-4 py-2 rounded-xl border border-green-400 bg-white text-base font-bold text-green-900 hover:bg-green-100 disabled:opacity-50">
              ↩ Deshacer
            </button>
            <button onClick={() => setUltimo(null)} className="px-3 py-2 rounded-xl text-base font-semibold text-green-900 hover:bg-green-100" aria-label="Quitar este aviso">✕</button>
          </span>
        </div>
      )}

      {regresado && (
        <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 p-3 rounded-2xl bg-sky-50 border border-sky-300">
          <p className="text-base font-semibold text-sky-900">
            ↩ Regresó a &quot;falta pedir&quot; todo lo de {regresado.texto}: ya está marcado abajo para que lo veas y lo vuelvas a imprimir.
          </p>
          <span className="flex gap-2">
            <button onClick={deshacerRegreso} disabled={ocupado} className="px-4 py-2 rounded-xl border border-sky-400 bg-white text-base font-bold text-sky-900 hover:bg-sky-100 disabled:opacity-50">
              Deshacer
            </button>
            <button onClick={() => setRegresado(null)} className="px-3 py-2 rounded-xl text-base font-semibold text-sky-900 hover:bg-sky-100" aria-label="Quitar este aviso">✕</button>
          </span>
        </div>
      )}

      {/* ¿Se marcó algo como pedido por error o se perdió el papel? Regresar todo lo de un lugar con un toque */}
      {!cargando && !verPedido && conPedido.length > 0 && (
        <details className="mb-4 rounded-2xl border border-stone-300 bg-white">
          <summary className="cursor-pointer px-4 py-3 text-base font-bold text-stone-800">
            ↩ ¿Lo pediste por error o se perdió la comanda? Regresar lo ya pedido de un lugar
          </summary>
          <div className="px-4 pb-4 space-y-2">
            <p className="text-sm text-stone-600">Regresa a &quot;falta pedir&quot; la plancha y los guisados que ya pediste de ese lugar (lo que ya tachaste en Empaque no se toca). Luego lo puedes volver a imprimir.</p>
            <div className="flex flex-wrap gap-2">
              {conPedido.map(({ b, ids, porciones: n }) => (
                <button key={b.clave} type="button" onClick={() => regresarLugar(b, ids)} disabled={ocupado}
                  className="px-4 py-2.5 rounded-xl border-2 border-sky-300 bg-sky-50 text-left leading-tight text-sky-900 hover:bg-sky-100 disabled:opacity-50">
                  <span className="block text-sm font-semibold">{b.porConfirmar ? 'Sin lugar' : b.hora ? horaBonita(b.hora) : 'Sin hora'}</span>
                  <span className="block text-lg font-bold">↩ {b.porConfirmar ? 'Por acomodar' : lugarCorto(b.sedeNombre)}</span>
                  <span className="block text-sm font-semibold">{plural(n, 'porción ya pedida', 'porciones ya pedidas')}</span>
                </button>
              ))}
            </div>
          </div>
        </details>
      )}

      {cargando ? (
        <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>
      ) : verPedido ? (
        tandas.length === 0 ? (
          <Vacio icono="📋" titulo="Todavía no has pedido nada a cocina" texto='Elige los bloques, copia los totales y toca "Ya pedí la plancha" o "Ya pedí los guisados".' />
        ) : (
          <div className="space-y-6">
            <p className="text-base text-stone-600">Lo que ya se pidió a cocina, lo último arriba. Si marcaste algo por error, regrésalo y vuelve a salir en lo que falta pedir.</p>
            {tandas.map(t => {
              const lado = LADOS.find(l => l.plancha === t.plancha)!
              const platillos = comandasPorPlatillo(t.pedidos, t.plancha, false, i => t.ids.includes(i.id))
              return (
                <section key={t.clave} className="space-y-3">
                  <div className="px-4 py-3 rounded-2xl bg-stone-800 text-white flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-xl font-black">
                      {t.hora ? `Pedido a las ${horaBonita(t.hora)}` : 'Ya pedido'} · {lado.titulo} · {suma(platillos)}
                      <span className="block text-base font-semibold text-stone-300">{enLista(t.lugares)}</span>
                    </h2>
                    {t.porRegresar.length > 0 && (
                      <button onClick={() => regresar(t.porRegresar, `${lado.corto} de ${enLista(t.lugares)}`)} disabled={ocupado}
                        className="px-4 py-2 rounded-xl bg-white text-base font-bold text-stone-900 hover:bg-stone-100 disabled:opacity-50">
                        ↩ Regresar a falta pedir
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-start">
                    {platillos.map(p => <Platillo key={p.platillo} p={p} />)}
                  </div>
                </section>
              )
            })}
          </div>
        )
      ) : bloques.length === 0 ? (
        <Vacio icono={totalPedido ? '✅' : '🧾'} titulo={totalPedido ? 'Ya está pedido todo a cocina' : 'Hoy no hay nada que pedir a cocina'}
          texto={totalPedido ? 'Lo nuevo que entre aparece aquí solo. En "📋 Ya pedido" ves lo que ya mandaste o ya empacaste.' : 'Cuando entre un pedido aparece aquí solo, sumado con los demás.'} />
      ) : (
        <div className="space-y-5">
          {/* Los bloques de hoy, en el orden en que salen: se eligen los que se van a pedir juntos */}
          <nav aria-label="Bloques que se van a pedir a cocina" className="flex flex-wrap gap-2">
            <button type="button" onClick={() => elegidos.verTodos(!todos)} aria-pressed={todos}
              className={`px-4 py-2.5 rounded-xl border-2 text-left leading-tight transition-colors ${
                todos ? 'bg-orange-600 border-orange-600 text-white' : 'bg-white border-stone-300 text-stone-800 hover:bg-stone-50'}`}>
              <span className="block text-sm font-semibold">Ver</span>
              <span className="block text-lg font-bold">Todo lo que falta</span>
              <span className="block text-sm font-semibold">{totalPorPedir} por pedir</span>
            </button>
            {bloques.map(b => {
              const activo = !todos && elegidos.claves.includes(b.clave)
              const deUltimaHora = ultimaHora.bloquesSinVer.has(b.clave)
              return (
                <button key={b.clave} type="button" onClick={() => elegidos.alternar(b.clave)} aria-pressed={activo}
                  className={`px-4 py-2.5 rounded-xl border-2 text-left leading-tight transition-colors ${deUltimaHora ? 'aro-vivo ' : ''}${
                    activo ? 'bg-orange-600 border-orange-600 text-white'
                      : b.faltan === 0 ? 'bg-stone-100 border-stone-200 text-stone-400 hover:bg-stone-200'
                        : b.porConfirmar ? 'bg-red-50 border-red-300 text-red-900 hover:bg-red-100'
                          : 'bg-white border-stone-300 text-stone-800 hover:bg-stone-50'}`}>
                  <span className="block text-sm font-semibold">{b.porConfirmar ? 'Sin lugar' : b.hora ? horaBonita(b.hora) : 'Sin hora'}</span>
                  <span className="block text-lg font-bold">{b.porConfirmar ? '⚠ Por acomodar' : lugarCorto(b.sedeNombre)}</span>
                  <span className="block text-sm font-semibold">
                    {/* Sin rojo ni 🚨 por lo que falta de un bloque ya empezado: el rojo es solo para pedidos nuevos de última hora */}
                    {b.faltan === 0 ? '✓ Ya pedido' : `${b.faltan} por pedir${b.pedidas > 0 ? ` · ${b.pedidas} ya` : ''}`}
                  </span>
                  {deUltimaHora && <span className="block text-sm font-black">🚨 Pedido de última hora</span>}
                </button>
              )
            })}
          </nav>

          {terminados > 0 && (
            <p className="text-base text-stone-600">
              ✓ {plural(terminados, 'bloque ya no tiene', 'bloques ya no tienen')} nada por pedir (ya pedido o ya tachado en Empaque): {terminados === 1 ? 'está' : 'están'} en “📋 Ya pedido”.
            </p>
          )}

          {marcados.length > 0 && (
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-base font-semibold text-stone-700">
              Sumando: {deQue}. Toca otro bloque para agregarlo o quitarlo.
              <button type="button" onClick={elegidos.desmarcarTodo} className="px-3 py-1.5 rounded-xl border border-stone-300 bg-white text-base font-bold text-stone-900 hover:bg-stone-50">
                ✕ Desmarcar todos
              </button>
            </p>
          )}

          {nadaMarcado ? (
            <Vacio icono="👆" titulo={totalPorPedir === 0 ? 'Ya está pedido todo a cocina' : 'Marca los bloques que quieres pedir'}
              texto={totalPorPedir === 0
                ? 'Lo nuevo que entre aparece arriba, en su bloque. En "📋 Ya pedido" ves lo que ya mandaste.'
                : 'Toca arriba uno o varios bloques (o "Todo lo que falta"), o dilo con 🎤 Hablar ("ACME y papelería"). Se quedan marcados aunque cambies de pestaña.'} />
          ) : suma(lados[0].platillos) + suma(lados[1].platillos) === 0 ? (
            <Vacio icono="✅" titulo={marcados.length ? 'De estos bloques ya está pedido todo' : 'Ya está pedido todo a cocina'}
              texto='Lo nuevo que entre aparece aquí solo. En "📋 Ya pedido" ves lo que ya mandaste.' />
          ) : (
            <DosLados lados={lados.map(l => ({
              ...l,
              accion: (
                <div className="flex flex-wrap gap-2">
                  <button onClick={() => yaLoPedi(l.plancha, l.corto)} disabled={ocupado} className={estiloBoton.principal}>
                    ✅ Ya pedí {l.corto} ({suma(l.platillos)})
                  </button>
                  <button onClick={() => imprimir(l.plancha, l.estacion, l.corto)} disabled={ocupado} className={estiloBoton.secundario}
                    title={`Imprimir esta comanda y dejarla como ya pedida (${l.corto})`} aria-label={`Imprimir la comanda de ${l.corto} y dejarla como ya pedida`}>🖨</button>
                </div>
              ),
            }))} />
          )}

          {!nadaMarcado && suma(lados[0].platillos) + suma(lados[1].platillos) > 0 && (
            <p className="flex flex-wrap items-center gap-2 text-sm text-stone-600">
              🖨 Rollo de la impresora:
              {([58, 80] as AnchoTicket[]).map(a => (
                <button key={a} type="button" aria-pressed={ancho === a}
                  onClick={() => guardarAnchoDelTicket(a)}
                  className={`px-2.5 py-1 rounded-lg border text-sm font-bold ${ancho === a ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300 bg-white text-stone-800 hover:bg-stone-50'}`}>
                  {a} mm
                </button>
              ))}
            </p>
          )}
        </div>
      )}

      {aviso}
    </>
  )
}
