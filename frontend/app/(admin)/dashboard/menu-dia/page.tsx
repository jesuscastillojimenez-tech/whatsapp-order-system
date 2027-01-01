'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { supabase } from '../../../../lib/supabase';
import { llamarApi } from '../../../../lib/api';
import { hoyLocal, useSesion } from '../../../../lib/sesion';
import { Dato, Encabezado, Interruptor, Tarjeta, estiloBoton, useAviso } from '../../../../components/ui';
import { CargarMenuFoto } from '../../../../components/CargarMenuFoto';
import { MenuRapido } from '../../../../components/MenuRapido';
import { esDePlanchaPorNombre, esEstacionPlancha } from '../../../../lib/bloques';
import { releerChatsDeHoy } from '../../../../lib/releer';

interface PlatilloDia {
  id: string;
  nombre: string;
  categoria: string;
  precio: number;
  vendible_solo: boolean;
  disponible: boolean;
  estacion_id: string;
}

interface Estacion { id: string; nombre: string; }

interface PlatilloCarta { id: string; nombre: string; precio: number; disponible: boolean; }

interface FilaMenu {
  id: string;
  platillo_id: string;
  porciones_totales: number | null;
  porciones_vendidas: number;
  agotado: boolean;
}

const CATEGORIAS: Record<string, string> = {
  SOPA: '🥣 Sopas',
  ARROZ: '🍚 Arroz y pastas',
  GUISADO: '🍲 Guisados',
  GUARNICION: '🥗 Guarniciones',
  BEBIDA_DIA: '🥤 Agua del día',
  POSTRE: '🍮 Postres',
};

const nombreCategoria = (c: string) => CATEGORIAS[c] ?? c;
const claseCampo = 'w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-base text-stone-900 focus:outline-none focus:border-orange-500 focus:ring-2 focus:ring-orange-200';

export default function MenuDelDia() {
  const { perfil } = useSesion();
  const [fecha, setFecha] = useState(() => hoyLocal(perfil.zona_horaria));
  const [platillos, setPlatillos] = useState<PlatilloDia[]>([]);
  const [carta, setCarta] = useState<PlatilloCarta[]>([]);
  const [menu, setMenu] = useState<Record<string, FilaMenu>>({});
  const [estaciones, setEstaciones] = useState<Estacion[]>([]);
  const [nuevo, setNuevo] = useState({ nombre: '', categoria: 'GUISADO', precio: '', vendible_solo: true });
  const [confirmarBorrado, setConfirmarBorrado] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [releyendo, setReleyendo] = useState(false);
  const esHoy = fecha === hoyLocal(perfil.zona_horaria);

  async function releer() {
    setReleyendo(true);
    const r = await releerChatsDeHoy();
    setReleyendo(false);
    avisar(r.texto, r.ok ? 'ok' : 'error');
  }
  const { avisar, aviso } = useAviso();

  const consultar = useCallback(async () => {
    const [{ data: pl }, { data: md }, { data: ca }, { data: es }] = await Promise.all([
      supabase.from('platillos').select('id, nombre, categoria, precio, vendible_solo, disponible, estacion_id').eq('del_dia', true).order('nombre'),
      supabase.from('menu_dia').select('id, platillo_id, porciones_totales, porciones_vendidas, agotado').eq('fecha', fecha),
      supabase.from('platillos').select('id, nombre, precio, disponible').eq('del_dia', false).order('nombre'),
      supabase.from('estaciones').select('id, nombre').eq('activa', true),
    ]);
    return {
      platillos: (pl as PlatilloDia[]) || [],
      menu: Object.fromEntries(((md as FilaMenu[]) || []).map(f => [f.platillo_id, f])),
      carta: (ca as PlatilloCarta[]) || [],
      estaciones: (es as Estacion[]) || [],
    };
  }, [fecha]);

  const aplicar = useCallback((d: Awaited<ReturnType<typeof consultar>>) => {
    setPlatillos(d.platillos);
    setMenu(d.menu);
    setCarta(d.carta);
    setEstaciones(d.estaciones);
  }, []);

  const cargar = useCallback(async () => aplicar(await consultar()), [consultar, aplicar]);

  useEffect(() => {
    let activo = true;
    const recargar = () => { consultar().then(d => { if (activo) aplicar(d); }); };
    recargar();
    const canal = supabase
      .channel('menu_dia_sync')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'menu_dia' }, recargar)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'platillos' }, recargar)
      .subscribe();
    return () => { activo = false; supabase.removeChannel(canal); };
  }, [consultar, aplicar]);

  const porCategoria = useMemo(() => {
    const grupos: Record<string, PlatilloDia[]> = {};
    for (const p of platillos) (grupos[p.categoria] ??= []).push(p);
    return Object.entries(grupos).sort(([a], [b]) => Object.keys(CATEGORIAS).indexOf(a) - Object.keys(CATEGORIAS).indexOf(b));
  }, [platillos]);

  async function alternarEnMenu(platillo: PlatilloDia) {
    const fila = menu[platillo.id];
    if (fila) {
      if (fila.porciones_vendidas > 0) {
        avisar(`${platillo.nombre} ya tiene ventas este día; mejor márcalo como "Se acabó".`, 'error');
        return;
      }
      const { error } = await supabase.from('menu_dia').delete().eq('id', fila.id);
      if (error) avisar('No se pudo quitar del menú', 'error');
    } else {
      const { error } = await supabase.from('menu_dia').insert({
        restaurante_id: perfil.restaurante_id,
        fecha,
        platillo_id: platillo.id,
        // Sin tope: con un tope puesto solo, el guisado desaparecía del menú al llegar a esa cifra. Lo pone la dueña si quiere.
        porciones_totales: null,
      });
      if (error) avisar('No se pudo agregar al menú', 'error');
    }
    cargar();
  }

  async function cambiarPorciones(fila: FilaMenu, valor: string) {
    const total = valor.trim() === '' ? null : Math.max(0, parseInt(valor, 10) || 0);
    if (total === fila.porciones_totales) return;
    if (total !== null && total < fila.porciones_vendidas) {
      avisar(`Ya se vendieron ${fila.porciones_vendidas}; no puede haber menos porciones.`, 'error');
      return;
    }
    const { error } = await supabase.from('menu_dia').update({ porciones_totales: total }).eq('id', fila.id);
    avisar(error ? 'No se pudieron guardar las porciones' : 'Porciones guardadas', error ? 'error' : 'ok');
    cargar();
  }

  async function alternarAgotado(fila: FilaMenu) {
    const { error } = await supabase.from('menu_dia').update({ agotado: !fila.agotado }).eq('id', fila.id);
    if (error) avisar('No se pudo cambiar', 'error');
    cargar();
  }

  async function alternarCarta(p: PlatilloCarta) {
    setCarta(prev => prev.map(x => (x.id === p.id ? { ...x, disponible: !p.disponible } : x)));
    const { error } = await supabase.from('platillos').update({ disponible: !p.disponible }).eq('id', p.id);
    if (error) {
      avisar('No se pudo guardar el cambio', 'error');
      cargar();
    } else {
      avisar(p.disponible ? `${p.nombre}: se acabó` : `${p.nombre}: disponible otra vez`);
    }
  }

  async function copiarDiaAnterior() {
    const { data: anterior } = await supabase
      .from('menu_dia')
      .select('fecha')
      .lt('fecha', fecha)
      .order('fecha', { ascending: false })
      .limit(1);
    const fechaAnterior = anterior?.[0]?.fecha;
    if (!fechaAnterior) {
      avisar('No hay un menú anterior para copiar', 'error');
      return;
    }
    const { data: filas } = await supabase.from('menu_dia').select('platillo_id').eq('fecha', fechaAnterior);
    // Se copian los platillos, no sus topes de porciones: cuántas hay se decide cada día
    const nuevas = (filas || [])
      .filter(f => !menu[f.platillo_id])
      .map(f => ({ restaurante_id: perfil.restaurante_id, fecha, platillo_id: f.platillo_id, porciones_totales: null }));
    if (nuevas.length) {
      const { error } = await supabase.from('menu_dia').insert(nuevas);
      if (error) { avisar('No se pudo copiar el menú', 'error'); return; }
    }
    avisar(`Copiado el menú del ${fechaAnterior}`);
    cargar();
  }

  // Los guisados del día van a su estación; la Plancha es para la carta y lo que la dueña marque (ej. pescado empanizado)
  const plancha = estaciones.find(e => esEstacionPlancha(e.nombre));
  const guisados = estaciones.find(e => !esEstacionPlancha(e.nombre));

  async function alternarPlancha(p: PlatilloDia) {
    const destino = esEstacionPlancha(estaciones.find(e => e.id === p.estacion_id)?.nombre) ? guisados : plancha;
    if (!destino) { avisar('Falta la estación de Plancha o de guisados', 'error'); return; }
    const { error } = await supabase.from('platillos').update({ estacion_id: destino.id }).eq('id', p.id);
    avisar(error ? 'No se pudo cambiar' : `${p.nombre}: se hace en ${destino === plancha ? 'la plancha' : 'guisados del día'}`, error ? 'error' : 'ok');
    cargar();
  }

  async function crearPlatillo(e: React.FormEvent) {
    e.preventDefault();
    // Un guisado que se hace en la plancha por cómo se llama ("… con chuleta", "… asado") nace del lado de Plancha
    const estacion = (nuevo.categoria === 'GUISADO' && esDePlanchaPorNombre(nuevo.nombre) ? plancha : null) ?? guisados ?? plancha;
    if (!estacion) { avisar('Primero crea una estación de cocina', 'error'); return; }
    const { data, error } = await supabase
      .from('platillos')
      .insert({
        restaurante_id: perfil.restaurante_id,
        estacion_id: estacion.id,
        nombre: nuevo.nombre.trim(),
        categoria: nuevo.categoria,
        precio: Number(nuevo.precio) || 0,
        vendible_solo: nuevo.vendible_solo,
        del_dia: true,
      })
      .select('id, nombre, categoria, precio, vendible_solo, disponible, estacion_id')
      .single();
    if (error || !data) { avisar('No se pudo crear el platillo', 'error'); return; }
    setNuevo({ nombre: '', categoria: nuevo.categoria, precio: '', vendible_solo: true });
    await alternarEnMenu(data as PlatilloDia);
    avisar(`${data.nombre} agregado al menú`);
  }

  async function borrarTodoElMenu() {
    setBorrando(true);
    try {
      const r = await llamarApi<{ borrados: number; conservados: number }>('/api/v1/admin/menu/borrar-todo', { metodo: 'POST' });
      avisar(
        r.conservados
          ? `Menú borrado: ${r.borrados} platillos. ${r.conservados} ya tenían pedidos y quedaron como "Se acabó".`
          : `Menú borrado: ${r.borrados} platillos. Ya puedes cargar el nuevo.`
      );
      setConfirmarBorrado(false);
      cargar();
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo borrar el menú', 'error');
    } finally {
      setBorrando(false);
    }
  }

  const enMenu = Object.keys(menu).length;
  const porcionesHoy = Object.values(menu).reduce(
    (acc, f) => ({ vendidas: acc.vendidas + f.porciones_vendidas, totales: acc.totales + (f.porciones_totales ?? 0) }),
    { vendidas: 0, totales: 0 }
  );
  const agotados = Object.values(menu).filter(f => f.agotado).length + carta.filter(c => !c.disponible).length;

  return (
    <>
      <Encabezado titulo="Menú del día" descripcion="Escribe los guisados de hoy y listo. Sin el menú de hoy, las comidas del día no se anotan.">
        <input
          type="date" value={fecha} onChange={e => setFecha(e.target.value)}
          aria-label="Fecha del menú"
          className="px-4 py-3 rounded-xl bg-white border border-stone-300 text-base"
        />
        <button onClick={copiarDiaAnterior} className={estiloBoton.secundario}>📋 Copiar el menú anterior</button>
      </Encabezado>

      <MenuRapido fecha={fecha} restauranteId={perfil.restaurante_id} platillos={platillos} menu={menu} estaciones={estaciones} avisar={avisar} alTerminar={cargar} />

      {/* La foto queda para cuando cambia mucho (o la primera vez); lo de todos los días se escribe arriba */}
      <details className="mb-6">
        <summary className="inline-block cursor-pointer px-4 py-2 rounded-xl border border-stone-300 bg-white text-base font-semibold text-stone-700 hover:bg-stone-50">
          📷 Cargar el menú con una foto
        </summary>
        <div className="mt-3"><CargarMenuFoto fecha={fecha} alTerminar={cargar} avisar={avisar} /></div>
      </details>

      {esHoy && Object.keys(menu).length > 0 && (
        <div className="mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl bg-sky-50 border border-sky-200">
          <p className="text-base text-sky-900">
            ¿Llegaron pedidos antes de cargar el menú de hoy? Léelos otra vez para que se anoten (no se duplican).
          </p>
          <button onClick={releer} disabled={releyendo} className={`shrink-0 ${estiloBoton.secundario}`}>
            {releyendo ? 'Leyendo…' : '🔄 Releer chats de hoy'}
          </button>
        </div>
      )}

      <section className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-6">
        <Dato etiqueta="Platillos en el menú" valor={enMenu} />
        <Dato etiqueta="Porciones vendidas" valor={<>{porcionesHoy.vendidas}<span className="text-lg text-stone-400"> / {porcionesHoy.totales || 'sin límite'}</span></>} />
        <Dato etiqueta="Se acabó" valor={agotados} tono={agotados ? 'mal' : 'normal'} />
      </section>

      {porCategoria.length === 0 && (
        <p className="mb-6 py-10 text-center text-base text-stone-500 bg-white rounded-2xl border border-dashed border-stone-300">
          Aún no hay platillos del día. Crea el primero abajo.
        </p>
      )}

      <div className="space-y-4">
        {porCategoria.map(([categoria, lista]) => (
          <Tarjeta key={categoria}>
            <h2 className="text-xl font-bold mb-3">{nombreCategoria(categoria)}</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {lista.map(p => {
                const fila = menu[p.id];
                const restantes = fila?.porciones_totales != null ? fila.porciones_totales - fila.porciones_vendidas : null;
                return (
                  <div key={p.id} className={`p-4 rounded-xl border ${fila ? 'bg-orange-50/50 border-orange-200' : 'bg-stone-50 border-stone-200'}`}>
                    <div className="flex items-center justify-between gap-3">
                      <label className="flex items-center gap-3 cursor-pointer min-w-0">
                        <input type="checkbox" checked={!!fila} onChange={() => alternarEnMenu(p)} className="h-6 w-6 accent-orange-600 shrink-0" />
                        <span className="min-w-0">
                          <span className={`block text-lg font-semibold truncate ${fila?.agotado ? 'line-through text-stone-400' : 'text-stone-900'}`}>{p.nombre}</span>
                          <span className="text-sm text-stone-500">
                            {p.vendible_solo ? `$${Number(p.precio).toFixed(2)} suelto` : 'Solo en comida corrida'}
                          </span>
                        </span>
                      </label>
                      {p.categoria === 'GUISADO' && plancha && (() => {
                        const enPlancha = p.estacion_id === plancha.id;
                        return (
                          <button
                            onClick={() => alternarPlancha(p)}
                            title={enPlancha ? 'Se hace en la plancha (sale del lado de Plancha en Cocina)' : 'Tócalo si este guisado se hace en la plancha'}
                            className={`px-3 py-2 rounded-xl text-sm font-bold shrink-0 border ${enPlancha ? 'bg-orange-600 border-orange-600 text-white' : 'bg-white border-stone-300 text-stone-500'}`}
                          >
                            🔥 Plancha
                          </button>
                        );
                      })()}
                      {fila && (
                        <button
                          onClick={() => alternarAgotado(fila)}
                          className={`px-4 py-2 rounded-xl text-base font-bold shrink-0 border ${fila.agotado ? 'bg-red-600 border-red-600 text-white' : 'bg-white border-stone-300 text-stone-700'}`}
                        >
                          {fila.agotado ? 'Agotado' : 'Se acabó'}
                        </button>
                      )}
                    </div>
                    {fila && (
                      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-base">
                        <label className="flex items-center gap-2">
                          <span className="text-stone-600">Porciones</span>
                          <input
                            type="number" min={0} placeholder="Sin límite"
                            defaultValue={fila.porciones_totales ?? ''}
                            key={`${fila.id}-${fila.porciones_totales}`}
                            onBlur={e => cambiarPorciones(fila, e.target.value)}
                            className="w-24 px-3 py-2 rounded-lg bg-white border border-stone-300"
                          />
                        </label>
                        <span className="text-stone-600">Vendidas: <strong className="text-stone-900">{fila.porciones_vendidas}</strong></span>
                        {restantes !== null && (
                          <span className={`font-bold ${restantes <= 5 ? 'text-red-700' : 'text-green-700'}`}>Quedan {restantes}</span>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </Tarjeta>
        ))}

        {carta.length > 0 && (
          <Tarjeta>
            <h2 className="text-xl font-bold">🌮 Platillos de siempre (a la carta)</h2>
            <p className="text-base text-stone-500 mb-3">Apágalo cuando se acabe y el bot dejará de ofrecerlo.</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {carta.map(p => (
                <div key={p.id} className="p-4 rounded-xl border border-stone-200 bg-stone-50 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className={`text-lg font-semibold truncate ${p.disponible ? '' : 'line-through text-stone-400'}`}>{p.nombre}</p>
                    <p className={`text-sm font-semibold ${p.disponible ? 'text-green-700' : 'text-red-700'}`}>
                      ${Number(p.precio).toFixed(2)} · {p.disponible ? 'Hay' : 'Se acabó'}
                    </p>
                  </div>
                  <Interruptor encendido={p.disponible} onCambiar={() => alternarCarta(p)} etiqueta={`Hay ${p.nombre}`} />
                </div>
              ))}
            </div>
          </Tarjeta>
        )}

        <Tarjeta>
          <form onSubmit={crearPlatillo} className="grid grid-cols-1 sm:grid-cols-5 gap-3 items-end">
            <h2 className="sm:col-span-5 text-xl font-bold">➕ Nuevo platillo del día</h2>
            <label className="sm:col-span-2 space-y-1">
              <span className="text-base font-semibold text-stone-700">Nombre</span>
              <input
                required value={nuevo.nombre} onChange={e => setNuevo(n => ({ ...n, nombre: e.target.value }))}
                placeholder="Tinga de pollo"
                className={claseCampo}
              />
            </label>
            <label className="space-y-1">
              <span className="text-base font-semibold text-stone-700">Tipo</span>
              <select value={nuevo.categoria} onChange={e => setNuevo(n => ({ ...n, categoria: e.target.value }))} className={claseCampo}>
                {Object.entries(CATEGORIAS).map(([valor, etiqueta]) => <option key={valor} value={valor}>{etiqueta}</option>)}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-base font-semibold text-stone-700">Precio suelto</span>
              <input
                type="number" min={0} step="0.5" value={nuevo.precio} disabled={!nuevo.vendible_solo}
                onChange={e => setNuevo(n => ({ ...n, precio: e.target.value }))}
                className={`${claseCampo} disabled:opacity-40`}
              />
            </label>
            <div className="space-y-2">
              <label className="flex items-center gap-2 text-base text-stone-700">
                <input type="checkbox" checked={!nuevo.vendible_solo} onChange={e => setNuevo(n => ({ ...n, vendible_solo: !e.target.checked }))} className="h-5 w-5 accent-orange-600" />
                Solo en comida corrida
              </label>
              <button type="submit" className={`w-full ${estiloBoton.principal}`}>Crear y agregar</button>
            </div>
          </form>
        </Tarjeta>

        {platillos.length + carta.length > 0 && (
          <Tarjeta className="border-red-200">
            <h2 className="text-xl font-bold">🗑️ Empezar el menú de cero</h2>
            <p className="text-base text-stone-600 mb-3">
              Si cargaste una foto equivocada o quieres cambiar todo el menú, borra todos los platillos (del día y de la carta) y vuelve a subir la foto.
              La comida corrida se queda; la siguiente foto actualiza su precio.
            </p>
            {!confirmarBorrado ? (
              <button onClick={() => setConfirmarBorrado(true)} className={estiloBoton.peligro}>Borrar todo el menú</button>
            ) : (
              <div className="p-4 rounded-xl bg-red-50 border border-red-200 space-y-3">
                <p className="text-base font-semibold text-red-800">
                  ¿Seguro? Se borrarán los {platillos.length + carta.length} platillos y no se puede deshacer.
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    onClick={borrarTodoElMenu} disabled={borrando}
                    className="px-5 py-3 rounded-xl text-base font-bold text-white bg-red-600 hover:bg-red-700 disabled:opacity-50 transition-colors"
                  >
                    {borrando ? 'Borrando…' : 'Sí, borrar todo'}
                  </button>
                  <button onClick={() => setConfirmarBorrado(false)} disabled={borrando} className={estiloBoton.secundario}>Cancelar</button>
                </div>
              </div>
            )}
          </Tarjeta>
        )}
      </div>

      {aviso}
    </>
  );
}
