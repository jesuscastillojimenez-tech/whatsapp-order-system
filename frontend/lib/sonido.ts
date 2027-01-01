'use client'

/**
 * El timbre del panel: suena cuando llega un pedido nuevo o uno de última hora. Es un timbre suave de dos notas que
 * suben (tipo campanita de las aplicaciones de reparto), tres veces seguidas, a buen volumen. Se hace con el propio navegador: no usa
 * ningún archivo de sonido.
 *
 * El navegador solo deja sonar después de que alguien tocó la pantalla al menos una vez: `prepararSonido` espera ese
 * primer toque y desde ahí el timbre suena solo, aunque nadie esté tocando nada.
 */

const CLAVE = 'cocina:sonido-ultima-hora' // La misma de antes: quien lo había apagado lo sigue teniendo apagado

type ConWebkit = Window & { webkitAudioContext?: typeof AudioContext }

let contexto: AudioContext | null = null
let ultimoTimbre = 0

function abrirContexto(): AudioContext | null {
  try {
    if (!contexto) {
      const Audio = window.AudioContext ?? (window as ConWebkit).webkitAudioContext
      if (!Audio) return null
      contexto = new Audio()
    }
    if (contexto.state === 'suspended') contexto.resume().catch(() => {})
    return contexto
  } catch {
    return null
  }
}

/** Deja listo el sonido con el primer toque o tecla en la página (se llama una vez, al abrir el panel). */
export function prepararSonido(): () => void {
  const despertar = () => { abrirContexto() }
  window.addEventListener('pointerdown', despertar)
  window.addEventListener('keydown', despertar)
  return () => {
    window.removeEventListener('pointerdown', despertar)
    window.removeEventListener('keydown', despertar)
  }
}

export function sonidoEncendido(): boolean {
  try { return localStorage.getItem(CLAVE) !== 'no' } catch { return true }
}

export function guardarSonido(encendido: boolean) {
  try { localStorage.setItem(CLAVE, encendido ? 'si' : 'no') } catch { /* no se recuerda */ }
}

/** A dónde van todas las notas: un tope que deja subir el volumen sin que truene la bocina. */
let salida: AudioNode | null = null
function salidaDe(ctx: AudioContext): AudioNode {
  if (!salida) {
    const tope = ctx.createDynamicsCompressor()
    tope.threshold.value = -8
    tope.knee.value = 6
    tope.ratio.value = 12
    tope.attack.value = 0.003
    tope.release.value = 0.2
    tope.connect(ctx.destination)
    salida = tope
  }
  return salida
}

const DURA = 0.9 // Segundos que tarda en apagarse cada nota

/** Una nota de campanita: empieza de golpe y se apaga sola, sin cortes. */
function nota(ctx: AudioContext, frecuencia: number, cuando: number, fuerza: number) {
  for (const [multiplo, parte] of [[1, 1], [2, 0.3], [3, 0.12]] as const) {
    const tono = ctx.createOscillator()
    const volumen = ctx.createGain()
    tono.type = 'sine'
    tono.frequency.value = frecuencia * multiplo
    volumen.gain.setValueAtTime(0.0001, cuando)
    volumen.gain.exponentialRampToValueAtTime(fuerza * parte, cuando + 0.012)
    volumen.gain.exponentialRampToValueAtTime(0.0001, cuando + DURA)
    tono.connect(volumen)
    volumen.connect(salidaDe(ctx))
    tono.start(cuando)
    tono.stop(cuando + DURA + 0.05)
  }
}

/**
 * El timbre: tres notas que suben (mi-la-do sostenido), `veces` veces. Si acaba de sonar (menos de 4 segundos) no vuelve a sonar:
 * así un pedido nuevo que además es de última hora no suena doble. `aunqueEsteApagado`: para probar cómo suena.
 */
export function timbrar(veces = 3, aunqueEsteApagado = false) {
  if (!aunqueEsteApagado && !sonidoEncendido()) return
  const ahora = Date.now()
  if (ahora - ultimoTimbre < 4000) return
  const ctx = abrirContexto()
  if (!ctx) return
  const sonar = () => {
    ultimoTimbre = Date.now()
    // Cada timbrazo: tres notas que suben (mi, la, do sostenido). Fuerte, para que se oiga en la cocina (el 20/11 la
    // dueña pidió que sonara más); el tope de `salidaDe` evita que truene
    for (let k = 0; k < veces; k++) {
      const inicio = ctx.currentTime + 0.05 + k * 1.15
      nota(ctx, 659.25, inicio, 0.6) // Mi
      nota(ctx, 880, inicio + 0.16, 0.7) // La
      nota(ctx, 1108.73, inicio + 0.32, 0.75) // Do sostenido
    }
  }
  if (ctx.state === 'running') { sonar(); return }
  // Todavía dormido: despierta enseguida si esto viene de un toque (el botón de probar). Si nadie ha tocado la
  // pantalla el navegador no lo deja sonar, y un timbre que llegara tarde solo confundiría: se descarta
  ctx.resume().then(() => { if (Date.now() - ahora < 1500) sonar() }).catch(() => {})
}
