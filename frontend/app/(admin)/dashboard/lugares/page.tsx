'use client';

import { useCallback, useEffect, useState } from 'react';
import { supabase } from '../../../../lib/supabase';
import { useSesion } from '../../../../lib/sesion';
import { Sede, cargarSedes, esPorConfirmar, horaBonita, horaHHMM } from '../../../../lib/sedes';
import { Encabezado, Interruptor, Tarjeta, Vacio, estiloBoton, useAviso } from '../../../../components/ui';

/** Primero los que salen antes (hora), luego por orden de salida y nombre. */
function ordenar(a: Sede, b: Sede) {
  const ha = horaHHMM(a.hora_entrega) ?? '99:99', hb = horaHHMM(b.hora_entrega) ?? '99:99';
  if (ha !== hb) return ha.localeCompare(hb);
  const oa = a.orden ?? 999, ob = b.orden ?? 999;
  return oa !== ob ? oa - ob : a.nombre.localeCompare(b.nombre, 'es');
}

export default function PantallaLugares() {
  const { perfil } = useSesion();
  const [lugares, setLugares] = useState<Sede[]>([]);
  const [conHorario, setConHorario] = useState(true);
  const [nuevo, setNuevo] = useState('');
  const [verDesactivados, setVerDesactivados] = useState(false);
  const { avisar, aviso } = useAviso();

  const consultar = useCallback(async () => {
    const { sedes, conHorario } = await cargarSedes();
    return { sedes: sedes.filter(s => !esPorConfirmar(s)).sort(ordenar), conHorario };
  }, []);

  const aplicar = useCallback((d: Awaited<ReturnType<typeof consultar>>) => { setLugares(d.sedes); setConHorario(d.conHorario); }, []);
  const cargar = useCallback(async () => aplicar(await consultar()), [consultar, aplicar]);

  useEffect(() => {
    let activo = true;
    const recargar = () => { consultar().then(d => { if (activo) aplicar(d); }); };
    recargar();
    const alVolver = () => { if (document.visibilityState === 'visible') recargar(); };
    window.addEventListener('focus', recargar);
    document.addEventListener('visibilitychange', alVolver);
    return () => {
      activo = false;
      window.removeEventListener('focus', recargar);
      document.removeEventListener('visibilitychange', alVolver);
    };
  }, [consultar, aplicar]);

  const repetido = (nombre: string, sinId?: string) =>
    lugares.some(l => l.id !== sinId && l.nombre.trim().toLowerCase() === nombre.trim().toLowerCase());

  async function agregar(e: React.FormEvent) {
    e.preventDefault();
    const nombre = nuevo.trim();
    if (!nombre) return;
    if (repetido(nombre)) { avisar(`"${nombre}" ya está en la lista`, 'error'); return; }
    const { error } = await supabase.from('sedes_entrega').insert({ restaurante_id: perfil.restaurante_id, nombre, activa: true });
    if (error) { avisar('No se pudo agregar el lugar', 'error'); return; }
    setNuevo('');
    avisar(`${nombre} agregado. Ponle su hora de entrega.`);
    cargar();
  }

  async function guardar(lugar: Sede, cambios: Partial<Sede>, mensaje: string) {
    const { error } = await supabase.from('sedes_entrega').update(cambios).eq('id', lugar.id);
    avisar(error ? 'No se pudo guardar' : mensaje, error ? 'error' : 'ok');
    cargar();
  }

  function renombrar(lugar: Sede, nombre: string) {
    const limpio = nombre.trim();
    if (!limpio || limpio === lugar.nombre) return;
    if (repetido(limpio, lugar.id)) {
      avisar(`Ya existe "${limpio}". Desactiva el repetido en lugar de renombrarlo.`, 'error');
      cargar();
      return;
    }
    guardar(lugar, { nombre: limpio }, 'Nombre guardado');
  }

  function cambiarHora(lugar: Sede, valor: string) {
    const hora = valor || null;
    if (hora === horaHHMM(lugar.hora_entrega)) return;
    guardar(lugar, { hora_entrega: hora }, hora ? `${lugar.nombre}: se entrega a las ${horaBonita(hora)}` : `${lugar.nombre}: sin hora fija`);
  }

  function cambiarOrden(lugar: Sede, valor: string) {
    const orden = valor.trim() === '' ? null : Math.max(1, parseInt(valor, 10) || 1);
    if (orden === lugar.orden) return;
    guardar(lugar, { orden }, 'Orden de salida guardado');
  }

  async function alternar(lugar: Sede) {
    setLugares(prev => prev.map(l => (l.id === lugar.id ? { ...l, activa: !l.activa } : l)));
    const { error } = await supabase.from('sedes_entrega').update({ activa: !lugar.activa }).eq('id', lugar.id);
    if (error) { avisar('No se pudo cambiar', 'error'); cargar(); return; }
    avisar(lugar.activa ? `${lugar.nombre}: ya no se ofrece` : `${lugar.nombre}: activo otra vez`);
  }

  const activos = lugares.filter(l => l.activa);
  const desactivados = lugares.filter(l => !l.activa);
  const campo = 'px-3 py-2 rounded-lg bg-white border border-stone-300 text-lg disabled:bg-stone-100 disabled:text-stone-400';

  const fila = (l: Sede) => (
    <li key={l.id} className="p-3 rounded-xl border border-stone-200 bg-stone-50 grid grid-cols-[1fr_auto] sm:grid-cols-[1fr_auto_auto_auto] items-center gap-3">
      <input
        defaultValue={l.nombre}
        key={`${l.id}-${l.nombre}`}
        onBlur={e => renombrar(l, e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
        aria-label={`Nombre de ${l.nombre}`}
        className={`min-w-0 ${campo} ${l.activa ? '' : 'text-stone-400 line-through'}`}
      />
      <label className="flex items-center gap-2 text-sm text-stone-600 row-start-2 sm:row-start-auto">
        🕑
        <input
          type="time" step={300} disabled={!conHorario}
          defaultValue={horaHHMM(l.hora_entrega) ?? ''} key={`${l.id}-h-${l.hora_entrega}`}
          onBlur={e => cambiarHora(l, e.target.value)}
          aria-label={`Hora de entrega en ${l.nombre}`}
          className={`w-32 ${campo}`}
        />
      </label>
      <label className="flex items-center gap-2 text-sm text-stone-600 row-start-2 sm:row-start-auto">
        Sale
        <input
          type="number" min={1} placeholder="—" disabled={!conHorario}
          defaultValue={l.orden ?? ''} key={`${l.id}-o-${l.orden}`}
          onBlur={e => cambiarOrden(l, e.target.value)}
          aria-label={`Orden de salida de ${l.nombre}`}
          className={`w-16 ${campo}`}
        />
        º
      </label>
      <Interruptor encendido={l.activa} onCambiar={() => alternar(l)} etiqueta={`Entregar en ${l.nombre}`} />
    </li>
  );

  return (
    <>
      <Encabezado
        titulo="Lugares y horarios de entrega"
        descripcion="A dónde llevan los pedidos y a qué hora. Cocina, Empaque y Hoy agrupan los pedidos por lugar y hora."
      />

      {!conHorario && (
        <p className="mb-4 p-4 rounded-2xl bg-amber-50 border border-amber-300 text-base text-amber-900">
          ⚠ Para poder poner horarios falta aplicar en Supabase el archivo <strong>supabase/migrations/10_horarios_sedes.sql</strong>
          {' '}(Supabase → SQL Editor → pegar → Run). Mientras tanto se agrupa por lugar y por la hora que pidió el cliente.
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Tarjeta className="lg:col-span-2">
          <h2 className="text-xl font-bold mb-3">Lugares activos ({activos.length})</h2>
          {activos.length === 0 ? (
            <Vacio icono="📍" titulo="Todavía no hay lugares" texto="Agrega los lugares a los que entregas." />
          ) : (
            <ul className="space-y-2">{activos.map(fila)}</ul>
          )}

          {desactivados.length > 0 && (
            <div className="mt-5">
              <button onClick={() => setVerDesactivados(v => !v)} className="text-base font-semibold text-stone-600 hover:text-stone-900">
                {verDesactivados ? '▾' : '▸'} Desactivados ({desactivados.length})
              </button>
              {verDesactivados && <ul className="mt-2 space-y-2">{desactivados.map(fila)}</ul>}
            </div>
          )}
        </Tarjeta>

        <div className="space-y-4">
          <Tarjeta>
            <form onSubmit={agregar} className="space-y-3">
              <h2 className="text-xl font-bold">➕ Agregar lugar</h2>
              <input
                value={nuevo} onChange={e => setNuevo(e.target.value)}
                placeholder="Biblioteca Central"
                aria-label="Nombre del lugar"
                className="w-full px-4 py-3 rounded-xl bg-white border border-stone-300 text-lg"
              />
              <button type="submit" className={`w-full ${estiloBoton.principal}`}>Agregar</button>
            </form>
          </Tarjeta>
          <Tarjeta>
            <h2 className="text-lg font-bold mb-2">Cómo funciona</h2>
            <ul className="space-y-2 text-base text-stone-700">
              <li>• <strong>Hora:</strong> a qué hora se entrega en ese lugar. Los pedidos que no dicen hora toman esta.</li>
              <li>• <strong>Sale:</strong> el orden en que salen los lugares que tienen la misma hora (ej. Kiosko 1º, Gimnasio Cumbre 2º).</li>
              <li>• Si el cliente pide otra hora, su pedido sale en su propio bloque.</li>
              <li>• El bot une “la ACME”, “Plaza Azul” o un nombre de WhatsApp como “Laura ACME” con este lugar.</li>
              <li>• Apaga un lugar para que ya no se use. Toca un nombre para corregirlo.</li>
            </ul>
          </Tarjeta>
        </div>
      </div>

      {aviso}
    </>
  );
}
