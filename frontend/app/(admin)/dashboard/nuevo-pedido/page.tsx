'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { supabase } from '../../../../lib/supabase';
import { llamarApi } from '../../../../lib/api';
import { useSesion } from '../../../../lib/sesion';
import { Encabezado, Tarjeta, estiloBoton, useAviso } from '../../../../components/ui';

interface Opcion { id: string; nombre: string }
interface Tiempo { id: string; nombre: string; categoria: string; obligatorio: boolean; opciones: Opcion[] }
interface Paquete { id: string; nombre: string; precio: number; tiempos: Tiempo[] }
interface Platillo { id: string; nombre: string; precio: number; categoria: string }
interface Lugar { id: string; nombre: string }
interface Catalogo { platillos: Platillo[]; paquetes: Paquete[]; sedes: Lugar[] }
interface Corrida { clave: number; paquete_id: string; cantidad: number; selecciones: Record<string, string>; notas: string }

const OTRO_LUGAR = '__otro__';
const campo = 'w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500';
const pesos = (n: number) => `$${n.toLocaleString('es-MX', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

function parametros() {
  if (typeof window === 'undefined') return new URLSearchParams();
  return new URLSearchParams(window.location.search);
}

export default function NuevoPedido() {
  const { perfil } = useSesion();
  const { avisar, aviso } = useAviso();
  const [catalogo, setCatalogo] = useState<Catalogo | null>(null);
  const [cliente, setCliente] = useState(() => ({
    nombre: parametros().get('nombre') ?? '',
    telefono: parametros().get('telefono') ?? '',
  }));
  const [canal, setCanal] = useState<'WHATSAPP' | 'MOSTRADOR'>(() => (parametros().get('telefono') ? 'WHATSAPP' : 'MOSTRADOR'));
  const [lugarId, setLugarId] = useState('');
  const [lugarNuevo, setLugarNuevo] = useState(() => parametros().get('lugar') ?? '');
  const [hora, setHora] = useState('');
  const [pago, setPago] = useState('Efectivo');
  const [notas, setNotas] = useState('');
  const [corridas, setCorridas] = useState<Corrida[]>([]);
  const [sueltos, setSueltos] = useState<Record<string, number>>({});
  const [total, setTotal] = useState<{ valor: number | null; error: string | null }>({ valor: null, error: null });
  const [guardando, setGuardando] = useState(false);

  const consultarCatalogo = useCallback(async () => {
    const { data } = await supabase.rpc('catalogo_del_dia', { p_restaurante_id: perfil.restaurante_id });
    return (data as Catalogo) ?? { platillos: [], paquetes: [], sedes: [] };
  }, [perfil.restaurante_id]);

  useEffect(() => {
    let activo = true;
    consultarCatalogo().then(c => {
      if (!activo) return;
      setCatalogo(c);
      // Si viene de "Te esperan" con un lugar que ya está en la lista, se elige solo
      const pedido = parametros().get('lugar');
      const existente = pedido ? c.sedes.find(s => s.nombre.toLowerCase() === pedido.toLowerCase()) : undefined;
      if (existente) { setLugarId(existente.id); setLugarNuevo(''); }
      else if (pedido) setLugarId(OTRO_LUGAR);
    });
    return () => { activo = false; };
  }, [consultarCatalogo]);

  const paquetes = useMemo(() => Object.fromEntries((catalogo?.paquetes ?? []).map(p => [p.id, p])), [catalogo]);

  const cuerpo = useMemo(() => ({
    items: Object.entries(sueltos).filter(([, n]) => n > 0).map(([platillo_id, cantidad]) => ({ platillo_id, cantidad, modificadores: [] })),
    paquetes: corridas.map(c => ({
      paquete_id: c.paquete_id,
      cantidad: c.cantidad,
      notas: c.notas.trim() || null,
      selecciones: Object.entries(c.selecciones).filter(([, p]) => p).map(([tiempo_id, platillo_id]) => ({ tiempo_id, platillo_id })),
    })),
  }), [sueltos, corridas]);
  const vacio = cuerpo.items.length === 0 && cuerpo.paquetes.length === 0;

  // El total lo calcula la base de datos (igual que con el bot)
  useEffect(() => {
    if (vacio) return;
    let activo = true;
    const temporizador = setTimeout(() => {
      llamarApi<{ total: number }>('/api/v1/admin/pedidos/cotizar', { metodo: 'POST', cuerpo })
        .then(r => { if (activo) setTotal({ valor: Number(r.total), error: null }); })
        .catch(e => { if (activo) setTotal({ valor: null, error: e instanceof Error ? e.message : 'No se pudo calcular' }); });
    }, 400);
    return () => { activo = false; clearTimeout(temporizador); };
  }, [cuerpo, vacio]);

  function agregarCorrida(paquete: Paquete) {
    // Los tiempos con una sola opción se eligen solos
    const selecciones = Object.fromEntries(paquete.tiempos.filter(t => t.opciones.length === 1).map(t => [t.id, t.opciones[0].id]));
    setCorridas(prev => [...prev, { clave: Date.now(), paquete_id: paquete.id, cantidad: 1, selecciones, notas: '' }]);
  }

  function cambiarCorrida(clave: number, cambios: Partial<Corrida>) {
    setCorridas(prev => prev.map(c => (c.clave === clave ? { ...c, ...cambios } : c)));
  }

  function limpiar() {
    setCliente({ nombre: '', telefono: '' });
    setLugarId(''); setLugarNuevo(''); setHora(''); setNotas(''); setPago('Efectivo');
    setCorridas([]); setSueltos({}); setTotal({ valor: null, error: null });
  }

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    if (vacio) { avisar('Agrega al menos una comida corrida o un platillo', 'error'); return; }
    if (!lugarId || (lugarId === OTRO_LUGAR && !lugarNuevo.trim())) { avisar('Elige a dónde se entrega', 'error'); return; }
    for (const c of corridas) {
      const falta = paquetes[c.paquete_id]?.tiempos.find(t => t.obligatorio && t.opciones.length > 1 && !c.selecciones[t.id]);
      if (falta) { avisar(`Falta elegir ${falta.nombre.toLowerCase()} en ${paquetes[c.paquete_id].nombre}`, 'error'); return; }
    }
    setGuardando(true);
    try {
      let sedeId = lugarId;
      if (lugarId === OTRO_LUGAR) {
        // Un lugar nuevo que la dueña aceptó: entra a la lista
        const nombre = lugarNuevo.trim();
        const { data, error } = await supabase
          .from('sedes_entrega').insert({ restaurante_id: perfil.restaurante_id, nombre, activa: true }).select('id').single();
        if (error || !data) throw new Error('No se pudo agregar el lugar');
        sedeId = data.id;
      }
      const r = await llamarApi<{ folio: number; total: number }>('/api/v1/admin/manual-order', {
        metodo: 'POST',
        cuerpo: {
          ...cuerpo,
          sede_id: sedeId,
          cliente_nombre: cliente.nombre.trim() || null,
          cliente_telefono: cliente.telefono.replace(/\D/g, '') || null,
          hora_programada: hora || null,
          metodo_pago: pago,
          notas: notas.trim() || null,
          canal,
        },
      });
      avisar(`Pedido #${r.folio} guardado (${pesos(Number(r.total))}). Ya está en cocina.`);
      limpiar();
      setCatalogo(await consultarCatalogo());
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo guardar el pedido', 'error');
    } finally {
      setGuardando(false);
    }
  }

  if (!catalogo) {
    return <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>;
  }

  const sinMenu = catalogo.paquetes.length === 0 && catalogo.platillos.length === 0;

  return (
    <>
      <Encabezado titulo="Nuevo pedido" descripcion="Para pedidos que tomas tú (en persona, por teléfono o en un chat de WhatsApp). Llega a cocina igual que los del bot.">
        <Link href="/dashboard" className={estiloBoton.secundario}>← Volver a Hoy</Link>
      </Encabezado>

      {sinMenu ? (
        <p className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-base text-amber-900">
          Hoy no hay nada en el menú. Primero carga el <Link href="/dashboard/menu-dia" className="underline font-semibold">Menú del día</Link>.
        </p>
      ) : (
        <form onSubmit={guardar} className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 space-y-4">
            {catalogo.paquetes.length > 0 && (
              <Tarjeta>
                <h2 className="text-xl font-bold mb-3">🍽️ Comidas corridas</h2>
                <div className="flex flex-wrap gap-2 mb-3">
                  {catalogo.paquetes.map(p => (
                    <button type="button" key={p.id} onClick={() => agregarCorrida(p)} className={estiloBoton.secundario}>
                      ➕ {p.nombre} ({pesos(Number(p.precio))})
                    </button>
                  ))}
                </div>
                <div className="space-y-3">
                  {corridas.map(c => {
                    const pq = paquetes[c.paquete_id];
                    return (
                      <div key={c.clave} className="p-4 rounded-xl border border-stone-200 bg-stone-50 space-y-3">
                        <div className="flex items-center justify-between gap-3">
                          <p className="text-lg font-bold">{pq?.nombre}</p>
                          <div className="flex items-center gap-2">
                            <label className="flex items-center gap-2 text-base">
                              Cantidad
                              <input
                                type="number" min={1} max={50} value={c.cantidad}
                                onChange={e => cambiarCorrida(c.clave, { cantidad: Math.max(1, Number(e.target.value) || 1) })}
                                className="w-20 px-3 py-2 rounded-lg border border-stone-300 bg-white"
                              />
                            </label>
                            <button type="button" onClick={() => setCorridas(prev => prev.filter(x => x.clave !== c.clave))}
                              className="px-3 py-2 rounded-lg text-red-700 border border-red-200 bg-white" aria-label="Quitar comida corrida">
                              Quitar
                            </button>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          {pq?.tiempos.map(t => (
                            <label key={t.id} className="space-y-1">
                              <span className="text-base font-semibold text-stone-700">{t.nombre}{!t.obligatorio && ' (opcional)'}</span>
                              <select
                                value={c.selecciones[t.id] ?? ''}
                                onChange={e => cambiarCorrida(c.clave, { selecciones: { ...c.selecciones, [t.id]: e.target.value } })}
                                className={campo}
                              >
                                <option value="">{t.obligatorio ? 'Elige…' : 'Sin'}</option>
                                {t.opciones.map(o => <option key={o.id} value={o.id}>{o.nombre}</option>)}
                              </select>
                            </label>
                          ))}
                        </div>
                        <input
                          value={c.notas} onChange={e => cambiarCorrida(c.clave, { notas: e.target.value })}
                          placeholder="Notas para cocina (sin cebolla, poco arroz…)" className={campo}
                        />
                      </div>
                    );
                  })}
                </div>
              </Tarjeta>
            )}

            {catalogo.platillos.length > 0 && (
              <Tarjeta>
                <h2 className="text-xl font-bold mb-3">🌮 Platillos sueltos y bebidas</h2>
                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {catalogo.platillos.map(p => {
                    const n = sueltos[p.id] ?? 0;
                    return (
                      <li key={p.id} className={`p-3 rounded-xl border flex items-center justify-between gap-3 ${n ? 'border-orange-300 bg-orange-50' : 'border-stone-200 bg-stone-50'}`}>
                        <div className="min-w-0">
                          <p className="text-base font-semibold truncate">{p.nombre}</p>
                          <p className="text-sm text-stone-500">{pesos(Number(p.precio))}</p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <button type="button" onClick={() => setSueltos(s => ({ ...s, [p.id]: Math.max(0, n - 1) }))}
                            className="h-10 w-10 rounded-lg border border-stone-300 bg-white text-xl" aria-label={`Quitar ${p.nombre}`}>−</button>
                          <span className="w-6 text-center text-lg font-bold">{n}</span>
                          <button type="button" onClick={() => setSueltos(s => ({ ...s, [p.id]: n + 1 }))}
                            className="h-10 w-10 rounded-lg border border-stone-300 bg-white text-xl" aria-label={`Agregar ${p.nombre}`}>+</button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </Tarjeta>
            )}
          </div>

          <div className="space-y-4">
            <Tarjeta className="space-y-3">
              <h2 className="text-xl font-bold">👤 Cliente</h2>
              <input value={cliente.nombre} onChange={e => setCliente(c => ({ ...c, nombre: e.target.value }))} placeholder="Nombre" aria-label="Nombre del cliente" className={campo} />
              <input value={cliente.telefono} onChange={e => setCliente(c => ({ ...c, telefono: e.target.value }))} placeholder="Teléfono (opcional)" inputMode="tel" aria-label="Teléfono del cliente" className={campo} />
              <div className="grid grid-cols-2 gap-2">
                {(['WHATSAPP', 'MOSTRADOR'] as const).map(v => (
                  <button type="button" key={v} onClick={() => setCanal(v)}
                    className={`px-3 py-2 rounded-xl border text-base font-semibold ${canal === v ? 'border-orange-600 bg-orange-50 text-orange-700' : 'border-stone-300 bg-white text-stone-600'}`}>
                    {v === 'WHATSAPP' ? '💬 WhatsApp' : '🏪 En persona'}
                  </button>
                ))}
              </div>
            </Tarjeta>

            <Tarjeta className="space-y-3">
              <h2 className="text-xl font-bold">📍 Entrega</h2>
              <select value={lugarId} onChange={e => setLugarId(e.target.value)} aria-label="Lugar de entrega" className={campo}>
                <option value="">Elige el lugar…</option>
                {catalogo.sedes.map(s => <option key={s.id} value={s.id}>{s.nombre}</option>)}
                <option value={OTRO_LUGAR}>Otro lugar (agregarlo a la lista)</option>
              </select>
              {lugarId === OTRO_LUGAR && (
                <input value={lugarNuevo} onChange={e => setLugarNuevo(e.target.value)} placeholder="Nombre del lugar" aria-label="Nombre del lugar nuevo" className={campo} />
              )}
              <label className="block space-y-1">
                <span className="text-base font-semibold text-stone-700">Hora (vacío = lo antes posible)</span>
                <input type="time" value={hora} onChange={e => setHora(e.target.value)} className={campo} />
              </label>
              <select value={pago} onChange={e => setPago(e.target.value)} aria-label="Forma de pago" className={campo}>
                <option>Efectivo</option>
                <option>Transferencia</option>
              </select>
              <textarea value={notas} onChange={e => setNotas(e.target.value)} placeholder="Notas del pedido (piso, oficina…)" rows={2} className={campo} />
            </Tarjeta>

            <Tarjeta>
              <p className="text-sm font-semibold text-stone-500">Total</p>
              <p className="text-3xl font-bold">{vacio ? '—' : total.valor !== null ? pesos(total.valor) : '…'}</p>
              {!vacio && total.error && <p className="mt-1 text-base text-red-700">{total.error}</p>}
              <button type="submit" disabled={guardando} className={`mt-4 w-full ${estiloBoton.principal}`}>
                {guardando ? 'Guardando…' : 'Guardar y mandar a cocina'}
              </button>
            </Tarjeta>
          </div>
        </form>
      )}

      {aviso}
    </>
  );
}
