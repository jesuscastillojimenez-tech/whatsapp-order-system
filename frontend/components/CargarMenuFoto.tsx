'use client'

import { useRef, useState } from 'react'
import { llamarApi } from '../lib/api'
import { Tarjeta, estiloBoton } from './ui'

interface PlatilloLeido { nombre: string; categoria: string; precio: number | null; solo_en_corrida: boolean }
interface ComidaCorrida { nombre: string; precio: number; incluye: string[]; descripcion: string | null }
interface MenuLeido { platillos: PlatilloLeido[]; comida_corrida: ComidaCorrida | null; dudas: string | null }
interface Fila extends PlatilloLeido { incluir: boolean; clave: number }
interface Resultado { platillos_nuevos: number; platillos_actualizados: number; agregados_al_menu: number; comida_corrida: string | null }

const TIPOS: Record<string, string> = {
  SOPA: '🥣 Sopa',
  ARROZ: '🍚 Arroz / pasta',
  GUISADO: '🍲 Guisado',
  GUARNICION: '🥗 Guarnición',
  BEBIDA_DIA: '🥤 Agua del día',
  POSTRE: '🍮 Postre',
  CARTA: '🌮 De siempre (carta)',
}
const campo = 'w-full px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900'

/** Achica la foto antes de subirla (las del celular pesan varios MB). */
async function prepararImagen(archivo: File): Promise<{ base64: string; mime: string }> {
  try {
    const bitmap = await createImageBitmap(archivo)
    const escala = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height))
    const lienzo = document.createElement('canvas')
    lienzo.width = Math.round(bitmap.width * escala)
    lienzo.height = Math.round(bitmap.height * escala)
    lienzo.getContext('2d')!.drawImage(bitmap, 0, 0, lienzo.width, lienzo.height)
    return { base64: lienzo.toDataURL('image/jpeg', 0.85), mime: 'image/jpeg' }
  } catch {
    // Formatos que el navegador no puede dibujar (p. ej. HEIC): se manda tal cual
    const base64 = await new Promise<string>((ok, mal) => {
      const lector = new FileReader()
      lector.onload = () => ok(String(lector.result))
      lector.onerror = () => mal(lector.error)
      lector.readAsDataURL(archivo)
    })
    return { base64, mime: archivo.type || 'image/jpeg' }
  }
}

export function CargarMenuFoto({ fecha, alTerminar, avisar }: {
  fecha: string
  alTerminar: () => void
  avisar: (texto: string, tipo?: 'ok' | 'error') => void
}) {
  const entrada = useRef<HTMLInputElement>(null)
  const [vista, setVista] = useState<string | null>(null)
  const [leyendo, setLeyendo] = useState(false)
  const [guardando, setGuardando] = useState(false)
  const [filas, setFilas] = useState<Fila[] | null>(null)
  const [corrida, setCorrida] = useState<(ComidaCorrida & { incluir: boolean }) | null>(null)
  const [dudas, setDudas] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  function reiniciar() {
    setVista(null); setFilas(null); setCorrida(null); setDudas(null); setError(null)
    if (entrada.current) entrada.current.value = ''
  }

  async function elegirFoto(e: React.ChangeEvent<HTMLInputElement>) {
    const archivo = e.target.files?.[0]
    if (!archivo) return
    setError(null); setFilas(null); setCorrida(null); setDudas(null)
    setLeyendo(true)
    try {
      const { base64, mime } = await prepararImagen(archivo)
      setVista(base64)
      const menu = await llamarApi<MenuLeido>('/api/v1/admin/menu/leer-foto', { metodo: 'POST', cuerpo: { imagen_base64: base64, mime } })
      setFilas(menu.platillos.map((p, i) => ({ ...p, incluir: true, clave: i })))
      setCorrida(menu.comida_corrida ? { ...menu.comida_corrida, incluir: true } : null)
      setDudas(menu.dudas)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo leer la foto')
    } finally {
      setLeyendo(false)
    }
  }

  function cambiar(clave: number, cambios: Partial<Fila>) {
    setFilas(prev => prev?.map(f => (f.clave === clave ? { ...f, ...cambios } : f)) ?? null)
  }

  function agregarFila() {
    setFilas(prev => [...(prev ?? []), { nombre: '', categoria: 'GUISADO', precio: null, solo_en_corrida: false, incluir: true, clave: Date.now() }])
  }

  async function guardar() {
    const elegidos = (filas ?? []).filter(f => f.incluir && f.nombre.trim())
    if (!elegidos.length && !corrida?.incluir) {
      avisar('No hay nada marcado para guardar', 'error')
      return
    }
    setGuardando(true)
    try {
      const r = await llamarApi<Resultado>('/api/v1/admin/menu/aplicar', {
        metodo: 'POST',
        cuerpo: {
          fecha,
          platillos: elegidos.map(({ nombre, categoria, precio, solo_en_corrida }) => ({
            nombre: nombre.trim(), categoria, solo_en_corrida: categoria === 'CARTA' ? false : solo_en_corrida,
            precio: solo_en_corrida && categoria !== 'CARTA' ? null : precio,
          })),
          comida_corrida: corrida?.incluir ? { nombre: corrida.nombre, precio: corrida.precio, incluye: corrida.incluye, descripcion: corrida.descripcion } : null,
        },
      })
      const partes = [`${r.agregados_al_menu} platillos agregados al menú`]
      if (r.platillos_nuevos) partes.push(`${r.platillos_nuevos} nuevos`)
      if (r.comida_corrida) partes.push(`comida corrida ${r.comida_corrida}`)
      avisar(`Listo: ${partes.join(', ')}.`)
      reiniciar()
      alTerminar()
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo guardar el menú', 'error')
    } finally {
      setGuardando(false)
    }
  }

  return (
    <Tarjeta className="mb-6 border-orange-200 bg-orange-50/40">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">📷 Cargar el menú desde una foto</h2>
          <p className="text-base text-stone-600">Toma o sube la foto del menú. Lo leo, lo revisas y lo guardas en el menú del {fecha}.</p>
        </div>
        <label className={`${estiloBoton.principal} cursor-pointer text-center ${leyendo ? 'opacity-50 pointer-events-none' : ''}`}>
          {leyendo ? 'Leyendo la foto…' : vista ? 'Otra foto' : 'Subir foto'}
          <input ref={entrada} type="file" accept="image/*" onChange={elegirFoto} className="sr-only" />
        </label>
      </div>

      {error && <p className="mt-4 p-3 rounded-xl bg-red-50 border border-red-200 text-base text-red-800">{error}</p>}

      {leyendo && (
        <p className="mt-4 flex items-center gap-3 text-base text-stone-600">
          <span className="animate-spin rounded-full h-5 w-5 border-b-2 border-orange-600" /> Leyendo el menú, tarda unos segundos…
        </p>
      )}

      {filas && (
        <div className="mt-5 grid grid-cols-1 lg:grid-cols-[220px_1fr] gap-5">
          {vista && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={vista} alt="Foto del menú" className="w-full max-h-96 object-contain rounded-xl border border-stone-200 bg-white" />
          )}
          <div className="space-y-4">
            <p className="text-base text-stone-700">
              Revisa lo que leí. Corrige lo que esté mal y quita la palomita a lo que no quieras agregar.
            </p>
            {dudas && <p className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-base text-amber-900">⚠️ {dudas}</p>}

            {corrida && (
              <div className="p-4 rounded-xl bg-white border border-stone-200">
                <label className="flex items-center gap-3">
                  <input type="checkbox" checked={corrida.incluir} onChange={e => setCorrida({ ...corrida, incluir: e.target.checked })} className="h-5 w-5 accent-orange-600" />
                  <span className="text-lg font-bold">🍽️ {corrida.nombre}</span>
                </label>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-base">
                  <label className="flex items-center gap-2">
                    Precio $
                    <input
                      type="number" min={0} step="0.5" value={corrida.precio}
                      onChange={e => setCorrida({ ...corrida, precio: Number(e.target.value) || 0 })}
                      className="w-24 px-3 py-2 rounded-lg border border-stone-300"
                    />
                  </label>
                  <span className="text-stone-600">Incluye: {corrida.incluye.map(c => TIPOS[c]?.split(' ').slice(1).join(' ') ?? c).join(', ')}</span>
                </div>
              </div>
            )}

            <ul className="space-y-2">
              {filas.map(f => (
                <li key={f.clave} className={`p-3 rounded-xl border ${f.incluir ? 'bg-white border-stone-200' : 'bg-stone-50 border-stone-200 opacity-60'}`}>
                  <div className="grid grid-cols-[auto_1fr] sm:grid-cols-[auto_1.6fr_1fr_110px_auto] gap-2 items-center">
                    <input type="checkbox" checked={f.incluir} onChange={e => cambiar(f.clave, { incluir: e.target.checked })} aria-label={`Agregar ${f.nombre}`} className="h-5 w-5 accent-orange-600" />
                    <input value={f.nombre} onChange={e => cambiar(f.clave, { nombre: e.target.value })} placeholder="Nombre del platillo" aria-label="Nombre" className={campo} />
                    <select value={f.categoria} onChange={e => cambiar(f.clave, { categoria: e.target.value })} aria-label="Tipo" className={`${campo} col-start-2 sm:col-start-auto`}>
                      {Object.entries(TIPOS).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                    </select>
                    <input
                      type="number" min={0} step="0.5" placeholder="Precio"
                      value={f.solo_en_corrida && f.categoria !== 'CARTA' ? '' : f.precio ?? ''}
                      disabled={f.solo_en_corrida && f.categoria !== 'CARTA'}
                      onChange={e => cambiar(f.clave, { precio: e.target.value === '' ? null : Number(e.target.value) })}
                      aria-label="Precio suelto"
                      className={`${campo} col-start-2 sm:col-start-auto disabled:bg-stone-100`}
                    />
                    {f.categoria !== 'CARTA' ? (
                      <label className="col-start-2 sm:col-start-auto flex items-center gap-2 text-sm text-stone-700 whitespace-nowrap">
                        <input type="checkbox" checked={f.solo_en_corrida} onChange={e => cambiar(f.clave, { solo_en_corrida: e.target.checked })} className="h-4 w-4 accent-orange-600" />
                        Solo en corrida
                      </label>
                    ) : <span className="hidden sm:block" />}
                  </div>
                </li>
              ))}
            </ul>

            <div className="flex flex-wrap gap-2">
              <button onClick={guardar} disabled={guardando} className={estiloBoton.principal}>
                {guardando ? 'Guardando…' : `Agregar al menú del ${fecha}`}
              </button>
              <button onClick={agregarFila} className={estiloBoton.secundario}>➕ Falta un platillo</button>
              <button onClick={reiniciar} className={estiloBoton.secundario}>Cancelar</button>
            </div>
          </div>
        </div>
      )}
    </Tarjeta>
  )
}
