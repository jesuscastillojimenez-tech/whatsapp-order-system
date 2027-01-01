/**
 * Comandas para la impresora de tickets (rollo térmico). Desde el 27/11 se imprimen DIRECTO en la impresora de la
 * laptop (`mandarALaImpresora` → backend, `services/impresora.py`), sin el cuadro de imprimir del navegador.
 * `htmlDeComandas` / `imprimirComandas` son la versión anterior (ventana del navegador) y ya no se usan.
 * Lo que se lee de lejos es cada platillo con su total y, debajo, cada forma de servirlo con su guarnición y lo que
 * la cocinera le hace distinto en la misma línea ("1 con arroz · MUY DORADA"), para que sepa cuál es.
 * Los lugares y la hora van chiquitos arriba: a cocina solo le sirve de referencia.
 *
 * El ancho del rollo se elige en Comandas y se recuerda en cada aparato (`anchoDelTicket`): 58 mm (impresoras chicas
 * y portátiles, 48 mm de impresión) o 80 mm (de escritorio, 72 mm de impresión). Sin elegir, 58 mm.
 * El tamaño de la hoja lo pone el controlador de la impresora (en Chrome, "size" con largo automático no existe):
 * aquí solo se fija el ancho de lo impreso y margen cero, que además quita la fecha y la dirección que Chrome pone
 * arriba y abajo de la hoja.
 */
import { useSyncExternalStore } from 'react'
import { llamarApi } from './api'

export interface Comanda {
  titulo: string // "1:15 pm ACME y 2:00 pm Kiosko" (sale chiquito)
  subtitulo?: string // "6 pedidos"
  estacion?: string // "Plancha" o "Guisados del día" (sale arriba del ticket)
  // Cada platillo una vez; debajo, cada forma de servirlo: "2 con arroz", "1 con arroz · MUY DORADA"
  lineas: { cantidad: number; texto: string; carta?: boolean; variantes?: { cantidad: number; con: string; prep: string | null }[] }[]
}

export type AnchoTicket = 58 | 80

const CLAVE_ANCHO = 'cocina.ticket.ancho'

/** Medidas de cada rollo: ancho que se puede imprimir, margen a los lados y tamaños de letra (px). */
const MEDIDAS: Record<AnchoTicket, { impreso: number; lado: number; estacion: number; donde: number; linea: number; cantidad: number; numero: number; detalle: number; sec: number; pie: number }> = {
  58: { impreso: 48, lado: 0, estacion: 15, donde: 9, linea: 14, cantidad: 18, numero: 8, detalle: 13, sec: 11, pie: 9 },
  80: { impreso: 72, lado: 4, estacion: 18, donde: 10, linea: 17, cantidad: 22, numero: 12, detalle: 15, sec: 12, pie: 10 },
}

/** El ancho de rollo elegido en este aparato (58 mm si nunca se eligió). */
export function anchoDelTicket(): AnchoTicket {
  try { return localStorage.getItem(CLAVE_ANCHO) === '80' ? 80 : 58 } catch { return 58 }
}

const avisarCambio = new Set<() => void>()

export function guardarAnchoDelTicket(ancho: AnchoTicket) {
  try { localStorage.setItem(CLAVE_ANCHO, String(ancho)) } catch { /* no se recuerda: se queda en 58 mm */ }
  avisarCambio.forEach(f => f())
}

function suscribir(f: () => void) {
  avisarCambio.add(f)
  window.addEventListener('storage', f) // Otra pestaña del mismo aparato lo cambió
  return () => { avisarCambio.delete(f); window.removeEventListener('storage', f) }
}

/** El ancho elegido en este aparato, para la pantalla (en el servidor, 58 mm). */
export function useAnchoDelTicket(): AnchoTicket {
  return useSyncExternalStore(suscribir, anchoDelTicket, () => 58 as AnchoTicket)
}

const escapar = (t: string) => t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** La página completa de los tickets (sin abrir nada): la usa `imprimirComandas` y sirve para revisarla. */
export function htmlDeComandas(comandas: Comanda[], negocio: string, ancho: AnchoTicket = anchoDelTicket(), ahora = new Date()): string {
  const m = MEDIDAS[ancho]
  const cuando = ahora.toLocaleString('es-MX', { dateStyle: 'short', timeStyle: 'short' })
  const tickets = comandas.filter(c => c.lineas.length > 0).map(c => {
    const corrida = c.lineas.filter(l => !l.carta)
    const carta = c.lineas.filter(l => l.carta)
    // Si todas van igual: "con arroz" (sin número). Si no, una línea por cada forma, con cuántas son:
    // "2 con arroz" / "1 con arroz · MUY DORADA" / "1 con espagueti"
    const formas = (l: Comanda['lineas'][number]) => {
      const vs = l.variantes ?? []
      const prep = (p: string | null) => (p ? ` · <b>${escapar(p.toUpperCase())}</b>` : '')
      if (vs.length === 1) return `<div class="con">${escapar(vs[0].con)}${prep(vs[0].prep)}</div>`
      return vs.map(v => `<div class="con">${v.cantidad} ${escapar(v.con)}${prep(v.prep)}</div>`).join('')
    }
    const filas = (ls: Comanda['lineas']) =>
      ls.map(l => `<tr><td class="n">${l.cantidad}</td><td><div class="platillo">${escapar(l.texto)}</div>${formas(l)}</td></tr>`).join('')
    return `
      <section class="ticket">
        <div class="estacion">${escapar((c.estacion ?? 'Cocina').toUpperCase())}</div>
        <div class="donde">${escapar(c.titulo)}${c.subtitulo ? ` · ${escapar(c.subtitulo)}` : ''}</div>
        <hr/>
        ${corrida.length ? `<table>${filas(corrida)}</table>` : ''}
        ${carta.length ? `<div class="sec">A LA CARTA</div><table>${filas(carta)}</table>` : ''}
        <hr/>
        <div class="pie">Total: ${c.lineas.reduce((s, l) => s + l.cantidad, 0)} · ${escapar(negocio)} · ${escapar(cuando)}</div>
      </section>`
  }).join('')

  return `<!doctype html><html><head><meta charset="utf-8"><title>Comandas</title><style>
    @page { margin: 0; }
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    body { width: ${m.impreso + 2 * m.lado}mm; padding: 1mm ${m.lado}mm 0; font-family: Arial, Helvetica, sans-serif; color: #000;
           overflow-wrap: anywhere; }
    .ticket { width: ${m.impreso}mm; page-break-after: always; break-after: page; padding-bottom: 6mm; }
    .ticket:last-child { page-break-after: auto; break-after: auto; }
    .estacion { font-size: ${m.estacion}px; font-weight: bold; text-align: center; }
    .donde { font-size: ${m.donde}px; text-align: center; line-height: 1.2; margin-top: 1px; }
    hr { border: 0; border-top: 1px dashed #000; margin: 5px 0; }
    table { width: 100%; border-collapse: collapse; }
    tr + tr td { border-top: 1px dotted #000; }
    td { padding: 4px 0 5px; vertical-align: top; line-height: 1.2; }
    td.n { width: ${m.numero}mm; font-size: ${m.cantidad}px; font-weight: bold; line-height: 1.05; }
    .platillo { font-size: ${m.linea}px; font-weight: bold; }
    .con { font-size: ${m.detalle}px; margin-top: 1px; }
    .con b { font-weight: bold; }
    .sec { font-size: ${m.sec}px; font-weight: bold; margin: 5px 0 2px; }
    .pie { font-size: ${m.pie}px; text-align: center; }
  </style></head><body>${tickets}</body></html>`
}

/**
 * Manda las comandas a la impresora de tickets de la laptop (el backend las convierte en ESC/POS: letra grande,
 * negritas y acentos de la propia impresora). Sirve desde cualquier aparato del local. Devuelve el error para
 * mostrarlo ("La impresora no respondió…") o null si salió.
 */
export async function mandarALaImpresora(comandas: Comanda[], negocio: string): Promise<string | null> {
  const conAlgo = comandas.filter(c => c.lineas.length > 0)
  if (!conAlgo.length) return 'No hay nada que imprimir'
  try {
    await llamarApi('/api/v1/admin/impresora/comandas', { metodo: 'POST', cuerpo: { comandas: conAlgo, negocio, ancho: anchoDelTicket() } })
    return null
  } catch (e) {
    return e instanceof Error ? e.message : 'No se pudo imprimir'
  }
}

/** Antes del 27/11 (sin impresora en la laptop): abre la ventana de imprimir del navegador. Ya no se usa. */
export function imprimirComandas(comandas: Comanda[], negocio: string): boolean {
  if (!comandas.some(c => c.lineas.length > 0)) return false
  const ventana = window.open('', 'comandas', 'width=420,height=640')
  if (!ventana) return false
  ventana.document.open()
  ventana.document.write(htmlDeComandas(comandas, negocio))
  ventana.document.close()
  ventana.focus()
  setTimeout(() => { ventana.print() }, 250)
  ventana.onafterprint = () => ventana.close()
  return true
}
