'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { llamarApi } from '../lib/api'
import { horaLocal } from '../lib/sesion'

interface ChatSinPedido {
  telefono: string
  nombre: string | null
  tipo: 'voz' | 'foto' | 'duda'
  motivo?: string | null
  hora: string | null
  ultimo_texto: string | null
}

const PREFIJO = 'cocina:sin-pedido-vistos:'
const llave = (c: ChatSinPedido) => `${c.telefono}|${c.hora ?? ''}`
/** El mismo número aunque venga como 52… o 521…: sus últimos 10 dígitos (un código `lid:` se compara tal cual). */
const mismoNumero = (t: string) => (t.startsWith('lid:') ? t : t.replace(/\D/g, '').slice(-10))

function leerVistos(fecha: string): string[] {
  try {
    const guardado = JSON.parse(localStorage.getItem(PREFIJO + fecha) || '[]')
    return Array.isArray(guardado) ? guardado : []
  } catch {
    return []
  }
}

/**
 * Chats de hoy que pueden traer un pedido sin anotar: mandaron una nota de voz o una foto (el sistema no las oye ni las
 * ve) o pidieron algo que no se pudo anotar (no está en el menú de hoy, no se entendió). Hay que revisar el chat y
 * anotarlo a mano. "Ya lo revisé" lo quita en este aparato por hoy (si vuelve a escribir, vuelve a salir).
 * `conPedido`: teléfonos que ya tienen pedido hoy; sus fotos no se avisan.
 */
export function SinPedido({ zona, hoy, esAdmin, conPedido = [] }: { zona: string; hoy: string; esAdmin: boolean; conPedido?: string[] }) {
  const [lista, setLista] = useState<ChatSinPedido[]>([])
  const [vistos, setVistos] = useState<string[]>(() => leerVistos(hoy))

  const consultar = useCallback(() => llamarApi<ChatSinPedido[]>('/api/v1/admin/whatsapp/sin-pedido'), [])

  useEffect(() => {
    let activo = true
    const recargar = () => { consultar().then(d => { if (activo && Array.isArray(d)) setLista(d) }).catch(() => {}) }
    recargar()
    const cadaMinuto = setInterval(recargar, 60_000)
    window.addEventListener('focus', recargar)
    return () => { activo = false; clearInterval(cadaMinuto); window.removeEventListener('focus', recargar) }
  }, [consultar])

  function yaLoRevise(c: ChatSinPedido) {
    const nuevos = [...vistos, llave(c)]
    setVistos(nuevos)
    try { localStorage.setItem(PREFIJO + hoy, JSON.stringify(nuevos)) } catch {}
  }

  // Una foto de quien YA tiene pedido hoy casi siempre es su comprobante de pago: no se avisa (la nota de voz sí)
  const yaPidio = new Set(conPedido.map(mismoNumero))
  const pendientes = lista.filter(c => !vistos.includes(llave(c)) && !(c.tipo === 'foto' && yaPidio.has(mismoNumero(c.telefono))))
  if (pendientes.length === 0) return null

  return (
    <section role="alert" className="mb-4 p-4 rounded-2xl bg-red-50 border-2 border-red-300">
      <h2 className="text-xl font-bold text-red-900">
        ⚠ Revisa {pendientes.length === 1 ? 'este chat' : `estos ${pendientes.length} chats`}: puede haber un pedido sin anotar
      </h2>
      <p className="text-base text-red-900 mb-3">
        El sistema no pudo anotar lo que pidieron (nota de voz, foto o algo que no está en el menú de hoy).
      </p>
      <ul className="space-y-2">
        {pendientes.map(c => {
          const tieneNumero = !c.telefono.startsWith('lid:')
          const quien = c.nombre || (tieneNumero ? `+${c.telefono}` : 'Cliente sin nombre')
          return (
            <li key={llave(c)} className="p-3 rounded-xl bg-white border border-red-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-lg font-bold truncate">{quien}</p>
                <p className="text-base text-stone-700">
                  {c.tipo === 'voz' ? '🎤 Mandó una nota de voz' : c.tipo === 'foto' ? '📷 Mandó una foto (puede ser su comprobante de pago)' : `❓ No se anotó: ${c.motivo || 'no se entendió qué pidió'}`}
                  {c.hora && <> ({c.tipo === 'duda' ? 'escribió' : 'fue'} a las {horaLocal(c.hora, zona)})</>}
                </p>
                {c.ultimo_texto && <p className="text-sm text-stone-500 line-clamp-2">{c.tipo === 'duda' ? 'Escribió' : 'También escribió'}: “{c.ultimo_texto}”</p>}
              </div>
              <div className="flex flex-wrap gap-2 shrink-0">
                {tieneNumero && (
                  <a href={`https://wa.me/${c.telefono}`} target="_blank" rel="noreferrer"
                    className="px-4 py-2 rounded-xl bg-green-600 hover:bg-green-700 text-white font-bold">
                    Abrir chat
                  </a>
                )}
                {esAdmin && (
                  <Link
                    href={`/dashboard/nuevo-pedido?telefono=${encodeURIComponent(c.telefono)}${c.nombre ? `&nombre=${encodeURIComponent(c.nombre)}` : ''}`}
                    className="px-4 py-2 rounded-xl bg-orange-600 hover:bg-orange-700 text-white font-bold">
                    📝 Anotar su pedido
                  </Link>
                )}
                <button onClick={() => yaLoRevise(c)} className="px-4 py-2 rounded-xl bg-white border border-stone-300 font-semibold">
                  Ya lo revisé
                </button>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
