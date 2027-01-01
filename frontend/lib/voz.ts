/**
 * Órdenes de voz: entender lo que se le dijo al sistema y armar la respuesta con los pedidos de hoy. SIN inteligencia
 * artificial: el navegador convierte la voz en texto (gratis) y aquí se entiende con reglas, comparando lo dicho con los
 * lugares, las horas y los nombres que hay HOY. Como el dictado se equivoca con los nombres ("Sianya" por Zyanya,
 * "quiosco" por Kiosko), las palabras se comparan por cómo suenan y se tolera una o dos letras distintas.
 *
 * Lo que entiende:
 * - "pedidos de Biblioteca", "enséñame Notaría", "pedidos de las dos y media"  → los pedidos de ese lugar u hora
 * - "qué pidió Sara", "busca a Carlos Prado", "pedido de Amelia"               → lo que pidió esa persona
 * - "qué falta de Biblioteca", "qué falta para las tres", "qué falta"           → lo que falta por pedir, empacar o salir
 * - "abre empaque", "ve a comandas", "pantalla de hoy"                         → cambia de pantalla
 * - "resumen", "cuántos pedidos llevamos"                                      → todos los lugares del día
 *
 * Todo es de solo ver: una orden de voz nunca marca como pedido o empacado, ni cancela ni cambia ningún pedido.
 *
 * Desde el 23/11 la respuesta ya NO sale en una ventana: se cumple en la pantalla (`ordenDeVoz`): marca los lugares en
 * Empaque o los bloques en Comandas ("ACME y papelería", "agrega biblioteca", "quita Kiosko", "qué falta", "desmarca
 * todo") y a una persona la busca en Hoy. `interpretar` (la respuesta en lista de la ventana) quedó sin usar.
 */
import { Bloque, ItemPedido, LineaComida, PedidoBloque, agruparEnBloques, agruparPorLugar, claveDelPedido, comandasPorPlatillo, faltaPedir, nombreCliente, partesDelPedido } from './bloques'
import { Sede, horaBonita, lugarCorto } from './sedes'

export interface LineaDeVoz { texto: string; estado: 'falta pedir a cocina' | 'ya pedido a cocina' | 'empacado' | null }

export interface RenglonDeVoz {
  clave: string
  quien: string
  desde: string | null // "📱 desde el número de …"
  folio: number | null
  lugar: string
  hora: string | null
  salio: boolean
  lineas: LineaDeVoz[]
}

export interface SeccionDeVoz { titulo: string; nota: string; totales: string[]; renglones: RenglonDeVoz[] }

export type RespuestaDeVoz =
  | { tipo: 'lista'; entendido: string; secciones: SeccionDeVoz[]; vacio: string | null }
  | { tipo: 'ir'; entendido: string; ruta: string }
  | { tipo: 'no' }

/** Ejemplos que se muestran en la ventana (y cuando no se entendió). */
export const EJEMPLOS_DE_VOZ = ['ACME y papelería', 'Agrega Biblioteca', 'Quita Kiosko', 'Cuántos faltan para Notaría y de quién', 'Qué falta de Kiosko, la carta', 'Qué pidió Sara', 'Abre comandas']

// --- Comparar palabras por cómo suenan ---

const llano = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9:ñ ]/g, ' ').replace(/\s+/g, ' ').trim()

/** Cómo suena una palabra, más o menos: "Zyanya" y "Sianya" → "siania"; "quiosco" y "Kiosko" → "kiosko". */
export function sonido(palabra: string): string {
  return llano(palabra)
    .replace(/ñ/g, 'ni').replace(/qu(?=[ei])/g, 'k').replace(/qu/g, 'k').replace(/c(?=[ei])/g, 's').replace(/ch/g, 'x').replace(/c/g, 'k')
    .replace(/z/g, 's').replace(/v/g, 'b').replace(/ll/g, 'i').replace(/y/g, 'i').replace(/w/g, 'u').replace(/ph/g, 'f')
    .replace(/g(?=[ei])/g, 'j').replace(/h/g, '').replace(/uo/g, 'o').replace(/(.)\1+/g, '$1')
}

function distancia(a: string, b: string): number {
  const fila = Array.from({ length: b.length + 1 }, (_, j) => j)
  for (let i = 1; i <= a.length; i++) {
    let diagonal = fila[0]
    fila[0] = i
    for (let j = 1; j <= b.length; j++) {
      const arriba = fila[j]
      fila[j] = Math.min(fila[j] + 1, fila[j - 1] + 1, diagonal + (a[i - 1] === b[j - 1] ? 0 : 1))
      diagonal = arriba
    }
  }
  return fila[b.length]
}

/**
 * Qué tanto se parecen lo dicho y una palabra del sistema, perdonando cómo lo escribió el dictado:
 * 3 = suenan igual ("Sara"/"Sara", "quiosco"/"Kiosko") · 2 = una empieza como la otra ("Cris"/"Cristina") ·
 * 1 = casi igual, una o dos letras distintas ("Sara"/"Ara", "Cris"/"Gris") · 0 = no se parecen.
 * Con eso, si hay una que suena igual, las que solo se parecen no cuentan.
 */
export function parecido(dicho: string, palabra: string): number {
  const a = sonido(dicho), b = sonido(palabra)
  if (!a || !b) return 0
  if (a === b) return 3
  const corta = Math.min(a.length, b.length), larga = Math.max(a.length, b.length)
  if (corta >= 4 && (a.startsWith(b) || b.startsWith(a))) return 2
  return distancia(a, b) <= (larga >= 7 ? 2 : larga >= 4 ? 1 : 0) ? 1 : 0
}

/** ¿Lo dicho y la palabra del sistema son la misma, perdonando cómo lo escribió el dictado? */
export const sePareceA = (dicho: string, palabra: string) => parecido(dicho, palabra) > 0

/** Cuánto se parece lo dicho a un nombre (de lugar o de persona): por cada palabra dicha, su mejor parecido. */
const puntosDe = (dichas: string[], delNombre: string[]) => dichas.reduce((s, d) => s + Math.max(0, ...delNombre.map(w => parecido(d, w))), 0)

// Palabras de la orden que no son ni un lugar ni un nombre
const DE_RELLENO = new Set(('a al algo ahi ahora con cual cuales cuanto cuantos cuantas da dame de del dime donde el ella en ensena ensename es esta estan '
  + 'favor hay la las le lo los me mi muestra muestrame mostrar necesito para pedido pedidos pidio pidieron pide piden pidiendo por porfa porfavor puedes '
  + 'que quien quiero revisa revisar revisame se sede sedes lugar lugares sobre son su sus tiene tienen todo todos todas un una uno va van ve ver veo y ya '
  + 'falta faltan faltando pendiente pendientes salir sale salen salio empacar empacado empacados pedir cocina hora horas tarde manana hoy dia '
  + 'busca buscar buscame encuentra persona cliente clienta senor senora nombre lleva llevan llevamos resumen comida comidas '
  // Marcar en la pantalla: "marca ACME", "agrega biblioteca", "quita Kiosko", "en empaque", "solo papelería"
  + 'marca marcame marcar selecciona seleccioname pon ponme agrega agregame agregar anade anademe suma sumale tambien ademas '
  + 'quita quitame quitar desmarca desmarcame desmarcar saca sacame oculta esconde limpia borra marcas seleccion '
  + 'empaque empaques comandas comanda solo solamente nada mas tengo ahorita ahora tenemos '
  // De qué lado de la cocina: "cuántos faltan para Kiosko, la carta", "qué falta de guisados para Notaría"
  + 'carta plancha guisado guisados').split(' '))

// Palabras de los nombres de lugares que no los distinguen
const DE_LUGAR = new Set('edificio torre plaza avenida av calle col colonia empresas empresa oficina oficinas pro canal del de la las los el y'.split(' '))

// --- La hora ---

const NUMEROS: Record<string, number> = { una: 1, uno: 1, dos: 2, tres: 3, cuatro: 4, cinco: 5, seis: 6, siete: 7, ocho: 8, nueve: 9, diez: 10, once: 11, doce: 12 }
const MINUTOS: Record<string, number> = { media: 30, cuarto: 15, quince: 15, treinta: 30, diez: 10, veinte: 20, cinco: 5, cuarenta: 40, cincuenta: 50 }

/** A la hora del servicio: "las 2" es 14:00 y "la una" es 13:00 (de 1 a 7 siempre es de la tarde). */
const deLaTarde = (h: number) => (h >= 1 && h <= 7 ? h + 12 : h)
const dosCifras = (n: number) => String(n).padStart(2, '0')

/** La hora que se dijo ("las dos y media" → "14:30", "2:15" → "14:15", "cuarto para las tres" → "14:45") o null. */
export function horaDicha(texto: string): string | null {
  const t = llano(texto)
  const palabraHora = '(\\d{1,2}|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce)'
  const aNumero = (x: string) => NUMEROS[x] ?? Number(x)
  const antes = t.match(new RegExp(`\\b(cuarto|diez|cinco|veinte)\\s+para\\s+(?:la|las)\\s+${palabraHora}\\b`))
  if (antes) {
    const h = deLaTarde(aNumero(antes[2])) - 1
    return `${dosCifras(h)}:${dosCifras(60 - MINUTOS[antes[1]])}`
  }
  const conPuntos = t.match(/\b(\d{1,2})[:.](\d{2})\b/)
  if (conPuntos) return `${dosCifras(deLaTarde(Number(conPuntos[1])))}:${conPuntos[2]}`
  const hablada = t.match(new RegExp(`\\b(?:la|las)\\s+${palabraHora}\\b(?:\\s+(?:y|con)\\s+(media|cuarto|quince|treinta|diez|veinte|cinco|cuarenta|cincuenta|\\d{1,2}))?(?:\\s+(\\d{2})\\b)?`))
  if (hablada) {
    const h = aNumero(hablada[1])
    if (!(h >= 1 && h <= 23)) return null
    const m = hablada[2] ? (MINUTOS[hablada[2]] ?? Number(hablada[2])) : hablada[3] ? Number(hablada[3]) : 0
    return `${dosCifras(deLaTarde(h))}:${dosCifras(m >= 0 && m < 60 ? m : 0)}`
  }
  return null
}

// --- Las pantallas ---

const PANTALLAS: { ruta: string; nombre: string; palabras: string[] }[] = [
  { ruta: '/dashboard', nombre: 'Hoy', palabras: ['hoy', 'inicio'] },
  { ruta: '/comandas', nombre: 'Comandas', palabras: ['comandas', 'comanda'] },
  { ruta: '/empaque', nombre: 'Empaque', palabras: ['empaque', 'empaques'] },
  { ruta: '/dashboard/historial', nombre: 'Historial', palabras: ['historial', 'ventas'] },
  { ruta: '/dashboard/lugares', nombre: 'Lugares', palabras: ['lugares'] },
  { ruta: '/dashboard/clientes', nombre: 'Clientes', palabras: ['clientes'] },
  { ruta: '/dashboard/whatsapp', nombre: 'WhatsApp', palabras: ['whatsapp', 'wasap', 'guasap', 'watsap'] },
  { ruta: '/dashboard/menu-dia', nombre: 'Menú del día', palabras: ['menu'] },
]
const VERBO_DE_IR = /\b(abre|abrir|abreme|ve|ir|vamos|vete|pasa|pasame|cambia|cambiate|regresa|pantalla|pestana|seccion)\b/

function pantallaDicha(t: string): { ruta: string; nombre: string } | null {
  const palabras = t.split(' ')
  const pantalla = PANTALLAS.find(p => p.palabras.some(w => palabras.includes(w)))
  if (!pantalla) return null
  // "empaque", "el empaque" o "abre empaque" sí; "qué falta hoy" o "pedidos de hoy" no son ir a la pantalla Hoy
  return VERBO_DE_IR.test(t) || palabras.length <= 2 ? pantalla : null
}

// --- Armar la respuesta ---

const ESTADO: Record<string, LineaDeVoz['estado']> = { sin_pedir: 'falta pedir a cocina', pedido: 'ya pedido a cocina', empacado: 'empacado' }
const lineaDeVoz = (l: LineaComida): LineaDeVoz => ({
  texto: `${l.cantidad > 1 ? `${l.cantidad} × ` : ''}${l.texto}${l.nota ? ` · ${l.nota}` : ''}`,
  estado: l.estado ? ESTADO[l.estado] : null,
})

function renglonesDe(p: PedidoBloque, b: Bloque, soloLoQueFalta = false): RenglonDeVoz[] {
  return partesDelPedido(p).map(parte => ({
    clave: parte.clave,
    quien: parte.persona === 'Sin nombre' ? nombreCliente(p) : parte.persona,
    desde: parte.desde,
    folio: p.folio,
    lugar: b.porConfirmar ? 'Sin lugar' : lugarCorto(b.sedeNombre),
    hora: b.hora,
    salio: p.estado === 'ENTREGADO',
    lineas: parte.lineas.filter(l => !soloLoQueFalta || l.estado !== 'empacado').map(lineaDeVoz),
  })).filter(r => r.lineas.length > 0)
}

/** "3 Cochinita pibil con arroz", sumado, de los platillos que cumplen `cuenta`. */
function sumado(pedidos: PedidoBloque[], cuenta: (estado: string) => boolean): string[] {
  return [true, false].flatMap(plancha => comandasPorPlatillo(pedidos, plancha, false, i => cuenta(i.estado_preparacion)))
    .flatMap(g => g.guarniciones.map(x => `${x.cantidad} ${g.platillo} ${x.conQue}`))
}

const plural = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`
const tituloDe = (b: Bloque) => (b.porConfirmar ? '⚠ Sin lugar' : `📍 ${b.sedeNombre}`)

function seccionCompleta(b: Bloque): SeccionDeVoz {
  const porSalir = b.pedidos.filter(p => p.estado !== 'ENTREGADO'), salidos = b.pedidos.filter(p => p.estado === 'ENTREGADO')
  const faltaEmpacar = sumado(porSalir, e => e !== 'LISTO')
  return {
    titulo: tituloDe(b),
    nota: [b.hora ? `Sale ${horaBonita(b.hora)}` : 'Sin hora', plural(b.pedidos.length, 'pedido', 'pedidos'), salidos.length ? `${salidos.length} ya ${salidos.length === 1 ? 'salió' : 'salieron'}` : ''].filter(Boolean).join(' · '),
    totales: faltaEmpacar.length ? [`Falta empacar: ${faltaEmpacar.join(', ')}`] : porSalir.length ? ['Todo empacado: falta que salga'] : ['Ya salió todo'],
    renglones: [...porSalir, ...salidos].flatMap(p => renglonesDe(p, b)),
  }
}

/** Solo lo que falta de ese bloque: por pedir a cocina, por empacar y por salir. null si no falta nada. */
function seccionDeFaltantes(b: Bloque): SeccionDeVoz | null {
  const porSalir = b.pedidos.filter(p => p.estado !== 'ENTREGADO')
  if (!porSalir.length) return null
  const porPedir = sumado(porSalir, e => e === 'PENDIENTE'), porEmpacar = sumado(porSalir, e => e === 'PEDIDO')
  const renglones = porSalir.flatMap(p => renglonesDe(p, b, true))
  // Los pedidos que ya están empacados completos y solo esperan salir
  const listos = porSalir.filter(p => renglonesDe(p, b, true).length === 0).length
  return {
    titulo: tituloDe(b),
    nota: [b.hora ? `Sale ${horaBonita(b.hora)}` : 'Sin hora', `${plural(porSalir.length, 'pedido', 'pedidos')} sin salir`].join(' · '),
    totales: [
      porPedir.length ? `Falta pedir a cocina: ${porPedir.join(', ')}` : '',
      porEmpacar.length ? `Ya pedido, falta empacar: ${porEmpacar.join(', ')}` : '',
      listos ? `Ya empacado, falta que salga: ${plural(listos, 'pedido', 'pedidos')}` : '',
    ].filter(Boolean),
    // Si ya está todo empacado se listan los pedidos que faltan por salir
    renglones: renglones.length ? renglones : porSalir.flatMap(p => renglonesDe(p, b)),
  }
}

const minutosDe = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5))

/**
 * Entiende una orden dicha (ya convertida a texto) y arma la respuesta con los pedidos de hoy. Función pura.
 * `pedidos`: los de hoy sin cancelar (incluye los que ya salieron).
 */
export function interpretar(texto: string, pedidos: PedidoBloque[], sedes: Sede[], zona: string): RespuestaDeVoz {
  const t = textoDeLaOrden(texto)
  if (!t) return { tipo: 'no' }

  const pantalla = pantallaDicha(t)
  if (pantalla) return { tipo: 'ir', entendido: `Abrir ${pantalla.nombre}`, ruta: pantalla.ruta }

  const { hojas, hora, lugares, deNombre, dePersona, enHora, enLugar, deDonde } = analizar(t, pedidos, sedes, zona)

  // 1. Lo que falta (de un lugar, de una hora o de todo)
  if (PIDE_LO_QUE_FALTA.test(t)) {
    // Con hora se ve por bloque (hora + lugar); sin hora, por lugar
    const bloques = (hora ? agruparEnBloques(pedidos, sedes, zona) : hojas).filter(b => enHora(b) && enLugar(b))
    const secciones = bloques.map(seccionDeFaltantes).filter((s): s is SeccionDeVoz => !!s)
    return {
      tipo: 'lista', entendido: `Lo que falta${deDonde ? ` de ${deDonde}` : ' de todo el día'}`, secciones,
      vacio: secciones.length ? null : bloques.length ? `No falta nada${deDonde ? ` de ${deDonde}` : ''}: ya salió todo.` : `Hoy no hay pedidos${deDonde ? ` de ${deDonde}` : ''}.`,
    }
  }

  // 2. Lo que pidió una persona
  const pidePersona = PIDE_UNA_PERSONA.test(t)
  if (dePersona.length && (pidePersona || !lugares.length)) {
    const suyos = dePersona.filter(r => !lugares.length || lugares.some(x => lugarCorto(x.hoja.sedeNombre) === r.lugar))
    const lista = suyos.length ? suyos : dePersona
    const nombres = [...new Set(lista.map(r => r.quien))]
    return {
      tipo: 'lista', entendido: `Lo que pidió ${nombres.slice(0, 3).join(', ')}${nombres.length > 3 ? ` y ${nombres.length - 3} más` : ''}`, vacio: null,
      secciones: [{ titulo: `👤 ${nombres.length === 1 ? nombres[0] : `${nombres.length} personas con ese nombre`}`, nota: plural(lista.length, 'pedido', 'pedidos'), totales: [], renglones: lista }],
    }
  }
  if (pidePersona && deNombre.length && !lugares.length && !hora) {
    return { tipo: 'lista', entendido: `Lo que pidió "${deNombre.join(' ')}"`, secciones: [], vacio: `Hoy no hay ningún pedido a nombre de "${deNombre.join(' ')}". Si sí pidió, búscalo en Hoy por lo que escribió.` }
  }

  // 3. Los pedidos de un lugar o de una hora
  const pidioSinLugar = PIDE_SIN_LUGAR.test(t)
  if (lugares.length || hora || pidioSinLugar) {
    const bloques = !lugares.length && pidioSinLugar ? [] : (hora ? agruparEnBloques(pedidos, sedes, zona) : hojas).filter(b => enHora(b) && enLugar(b))
    return {
      tipo: 'lista', entendido: `Pedidos ${deDonde ? `de ${deDonde}` : 'sin lugar'}`, secciones: bloques.map(seccionCompleta),
      vacio: bloques.length ? null : deDonde ? `Hoy no hay pedidos de ${deDonde}.` : 'Hoy no hay ningún pedido sin lugar.',
    }
  }

  // 4. Todo el día
  if (PIDE_TODO_EL_DIA.test(t)) {
    return {
      tipo: 'lista', entendido: 'Resumen del día', vacio: hojas.length ? null : 'Hoy todavía no hay pedidos.',
      secciones: hojas.map(h => ({ ...seccionCompleta(h), renglones: [] })),
    }
  }

  return { tipo: 'no' }
}

const PIDE_LO_QUE_FALTA = /\bfalta|\bfaltan|\bpendiente|\bsin (salir|empacar|pedir)\b|\bpor (salir|empacar|pedir)\b/
const PIDE_UNA_PERSONA = /\bpidio|\bpidieron|\bpedido de\b|\bbusca|\bquien\b|\bque lleva\b|\bencuentra/
const PIDE_SIN_LUGAR = /\bsin lugar\b|\bpor acomodar\b/
const PIDE_TODO_EL_DIA = /\bresumen\b|\bcuantos\b|\bcuantas\b|\bllevamos\b|\btodos los (pedidos|lugares)\b|\btodo el dia\b/

/** Lo dicho, en minúsculas y sin acentos. Las siglas deletreadas se juntan: el dictado a veces escribe "s p r" o "c n d h". */
const textoDeLaOrden = (texto: string) => llano(texto).replace(/\b(?:[a-z] ){2,}[a-z]\b/g, siglas => siglas.replace(/ /g, ''))

/** De una orden ya en texto llano: qué lugares, qué hora y qué personas nombró, comparando con los pedidos de hoy. */
function analizar(t: string, pedidos: PedidoBloque[], sedes: Sede[], zona: string) {
  const hojas = agruparPorLugar(pedidos, sedes, zona)
  const hora = horaDicha(t)
  // Lo dicho, sin las palabras de la orden ni los números de la hora
  const dichas = t.split(' ').filter(w => w.length >= 2 && !DE_RELLENO.has(w) && !/^\d+(:\d+)?$/.test(w) && !(w in NUMEROS && hora) && !(w in MINUTOS && hora))

  // Todas las personas de hoy, con las palabras de su nombre
  const gente = hojas.flatMap(h => h.pedidos.flatMap(p => renglonesDe(p, h).map(renglon => ({
    renglon,
    nombres: llano(`${renglon.quien} ${renglon.desde ? '' : `${nombreCliente(p)} ${p.cliente_nombre ?? ''}`}`).split(' ').filter(w => w.length >= 2),
  }))))
  const mejoresPersonas = (palabras: string[]) => {
    const conPuntos = gente.map(g => ({ renglon: g.renglon, puntos: puntosDe(palabras, g.nombres) })).filter(x => x.puntos > 0)
    const mejor = Math.max(0, ...conPuntos.map(x => x.puntos))
    return { mejor, renglones: conPuntos.filter(x => x.puntos === mejor).map(x => x.renglon) }
  }

  // ¿Qué lugares nombró? ("torre" o "edificio" solos no distinguen)
  const candidatos = hojas.filter(h => !h.porConfirmar).map(h => {
    const delLugar = llano(h.sedeNombre).split(' ').filter(w => w.length >= 2 && !DE_LUGAR.has(w) && !/^\d+$/.test(w))
    return { hoja: h, delLugar, puntos: puntosDe(dichas, delLugar) }
  }).filter(x => x.puntos > 0)
  const mejorLugar = Math.max(0, ...candidatos.map(x => x.puntos))
  // Si lo dicho se parece MÁS al nombre de una persona que a un lugar, es una persona ("Cris" no es el edificio "Gris")
  const esPersonaYNoLugar = mejoresPersonas(dichas).mejor > mejorLugar
  // Se pueden decir VARIOS lugares ("ACME y papelería", "Kiosko y Gimnasio Cumbre"): cada palabra dicha jala al lugar al que
  // más se parece (si empatan varios, al que mejor coincide con todo lo dicho). Una palabra que solo "casi" se parece
  // no cuenta cuando otra sí se dijo clara
  const porPalabra = dichas.map(dicha => {
    const pts = candidatos.map(c => Math.max(0, ...c.delLugar.map(w => parecido(dicha, w))))
    const mejor = Math.max(0, ...pts)
    const empatados = candidatos.filter((_, n) => mejor > 0 && pts[n] === mejor)
    const tope = Math.max(0, ...empatados.map(c => c.puntos))
    return { dicha, mejor, de: empatados.filter(c => c.puntos === tope) }
  })
  const minimo = porPalabra.some(x => x.mejor >= 2) ? 2 : 1
  const claras = porPalabra.filter(x => x.mejor >= minimo)
  let lugares: { hoja: Bloque; puntos: number; acertadas: string[] }[] = esPersonaYNoLugar ? []
    : candidatos.filter(c => claras.some(x => x.de.includes(c)))
      .map(c => ({ hoja: c.hoja, puntos: c.puntos, acertadas: claras.filter(x => x.de.includes(c)).map(x => x.dicha) }))
  if (/\bsin lugar\b|\bpor acomodar\b/.test(t)) lugares = [...lugares, ...hojas.filter(h => h.porConfirmar).map(hoja => ({ hoja, puntos: 0, acertadas: [] as string[] }))]

  // ¿Qué personas nombró? Con las palabras que no fueron de un lugar
  const usadasEnLugar = new Set(lugares.flatMap(x => x.acertadas))
  const deNombre = dichas.filter(d => !usadasEnLugar.has(d))
  const dePersona = deNombre.length ? mejoresPersonas(deNombre).renglones : []

  const enHora = (b: Bloque) => !hora || (!!b.hora && Math.abs(minutosDe(b.hora) - minutosDe(hora)) <= 10)
  const enLugar = (b: Bloque) => !lugares.length || lugares.some(x => x.hoja.sede?.id === b.sede?.id && x.hoja.porConfirmar === b.porConfirmar)
  const deDonde = [lugares.length ? lugares.map(x => (x.hoja.porConfirmar ? 'sin lugar' : lugarCorto(x.hoja.sedeNombre))).join(' y ') : '', hora ? `las ${horaBonita(hora)}` : ''].filter(Boolean).join(', a ')

  return { hojas, hora, lugares, deNombre, dePersona, enHora, enLugar, deDonde }
}

// --- Órdenes que se cumplen EN la pantalla (sin ventana): marcar lugares en Empaque o bloques en Comandas ---

export type PantallaDeMarcas = 'empaque' | 'comandas'

/**
 * Lo que hay que hacer con una orden de voz, sin abrir ninguna ventana:
 * - `marcar`: dejar marcados esos lugares (Empaque) o bloques (Comandas). `modo`: 'solo' = se ven solo esos;
 *   'agregar' = además de lo que ya estaba; 'quitar' = se desmarcan. `todos` = "Todos los lugares" / "Todo lo que falta".
 * - `buscar`: una persona → se busca en Hoy, que la encuentra en cualquier hoja.
 * - `ir`: cambiar de pantalla. · `aviso`: se entendió pero no hay nada que mostrar. · `no`: no se entendió.
 */
export type OrdenDeVoz =
  // `universo`: todo lo que se puede marcar en esa pantalla (para quitar uno estando en "todos").
  // `detalle`: renglones de la respuesta ("Notaría · 🍲 2 Costilla con arroz — Celia, Gonzalo"), para la franja
  | { tipo: 'marcar'; entendido: string; pantalla: PantallaDeMarcas; claves: string[]; todos: boolean; modo: 'solo' | 'agregar' | 'quitar'; universo?: string[]; detalle?: string[] }
  | { tipo: 'buscar'; entendido: string; texto: string }
  | { tipo: 'ir'; entendido: string; ruta: string }
  | { tipo: 'aviso'; texto: string }
  | { tipo: 'no' }

const NOMBRE_DE_PANTALLA: Record<PantallaDeMarcas, string> = { empaque: 'Empaque', comandas: 'Comandas' }
const enLista = (nombres: string[]) => (nombres.length <= 1 ? nombres.join('') : `${nombres.slice(0, -1).join(', ')} y ${nombres[nombres.length - 1]}`)

/** ¿A esa hoja de Empaque le falta empacar algo? (igual que la pantalla: un pedido sin salir con una comida sin tachar) */
const faltaEmpacar = (h: Bloque) => h.pedidos.some(p => {
  if (p.estado === 'ENTREGADO') return false
  const comidas = claveDelPedido(p).filter(l => l.itemIds.length > 0)
  return comidas.length === 0 || comidas.some(l => l.estado !== 'empacado')
})

/**
 * Entiende una orden dicha y dice qué marcar en la pantalla. `donde`: la pantalla en la que está quien habla; si no es
 * Empaque ni Comandas (o la orden nombra otra: "ACME en comandas"), se marca en la que se dijo o, si no, en Empaque.
 * Función pura. `pedidos`: los de hoy sin cancelar (incluye los que ya salieron).
 */
export function ordenDeVoz(texto: string, pedidos: PedidoBloque[], sedes: Sede[], zona: string, donde: PantallaDeMarcas | null): OrdenDeVoz {
  const t = textoDeLaOrden(texto)
  if (!t) return { tipo: 'no' }

  const ir = pantallaDicha(t)
  if (ir) return { tipo: 'ir', entendido: `Abrí ${ir.nombre}`, ruta: ir.ruta }

  const palabras = t.split(' ')
  const pantalla: PantallaDeMarcas = palabras.some(w => w === 'comandas' || w === 'comanda') ? 'comandas'
    : palabras.some(w => w === 'empaque' || w === 'empaques') ? 'empaque' : donde ?? 'empaque'
  const en = NOMBRE_DE_PANTALLA[pantalla]
  const { hojas, hora, lugares, deNombre, dePersona, enHora, enLugar, deDonde } = analizar(t, pedidos, sedes, zona)
  const quita = /\b(quita|quitame|quitar|desmarca|desmarcame|desmarcar|saca|sacame|oculta|esconde|limpia|borra)\b/.test(t)
  const agrega = /\b(agrega|agregame|agregar|anade|anademe|suma|sumale|tambien|ademas)\b/.test(t)

  // "Desmarca todo", "quita las marcas", "limpia la selección"
  if (quita && !lugares.length && !hora && /\b(todo|todos|todas|marcas|seleccion)\b/.test(t)) {
    return { tipo: 'marcar', entendido: `Desmarqué todo en ${en}`, pantalla, claves: [], todos: false, modo: 'solo' }
  }

  // Lo que se puede marcar en esa pantalla: hojas por lugar (Empaque) o bloques hora + lugar con algo de cocina (Comandas)
  const vivos = pedidos.filter(p => p.estado !== 'ENTREGADO')
  const deCocina = (b: Bloque, cuenta: (i: ItemPedido) => boolean) => b.pedidos.some(p => p.items_pedido.some(cuenta))
  // (en Comandas solo se ofrecen los bloques a los que les falta pedir algo, igual que en la pantalla)
  const marcables: Bloque[] = pantalla === 'comandas' ? agruparEnBloques(vivos, sedes, zona).filter(b => deCocina(b, faltaPedir)) : hojas
  // En Empaque las hojas son por lugar: con hora se toman los lugares que tienen algo saliendo a esa hora
  const aEsaHora = (h: Bloque) => !hora || (pantalla === 'comandas' ? enHora(h) : agruparEnBloques(h.pedidos, sedes, zona).some(enHora))
  const pedidas = marcables.filter(b => aEsaHora(b) && enLugar(b))
  const nombres = (lista: Bloque[]) => enLista([...new Set(lista.map(b => (b.porConfirmar ? 'Sin lugar' : lugarCorto(b.sedeNombre))))])

  // 1. Lo que falta (de un lugar, de una hora o de todo): se marcan los que tienen algo pendiente y se dice cuánto
  //    falta PEDIR A COCINA y de quién ("cuántos faltan para Notaría y de quién", "qué falta de Kiosko, la carta")
  if (PIDE_LO_QUE_FALTA.test(t)) {
    // De qué lado: la carta / la plancha, los guisados del día, o los dos
    const lado: boolean | null = /\b(carta|plancha)\b/.test(t) ? true : /\bguisados?\b|\bdel dia\b/.test(t) ? false : null
    const deQueLado = lado === null ? '' : lado ? ' de la carta (plancha)' : ' de guisados del día'
    const renglones: string[] = []
    let porPedir = 0
    const contar = (lista: Bloque[]) => {
      for (const b of lista) {
        const sinSalir = b.pedidos.filter(p => p.estado !== 'ENTREGADO')
        for (const plancha of [true, false].filter(x => lado === null || x === lado)) {
          for (const g of comandasPorPlatillo(sinSalir, plancha)) for (const x of g.guarniciones) {
            porPedir += x.cantidad
            renglones.push(`${b.porConfirmar ? 'Sin lugar' : lugarCorto(b.sedeNombre)} · ${plancha ? '🔥' : '🍲'} ${x.cantidad} ${g.platillo} ${x.conQue} — ${x.quienes.join(', ')}`)
          }
        }
      }
    }
    const detalle = () => (renglones.length > 10 ? [...renglones.slice(0, 10), `… y ${renglones.length - 10} más: están en el recuadro de cocina`] : renglones)
    const cuantos = () => (porPedir ? `${porPedir === 1 ? 'falta 1' : `faltan ${porPedir}`} por pedir a cocina${deQueLado}` : `no falta nada por pedir a cocina${deQueLado}`)

    if (lugares.length || hora) {
      // Preguntó por un lugar (o una hora): se agrega a lo marcado, para no quitarle lo que está empacando
      if (!pedidas.length) return { tipo: 'aviso', texto: pantalla === 'comandas' ? `De ${deDonde} no falta nada por pedir a cocina.` : `Hoy no hay pedidos de ${deDonde}.` }
      contar(pedidas)
      return { tipo: 'marcar', entendido: `${nombres(pedidas)}: ${cuantos()}`, detalle: detalle(), pantalla, claves: pedidas.map(b => b.clave), todos: false, modo: 'agregar' }
    }
    // Dijo un nombre que no es de ningún lugar ni persona de hoy ("cuántos faltan para Marte"): no se marca todo
    if (deNombre.length && !dePersona.length) return { tipo: 'aviso', texto: `Hoy no hay pedidos de "${deNombre.join(' ')}".` }
    const conPendiente = pedidas.filter(b => (pantalla === 'comandas' ? deCocina(b, faltaPedir) : faltaEmpacar(b)))
    if (!conPendiente.length) {
      return { tipo: 'aviso', texto: pedidas.length ? `No falta nada por ${pantalla === 'comandas' ? 'pedir a cocina' : 'empacar'}.` : 'Hoy no hay pedidos.' }
    }
    contar(conPendiente)
    const cuales = conPendiente.length > 4 ? `${conPendiente.length} lugares` : nombres(conPendiente)
    return {
      tipo: 'marcar', entendido: `Marqué en ${en} lo que falta (${cuales}): ${cuantos()}`, detalle: detalle(),
      pantalla, claves: conPendiente.map(b => b.clave), todos: false, modo: 'solo',
    }
  }

  // 2. Lo que pidió una persona: se busca en Hoy
  const pidePersona = PIDE_UNA_PERSONA.test(t)
  if (dePersona.length && (pidePersona || !lugares.length)) {
    const quienes = [...new Set(dePersona.map(r => r.quien))]
    // Con una sola persona se busca por su nombre como está escrito (el dictado lo pudo escribir distinto)
    return { tipo: 'buscar', entendido: `Busqué en Hoy a ${enLista(quienes.slice(0, 3))}${quienes.length > 3 ? ' y más' : ''}`, texto: quienes.length === 1 ? quienes[0] : deNombre.join(' ') }
  }
  if (pidePersona && deNombre.length && !lugares.length && !hora) return { tipo: 'buscar', entendido: `Busqué en Hoy "${deNombre.join(' ')}"`, texto: deNombre.join(' ') }

  // 3. Los pedidos de uno o varios lugares, o de una hora: se marcan
  const pidioSinLugar = PIDE_SIN_LUGAR.test(t)
  if (lugares.length || hora || pidioSinLugar) {
    const lista = !lugares.length && pidioSinLugar ? [] : pedidas
    if (!lista.length) return { tipo: 'aviso', texto: !deDonde ? 'Hoy no hay ningún pedido sin lugar.' : pantalla === 'comandas' ? `De ${deDonde} no falta nada por pedir a cocina.` : `Hoy no hay pedidos de ${deDonde}.` }
    const modo = quita ? 'quitar' : agrega ? 'agregar' : 'solo'
    return {
      tipo: 'marcar', pantalla, claves: lista.map(b => b.clave), todos: false, modo, universo: marcables.map(b => b.clave),
      entendido: `${modo === 'quitar' ? 'Desmarqué' : modo === 'agregar' ? 'Agregué' : 'Marqué'} ${nombres(lista)}${hora ? ` (${horaBonita(hora)})` : ''} en ${en}`,
    }
  }

  // 4. Todo el día
  if (PIDE_TODO_EL_DIA.test(t) || /\btodo\b|\btodos\b/.test(t)) {
    return { tipo: 'marcar', entendido: pantalla === 'comandas' ? 'Marqué todo lo que falta en Comandas' : 'Marqué todos los lugares en Empaque', pantalla, claves: [], todos: true, modo: 'solo' }
  }

  return { tipo: 'no' }
}
