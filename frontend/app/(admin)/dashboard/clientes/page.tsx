'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { hoyLocal, useSesion } from '../../../../lib/sesion';
import { Sede, cargarSedes, esPorConfirmar, horaBonita, horaHHMM } from '../../../../lib/sedes';
import { Cliente, cambiarLugarDelCliente, cargarClientes, guardarHoraDelCliente, guardarNombreDelCliente, lugarDe } from '../../../../lib/clientes';
import { Encabezado, Vacio, useAviso } from '../../../../components/ui';
import { CampoTelefono } from '../../../../components/CampoTelefono';
import { DetalleCliente } from '../../../../components/DetalleCliente';

const campo = 'px-3 py-2 rounded-lg bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500';
const sinAcentos = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

interface Grupo { clave: string; sede: Sede | null; hora: string | null; clientes: Cliente[] }

/**
 * La lista de clientes por lugar y hora, como la tiene la dueña en la cabeza: a dónde y a qué hora se le manda a cada
 * uno. Lo que se cambia aquí es lo que el sistema usa cuando el cliente no lo dice en su mensaje.
 */
export default function PantallaClientes() {
  const { perfil } = useSesion();
  const hoy = hoyLocal(perfil.zona_horaria);
  const [clientes, setClientes] = useState<Cliente[]>([]);
  const [sedes, setSedes] = useState<Sede[]>([]);
  const [cargando, setCargando] = useState(true);
  const [buscar, setBuscar] = useState('');
  // El cliente al que se le está escribiendo o corrigiendo el número
  const [editandoTel, setEditandoTel] = useState<string | null>(null);
  // El cliente del que se están viendo sus indicaciones fijas y su historial de pedidos
  const [abierto, setAbierto] = useState<string | null>(null);
  const { avisar, aviso } = useAviso();

  const consultar = useCallback(async () => {
    const [lista, lugares] = await Promise.all([cargarClientes(), cargarSedes()]);
    return { lista, sedes: lugares.sedes };
  }, []);

  const recargar = useCallback(async () => {
    const d = await consultar();
    setClientes(d.lista); setSedes(d.sedes); setCargando(false);
  }, [consultar]);

  useEffect(() => {
    let activo = true;
    consultar().then(d => { if (activo) { setClientes(d.lista); setSedes(d.sedes); setCargando(false); } });
    return () => { activo = false; };
  }, [consultar]);

  const lugares = useMemo(() => sedes.filter(s => s.activa && !esPorConfirmar(s)).sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')), [sedes]);

  const grupos = useMemo(() => {
    const porId = new Map(sedes.map(s => [s.id, s]));
    const palabras = sinAcentos(buscar).split(/\s+/).filter(Boolean);
    const mapa = new Map<string, Grupo>();
    for (const c of clientes) {
      const texto = sinAcentos(`${c.nombre ?? ''} ${c.telefono} ${c.costumbre_duena?.indicaciones ?? ''}`);
      if (palabras.some(p => !texto.includes(p))) continue;
      const id = lugarDe(c);
      const sede = (id && porId.get(id)) || null;
      const sinLugar = esPorConfirmar(sede);
      const clave = sinLugar ? 'sin-lugar' : sede!.id;
      if (!mapa.has(clave)) mapa.set(clave, { clave, sede: sinLugar ? null : sede, hora: sinLugar ? null : horaHHMM(sede?.hora_entrega), clientes: [] });
      mapa.get(clave)!.clientes.push(c);
    }
    for (const g of mapa.values()) g.clientes.sort((a, b) => (a.nombre ?? 'zzz').localeCompare(b.nombre ?? 'zzz', 'es'));
    return [...mapa.values()].sort((a, b) => {
      if (!a.sede || !b.sede) return a.sede ? 1 : b.sede ? -1 : 0;
      const ha = a.hora ?? '99:99', hb = b.hora ?? '99:99';
      if (ha !== hb) return ha.localeCompare(hb);
      const oa = a.sede.orden ?? 999, ob = b.sede.orden ?? 999;
      return oa !== ob ? oa - ob : a.sede.nombre.localeCompare(b.sede.nombre, 'es');
    });
  }, [clientes, sedes, buscar]);

  async function ponerLugar(c: Cliente, sedeId: string) {
    if (!sedeId) return;
    const movidos = await cambiarLugarDelCliente(c.id, sedeId, hoy);
    const lugar = sedes.find(s => s.id === sedeId)?.nombre ?? 'el lugar';
    avisar(movidos === null ? 'No se pudo guardar el lugar'
      : `${c.nombre || 'Cliente'}: desde ahora va a ${lugar}${movidos ? ` (también ${movidos === 1 ? 'su pedido' : `sus ${movidos} pedidos`} de hoy)` : ''}`, movidos === null ? 'error' : 'ok');
    recargar();
  }

  async function ponerHora(c: Cliente, hora: string) {
    if (hora === (c.costumbre_duena?.hora ?? '')) return;
    const ok = await guardarHoraDelCliente(c, hora, hoy, perfil.zona_horaria);
    avisar(ok ? (hora ? `${c.nombre || 'Cliente'}: siempre a las ${horaBonita(hora)}` : `${c.nombre || 'Cliente'}: a la hora de su lugar`) : 'No se pudo guardar la hora', ok ? 'ok' : 'error');
    recargar();
  }

  async function ponerNombre(c: Cliente, nombre: string) {
    if (!nombre.trim() || nombre.trim() === (c.nombre ?? '')) return;
    const ok = await guardarNombreDelCliente(c.id, nombre, hoy);
    avisar(ok ? 'Nombre guardado' : 'No se pudo guardar el nombre', ok ? 'ok' : 'error');
    recargar();
  }

  const total = grupos.reduce((s, g) => s + g.clientes.length, 0);

  return (
    <>
      <Encabezado titulo="Clientes" descripcion="A dónde y a qué hora se le manda a cada cliente, sus indicaciones fijas y los pedidos que ha hecho. Lo que cambies aquí es lo que el sistema usa cuando el cliente no lo dice en su mensaje.">
        <input value={buscar} onChange={e => setBuscar(e.target.value)} placeholder="🔎 Buscar por nombre o teléfono" aria-label="Buscar cliente"
          className={`${campo} w-full sm:w-72 py-3`} />
      </Encabezado>

      {cargando ? (
        <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>
      ) : total === 0 ? (
        <Vacio icono="👥" titulo={buscar ? 'Nadie con ese nombre' : 'Todavía no hay clientes'} texto={buscar ? 'Prueba con otra palabra.' : 'Aparecen aquí solos cuando hacen su primer pedido.'} />
      ) : (
        <div className="space-y-4">
          {grupos.map(g => (
            <section key={g.clave} className={`rounded-2xl border-2 bg-white overflow-hidden ${g.sede ? 'border-stone-200' : 'border-red-300'}`}>
              <header className={`px-4 py-3 flex flex-wrap items-baseline justify-between gap-2 ${g.sede ? 'bg-stone-50' : 'bg-red-50'}`}>
                <h2 className="text-xl font-bold">
                  {g.sede ? <>📍 {g.sede.nombre}</> : '⚠ Sin lugar: elige a dónde se le manda'}
                  {g.sede && <span className="ml-2 text-base font-semibold text-stone-600">· sale {g.hora ? horaBonita(g.hora) : '(sin hora: ponla en Lugares)'}</span>}
                </h2>
                <span className="text-base text-stone-600">{g.clientes.length} {g.clientes.length === 1 ? 'cliente' : 'clientes'}</span>
              </header>
              <ul className="divide-y divide-stone-100">
                {g.clientes.map(c => {
                  const acostumbra = c.costumbre?.hora && !c.costumbre_duena?.hora ? c.costumbre.hora : null;
                  const sinNumero = c.telefono.startsWith('lid:');
                  return (
                    <li key={c.id} className="px-4 py-2.5 grid grid-cols-1 sm:grid-cols-[minmax(10rem,1.3fr)_minmax(10rem,1.3fr)_minmax(9rem,auto)] gap-x-4 gap-y-2 items-center">
                      <div className="min-w-0">
                        <input defaultValue={c.nombre ?? ''} key={`${c.id}-${c.nombre}`} placeholder="Sin nombre" aria-label="Nombre del cliente"
                          onBlur={e => ponerNombre(c, e.target.value)} onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
                          className="w-full px-2 py-1 -mx-2 rounded-lg text-lg font-bold bg-transparent border border-transparent hover:border-stone-300 focus:border-orange-500 focus:bg-white focus:outline-none" />
                        <p className="text-sm text-stone-500">
                          <button type="button" onClick={() => setEditandoTel(editandoTel === c.id ? null : c.id)} aria-expanded={editandoTel === c.id}
                            title={sinNumero ? 'Escribir su número' : 'Corregir su número'} className="font-semibold underline decoration-dotted hover:text-stone-900">
                            {sinNumero ? '✏️ Sin número: ponérselo' : `+${c.telefono} ✏️`}
                          </button>
                          {' '}· {c.total_pedidos} {c.total_pedidos === 1 ? 'pedido' : 'pedidos'}
                        </p>
                        <button type="button" onClick={() => setAbierto(abierto === c.id ? null : c.id)} aria-expanded={abierto === c.id}
                          className="mt-0.5 text-sm font-semibold text-orange-700 underline decoration-dotted hover:text-orange-900">
                          {abierto === c.id ? '▲ Cerrar' : '📋 Indicaciones e historial'}
                        </button>
                        {c.costumbre_duena?.indicaciones && abierto !== c.id && (
                          <p className="text-sm font-semibold text-amber-800">📝 {c.costumbre_duena.indicaciones}</p>
                        )}
                        {editandoTel === c.id && (
                          <div className="mt-1 max-w-sm">
                            <CampoTelefono actual={c.telefono} avisar={avisar} alGuardar={() => { setEditandoTel(null); recargar(); }} />
                          </div>
                        )}
                      </div>
                      <select value={g.sede ? g.sede.id : ''} onChange={e => ponerLugar(c, e.target.value)} aria-label={`Lugar de ${c.nombre ?? 'cliente'}`}
                        className={`${campo} w-full ${g.sede ? '' : 'border-2 border-red-300 font-semibold'}`}>
                        <option value="" disabled>📍 ¿A dónde se le manda?</option>
                        {lugares.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
                      </select>
                      <label className="flex items-center gap-2 text-sm text-stone-600">
                        <span className="shrink-0">Su hora</span>
                        <span className="min-w-0">
                          <input type="time" defaultValue={c.costumbre_duena?.hora ?? ''} key={`${c.id}-${c.costumbre_duena?.hora ?? ''}`} aria-label={`Hora de ${c.nombre ?? 'cliente'}`}
                            onBlur={e => ponerHora(c, e.target.value)} className={`${campo} w-full`} />
                          <span className="block text-xs text-stone-500">{c.costumbre_duena?.hora ? 'Siempre a esta hora' : acostumbra ? `Vacía: acostumbra ${horaBonita(acostumbra)}` : 'Vacía: la de su lugar'}</span>
                        </span>
                      </label>
                      {abierto === c.id && (
                        <div className="sm:col-span-3">
                          <DetalleCliente cliente={c} sedes={sedes} avisar={avisar} alGuardar={recargar} />
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      )}

      {aviso}
    </>
  );
}
