/**
 * Ficha de costumbre de cada cliente (migración 11): lo que el sistema dedujo de sus pláticas anteriores
 * (`costumbre`) y lo que la dueña corrigió (`costumbre_duena`, manda). El bot la usa para lo que el cliente no dice.
 */
import { supabase } from './supabase'
import { horaBonita } from './sedes'

export interface Costumbre {
  lugar?: string | null
  lugar_sede_id?: string | null
  hora?: string | null // "14:00"
  sopa?: string | null // "Consomé" | "Sopa"
  arroz?: string | null // "Arroz" | "Espagueti" | "Frijoles"
  lo_de_siempre?: string | null
  // Lo que la dueña sabe de este cliente y escribió a mano ("Siempre pide pechuga asada sola, sin sopa, arroz ni
  // agua"). El bot lo lee en cada pedido suyo; solo manda más lo que el cliente pida distinto ese día.
  indicaciones?: string | null
  nombre?: string | null
  evidencia?: string[]
  dias_leidos?: number
}

export interface FichaCliente {
  id: string
  nombre: string | null
  costumbre: Costumbre | null
  costumbre_duena: Costumbre | null
  costumbre_al: string | null
}

export const CAMPOS_EDITABLES = ['lugar_sede_id', 'hora', 'sopa', 'arroz', 'lo_de_siempre', 'indicaciones'] as const

/** Lo que el bot usa: lo deducido con lo de la dueña encima. */
export function fichaFinal(f: Pick<FichaCliente, 'costumbre' | 'costumbre_duena'> | null | undefined): Costumbre {
  const deLaDuena = Object.fromEntries(Object.entries(f?.costumbre_duena ?? {}).filter(([, v]) => v !== null && v !== ''))
  return { ...(f?.costumbre ?? {}), ...deLaDuena }
}

/** "ACME · 2:00 pm · C | A" (vacío si no hay nada claro). */
export function resumenFicha(c: Costumbre, nombreDeSede: (id: string) => string | undefined): string {
  const lugar = (c.lugar_sede_id && nombreDeSede(c.lugar_sede_id)) || c.lugar
  const sopa = c.sopa ? (/consom/i.test(c.sopa) ? 'C' : 'S') : null
  const arroz = c.arroz ? (/espag/i.test(c.arroz) ? 'E' : /frijol/i.test(c.arroz) ? 'F' : 'A') : null
  const acompana = sopa || arroz ? `${sopa ?? '—'} | ${arroz ?? '—'}` : null
  return [lugar, c.hora ? horaBonita(c.hora) : null, acompana, c.lo_de_siempre ? `“${c.lo_de_siempre}”` : null]
    .filter(Boolean).join(' · ')
}

/**
 * Fichas de varios clientes. `disponible: false` si la base aún no tiene la migración 11 (el panel sigue igual, sin fichas).
 */
export async function cargarFichas(ids: string[]): Promise<{ disponible: boolean; fichas: Record<string, FichaCliente> }> {
  if (!ids.length) return { disponible: true, fichas: {} }
  const { data, error } = await supabase.from('clientes')
    .select('id, nombre, costumbre, costumbre_duena, costumbre_al').in('id', ids)
  if (error) return { disponible: false, fichas: {} }
  return { disponible: true, fichas: Object.fromEntries(((data as FichaCliente[]) || []).map(f => [f.id, f])) }
}

/** Guarda lo que corrigió la dueña (solo lo que cambió respecto a lo deducido). `null` quita la corrección. */
export async function guardarCorreccion(clienteId: string, correccion: Costumbre | null): Promise<boolean> {
  // El nombre que le puso la dueña (pantalla Clientes) no es parte de esta ventana: se conserva. Sus indicaciones
  // tampoco se pierden al quitar la corrección (no corrigen nada deducido: son instrucciones suyas)
  const { data } = await supabase.from('clientes').select('costumbre_duena').eq('id', clienteId).limit(1)
  const guardada = (data?.[0]?.costumbre_duena as Costumbre | null) ?? {}
  const seConserva = { ...(guardada.nombre ? { nombre: guardada.nombre } : {}), ...(correccion === null && guardada.indicaciones ? { indicaciones: guardada.indicaciones } : {}) }
  const limpia = Object.fromEntries(Object.entries({ ...(correccion ?? {}), ...seConserva }).filter(([, v]) => v !== null && v !== undefined && v !== ''))
  const { error } = await supabase.from('clientes')
    .update({ costumbre_duena: Object.keys(limpia).length ? limpia : null }).eq('id', clienteId)
  return !error
}
