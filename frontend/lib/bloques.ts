/**
 * Cómo se organiza la operación (igual que las hojas de la dueña):
 * 1. Por BLOQUE de entrega: lugar + hora (la que pidió el cliente o, si no dijo, la hora del lugar).
 * 2. Dentro del bloque, cada cliente en una línea con su "clave": C | A | Chile (consomé, arroz, chile relleno).
 * 3. Dentro del bloque, los pedidos juntos por guisado con su guarnición ("Gorditas con arroz").
 * 4. Para cocina, los totales del bloque: "3 Gorditas con arroz", "2 Pollo en salsa verde con espagueti", separados en
 *    Plancha (la carta y lo que la dueña marque como de plancha, ej. pescado empanizado) y Guisados del día.
 */
import { Sede, esPorConfirmar, horaHHMM } from './sedes'

export interface ItemPedido {
  id: string
  cantidad: number
  // De lo que se cocina: PENDIENTE = falta pedirlo a cocina · PEDIDO = ya se pidió · LISTO = ya está empacado.
  // Lo que no se cocina (sopa, arroz, agua, extras) nace LISTO.
  estado_preparacion: string
  pedido_cocina_at?: string | null // Cuándo se pidió a cocina (si la base ya tiene la migración 12)
  pedido_paquete_id: string | null
  modificadores_json: { notas?: string | null } | null
  platillos: { nombre: string; categoria: string | null; estaciones?: { nombre: string } | null } | null
}

export interface PedidoBloque {
  id: string
  folio: number | null
  cliente_nombre: string | null
  cliente_telefono: string | null
  estado: string
  estado_pago: string
  total: number
  canal: string | null
  hora_entrega_programada: string | null
  notas: string | null
  sede_id: string | null
  cliente_id?: string | null
  created_at?: string | null // Cuándo mandó el cliente el mensaje con su pedido
  clientes?: { nombre: string | null } | null // Su ficha en Clientes: el nombre que le puso la dueña manda
  pedido_paquetes: { id: string; cantidad: number; paquetes: { nombre: string } | null }[]
  items_pedido: ItemPedido[]
}

/** Lo que se pide de Supabase para armar bloques (usar en .select()). `conHora`: con la hora en que se pidió a cocina. */
export const selectPedido = (conHora: boolean) => `
  id, folio, cliente_nombre, cliente_telefono, cliente_id, estado, estado_pago, total, canal, hora_entrega_programada, notas, sede_id, created_at,
  clientes ( nombre ),
  pedido_paquetes ( id, cantidad, paquetes ( nombre ) ),
  items_pedido ( id, cantidad, estado_preparacion, ${conHora ? 'pedido_cocina_at, ' : ''}pedido_paquete_id, modificadores_json, platillos ( nombre, categoria, estaciones ( nombre ) ) )
`

export interface Bloque<T extends PedidoBloque = PedidoBloque> {
  clave: string
  hora: string | null // "13:15"
  sede: Sede | null
  sedeNombre: string
  porConfirmar: boolean
  pedidos: T[]
}

/** Hora local "HH:MM" (24 h) de un timestamp. */
export function horaDe(iso: string | null, zona: string): string | null {
  if (!iso) return null
  return new Intl.DateTimeFormat('en-GB', { timeZone: zona, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(iso))
}

type ConNombre = { cliente_nombre: string | null; clientes?: { nombre: string | null } | null }

/** Cómo se llama el cliente: el nombre de su ficha en Clientes (lo que puso la dueña) y, si no tiene, el del pedido. */
export const nombreCliente = (p: ConNombre) => p.clientes?.nombre?.trim() || p.cliente_nombre?.trim() || 'Sin nombre'

const palabrasDe = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter(Boolean)

/**
 * El nombre que venía en el pedido cuando es de OTRA persona que la de la ficha ("a nombre de Victoria Padilla" desde
 * el WhatsApp de Armando Molina). Si solo es otra forma del mismo nombre ("Vane" / "Vanesa Molina LMN"), null.
 */
export function aNombreDe(p: ConNombre): string | null {
  const ficha = p.clientes?.nombre?.trim(), pedido = p.cliente_nombre?.trim()
  if (!ficha || !pedido) return null
  const deFicha = palabrasDe(ficha)
  const mismo = palabrasDe(pedido).every(w => deFicha.some(f => f.startsWith(w) || w.startsWith(f)))
  return mismo ? null : pedido
}

/** ¿Los dos nombres son de la misma persona? ("Ara" y "Araceli", "Vane" y "Vanesa Molina LMN"). */
function mismaPersona(a: string, b: string): boolean {
  const pa = palabrasDe(a), pb = palabrasDe(b)
  // "Fco Rgz" es "Francisco Rodriguez": una abreviatura de puras consonantes (con vocal solo al final) cuyas letras
  // van en ese orden dentro de la palabra completa. "Ana" no es "Adriana": tiene vocales, no es abreviatura
  const abrevia = (corta: string, larga: string) => {
    if (!/^[^aeiou]{2,4}[aeiou]?$/.test(corta) || corta[0] !== larga[0] || corta.length >= larga.length) return false
    let desde = 0
    return [...corta].every(letra => (desde = larga.indexOf(letra, desde) + 1) > 0)
  }
  return pa.length > 0 && pb.length > 0 && pa.every(w => pb.some(f => f.startsWith(w) || w.startsWith(f) || abrevia(w, f) || abrevia(f, w)))
}

/** "Pidió 12:31" (hora en que llegó el mensaje del cliente con su pedido). */
export const horaDelPedido = (p: { created_at?: string | null }, zona: string) => horaDe(p.created_at ?? null, zona)

/** Teléfono real (no el código interno "lid:" de WhatsApp). */
export const telefonoVisible = (t: string | null) => (t && !t.startsWith('lid:') ? t : null)

export function agruparEnBloques<T extends PedidoBloque>(pedidos: T[], sedes: Sede[], zona: string): Bloque<T>[] {
  const porId = new Map(sedes.map(s => [s.id, s]))
  const bloques = new Map<string, Bloque<T>>()
  for (const p of pedidos) {
    const sede = (p.sede_id && porId.get(p.sede_id)) || null
    const porConfirmar = esPorConfirmar(sede)
    const hora = horaDe(p.hora_entrega_programada, zona) ?? horaHHMM(sede?.hora_entrega)
    const sedeNombre = porConfirmar ? 'Lugar por confirmar' : sede!.nombre
    const clave = porConfirmar ? 'zz|por-confirmar' : `${hora ?? '99:99'}|${sede!.id}`
    if (!bloques.has(clave)) bloques.set(clave, { clave, hora: porConfirmar ? null : hora, sede, sedeNombre, porConfirmar, pedidos: [] })
    bloques.get(clave)!.pedidos.push(p)
  }
  for (const b of bloques.values()) b.pedidos.sort((a, c) => nombreCliente(a).localeCompare(nombreCliente(c), 'es'))
  return [...bloques.values()].sort((a, b) => {
    if (a.porConfirmar !== b.porConfirmar) return a.porConfirmar ? 1 : -1
    const ha = a.hora ?? '99:99', hb = b.hora ?? '99:99'
    if (ha !== hb) return ha.localeCompare(hb)
    const oa = a.sede?.orden ?? 999, ob = b.sede?.orden ?? 999
    return oa !== ob ? oa - ob : a.sedeNombre.localeCompare(b.sedeNombre, 'es')
  })
}

/**
 * Las hojas del cuaderno: UNA por lugar (no una por cada hora). La hora de la hoja es la del lugar o, si el lugar no
 * tiene, la más temprana de sus pedidos; el pedido que va a otra hora la lleva anotada en su renglón (`horaPropia`).
 * Dentro de la hoja, primero lo que sale antes.
 */
export function agruparPorLugar<T extends PedidoBloque>(pedidos: T[], sedes: Sede[], zona: string): Bloque<T>[] {
  const porId = new Map(sedes.map(s => [s.id, s]))
  const hojas = new Map<string, Bloque<T>>()
  for (const p of pedidos) {
    const sede = (p.sede_id && porId.get(p.sede_id)) || null
    const porConfirmar = esPorConfirmar(sede)
    const clave = porConfirmar ? 'zz|por-confirmar' : `lugar|${sede!.id}`
    if (!hojas.has(clave)) {
      hojas.set(clave, { clave, hora: porConfirmar ? null : horaHHMM(sede?.hora_entrega), sede, sedeNombre: porConfirmar ? 'Lugar por confirmar' : sede!.nombre, porConfirmar, pedidos: [] })
    }
    hojas.get(clave)!.pedidos.push(p)
  }
  for (const h of hojas.values()) {
    const horas = h.pedidos.map(p => horaDe(p.hora_entrega_programada, zona)).filter((x): x is string => !!x).sort()
    if (!h.porConfirmar && !h.hora) h.hora = horas[0] ?? null
    const cuando = (p: T) => horaDe(p.hora_entrega_programada, zona) ?? h.hora ?? '99:99'
    h.pedidos.sort((a, c) => cuando(a).localeCompare(cuando(c)) || nombreCliente(a).localeCompare(nombreCliente(c), 'es'))
  }
  return [...hojas.values()].sort((a, b) => {
    if (a.porConfirmar !== b.porConfirmar) return a.porConfirmar ? -1 : 1
    const ha = a.hora ?? '99:99', hb = b.hora ?? '99:99'
    if (ha !== hb) return ha.localeCompare(hb)
    const oa = a.sede?.orden ?? 999, ob = b.sede?.orden ?? 999
    return oa !== ob ? oa - ob : a.sedeNombre.localeCompare(b.sedeNombre, 'es')
  })
}

/** La hora a la que va un pedido cuando NO es la de su hoja ("2:30 pm" al lado del nombre, como en el cuaderno). */
export function horaPropia(p: PedidoBloque, horaDeLaHoja: string | null, zona: string): string | null {
  const suya = horaDe(p.hora_entrega_programada, zona)
  return suya && suya !== horaDeLaHoja ? suya : null
}

// --- Clave de cada comida (como la anota la dueña) ---

const cat = (i: ItemPedido) => (i.platillos?.categoria || '').toUpperCase()
const nombreDeCarta = (i: ItemPedido) => i.platillos?.nombre || 'Platillo'

// --- Platillos de la carta con dos opciones en el nombre ("Alambre de pollo o de res") ---

const CON_OPCION = /^(.*?\s)(\S+)\s+o\s+(?:de\s+)?([^\s,()]+)(.*)$/i
const sinAcentos = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim()

/**
 * Cuando el cliente ya eligió, el platillo se llama por lo que pidió: "Alambre de pollo o de res" con la nota
 * "De pollo. Lleva: arroz y agua" → "Alambre de pollo". El backend deja la opción sola al inicio de la nota
 * (`bot.elegir_opcion_de_la_carta`). `frase`: ese pedazo de la nota, que ya no hace falta repetir. null si el nombre
 * no trae opciones o la nota no dice cuál.
 */
function opcionElegida(nombreCompleto: string, nota: string | null | undefined): { nombre: string; frase: string } | null {
  const m = nota ? nombreCompleto.match(CON_OPCION) : null
  if (!m || !nota) return null
  for (const frase of nota.split(/[.;\n]/).map(s => s.trim()).filter(Boolean)) {
    const dicho = sinAcentos(frase).replace(/^(?:es\s+|va\s+)?(?:de\s+|con\s+)?/, '')
    const elegida = [m[2], m[3]].find(o => sinAcentos(o) === dicho)
    if (elegida) return { nombre: `${m[1]}${elegida}${m[4]}`, frase }
  }
  return null
}

/** El nombre del platillo; en la carta, con la opción que eligió el cliente si su nota la dice. */
const nombre = (i: ItemPedido) => {
  const base = nombreDeCarta(i)
  if (cat(i) !== 'CARTA' || PATRON_EXTRA.test(base)) return base
  return opcionElegida(base, i.modificadores_json?.notas)?.nombre ?? base
}

/** La nota del renglón sin el "De pollo." que ya quedó en el nombre del platillo. */
function notaSinOpcion(i: ItemPedido): string | null {
  const nota = i.modificadores_json?.notas ?? null
  if (!nota || cat(i) !== 'CARTA') return nota
  const elegida = opcionElegida(nombreDeCarta(i), nota)
  if (!elegida) return nota
  return nota.replace(new RegExp(`(^|[.;\\n])\\s*${sinRegex(elegida.frase)}\\s*[.;]?\\s*`, 'i'), '$1').trim() || null
}

// --- El nombre corto de cada platillo (en el cuaderno la dueña escribe "Pollo oriental", no el renglón entero del menú) ---

/** Los platillos que se cocinan hoy, por su nombre completo: con ellos se sabe hasta dónde se puede acortar cada uno. */
let platillosDeHoy: string[] = []

/** Se llama cada vez que se cargan los pedidos del día (`usePedidosDelDia`). */
export function recordarPlatillos(pedidos: PedidoBloque[]): void {
  const vistos = new Set<string>()
  for (const p of pedidos) for (const i of p.items_pedido) if (vaACocina(i)) vistos.add(nombreDeCarta(i))
  platillosDeHoy = [...vistos]
}

/** Sin lo que el menú explica entre paréntesis o después de una coma: "Pollo oriental (pollo en cuadritos con…)" → "Pollo oriental". */
const sinExplicacion = (n: string) => n.split(/[(,]/)[0].replace(/\s+estilo\s+/i, ' ').replace(/\s+/g, ' ').trim()
const CONECTOR = /\s+(?:de|del|con|en|al|a\s+las?|y)\s+/gi

/**
 * El guisado del día como lo escribe la dueña: lo más corto que lo distingue de los demás platillos de hoy.
 * "Pollo estilo oriental (pollo en cuadritos con brócoli…)" → "Pollo oriental"; "Chile relleno de quesillo en caldillo…"
 * → "Chile relleno"; "Costilla de cerdo en salsa verde con nopales" → "Costilla". No se acorta hasta confundirse con
 * otro platillo de hoy: con "Pechuga asada" en la carta, "Pechuga en crema de poblano" queda "Pechuga en crema"; con
 * "Tacos dorados de pollo", "Tacos dorados de papa con queso" queda "Tacos dorados de papa".
 * `otros`: los demás platillos de hoy (por omisión, los de los pedidos cargados). Función pura si se le pasan.
 */
export function guisadoCorto(nombreCompleto: string, otros: string[] = platillosDeHoy): string {
  const base = sinExplicacion(nombreCompleto) || nombreCompleto.trim()
  const cortes = [...base.matchAll(CONECTOR)].filter(m => (m.index ?? 0) >= 4).map(m => base.slice(0, m.index))
  cortes.push(base)
  const llave = (t: string) => palabrasDe(sinExplicacion(t)).join(' ')
  const mismas = (t: string) => palabrasDe(sinExplicacion(t)).sort().join(' ')
  // El mismo platillo escrito de otra forma ("Longaniza con papas en salsa verde" / "Longaniza en salsa verde con papas") no estorba
  const ajenos = otros.filter(o => mismas(o) !== mismas(nombreCompleto)).map(llave).filter(Boolean)
  const choca = (corte: string) => {
    const k = palabrasDe(corte).join(' ')
    return ajenos.some(o => o === k || o.startsWith(`${k} `))
  }
  return cortes.find(c => !choca(c)) ?? base
}

/**
 * ¿Los dos nombres son el MISMO guisado escrito de otra forma? (24/11: el menú quedó con dos "Pollo estilo oriental…",
 * dos longanizas y dos albóndigas, y los pedidos se partieron entre los dos nombres.) Son el mismo si, sin acentos ni
 * signos, llevan las mismas palabras antes del paréntesis o lo de antes del paréntesis de uno es el principio del otro.
 * Igual que `menu_foto.mismo_guisado` en el backend.
 */
export function mismoGuisado(a: string, b: string): boolean {
  const base = (t: string) => palabrasDe(t.split(/[(,]/)[0])
  const pa = base(a), pb = base(b)
  if (!pa.length || !pb.length) return false
  if ([...pa].sort().join(' ') === [...pb].sort().join(' ')) return true
  const ja = pa.join(''), jb = pb.join('')
  return (ja.length >= 8 && palabrasDe(b).join('').startsWith(ja)) || (jb.length >= 8 && palabrasDe(a).join('').startsWith(jb))
}

/** El nombre con que se ve un platillo en las hojas: el guisado del día, corto; la carta, sin lo que va entre paréntesis. */
const nombreCorto = (i: ItemPedido) => (cat(i) === 'GUISADO' ? guisadoCorto(nombre(i)) : nombre(i).split(/[(,]/)[0].trim() || nombre(i))

/**
 * La letra de la sopa como la escribe la dueña en su cuaderno: C = consomé; lo demás, la inicial de la sopa del día
 * ("Lentejas" → L, "Sopa de fideo" → S). Si empieza con C y no es consomé, dos letras ("Crema de elote" → Cr).
 */
export function letraSopa(n: string) {
  if (/consom/i.test(n)) return 'C'
  const limpio = n.trim()
  const inicial = limpio.charAt(0).toUpperCase()
  if (!inicial) return 'S'
  return inicial === 'C' ? inicial + limpio.charAt(1).toLowerCase() : inicial
}

/** Las letras que se usan hoy para la sopa, para la leyenda: [["C", "Consomé"], ["L", "Lentejas"]]. */
export function sopasDelDia(pedidos: PedidoBloque[]): [string, string][] {
  const vistas = new Map<string, string>()
  for (const p of pedidos) for (const i of p.items_pedido) {
    if (i.pedido_paquete_id && cat(i) === 'SOPA' && !vistas.has(letraSopa(nombre(i)))) vistas.set(letraSopa(nombre(i)), nombre(i))
  }
  return [...vistas.entries()].sort((a, b) => a[0].localeCompare(b[0], 'es'))
}

// Si el cliente no dijo sopa o consomé (o arroz o espagueti) y no tiene costumbre, el sistema NO le pone nada y lo deja
// en las notas del pedido ("⚠ Revisar: no dijo sopa (Consomé o Lentejas)"). Ese aviso se ve en Hoy; en la clave sale
// "sin sopa" / "sin arroz", sin preguntas (24/11: "¿sopa?" estorbaba al empacar).
export const SIN_SOPA = 'sin sopa'
export const SIN_ARROZ = 'sin arroz'

// --- Guarnición: arroz o espagueti, o lo que el cliente pidió en su lugar (frijoles, ensalada, verduras) ---

/** Con qué va el platillo: su letra en la clave ("A", "E", "F", "Ens") y cómo se le dice a cocina ("con ensalada"). */
interface Guarnicion { letra: string; texto: string }
const ARROZ: Guarnicion = { letra: 'A', texto: 'arroz' }
const ESPAGUETI: Guarnicion = { letra: 'E', texto: 'espagueti' }
const FRIJOLES: Guarnicion = { letra: 'F', texto: 'frijoles' }
const ENSALADA: Guarnicion = { letra: 'Ens', texto: 'ensalada' }
const VERDURAS: Guarnicion = { letra: 'Ver', texto: 'verduras' }
const CAMBIOS: [RegExp, Guarnicion][] = [[/ensalad/i, ENSALADA], [/verdur/i, VERDURAS]]
const EN_VEZ = /\ben\s+(?:vez|lugar)\s+de\b/i

/** La guarnición por el nombre de su platillo ("Espagueti a la crema" → espagueti). */
function guarnicionDeNombre(n: string): Guarnicion {
  if (/espag/i.test(n)) return ESPAGUETI
  if (/arroz/i.test(n)) return ARROZ
  if (/frijol/i.test(n)) return FRIJOLES
  return CAMBIOS.find(([patron]) => patron.test(n))?.[1] ?? { letra: n, texto: n.toLowerCase() }
}

/**
 * Lo que el cliente pidió EN LUGAR del arroz o el espagueti, sacado de la nota del renglón: "Con frijoles en vez de
 * arroz", "Pide ensalada en vez de arroz/espagueti", "Lleva: consomé, ensalada". null si no cambió nada.
 * `yaTiene`: el renglón ya trae arroz o espagueti (entonces solo cuenta si dice "en vez de" / "en lugar de").
 */
function cambioDeGuarnicion(nota: string | null | undefined, yaTiene: boolean): Guarnicion | null {
  if (!nota) return null
  for (const frase of nota.split(/[.;\n]/)) {
    // Lo que va ANTES de "en vez de" es lo que lleva; lo de después es lo que se quita. "Espagueti en vez de ensalada"
    // NO es una comida con ensalada (antes se leía al revés)
    const corte = frase.search(EN_VEZ)
    const lleva = corte >= 0 ? frase.slice(0, corte) : frase
    const quita = corte >= 0 ? frase.slice(corte) : ''
    if (/frijol/i.test(lleva) && !/sin\s+frijol/i.test(lleva)) return FRIJOLES
    if (/\b(sin|extra|orden de)\b/i.test(lleva)) continue
    for (const [patron, guarnicion] of CAMBIOS) {
      if (!patron.test(lleva)) continue
      const enVez = corte >= 0 && (!/sopa|consom|caldo|lentej/i.test(quita) || /arroz|espag|guarnici/i.test(quita))
      if (enVez || (!yaTiene && /\b(lleva|con)\b/i.test(lleva))) return guarnicion
    }
  }
  return null
}

/**
 * Lo que el cliente CAMBIÓ de su comida, dicho con palabras: "espagueti en vez de ensalada", "lentejas en vez de
 * arroz", "con frijoles en vez de arroz". Sale de las frases con "en vez de" / "en lugar de" de la nota, y de como
 * escribe el bot lo que la comida del día lleva de más: "Lleva también: lentejas (en vez de arroz)".
 */
function cambiosDe(nota: string | null | undefined): string[] {
  const texto = sinPara(nota)
  if (!texto) return []
  const lista: string[] = []
  for (const m of texto.matchAll(/lleva\s+tambi[eé]n:?\s*([^.;\n(]*?)\s*\(\s*(en\s+(?:vez|lugar)\s+de[^)]*)\)/gi)) lista.push(`${m[1]} ${m[2]}`)
  for (const frase of texto.replace(/lleva(?:\s+tambi[eé]n)?:?[^.;\n]*[.;]?/gi, '').split(/[;\n]|\.(?=\s|$)/)) {
    if (EN_VEZ.test(frase)) lista.push(frase)
  }
  return lista.map(f => f.replace(/\s+/g, ' ').trim().toLowerCase()).filter(Boolean)
}

/**
 * Lo que la nota dice que LLEVA ("Lleva: consomé, sopa de caracol, sin agua y con salsa" → "consomé, sopa de caracol,
 * y con salsa"), sin lo que dice que no lleva ("sin agua") ni lo que cambió ("en vez de sopa").
 * `soloTambien`: solo lo de "Lleva también: …" (así escribe el bot lo que la comida del día lleva de más).
 */
function loQueLleva(nota: string | null | undefined, soloTambien = false): string {
  if (!nota) return ''
  const patron = soloTambien ? /lleva\s+tambi[eé]n:?([^.;\n]*)/gi : /lleva(?:\s+tambi[eé]n)?:?([^.;\n]*)/gi
  return [...nota.matchAll(patron)].map(m => m[1]).join(' , ')
    .replace(/\(?\s*\ben\s+(?:vez|lugar)\s+de(?:l|\s+la|\s+el)?\s+[a-záéíóúñ/]+(?:\s+o\s+[a-záéíóúñ]+)?\s*\)?/gi, ' ')
    .replace(/\bsin\s+(?:la\s+|el\s+)?[a-záéíóúñ]+/gi, ' ')
}

/**
 * Las sopas (letras) y las guarniciones que dice la nota. Casi siempre es una de cada una, pero el cliente puede
 * cambiar la sopa por la otra guarnición ("Lleva: espagueti y arroz" → A + E, sin sopa) o la guarnición por la otra
 * sopa ("Lleva: consomé y sopa de caracol" → C + S, sin arroz): eso está permitido y no cuesta.
 */
function acompana(nota: string | null | undefined, soloTambien = false): { sopas: string[]; guarniciones: Guarnicion[] } {
  const lleva = loQueLleva(nota, soloTambien)
  const sopas = [/consom/i.test(lleva) ? 'C' : null, /lentej/i.test(lleva) ? 'L' : /sopa|crema|caldo/i.test(lleva) ? 'S' : null]
  const guarniciones = [/arroz/i.test(lleva) ? ARROZ : null, /espag/i.test(lleva) ? ESPAGUETI : null, /frijol/i.test(lleva) ? FRIJOLES : null]
  return { sopas: sopas.filter((x): x is string => !!x), guarniciones: guarniciones.filter((x): x is Guarnicion => !!x) }
}

const EN_VEZ_DE_GUARNICION = /\ben\s+(?:vez|lugar)\s+de(?:l)?\s+(?:el\s+|la\s+)?(?:arroz|espag|pasta|guarnici)/i

/**
 * Las guarniciones con lo que el cliente pidió distinto (`cambio`: frijoles, ensalada, verduras). Lo REEMPLAZA si la
 * nota dice "en vez de arroz / espagueti" o si no llevaba ninguna; si no, va ADEMÁS: "frijoles y espagueti" lleva los
 * dos (25/11, Brenda: salía "F" y se perdía el espagueti).
 */
function conCambio(lista: Guarnicion[], cambio: Guarnicion | null, nota: string | null | undefined): Guarnicion[] {
  if (!cambio) return lista
  if (!lista.length || EN_VEZ_DE_GUARNICION.test(nota ?? '')) return [cambio]
  return lista.some(g => g.letra === cambio.letra) ? lista : [...lista, cambio]
}

/** Sopas y guarniciones de un platillo a la carta, sacadas de su nota "Lleva: consomé, espagueti y agua". */
function acompanaCarta(nota: string | null | undefined): { sopas: string[]; guarniciones: Guarnicion[] } {
  const { sopas, guarniciones } = acompana(nota)
  return { sopas, guarniciones: conCambio(guarniciones, cambioDeGuarnicion(nota, guarniciones.length > 0), nota) }
}

const conQueVa = (guarniciones: Guarnicion[]) => `con ${guarniciones.map(g => g.texto).join(' y ')}`

const notaDe = (i: ItemPedido | undefined) => i?.modificadores_json?.notas ?? null

/** Las comidas del día guardan la misma nota en cada uno de sus platillos (sopa, arroz, guisado, agua). */
const notaDelPaquete = (del: ItemPedido[]) => notaDe(del.find(x => notaDe(x)))

/**
 * Las guarniciones de una comida del día: lo que pidió en su lugar o, si no, su arroz o espagueti; y la segunda si
 * cambió la sopa por ella ("Lleva también: espagueti (en vez de sopa)").
 */
function guarnicionesDelPaquete(del: ItemPedido[]): Guarnicion[] {
  const arroz = del.find(x => cat(x) === 'ARROZ')
  const nota = notaDelPaquete(del)
  const lista = arroz ? [guarnicionDeNombre(nombre(arroz))] : []
  for (const g of acompana(nota, true).guarniciones) if (!lista.some(x => x.letra === g.letra)) lista.push(g)
  // Lo que pidió distinto: en vez de su arroz o espagueti, o además de él ("frijoles y espagueti" lleva los dos)
  return conCambio(lista, cambioDeGuarnicion(nota, !!arroz), nota)
}

/** Las sopas (letras) de una comida del día: la que eligió y la segunda si cambió el arroz por ella. */
function sopasDelPaquete(del: ItemPedido[]): string[] {
  const sopa = del.find(i => cat(i) === 'SOPA')
  const lista = sopa ? [letraSopa(nombre(sopa))] : []
  // Si cambió el arroz por OTRA de la misma sopa ("Lleva también: lentejas (en vez de arroz)"), lleva dos: "L + L"
  for (const letra of acompana(notaDelPaquete(del), true).sopas) lista.push(letra)
  return lista
}

// --- Para quién es cada comida ("Para: Nancy", "Para Beto.", "A nombre de Ofelia", "(para Bety)") ---

const PARA = /(?:^|[;.\n(]\s*)(?:para|a nombre de)\s*:?\s+([^;\n()]+)/i
const sinRegex = (t: string) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// Títulos que se escriben con punto y siguen con el nombre: "el mtro. Armando", "Lic. Pérez", "Dra. Ana"
const TITULO = /(?:^|\s)(?:mtr[oa]|maestr[oa]|lic|ing|dra?|sra?|srita|prof(?:r?a)?|arq|c\.?p|don|do[ñn]a|[a-zñ])$/i

/** La persona para la que es ese renglón, si la nota lo dice (el pedido sigue siendo de quien escribió). */
export function paraDe(nota: string | null | undefined): string | null {
  const m = nota?.match(PARA)
  if (!m) return null
  // Hasta donde empieza otra indicación: "Beto. Lleva: consomé…" → "Beto"; "el mtro. Armando" → "mtro. Armando".
  // El nombre termina en el primer punto que no sea de un título ("mtro.", "lic.", "dra."): "Álvaro. Muslo." →
  // "Álvaro". Antes solo se cortaba ante ciertas palabras y "Para Álvaro. Va con: Pollo en pipian. Estrellado" (el
  // huevo de Álvaro, 30/11) no se reconocía: el huevo salió en el renglón de quien escribió (FBR).
  let hasta = m[1].length
  for (const corte of m[1].matchAll(/([.,])\s+/g)) {
    const antes = m[1].slice(0, corte.index), despues = m[1].slice(corte.index + corte[0].length)
    const esTitulo = corte[1] === '.' && TITULO.test(antes)
    const otraIndicacion = /^(?:lleva|con|sin|solo|no|pide|quiere|va)\b/i.test(despues)
    if (otraIndicacion || (corte[1] === '.' && !esTitulo)) { hasta = corte.index; break }
  }
  const persona = m[1].slice(0, hasta).replace(/[.,\s]+$/, '').replace(/^(?:el|la)\s+(?=\S+\s+\S)/i, '').trim()
  if (!persona || persona.length > 40 || /^(?:las?\s|los\s|hoy|ma[ñn]ana|llevar|comer|aqu[ií]|ahorita|\d)/i.test(persona)) return null
  return persona
}

/** La nota sin el "Para: Nancy" (ese dato ya sale como nombre del renglón). */
function sinPara(nota: string | null | undefined): string {
  if (!nota) return ''
  const persona = paraDe(nota)
  if (!persona) return nota
  return nota
    .replace(new RegExp(`\\(\\s*(?:para|a nombre de)\\s*:?\\s+(?:(?:el|la)\\s+)?${sinRegex(persona)}\\s*\\)`, 'i'), '')
    .replace(new RegExp(`(?:para|a nombre de)\\s*:?\\s+(?:(?:el|la)\\s+)?${sinRegex(persona)}[.;,]?\\s*`, 'i'), '')
    .trim()
}

/** ¿La frase dice un cambio ("… en vez de …", "con frijoles")? Esos van aparte, con `cambiosDe`, o ya van en la clave. */
const esCambioDeGuarnicion = (frase: string) => EN_VEZ.test(frase) || /^\s*con\s+(?:frijoles|ensalada|verduras?)\s*$/i.test(frase)

/**
 * La nota para leer junto al renglón: primero lo que el cliente cambió ("espagueti en vez de ensalada") y luego lo
 * demás ("Sin ensalada", "Sin agua", "Con cubiertos"). Sin "Para…" (ya es el nombre) ni "Lleva: …" (ya va en las letras).
 */
function restoDeNota(nota: string | null | undefined): string | null {
  const resto = sinPara(nota).replace(/lleva(?:\s+tambi[eé]n)?:?[^.;\n]*[.;]?/gi, '').split(/[;\n]|\.(?=\s|$)/).map(s => s.trim())
    .filter(s => s && !esCambioDeGuarnicion(s))
  const partes = [...cambiosDe(nota), ...resto]
  return partes.length ? partes.join('; ') : null
}

// "Sopa extra" y las órdenes sueltas de acompañamiento aunque estén en la carta ("Orden de sopa, consomé, arroz o
// espagueti", "Pieza de aguacate"): las arma empaque, no van a cocina ni a la plancha. Igual que pedidos.es_extra.
// También el consomé por litro o medio litro: se sirve de la olla.
const PATRON_EXTRA = /\bextras?\b|^\s*(orden|pieza|porci[oó]n|media orden)\s+de\s+(sopa|consom|arroz|espag|frijol|papa|aguacate|huevo|pl[aá]tano|verdura|tortilla|ensalada|agua)|^\s*(cubiertos?|desechables?|servilletas?|bolsas?|popotes?)\b|\blitros?\b/i
const esExtra = (i: ItemPedido) => PATRON_EXTRA.test(nombre(i))
export const vaACocina = (i: ItemPedido) => ['GUISADO', 'CARTA'].includes(cat(i)) && !esExtra(i)

export const PLANCHA = 'Plancha'
export const esEstacionPlancha = (nombreEstacion: string | null | undefined) => (nombreEstacion ?? '').trim().toLowerCase() === PLANCHA.toLowerCase()
/** La carta siempre se hace en la plancha; un guisado del día solo si su estación es Plancha (ej. pescado empanizado). */
export const vaAPlancha = (i: ItemPedido) => cat(i) === 'CARTA' || esEstacionPlancha(i.platillos?.estaciones?.nombre)

/**
 * Lo que cocina prepara de un platillo con su guarnición: "Gorditas con arroz", "Pechuga asada con espagueti",
 * "Chilaquiles verdes con pollo con frijoles". Si no pidió guarnición: "… sin guarnición".
 */
function textoDeCocina(p: PedidoBloque, i: ItemPedido): string {
  const { platillo, conQue } = partesDeCocina(p, i)
  return `${platillo} ${conQue}`
}

/** El platillo y su guarnición por separado: { platillo: "Pechuga en crema", conQue: "con arroz" }. */
function partesDeCocina(p: PedidoBloque, i: ItemPedido): { platillo: string; conQue: string } {
  const guarniciones = i.pedido_paquete_id
    ? guarnicionesDelPaquete(p.items_pedido.filter(x => x.pedido_paquete_id === i.pedido_paquete_id))
    : acompanaCarta(notaDe(i)).guarniciones
  return { platillo: nombreCorto(i), conQue: guarniciones.length ? conQueVa(guarniciones) : 'sin guarnición' }
}

/**
 * Lo que cocina debe saber de un platillo además de su guarnición: los cambios que pidió el cliente y que no van ya en
 * "con frijoles" ("espagueti en vez de ensalada", "lentejas en vez de arroz") y cómo prepararlo ("Sin ensalada").
 */
function indicacionesDeCocina(i: ItemPedido): string | null {
  const cambios = cambiosDe(notaDe(i)).filter(c => !cambioDeGuarnicion(c, true))
  const prep = prepSinPieza(notaDePreparacion(notaSinOpcion(i)), nombre(i))
  const partes = [...cambios, ...(prep ? [prep] : [])]
  return partes.length ? partes.join('; ') : null
}

// Lo que se agrega o se quita al EMPACAR, no al cocinar: verduras y salsas de encima y guarniciones. Si el platillo
// lleva eso en su nombre ("Sin cebolla" en un bistec encebollado) es de la cocinera.
const DE_ENCIMA = /\b(ceboll\w*|jitomates?|tomates?|lechugas?|pepinos?|aguacates?|cremas?|quesos?|salsas?|salsitas?|chiles?|cilantro|rabanos?|nopal\w*|ensaladas?|arroz|espagueti|sopas?|consome|frijol\w*|verduras?)\b/g
// Lo que SIEMPRE es de empaque: pan, tortillas y botanas, aderezos, limones, bebidas, envases y lo que va aparte
const SIEMPRE_DE_EMPAQUE = /\b(limon\w*|tortillas?|bolillos?|pan(es)?|totopos?|saladitas?|galletas?|aderezos?|mayonesa|catsup|mostaza|guacamole|coca|refrescos?|latas?|botellas?|jugos?|aguas?|tapas?|envases?|charolas?|unicel|bolsas?|botecit\w*|botes?|cubiertos?|servilletas?|extra|aparte)\b|por separado|en vez de/

/**
 * Las indicaciones que son de la COCINERA (cómo prepararlo): "Muy dorada", "Picar la pechuga en pedacitos",
 * "Con huevo y pollo", "Sin crema" en una pechuga en crema, "Sin aguacate ni jitomate" en unos tacos dorados: lo que
 * el cliente pide QUITARLE al platillo lo hace quien lo sirve (26/11). Lo que se pone al empacar ("Con 1 bolillo",
 * "Con salsitas", "2 botecitos de crema", "espagueti en vez de sopa", "Sin arroz") se queda solo en Empaque.
 * Un ingrediente de encima que forma parte del platillo ("Sin cebolla" en un bistec encebollado, "Sin salsa" en una
 * costilla en salsa verde) sí es de la cocinera.
 */
export function soloDeCocina(indicaciones: string | null, platillo: string): string | null {
  if (!indicaciones) return null
  // Las palabras del platillo, también sin el "en" de "encebollado" o "enchiladas"
  const palabras = sinAcentos(platillo).split(/[^a-z0-9ñ]+/).filter(Boolean).flatMap(w => (w.startsWith('en') ? [w, w.slice(2)] : [w]))
  const enElPlatillo = (palabra: string) => palabras.some(w => w.startsWith(palabra.slice(0, 4)))
  const quedan: string[] = []
  for (const frase of indicaciones.split(/;\s*/)) {
    // "Sin aguacate, jitomate y cebolla": lo que sigue a un "Sin …" también es quitar
    let quitando = false
    const deLaFrase: string[] = []
    for (const trozo of frase.split(/,\s*/).map(f => f.trim())) {
      const f = sinAcentos(trozo)
      if (/^sin\b/.test(f)) quitando = true
      else if (/^(con|y|mas|poco|muy|bien|extra)\b/.test(f)) quitando = false
      if (!f || SIEMPRE_DE_EMPAQUE.test(f)) continue
      const deEncima = [...f.matchAll(DE_ENCIMA)].map(m => m[0])
      // 26/11 (Ingrid, tacos dorados "sin aguacate ni jitomate"): lo que se QUITA del platillo lo hace quien lo sirve
      // (la cocinera), salvo la sopa y la guarnición, que van aparte en la bolsa
      const quitaDelPlatillo = quitando && deEncima.length > 0 && deEncima.every(p => !QUE_VA_APARTE.test(p))
      if (quitaDelPlatillo || deEncima.every(enElPlatillo)) deLaFrase.push(trozo)
    }
    if (deLaFrase.length) quedan.push(deLaFrase.join(', '))
  }
  return quedan.length ? quedan.join('; ') : null
}

// La sopa y la guarnición van en su propio envase: "Sin sopa", "Sin arroz", "Sin ensalada" son de Empaque
const QUE_VA_APARTE = /^(arroz|espagueti|sopas?|consome|frijol\w*|verduras?|ensaladas?)$/

// --- En qué va cada platillo que se cocina (lo marca la dueña; las cocineras no usan el sistema) ---

/** Falta pedirlo a cocina. */
export const faltaPedir = (i: ItemPedido) => vaACocina(i) && i.estado_preparacion === 'PENDIENTE'
/** Ya se pidió a cocina y todavía no se empaca. */
export const yaPedido = (i: ItemPedido) => vaACocina(i) && i.estado_preparacion === 'PEDIDO'
/** Ya está en su bolsa. */
export const empacado = (i: ItemPedido) => vaACocina(i) && i.estado_preparacion === 'LISTO'

// --- Comandas: todo lo que hay que preparar, junto ---

export interface PlatilloComanda {
  platillo: string
  total: number
  // "con arroz" 3, "con espagueti" 1, "con frijoles" 2. `quienes`: de quién es cada una ("Grecia", "Ara ×2"), para
  // ubicar en la pantalla cuál falta (no se imprime en la comanda)
  guarniciones: { conQue: string; cantidad: number; quienes: string[] }[]
  // La pieza del pollo que pidieron: "muslo" 3, "pierna" 2, "sin decir pieza" 4. Vacío si nadie dijo pieza
  piezas: { pieza: string; cantidad: number }[]
  notas: string[] // Cómo prepararlo, cuando el cliente pidió algo especial ("1 con arroz: sin cebolla")
}

// --- La pieza del pollo: muslo o pierna ---

export const SIN_PIEZA = 'sin decir pieza'
const PIEZAS: { pieza: string; patron: RegExp }[] = [
  { pieza: 'pierna con muslo', patron: /\bpiernas?\s+(?:y|con)\s+muslos?\b|\bmuslos?\s+(?:y|con)\s+piernas?\b/ },
  { pieza: 'muslo', patron: /\bmuslos?\b/ },
  { pieza: 'pierna', patron: /\bpiernas?\b/ },
]
const ORDEN_PIEZA = ['muslo', 'pierna', 'pierna con muslo', SIN_PIEZA]

/**
 * La pieza que pidió el cliente, sacada de la nota del platillo ("Muslo.", "Con pierna", "Pollo en pipián muslo",
 * "Pollo/muslos en pipián"): cocina necesita saber cuántos son de muslo y cuántos de pierna. null si no dijo. No cuenta
 * cuando el propio platillo se llama así ("Pierna de cerdo adobada").
 */
export function piezaPedida(nota: string | null | undefined, platillo: string): string | null {
  const dicho = sinAcentos(sinPara(nota)), delPlatillo = sinAcentos(platillo)
  if (!dicho) return null
  return PIEZAS.find(x => x.patron.test(dicho) && !x.patron.test(delPlatillo))?.pieza ?? null
}

/** Las indicaciones de preparación sin lo que solo repite la pieza ("Con pierna", "Pollo en pipián muslo"): ya va aparte. */
function prepSinPieza(prep: string | null, platillo: string): string | null {
  if (!prep) return null
  const delPlatillo = new Set(sinAcentos(platillo).split(/[^a-z0-9ñ]+/))
  const soloLaPieza = (frase: string) => {
    const f = sinAcentos(frase)
    return /\b(muslos?|piernas?)\b/.test(f)
      && f.split(/[^a-z0-9ñ]+/).every(w => !w || delPlatillo.has(w) || /^(muslos?|piernas?|pollo|pieza|piezas|con|de|en|el|la|los|las|y|una?|su|del)$/.test(w))
  }
  const quedan = prep.split('; ').filter(frase => !soloLaPieza(frase))
  return quedan.length ? quedan.join('; ') : null
}

const ORDEN_GUARNICION = ['con arroz', 'con espagueti', 'con frijoles', 'con ensalada', 'con verduras']
const lugarDeGuarnicion = (conQue: string) => {
  const i = ORDEN_GUARNICION.indexOf(conQue)
  return i >= 0 ? i : conQue === 'sin guarnición' ? 8 : 5
}

/**
 * Para la pestaña Comandas: los platillos de un lado (plancha o guisados del día) sumados SIN importar el lugar ni la
 * hora, cada uno con sus guarniciones: Pechuga en crema 6 = 3 con arroz + 1 con espagueti + 2 con frijoles.
 * Un guisado del día que se hace en la plancha (su estación es Plancha, ej. filete de pescado) cuenta en plancha.
 * Solo lo que FALTA PEDIR a cocina, salvo `todo`. `cuenta`: para sumar solo algunos platillos (ej. lo ya pedido).
 */
export function comandasPorPlatillo(pedidos: PedidoBloque[], plancha: boolean, todo = false, cuenta?: (i: ItemPedido) => boolean): PlatilloComanda[] {
  const grupos = new Map<string, PlatilloComanda>()
  // De quién es cada platillo, por guarnición: nombre → cuántas
  const nombres = new Map<string, Map<string, number>>()
  for (const p of pedidos) {
    // La persona de cada comida ("Para Cris" dentro del pedido de Ara) o, si no dice, quien pidió
    let deQuien: Map<string, string> | null = null
    const personaDe = (id: string) => {
      if (!deQuien) {
        deQuien = new Map()
        for (const parte of partesDelPedido(p)) for (const l of parte.lineas) for (const itemId of l.itemIds) deQuien.set(itemId, parte.persona)
      }
      const persona = deQuien.get(id)
      return persona && persona !== 'Sin nombre' ? persona : quienPide(p)
    }
    for (const i of p.items_pedido) {
      if (!vaACocina(i) || vaAPlancha(i) !== plancha) continue
      if (cuenta ? !cuenta(i) : !todo && i.estado_preparacion !== 'PENDIENTE') continue
      const { platillo, conQue } = partesDeCocina(p, i)
      const g = grupos.get(platillo) ?? { platillo, total: 0, guarniciones: [], piezas: [], notas: [] }
      g.total += i.cantidad
      const linea = g.guarniciones.find(x => x.conQue === conQue)
      if (linea) linea.cantidad += i.cantidad
      else g.guarniciones.push({ conQue, cantidad: i.cantidad, quienes: [] })
      const suyos = nombres.get(`${platillo}|${conQue}`) ?? new Map<string, number>()
      const persona = personaDe(i.id)
      suyos.set(persona, (suyos.get(persona) ?? 0) + i.cantidad)
      nombres.set(`${platillo}|${conQue}`, suyos)
      // Muslo o pierna, si lo dijo (los que no dijeron se cuentan como "sin decir pieza")
      const pieza = piezaPedida(notaSinOpcion(i), nombre(i)) ?? SIN_PIEZA
      const dePieza = g.piezas.find(x => x.pieza === pieza)
      if (dePieza) dePieza.cantidad += i.cantidad
      else g.piezas.push({ pieza, cantidad: i.cantidad })
      const prep = soloDeCocina(indicacionesDeCocina(i), platillo)
      if (prep) g.notas.push(`${i.cantidad} ${conQue}: ${prep}`)
      grupos.set(platillo, g)
    }
  }
  for (const g of grupos.values()) {
    g.guarniciones.sort((a, b) => lugarDeGuarnicion(a.conQue) - lugarDeGuarnicion(b.conQue) || a.conQue.localeCompare(b.conQue, 'es'))
    for (const x of g.guarniciones) {
      x.quienes = [...(nombres.get(`${g.platillo}|${x.conQue}`) ?? new Map<string, number>()).entries()]
        .sort((a, b) => a[0].localeCompare(b[0], 'es')).map(([nombre, n]) => (n > 1 ? `${nombre} ×${n}` : nombre))
    }
    // Si nadie dijo pieza no hay nada que desglosar
    g.piezas = g.piezas.some(x => x.pieza !== SIN_PIEZA) ? g.piezas.sort((a, b) => ORDEN_PIEZA.indexOf(a.pieza) - ORDEN_PIEZA.indexOf(b.pieza)) : []
  }
  return [...grupos.values()].sort((a, b) => b.total - a.total || a.platillo.localeCompare(b.platillo, 'es'))
}

const minutosDe = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5))

/**
 * Indicaciones de preparación de un platillo para la comanda impresa, sin datos del cliente: se quita "Lleva: …" (ya
 * va en la guarnición), "Para Beto" (nombres), lo de la sopa (es de empaque) y lo de frijoles (ya va en la guarnición).
 */
export function notaDePreparacion(nota: string | null | undefined): string | null {
  if (!nota) return null
  const partes = sinPara(nota)
    .replace(/lleva:?[^.;]*[.;]?/gi, '')
    .split(/[.;\n]/)
    .map(s => s.trim())
    .filter(s => s && !/^(?:para|a nombre de):?\s/i.test(s) && !/\b(sopa|consom|frijol)/i.test(s) && !/\bde\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+$/.test(s))
    // El cambio de guarnición ya va en "con ensalada"
    .filter(s => !esCambioDeGuarnicion(s))
    // Fuera lo que es de empaque y no de la cocina ("Sin cubiertos", "No olvidar el postre") y la palabra suelta que
    // no dice cómo prepararlo (casi siempre un nombre: "Armando")
    .filter(s => !/cubiert|postre|servilleta|desechable|bolsa|popote|\baguas?\b|\bpag[ao]|\$\s*\d|billete|envase|lentej/i.test(s))
    .filter(s => /\s/.test(s) || /dorad|cocid|asad|picos|picante|sec[ao]|jugos|delgad|tostad|suave|quemad|t[eé]rmino|tiern/i.test(s))
  return partes.length ? partes.join('; ') : null
}

export type EstadoComida = 'sin_pedir' | 'pedido' | 'empacado'
const estadoDe = (i: ItemPedido): EstadoComida => (i.estado_preparacion === 'LISTO' ? 'empacado' : i.estado_preparacion === 'PENDIENTE' ? 'sin_pedir' : 'pedido')

/**
 * Un renglón del pedido, como lo anota la dueña: una comida ("C | A | Chile relleno", "Pechuga asada (C | E)") o un
 * extra ("+ Sopa extra"). `para`: la persona para la que es cuando el chat pidió para varias ("Nancy"); null = quien
 * escribió. `itemIds`/`estado`: lo que se tacha de ese renglón en Empaque y en qué va (el guisado de la comida, el
 * platillo de la carta o el extra); sin nada que tachar (una comida a la que le falta el guisado) van vacíos.
 */
export interface LineaComida {
  clave: string
  texto: string
  cantidad: number
  nota: string | null
  para: string | null
  platillo: string | null
  itemIds: string[]
  estado: EstadoComida | null
  // false = un extra o algo que no se cocina (cubiertos, sopa extra, huevo): no va a Comandas, pero en Empaque también
  // lleva su palomita (`itemIds`/`estado`: 'sin_pedir' = sin empacar, 'empacado' = ya en la bolsa)
  seCocina: boolean
  // De una comida (del día o de la carta), para escribirla siempre igual: sopa │ guarnición │ platillo. En letras
  // ("C", "A + E") o "sin sopa" / "sin arroz" si no lleva. null en los extras
  sopa: string | null
  guarnicion: string | null
  // Lo que cocina debe saber de ese platillo: la pieza (MUSLO), lo que cambió el cliente y cómo prepararlo
  cocina: string[]
  delDia: boolean // Es una comida del día (su guisado), no un platillo de la carta ni un extra
}

/** Sopa y guarnición en letras, como se escriben en la clave: "C" y "A", "L + L" y "sin arroz", "sin sopa" y "A + E". */
const enLetras = (sopas: string[], guarniciones: Guarnicion[]) => ({
  sopa: sopas.length ? sopas.join(' + ') : SIN_SOPA,
  guarnicion: guarniciones.length ? guarniciones.map(g => g.letra).join(' + ') : SIN_ARROZ,
})

/** Lo de cocina de un platillo, en pedazos: ["MUSLO", "espagueti en vez de ensalada", "Sin ensalada"]. */
function paraCocina(i: ItemPedido): string[] {
  const pieza = piezaPedida(notaSinOpcion(i), nombre(i))
  const indicaciones = indicacionesDeCocina(i)
  return [...(pieza ? [pieza.toUpperCase()] : []), ...(indicaciones ? indicaciones.split('; ') : [])]
}

/**
 * El pedido COMPLETO, renglón por renglón: primero las comidas del día, luego la carta y al final los extras.
 * Cada comida en clave: "C | A | Chile relleno", "Pechuga asada (C | E)", "+ Sopa extra".
 */
export function claveDelPedido(p: PedidoBloque): LineaComida[] {
  const lineas: LineaComida[] = []
  // De cada renglón: si lleva arroz (ahí va el huevo o el plátano) y si es una comida o un extra
  const conArroz = new Set<string>(), sonComida = new Set<string>()
  const huevos: { linea: LineaComida; item: ItemPedido }[] = []
  for (const pp of p.pedido_paquetes) {
    const del = p.items_pedido.filter(i => i.pedido_paquete_id === pp.id)
    const guisado = del.find(i => cat(i) === 'GUISADO')
    const { sopa, guarnicion } = enLetras(sopasDelPaquete(del), guarnicionesDelPaquete(del))
    const nota = notaDelPaquete(del)
    const platillo = guisado ? nombreCorto(guisado) : null
    sonComida.add(pp.id)
    if (guarnicionesDelPaquete(del).some(g => g.letra === ARROZ.letra)) conArroz.add(pp.id)
    lineas.push({
      clave: pp.id, texto: [sopa, guarnicion, platillo ?? pp.paquetes?.nombre ?? 'Comida'].join(' | '),
      cantidad: pp.cantidad, nota: restoDeNota(nota), para: paraDe(nota), platillo,
      itemIds: guisado ? [guisado.id] : [], estado: guisado ? estadoDe(guisado) : null, seCocina: true,
      sopa, guarnicion, cocina: guisado ? paraCocina(guisado) : [], delDia: true,
    })
  }
  const sueltos = p.items_pedido.filter(x => !x.pedido_paquete_id)
  // La carta antes que los extras
  for (const i of [...sueltos.filter(vaACocina), ...sueltos.filter(x => !vaACocina(x))]) {
    const nota = notaDe(i)
    const { sopas, guarniciones } = acompanaCarta(nota)
    // "C | E" lo de siempre; "A + E" si cambió la sopa por la otra guarnición; "C + S" si cambió el arroz por sopa
    const letras = [sopas.join(' + '), guarniciones.map(g => g.letra).join(' + ')].filter(Boolean)
    const seCocina = vaACocina(i)
    const corto = nombreCorto(i)
    const linea: LineaComida = {
      // Un extra va con "+"; el consomé por litro no es un extra: es una comida completa que arma empaque
      clave: i.id, texto: seCocina ? `${corto}${letras.length ? ` (${letras.join(' | ')})` : ''}` : /\blitros?\b/i.test(nombre(i)) ? nombre(i) : `+ ${nombre(i)}`,
      // La nota "Lleva: …" ya quedó en letras; solo se muestra lo demás (ej. "sin crema")
      // Un extra que no dice "Para X." pero nombra a una de las personas del pedido ("huevo para el arroz de Álvaro")
      // es de esa persona, no de quien escribió
      cantidad: i.cantidad, nota: restoDeNota(notaSinOpcion(i)), para: paraDe(nota) ?? (seCocina ? null : personaNombrada(nota, lineas)),
      platillo: seCocina ? corto : null,
      // Un extra suelto también se tacha en Empaque (su palomita), aunque no se cocine ni vaya a Comandas
      itemIds: [i.id], estado: estadoDe(i), seCocina,
      ...(seCocina ? { ...enLetras(sopas, guarniciones), cocina: paraCocina(i) } : { sopa: null, guarnicion: null, cocina: [] }),
      delDia: seCocina && cat(i) === 'GUISADO',
    }
    if (seCocina) {
      sonComida.add(i.id)
      if (guarniciones.some(g => g.letra === ARROZ.letra)) conArroz.add(i.id)
    } else if (ES_HUEVO_O_PLATANO.test(nombre(i))) huevos.push({ linea, item: i })
    else if (cat(i) === 'ARROZ' || /^\s*(orden de\s+)?arroz\b/i.test(nombre(i))) conArroz.add(i.id) // Una orden de arroz suelta
    lineas.push(linea)
  }
  return huevos.length ? conElHuevoEnSuComida(lineas, huevos, conArroz, sonComida) : lineas
}

/** La persona de las comidas ya puestas a la que nombra esa nota, si es UNA sola ("…para el arroz de Álvaro"). */
function personaNombrada(nota: string | null | undefined, lineas: LineaComida[]): string | null {
  if (!nota) return null
  const dichas = new Set(palabrasDe(nota))
  const personas = [...new Set(lineas.map(l => l.para).filter((x): x is string => !!x))]
  const nombradas = personas.filter(x => { const w = palabrasDe(x); return w.length > 0 && w.every(y => dichas.has(y)) })
  return nombradas.length === 1 ? nombradas[0] : null
}

// --- El huevo o el plátano del arroz: con cuál comida va ---

const ES_HUEVO_O_PLATANO = /\bhuevos?\b|\bpl[aá]tanos?\b/i

/**
 * El huevo o el plátano se pide para el arroz de UNA comida ("arroz con huevo estrellado"), pero se guarda como un
 * extra suelto y salía hasta abajo del pedido sin decir de cuál era. Aquí se pone justo debajo de su comida y dice con
 * cuál va: "+ Huevo → para el arroz de Tacos dorados". Se busca entre las comidas de la misma persona: la que lleva
 * arroz; si varias llevan arroz, la que nombra la nota; si hay uno para cada una, lo dice; si no se puede saber, queda
 * al final con "⚠ falta saber con cuál comida va".
 */
function conElHuevoEnSuComida(lineas: LineaComida[], huevos: { linea: LineaComida; item: ItemPedido }[], conArroz: Set<string>, sonComida: Set<string>): LineaComida[] {
  const persona = (l: LineaComida) => palabrasDe(l.para ?? '').join(' ')
  const debajoDe = new Map<string, LineaComida[]>()
  const sueltos = new Set(huevos.map(h => h.linea))
  for (const { linea, item } of huevos) {
    const nota = sinAcentos(notaDe(item) ?? '')
    // "Huevo" o "Plátano" si la nota dice cuál; si no, como se llama en el menú ("Huevo o plátano")
    const que = /platano/.test(nota) && !/huevo/.test(nota) ? 'Plátano' : /huevo/.test(nota) && !/platano/.test(nota) ? 'Huevo' : nombre(item)
    let suyas = lineas.filter(l => !sueltos.has(l) && persona(l) === persona(linea))
    // El huevo no dice de quién es y quien escribió no tiene comida propia (pidió para otros): se busca entre todas
    const deOtros = !linea.para && !suyas.some(l => sonComida.has(l.clave))
    if (deOtros) suyas = lineas.filter(l => !sueltos.has(l))
    const deArroz = suyas.filter(l => conArroz.has(l.clave))
    let candidatas = deArroz.length ? deArroz : suyas.filter(l => sonComida.has(l.clave))
    if (candidatas.length > 1) {
      // "…para el arroz de los tacos": la comida cuyo platillo nombra la nota
      const nombradas = candidatas.filter(l => l.platillo && palabrasDe(l.platillo).some(w => w.length >= 4 && nota.includes(w)))
      if (nombradas.length === 1) candidatas = nombradas
    }
    // Entre comidas de varias personas solo se acomoda si quedó UNA; el huevo pasa a ser de esa persona
    if (deOtros && candidatas.length !== 1) candidatas = []
    if (deOtros && candidatas.length === 1) linea.para = candidatas[0].para
    const deArrozSolo = (l: LineaComida) => conArroz.has(l.clave) && !sonComida.has(l.clave)
    const destino = (l: LineaComida) => (deArrozSolo(l) ? 'el arroz' : conArroz.has(l.clave) ? `el arroz de ${l.platillo ?? 'esa comida'}` : l.platillo ?? 'esa comida')
    // Lo que el bot escribe para decir cuál es ("Huevo.", "Va con: tacos dorados") ya quedó en el renglón
    const sinLoYaDicho = (quitaVaCon: boolean) => (linea.nota ?? '').split('; ')
      .filter(f => !/^(huevos?|pl[aá]tanos?)$/i.test(f.trim()) && !(quitaVaCon && /^va con\b/i.test(f.trim()))).join('; ') || null
    linea.nota = sinLoYaDicho(candidatas.length === 1)
    if (candidatas.length === 1) {
      linea.texto = `+ ${que} → para ${destino(candidatas[0])}`
      debajoDe.set(candidatas[0].clave, [...(debajoDe.get(candidatas[0].clave) ?? []), linea])
    } else if (candidatas.length > 1 && candidatas.reduce((s, l) => s + l.cantidad, 0) === linea.cantidad) {
      linea.texto = `+ ${que} → uno para cada ${deArroz.length ? 'arroz' : 'comida'}`
    } else {
      linea.texto = `+ ${que}`
      if (candidatas.length > 1) linea.nota = [linea.nota, '⚠ falta saber con cuál comida va'].filter(Boolean).join('; ')
    }
  }
  const acomodados = new Set([...debajoDe.values()].flat())
  return lineas.filter(l => !acomodados.has(l)).flatMap(l => [l, ...(debajoDe.get(l.clave) ?? [])])
}

// --- De quién es cada comida: un renglón por persona, y desde qué número se pidió ---

/**
 * Las comidas de UNA persona dentro de un pedido. Un chat puede pedir para varias ("una para Cris y otra para mí") o a
 * nombre de otra ("a nombre de Miguel"): cada persona sale en su propio renglón, como en el cuaderno.
 * `desde`: de quién es el número desde el que se pidió, cuando NO es de esa persona ("Ara"): sirve para rastrear el
 * pedido en WhatsApp. null = lo pidió ella misma desde su número. Por debajo sigue siendo un solo pedido (un folio).
 */
export interface ParteDelPedido {
  clave: string
  persona: string
  desde: string | null
  lineas: LineaComida[]
}

export function partesDelPedido(p: PedidoBloque): ParteDelPedido[] {
  const dueno = nombreCliente(p) // De quién es el número: su ficha en Clientes
  const otro = aNombreDe(p) // Todo el pedido va a nombre de otra persona ("a nombre de Miguel")
  const titular = otro ?? dueno
  const numero = telefonoVisible(p.cliente_telefono)
  const desdeQuien = dueno !== 'Sin nombre' ? dueno : numero ? `+${numero}` : 'un chat sin número'
  const esDelDueno = (n: string) => dueno !== 'Sin nombre' && mismaPersona(n, dueno)
  const partes: ParteDelPedido[] = []
  const parteDe = (persona: string) => {
    let parte = partes.find(x => palabrasDe(x.persona).join(' ') === palabrasDe(persona).join(' '))
    if (!parte) {
      parte = { clave: `${p.id}|${partes.length}`, persona, desde: persona === dueno ? null : desdeQuien, lineas: [] }
      partes.push(parte)
    }
    return parte
  }
  for (const l of claveDelPedido(p)) {
    // "Para Ara" desde el número de Ara es de ella misma; "Para Cris" es de otra persona
    const persona = !l.para ? titular : esDelDueno(l.para) ? dueno : otro && mismaPersona(l.para, otro) ? otro : l.para
    parteDe(persona).lineas.push(l)
  }
  if (!partes.length) return [{ clave: `${p.id}|0`, persona: titular, desde: titular === dueno ? null : desdeQuien, lineas: [] }]
  // Extras sueltos sin nombre cuando todas las comidas son de UNA sola persona: van con ella, no en un renglón aparte
  const esComida = (l: LineaComida) => !l.texto.startsWith('+ ')
  const sueltos = partes.find(x => !x.lineas.some(esComida))
  const conComida = partes.filter(x => x.lineas.some(esComida))
  if (sueltos && conComida.length === 1 && partes.length === 2) {
    conComida[0].lineas.push(...sueltos.lineas)
    return conComida
  }
  return partes
}

// --- Guisados del día que se hacen en la plancha ---

// "Bistec" ya NO está en la lista (25/11): el "Bistec de cerdo en salsa pasilla con nopales" es un guisado de olla y
// salió del lado de Plancha. Un bistec que sí se haga en la plancha se manda con el botón 🔥 Plancha de Menú del día.
const DE_PLANCHA = /\b(chuletas?|asad[oa]s?|plancha|parrilla|empanizad[oa]s?|milanesas?|arrachera|cecina|fajitas?|alambres?|hamburguesas?|dorad[oa]s?|empanadas?)\b/
// Lo que va en salsa, caldillo, adobo o mole es un guisado de olla aunque su nombre traiga una palabra de plancha
const DE_OLLA = /\ben\s+(salsa|caldillo|adobo|mole|pipian|chile|crema)\b|\b(guisad[oa]s?|entomatad[oa]s?|encacahuatad[oa]s?)\b/

/**
 * ¿Ese guisado se hace en la plancha, por cómo se llama? ("Chilaquiles verdes con chuleta", "Filete de pescado
 * empanizado", "Pollo asado"). Al cargar el menú del día esos guisados quedan solos del lado de Plancha; para los demás
 * está el botón 🔥 Plancha de Menú del día. Igual que `menu_foto.es_de_plancha` en el backend.
 */
export const esDePlanchaPorNombre = (nombreDelGuisado: string | null | undefined) => {
  const n = sinAcentos(nombreDelGuisado ?? '')
  return DE_PLANCHA.test(n) && !DE_OLLA.test(n)
}

/**
 * Los pedidos de un lugar para empacar, cada uno COMPLETO: juntos los que empiezan con el mismo platillo (primero el
 * platillo con más pedidos, como las hojas del cuaderno) y, dentro, en el orden en que fueron pidiendo.
 */
export function enOrdenDeEmpaque<T extends PedidoBloque>(pedidos: T[]): T[] {
  const primero = new Map(pedidos.map(p => [p.id, claveDelPedido(p).find(l => l.platillo)?.platillo ?? '~']))
  const cuantos = new Map<string, number>()
  for (const platillo of primero.values()) cuantos.set(platillo, (cuantos.get(platillo) ?? 0) + 1)
  const cuando = (a: T, b: T) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || (a.folio ?? 0) - (b.folio ?? 0)
  const enOrden = [...pedidos].sort((a, b) => {
    const pa = primero.get(a.id)!, pb = primero.get(b.id)!
    if (pa !== pb) return (pa === '~' ? 1 : pb === '~' ? -1 : cuantos.get(pb)! - cuantos.get(pa)!) || pa.localeCompare(pb, 'es')
    return cuando(a, b)
  })
  // Los pedidos del MISMO cliente van juntos, uno tras otro (24/11: Olivia pidió dos veces y Alan quedó en medio): todos
  // se ponen donde le toca al primero de ellos
  const cliente = (p: T) => p.cliente_id ?? p.cliente_telefono ?? `nombre:${palabrasDe(nombreCliente(p)).join(' ')}`
  const suyos = new Map<string, T[]>()
  for (const p of enOrden) suyos.set(cliente(p), [...(suyos.get(cliente(p)) ?? []), p])
  const puestos = new Set<string>()
  return enOrden.flatMap(p => {
    if (puestos.has(cliente(p))) return []
    puestos.add(cliente(p))
    return suyos.get(cliente(p))!.sort(cuando)
  })
}

// --- Empaque: los renglones de un lugar, juntos por platillo ---

/** Un renglón de la hoja de Empaque: las comidas de UNA persona. `primera`: es el primer renglón de su pedido. */
/** `otroPedido`: es de un pedido que el cliente hizo aparte, después; se acomoda junto con lo que ya había pedido. */
export interface RenglonDeEmpaque<T extends PedidoBloque = PedidoBloque> { pedido: T; parte: ParteDelPedido; primera: boolean; otroPedido?: boolean }

/** Los renglones que empiezan con el mismo platillo ("Tortitas"), para empacarlos de corrido. */
export interface GrupoDeEmpaque<T extends PedidoBloque = PedidoBloque> {
  platillo: string | null // null = renglones que solo llevan extras
  delDia: boolean
  comidas: number
  renglones: RenglonDeEmpaque<T>[]
}

/**
 * La hoja de un lugar agrupada POR PLATILLO (pedido de Jesús, 25/11: "todos los de tortitas, luego los del bistec; si
 * piden tacos, los tacos juntos"). Primero los guisados del día y luego la carta; dentro de cada parte, primero el
 * platillo con más renglones. Se agrupa por PERSONA (cada renglón), no por pedido: si un chat pidió tortitas para Ana y
 * bistec para Luis, cada uno va con su platillo (el renglón dice "📱 desde el número de…"). Una persona con dos
 * platillos distintos va con el primero. Dentro del grupo, los renglones del mismo cliente van seguidos y, entre
 * clientes, en el orden en que pidieron. Al final, los renglones que solo llevan extras.
 */
export function gruposDeEmpaque<T extends PedidoBloque>(pedidos: T[]): GrupoDeEmpaque<T>[] {
  const grupos = new Map<string, GrupoDeEmpaque<T>>()
  const cuando = (a: T, b: T) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || (a.folio ?? 0) - (b.folio ?? 0)
  const cliente = (p: T) => p.cliente_id ?? p.cliente_telefono ?? `nombre:${palabrasDe(nombreCliente(p)).join(' ')}`
  // 26/11 (Karen LMN: chilaquiles a las 11:40 y pechuga rellena a las 12:51): el pedido que un cliente hace APARTE, más
  // tarde, se empaca junto con lo que ya había pedido. Va al grupo de esa misma persona o, si es para otra, al del
  // primer renglón del cliente. Las personas de UN mismo pedido siguen cada una con su platillo (25/11).
  const grupoDe = new Map<string, string>()
  const pedidosDe = new Map<string, Set<string>>()
  for (const pedido of [...pedidos].sort(cuando)) {
    const c = cliente(pedido)
    const anteriores = pedidosDe.get(c) ?? new Set<string>()
    const otroPedido = anteriores.size > 0 && !anteriores.has(pedido.id)
    partesDelPedido(pedido).forEach((parte, n) => {
      const comida = parte.lineas.find(l => l.platillo)
      const propia = comida ? `${comida.delDia ? 'a' : 'b'}|${comida.platillo}` : 'z|'
      const persona = `${c}|${palabrasDe(parte.persona).join(' ')}`
      const clave = otroPedido ? grupoDe.get(persona) ?? grupoDe.get(c) ?? propia : propia
      const g = grupos.get(clave) ?? { platillo: comida?.platillo ?? null, delDia: !!comida?.delDia, comidas: 0, renglones: [] }
      g.renglones.push({ pedido, parte, primera: n === 0, otroPedido })
      g.comidas += g.platillo ? parte.lineas.filter(l => l.platillo === g.platillo).reduce((s, l) => s + l.cantidad, 0) : 0
      grupos.set(clave, g)
      if (!grupoDe.has(persona)) grupoDe.set(persona, clave)
      if (!grupoDe.has(c)) grupoDe.set(c, clave)
    })
    pedidosDe.set(c, anteriores.add(pedido.id))
  }
  for (const g of grupos.values()) {
    // Los renglones del mismo cliente, seguidos (donde le toca al primero de ellos)
    const suyos = new Map<string, RenglonDeEmpaque<T>[]>()
    for (const r of g.renglones) suyos.set(cliente(r.pedido), [...(suyos.get(cliente(r.pedido)) ?? []), r])
    g.renglones = [...suyos.values()].flat()
  }
  const lugar = (g: GrupoDeEmpaque<T>) => (g.platillo === null ? 2 : g.delDia ? 0 : 1)
  return [...grupos.values()].sort((a, b) => lugar(a) - lugar(b) || b.renglones.length - a.renglones.length
    || (a.platillo ?? '').localeCompare(b.platillo ?? '', 'es'))
}

// --- Empaque: lo de cocina de un lugar, comida por comida ---

/**
 * Un renglón del cuadrito "Falta pedir a cocina" de Empaque: cuántas comidas IGUALES (misma sopa, guarnición, platillo y
 * cambios), y de quién. Se escribe como la clave: "2  L │ A │ Longaniza", y abajo lo que cambió el cliente.
 */
export interface LineaDeCocina {
  clave: string
  cantidad: number
  sopa: string
  guarnicion: string
  platillo: string
  cocina: string[]
  quienes: string[]
}

/** Las comidas de un lado (plancha o guisados del día) de esos pedidos, juntas las iguales. `cuenta`: cuáles entran. */
export function lineasDeCocina(pedidos: PedidoBloque[], plancha: boolean, cuenta: (i: ItemPedido) => boolean): LineaDeCocina[] {
  const grupos = new Map<string, LineaDeCocina & { nombres: Map<string, number> }>()
  const porPlatillo = new Map<string, number>()
  for (const p of pedidos) {
    const items = new Map(p.items_pedido.map(i => [i.id, i]))
    for (const parte of partesDelPedido(p)) {
      const persona = parte.persona !== 'Sin nombre' ? parte.persona : quienPide(p)
      for (const l of parte.lineas) {
        const item = l.seCocina && l.itemIds.length ? items.get(l.itemIds[0]) : undefined
        if (!item || !l.platillo || vaAPlancha(item) !== plancha || !cuenta(item)) continue
        const sopa = l.sopa ?? SIN_SOPA, guarnicion = l.guarnicion ?? SIN_ARROZ
        const clave = [l.platillo, sopa, guarnicion, l.cocina.join('; ')].join('|')
        const g = grupos.get(clave) ?? { clave, cantidad: 0, sopa, guarnicion, platillo: l.platillo, cocina: l.cocina, quienes: [], nombres: new Map<string, number>() }
        g.cantidad += l.cantidad
        g.nombres.set(persona, (g.nombres.get(persona) ?? 0) + l.cantidad)
        grupos.set(clave, g)
        porPlatillo.set(l.platillo, (porPlatillo.get(l.platillo) ?? 0) + l.cantidad)
      }
    }
  }
  return [...grupos.values()]
    .map(({ nombres, ...g }) => ({ ...g, quienes: [...nombres.entries()].sort((a, b) => a[0].localeCompare(b[0], 'es')).map(([quien, n]) => (n > 1 ? `${quien} ×${n}` : quien)) }))
    // Juntos los del mismo platillo (primero el más pedido); dentro, primero los que no cambiaron nada
    .sort((a, b) => porPlatillo.get(b.platillo)! - porPlatillo.get(a.platillo)! || a.platillo.localeCompare(b.platillo, 'es')
      || a.cocina.length - b.cocina.length || b.cantidad - a.cantidad || a.clave.localeCompare(b.clave, 'es'))
}

// --- Buscar pedidos ---

/** WhatsApp mandó a este cliente solo con su código (LID): no se sabe su número. */
export const sinNumero = (p: { cliente_telefono: string | null }) => !!p.cliente_telefono?.startsWith('lid:')

/** No se sabe cómo se llama: ni la plática ni la agenda dieron un nombre. */
export const sinNombre = (p: ConNombre) => nombreCliente(p) === 'Sin nombre'

/**
 * Todo lo que se puede buscar de un pedido, en minúsculas y sin acentos: nombres, teléfono, número, comida, notas y
 * (`escrito`) lo que el cliente escribió hoy en su chat.
 */
export function textoDeBusqueda(p: PedidoBloque, lugar?: string | null, escrito?: string | null): string {
  const partes = [
    nombreCliente(p), p.cliente_nombre, telefonoVisible(p.cliente_telefono), `#${p.folio ?? ''}`, lugar, p.notas,
    sinNumero(p) ? 'sin numero' : null, escrito,
    ...claveDelPedido(p).flatMap(l => [l.texto, l.nota]),
    ...p.items_pedido.flatMap(i => [i.platillos?.nombre, i.modificadores_json?.notas]),
  ]
  return palabrasDe(partes.filter(Boolean).join(' ')).join(' ')
}

/** ¿El pedido tiene todas las palabras buscadas? ("alma filete", "5512", "#56", "acme pollo", "me manda dos") */
export function coincide(p: PedidoBloque, buscado: string, lugar?: string | null, escrito?: string | null): boolean {
  const palabras = palabrasDe(buscado.replace(/#/g, ' #'))
  if (!palabras.length) return true
  const texto = ` ${textoDeBusqueda(p, lugar, escrito)} `
  const folio = String(p.folio ?? '')
  // Un número corto (1 a 3 cifras) es el número de pedido; uno largo se busca en el teléfono
  return palabras.every(w => (/^\d{1,3}$/.test(w) ? folio === w : texto.includes(w)))
}

/** ¿Ese texto (lo escrito en un chat, un nombre, un teléfono) tiene todas las palabras buscadas? */
export function coincideTexto(texto: string, buscado: string): boolean {
  const palabras = palabrasDe(buscado)
  const donde = ` ${palabrasDe(texto).join(' ')} `
  return palabras.length > 0 && palabras.every(w => donde.includes(w))
}

// --- Comanda impresa ---

/**
 * La comanda impresa para las cocineras: SOLO el platillo con su guarnición ("2 Gorditas con arroz", "1 Tacos dorados
 * de pollo sin guarnición") y cómo prepararlo, sin nombres, teléfonos, notas del cliente ni precios. Solo lo pendiente
 * del lado que se imprime (plancha o guisados del día).
 */
export interface LineaDeComanda {
  cantidad: number
  texto: string // "Pechuga empanizada" (el platillo, UNA vez aunque vaya con distintas guarniciones)
  carta: boolean
  // Cada forma distinta de servirlo, ya contada, con su guarnición y lo que la cocinera le hace distinto, para que
  // sepa CUÁL es: { 2, "con arroz", null }, { 1, "con arroz", "Muy dorada" }, { 1, "con espagueti", null }
  variantes: { cantidad: number; con: string; prep: string | null }[]
}

/**
 * Los renglones de la comanda impresa: cada platillo UNA vez con su total y, debajo, cada forma de servirlo: con qué
 * guarnición y, en la misma línea, lo que la cocinera le hace distinto (la pieza del pollo y cómo prepararlo). Lo que
 * es de empaque (pan, verduras, salsas de encima, cambios de guarnición) no sale aquí (`soloDeCocina`).
 */
export function lineasDeComanda(pedidos: PedidoBloque[], plancha: boolean): LineaDeComanda[] {
  const grupos = new Map<string, { cantidad: number; texto: string; carta: boolean; porVariante: Map<string, { cantidad: number; con: string; prep: string | null }> }>()
  for (const p of pedidos) {
    for (const i of p.items_pedido) {
      if (!vaACocina(i) || i.estado_preparacion !== 'PENDIENTE' || vaAPlancha(i) !== plancha) continue
      const { platillo, conQue } = partesDeCocina(p, i)
      const carta = !i.pedido_paquete_id
      const clave = `${carta ? 'carta' : 'dia'}|${platillo}`
      const g = grupos.get(clave) ?? { cantidad: 0, texto: platillo, carta, porVariante: new Map() }
      g.cantidad += i.cantidad
      const pieza = piezaPedida(notaSinOpcion(i), nombre(i))
      const prep = [pieza, soloDeCocina(indicacionesDeCocina(i), platillo)].filter(Boolean).join(' · ') || null
      const v = g.porVariante.get(`${conQue}|${prep ?? ''}`) ?? { cantidad: 0, con: conQue, prep }
      v.cantidad += i.cantidad
      g.porVariante.set(`${conQue}|${prep ?? ''}`, v)
      grupos.set(clave, g)
    }
  }
  return [...grupos.values()]
    .map(({ porVariante, ...g }) => ({
      ...g,
      // Por guarnición (arroz, espagueti, frijoles…); dentro de cada una, primero las que van normales
      variantes: [...porVariante.values()].sort((a, b) => lugarDeGuarnicion(a.con) - lugarDeGuarnicion(b.con)
        || a.con.localeCompare(b.con, 'es') || Number(!!a.prep) - Number(!!b.prep) || b.cantidad - a.cantidad
        || (a.prep ?? '').localeCompare(b.prep ?? '', 'es')),
    }))
    .sort((a, b) => (a.carta === b.carta ? b.cantidad - a.cantidad || a.texto.localeCompare(b.texto, 'es') : a.carta ? 1 : -1))
}

// --- Empaque: lo que hay que meter en las bolsas, ya sumado ---

export interface Cuenta { nombre: string; cantidad: number }
export interface ResumenEmpaque { sopas: Cuenta[]; guarniciones: Cuenta[]; aguas: Cuenta[]; extras: Cuenta[] }

/**
 * Para la pestaña Empaque: cuántas sopas de cada una, cuántos arroces, espaguetis y frijoles, cuántas aguas y qué
 * extras llevan esos pedidos (lo que arma empaque; los platillos se ven aparte con `comandasPorPlatillo`).
 * En la comida del día sale de lo que se eligió; en la carta, de su nota "Lleva: consomé, espagueti y agua".
 */
export function resumenDeEmpaque(pedidos: PedidoBloque[]): ResumenEmpaque {
  const sopas = new Map<string, number>(), guarniciones = new Map<string, number>(), aguas = new Map<string, number>(), extras = new Map<string, number>()
  const mas = (m: Map<string, number>, k: string, n: number) => m.set(k, (m.get(k) ?? 0) + n)
  const conMayuscula = (t: string) => t.charAt(0).toUpperCase() + t.slice(1)
  for (const p of pedidos) {
    // La guarnición de cada comida del día se cuenta una vez: lo que pidió en su lugar o, si no, su arroz o espagueti
    for (const pp of p.pedido_paquetes) {
      const del = p.items_pedido.filter(i => i.pedido_paquete_id === pp.id)
      for (const guarnicion of guarnicionesDelPaquete(del)) mas(guarniciones, conMayuscula(guarnicion.texto), pp.cantidad)
      // La segunda sopa de quien cambió el arroz por ella ("Lleva también: lentejas (en vez de arroz)"): también se
      // cuenta, aunque sea otra de la misma (dos lentejas)
      for (const letra of acompana(notaDelPaquete(del), true).sopas) {
        const laMisma = del.find(i => cat(i) === 'SOPA' && letraSopa(nombre(i)) === letra)
        mas(sopas, laMisma ? nombre(laMisma) : letra === 'C' ? 'Consomé' : 'Sopa', pp.cantidad)
      }
    }
    for (const i of p.items_pedido) {
      const c = cat(i), n = nombre(i), nota = notaDe(i) ?? ''
      if (i.pedido_paquete_id) {
        if (c === 'SOPA') mas(sopas, n, i.cantidad)
        else if (c === 'BEBIDA_DIA') mas(aguas, n, i.cantidad)
        continue
      }
      if (vaACocina(i)) {
        // Puede llevar consomé Y sopa (cambió el arroz) o arroz Y espagueti (cambió la sopa); "sin agua" no es un agua
        const acompanado = acompanaCarta(nota)
        for (const letra of acompanado.sopas) mas(sopas, letra === 'C' ? 'Consomé' : 'Sopa', i.cantidad)
        if (/agua/i.test(loQueLleva(nota))) mas(aguas, 'Agua', i.cantidad)
        for (const guarnicion of acompanado.guarniciones) mas(guarniciones, conMayuscula(guarnicion.texto), i.cantidad)
        continue
      }
      mas(extras, n, i.cantidad)
    }
  }
  // "Sopa" o "Agua" a secas (de la carta) son la sopa y el agua del día cuando hoy solo hay una
  const juntarGenerico = (m: Map<string, number>, generico: string, noCuenta: RegExp) => {
    const otras = [...m.keys()].filter(k => k !== generico && !noCuenta.test(k))
    if (m.has(generico) && otras.length === 1) { mas(m, otras[0], m.get(generico)!); m.delete(generico) }
  }
  juntarGenerico(sopas, 'Sopa', /consom/i)
  juntarGenerico(aguas, 'Agua', /^$/)
  const lista = (m: Map<string, number>) => [...m.entries()].map(([nombre, cantidad]) => ({ nombre, cantidad }))
    .sort((a, b) => b.cantidad - a.cantidad || a.nombre.localeCompare(b.nombre, 'es'))
  return { sopas: lista(sopas), guarniciones: lista(guarniciones), aguas: lista(aguas), extras: lista(extras) }
}

// --- Empaque: cuánto lleva hoy de cada platillo (para cuidar el abasto) ---

/**
 * Para el recuadro "Lleva hoy" de Empaque: cuántas porciones se han pedido HOY de cada platillo que se cocina, contando
 * todo el día (lo que falta pedir, lo ya pedido, lo empacado y lo que ya salió). `delDia`: los guisados del día (aunque
 * se hagan en la plancha, ej. filete de pescado); `carta`: lo de la carta. El más pedido, arriba.
 */
export function llevaHoy(pedidos: PedidoBloque[]): { delDia: Cuenta[]; carta: Cuenta[] } {
  const delDia = new Map<string, number>(), carta = new Map<string, number>()
  for (const p of pedidos) {
    for (const i of p.items_pedido) {
      if (!vaACocina(i)) continue
      const esDelDia = cat(i) === 'GUISADO'
      const m = esDelDia ? delDia : carta
      const k = nombreCorto(i)
      m.set(k, (m.get(k) ?? 0) + i.cantidad)
    }
  }
  const lista = (m: Map<string, number>) => [...m.entries()].map(([nombre, cantidad]) => ({ nombre, cantidad }))
    .sort((a, b) => b.cantidad - a.cantidad || a.nombre.localeCompare(b.nombre, 'es'))
  return { delDia: lista(delDia), carta: lista(carta) }
}

// --- Pedidos de última hora: lo que entró y todavía no se pide a cocina ---

/** Quién hizo el pedido (de quién es el chat): su nombre o, si no se sabe, su número. */
export function quienPide(p: PedidoBloque): string {
  const quien = nombreCliente(p)
  return quien !== 'Sin nombre' ? quien : telefonoVisible(p.cliente_telefono) ?? 'chat sin número'
}

/**
 * Un pedido es "de última hora" si entra cuando faltan estos minutos o menos para que salga su lugar. Eran 30; el
 * 20/11 Amelia pidió a las 2:21 para LMN, que sale a las 3:00 (39 min antes), y no avisó: se subió a 45.
 */
export const MINUTOS_DE_ULTIMA_HORA = 45

export interface Urgente<T extends PedidoBloque = PedidoBloque> {
  pedido: T
  bloque: Bloque<T>
  itemIds: string[]      // Lo que falta pedir a cocina de ese pedido
  lineas: string[]       // "1 Pechuga en crema con arroz"
  faltan: number | null  // Minutos para que salga su bloque (negativo: ya pasó su hora); null si el bloque no tiene hora
}

/**
 * Lo que hay que pedir YA a cocina: SOLO los pedidos NUEVOS que entraron cuando faltaban `minutos` o menos para que
 * saliera su bloque (o después de su hora) y todavía no se piden. `ahora`: la hora local "HH:MM".
 *
 * Antes también avisaba de lo que faltaba pedir de un bloque del que "ya se había pedido" ese lado. Se quitó el 23/11
 * (pedido de Jesús): en el local casi no tocan "Ya pedí" y tachan directo en Empaque, así que en cuanto empacaban algo
 * de un lugar la alerta roja sonaba por todo lo demás de ese lugar, que no era nuevo ni urgente.
 */
export function urgentes<T extends PedidoBloque>(pedidos: T[], sedes: Sede[], zona: string, ahora: string, minutos = MINUTOS_DE_ULTIMA_HORA): Urgente<T>[] {
  const lista: Urgente<T>[] = []
  for (const b of agruparEnBloques(pedidos, sedes, zona)) {
    if (b.porConfirmar) continue
    const salida = b.hora ? minutosDe(b.hora) : null
    // Un bloque que salió hace más de 45 minutos ya no es "de última hora": se quita del aviso para no hacer ruido
    if (salida !== null && salida - minutosDe(ahora) < -45) continue
    for (const p of b.pedidos) {
      if (p.estado === 'ENTREGADO') continue
      const pidio = horaDelPedido(p, zona)
      const tarde = salida !== null && !!pidio && minutosDe(pidio) >= salida - minutos
      if (!tarde) continue
      const suyos = p.items_pedido.filter(faltaPedir)
      if (suyos.length === 0) continue
      lista.push({
        pedido: p, bloque: b, itemIds: suyos.map(i => i.id),
        lineas: suyos.map(i => `${i.cantidad} ${textoDeCocina(p, i)}`),
        faltan: salida !== null ? salida - minutosDe(ahora) : null,
      })
    }
  }
  return lista.sort((a, b) => (a.faltan ?? 9999) - (b.faltan ?? 9999))
}
