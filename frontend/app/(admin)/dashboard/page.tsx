'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { supabase } from '../../../lib/supabase';
import { llamarApi } from '../../../lib/api';
import { horaLocal, hoyLocal, useSesion } from '../../../lib/sesion';
import { PedidoBloque, agruparPorLugar, coincide, coincideTexto, sinNombre, sinNumero, sopasDelDia, telefonoVisible } from '../../../lib/bloques';
import { escritoPor, mensajeParaBuscar, platicaDe, usePlaticasDeHoy } from '../../../lib/platicas';
import { esPorConfirmar, horaBonita } from '../../../lib/sedes';
import { tieneRevisar, usePedidosDelDia } from '../../../lib/pedidosDelDia';
import { Encabezado, LeyendaClave, Vacio, useAviso } from '../../../components/ui';
import { SinPedido } from '../../../components/SinPedido';
import { Urgentes } from '../../../components/Urgentes';
import { useUrgentes } from '../../../lib/urgentes';
import { alPedirBusquedaEnHoy, tomarBusquedaEnHoy } from '../../../lib/marcados';
import { EnEspera } from '../../../components/EnEspera';
import { VentanaFicha } from '../../../components/FichaCliente';
import { VentanaVincular } from '../../../components/VincularCliente';
import { VentanaCandado } from '../../../components/Candado';
import { useVentas } from '../../../lib/ventas';
import { releerChatsDeHoy } from '../../../lib/releer';
import { FichaCliente, cargarFichas } from '../../../lib/fichas';
import { HojaLugar, lugarCorto } from '../../../components/HojaLugar';

interface FilaMenu { agotado: boolean; porciones_totales: number | null; porciones_vendidas: number; platillos: { nombre: string } | null; }
interface EstadoWhatsApp { configurado: boolean; conectado: boolean; bot_activo?: boolean; mudo?: boolean; ultimo_mensaje?: number | null; }

const pesos = (n: number) => `$${n.toLocaleString('es-MX', { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`;

// Filtros del buscador: pedidos a los que les falta saber quién es (número o nombre) o a dónde van
type Filtro = 'numero' | 'nombre' | 'lugar';
const FILTROS: { clave: Filtro; icono: string; texto: string; ayuda: string }[] = [
  { clave: 'numero', icono: '🔗', texto: 'Sin número', ayuda: 'WhatsApp no mandó su número. Con lo que escribió, busca su chat en el WhatsApp del celular; luego toca "🔗 ¿Quién es?" para elegirlo de tus contactos, o abre el pedido y ponle nombre y lugar. Queda guardado para la próxima vez.' },
  { clave: 'nombre', icono: '✏️', texto: 'Sin nombre', ayuda: 'No se supo cómo se llaman. Abre cada pedido (tócalo) y escribe su nombre: queda guardado en su ficha de cliente.' },
  { clave: 'lugar', icono: '📍', texto: 'Sin lugar', ayuda: 'No se supo a dónde van. Elige el lugar de cada uno: se recuerda para la próxima vez que pida ese cliente.' },
];

export default function PantallaHoy() {
  const { perfil } = useSesion();
  const hoy = hoyLocal(perfil.zona_horaria);
  const { pedidos, sedes, conHorario, cargando, recargar } = usePedidosDelDia(perfil.zona_horaria, 'pantalla_hoy');
  const [menu, setMenu] = useState<FilaMenu[]>([]);
  const [menuRevisado, setMenuRevisado] = useState(false);
  const [releyendo, setReleyendo] = useState(false);
  const [wa, setWa] = useState<EstadoWhatsApp | null>(null);
  const [fichas, setFichas] = useState<{ disponible: boolean; porCliente: Record<string, FichaCliente> }>({ disponible: false, porCliente: {} });
  const [fichaAbierta, setFichaAbierta] = useState<string | null>(null);
  const [vinculando, setVinculando] = useState<PedidoBloque | null>(null);
  const [vueltaFichas, setVueltaFichas] = useState(0);
  // El dinero del día solo se ve con la contraseña de ventas
  const ventas = useVentas();
  const [pidiendoClave, setPidiendoClave] = useState(false);
  const { avisar, aviso } = useAviso();
  // Pedidos de última hora que nadie ha visto: la pestaña de su lugar parpadea
  const ultimaHora = useUrgentes(pedidos, sedes, perfil.zona_horaria);

  useEffect(() => {
    let activo = true;
    const cargarMenu = () => supabase.from('menu_dia').select('agotado, porciones_totales, porciones_vendidas, platillos ( nombre )').eq('fecha', hoy)
      .then(({ data }) => { if (activo) { setMenu((data as unknown as FilaMenu[]) || []); setMenuRevisado(true); } });
    cargarMenu();
    const canal = supabase.channel('hoy_menu').on('postgres_changes', { event: '*', schema: 'public', table: 'menu_dia' }, cargarMenu).subscribe();
    // El WhatsApp se revisa cada 2 minutos: si se desconecta o deja de recibir mensajes, el aviso sale solo
    const revisarWa = () => llamarApi<EstadoWhatsApp>('/api/v1/admin/whatsapp/estado').then(d => { if (activo) setWa(d); }).catch(() => { if (activo) setWa(null); });
    revisarWa();
    const cadaRato = setInterval(revisarWa, 120_000);
    return () => { activo = false; clearInterval(cadaRato); supabase.removeChannel(canal); };
  }, [hoy]);

  const resumen = useMemo(() => {
    const porEntregar = pedidos.filter(p => p.estado !== 'ENTREGADO');
    const vendido = pedidos.reduce((s, p) => s + Number(p.total || 0), 0);
    const porCobrar = pedidos.filter(p => p.estado_pago !== 'PAGADO').reduce((s, p) => s + Number(p.total || 0), 0);
    return {
      total: pedidos.length,
      entregados: pedidos.length - porEntregar.length,
      revisar: porEntregar.filter(p => tieneRevisar(p.notas)).length,
      vendido,
      porCobrar,
      porEntregar,
    };
  }, [pedidos]);

  const { seAcabo, quedanPocos } = useMemo(() => {
    const seAcabo: string[] = [];
    const quedanPocos: string[] = [];
    for (const f of menu) {
      const nombre = f.platillos?.nombre;
      if (!nombre) continue;
      const restantes = f.porciones_totales != null ? f.porciones_totales - f.porciones_vendidas : null;
      if (f.agotado || (restantes !== null && restantes <= 0)) seAcabo.push(nombre);
      else if (restantes !== null && restantes <= 5) quedanPocos.push(`${nombre} (${restantes})`);
    }
    return { seAcabo, quedanPocos };
  }, [menu]);

  // Una "hoja" por lugar, como el cuaderno, en el orden en que salen; primero lo que falta acomodar (sin lugar no se
  // sabe en qué salida va). Incluye lo ya entregado (sale tachado)
  const bloques = useMemo(() => agruparPorLugar(pedidos, sedes, perfil.zona_horaria), [pedidos, sedes, perfil.zona_horaria]);
  const [elegida, setElegida] = useState<string | null>(null);
  // Buscador: encuentra un pedido en cualquier hoja por nombre, teléfono, número, comida, nota o lo que escribió el
  // cliente en su chat. Los filtros juntan los pedidos a los que les falta saber quién es o a dónde va
  // Una orden de voz ("qué pidió Sara") deja aquí lo que hay que buscar: al abrir Hoy o estando ya en ella
  const [buscar, setBuscar] = useState(() => tomarBusquedaEnHoy());
  const [filtro, setFiltro] = useState<Filtro | null>(null);
  useEffect(() => alPedirBusquedaEnHoy(texto => { setFiltro(null); setBuscar(texto); }), []);
  const platicas = usePlaticasDeHoy(pedidos.length);
  const faltan = useMemo(() => ({
    numero: pedidos.filter(sinNumero).length,
    nombre: pedidos.filter(sinNombre).length,
    lugar: bloques.filter(b => b.porConfirmar).reduce((s, b) => s + b.pedidos.length, 0),
  }), [pedidos, bloques]);
  const buscando = !!buscar.trim() || !!filtro;
  const encontrados = useMemo(() => {
    if (!buscando) return [];
    return bloques
      .map(b => ({
        ...b,
        pedidos: b.pedidos.filter(p =>
          (filtro === 'numero' ? sinNumero(p) : filtro === 'nombre' ? sinNombre(p) : filtro === 'lugar' ? b.porConfirmar : true)
          && coincide(p, buscar, b.porConfirmar ? 'sin lugar por acomodar' : b.sedeNombre, escritoPor(platicaDe(platicas, p.cliente_telefono)))),
      }))
      .filter(b => b.pedidos.length > 0);
  }, [bloques, buscar, filtro, buscando, platicas]);
  const cuantos = encontrados.reduce((s, b) => s + b.pedidos.length, 0);
  // Chats de hoy que dicen lo buscado y NO tienen pedido anotado (ej. pidió algo que no está dado de alta): antes el
  // buscador solo veía pedidos y de ese cliente no salía nada
  const chatsSinPedido = useMemo(() => {
    if (!buscar.trim() || filtro) return [];
    const conPedidoHoy = new Set(pedidos.map(p => p.cliente_telefono));
    return Object.entries(platicas)
      .filter(([telefono, mensajes]) => !conPedidoHoy.has(telefono) && escritoPor(mensajes).trim()
        && coincideTexto(`${telefonoVisible(telefono) ?? ''} ${escritoPor(mensajes)}`, buscar))
      .map(([telefono, mensajes]) => ({ telefono, mensaje: mensajeParaBuscar(mensajes) }));
  }, [buscar, filtro, pedidos, platicas]);
  const quitarBusqueda = () => { setBuscar(''); setFiltro(null); };
  // Si no se ha elegido hoja (o ya no existe), la primera a la que todavía le falta salir
  const hoja = bloques.find(b => b.clave === elegida)
    ?? bloques.find(b => b.pedidos.some(p => p.estado !== 'ENTREGADO'))
    ?? bloques[0];

  // Ficha de costumbre de cada cliente (si la base ya tiene la migración 11; si no, el panel sigue igual)
  const idsClientes = useMemo(() => [...new Set(pedidos.map(p => p.cliente_id).filter((id): id is string => !!id))].sort().join(','), [pedidos]);
  useEffect(() => {
    let activo = true;
    cargarFichas(idsClientes ? idsClientes.split(',') : []).then(r => { if (activo) setFichas({ disponible: r.disponible, porCliente: r.fichas }); });
    return () => { activo = false; };
  }, [idsClientes, vueltaFichas]);
  const lugares = useMemo(() => sedes.filter(s => s.activa && !esPorConfirmar(s)).sort((a, b) => a.nombre.localeCompare(b.nombre, 'es')), [sedes]);
  // Quien ya tiene pedido hoy y manda una foto casi siempre manda su comprobante de pago: no hace falta avisar
  const conPedido = useMemo(() => pedidos.map(p => p.cliente_telefono).filter((t): t is string => !!t), [pedidos]);

  const desde = wa?.ultimo_mensaje
    ? new Date(wa.ultimo_mensaje * 1000).toLocaleString('es-MX', { timeZone: perfil.zona_horaria, weekday: 'long', hour: 'numeric', minute: '2-digit' })
    : null;
  const avisoWhatsApp = wa && (!wa.conectado
    ? { texto: 'El WhatsApp está desconectado. Los pedidos NO se están anotando.', boton: 'Conectarlo' }
    : wa.mudo
      ? { texto: `No llegan mensajes${desde ? ` desde el ${desde}` : ''}. Si ya te escribieron y aquí no aparece nada, conecta el WhatsApp otra vez (Desconectar y escanear el código de nuevo).`, boton: 'Ir a WhatsApp' }
    : wa.bot_activo === false
      ? { texto: 'Está apagado el anotado automático. Los pedidos NO se están anotando.', boton: 'Encenderlo' }
      : null);

  if (cargando) {
    return <div className="py-24 flex justify-center"><div className="animate-spin rounded-full h-10 w-10 border-b-2 border-orange-600" /></div>;
  }

  async function releer() {
    setReleyendo(true);
    const r = await releerChatsDeHoy();
    setReleyendo(false);
    avisar(r.texto, r.ok ? 'ok' : 'error');
  }

  return (
    <>
      <Encabezado titulo="Hoy" descripcion="Como el cuaderno: una hoja por lugar, en el orden en que salen. Toca un lugar para ver su hoja.">
        {perfil.rol === 'ADMIN' && (
          <button onClick={releer} disabled={releyendo} title="Vuelve a leer todos los chats de hoy y anota lo que falte (sin duplicar)"
            className="px-5 py-3 rounded-xl text-base font-semibold text-stone-700 bg-white border border-stone-300 hover:bg-stone-50 disabled:opacity-50">
            {releyendo ? 'Leyendo…' : '🔄 Releer chats de hoy'}
          </button>
        )}
        {perfil.rol === 'ADMIN' && (
          <Link href="/dashboard/nuevo-pedido" className="px-5 py-3 rounded-xl text-base font-bold text-white bg-orange-600 hover:bg-orange-700">
            ➕ Nuevo pedido
          </Link>
        )}
      </Encabezado>

      {menuRevisado && menu.length === 0 && (
        <div role="alert" className="mb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl bg-red-50 border-2 border-red-300">
          <p className="text-base font-semibold text-red-900">
            🍲 Falta el menú de hoy. Sin menú, las comidas del día NO se anotan.
            Cárgalo y después toca &quot;🔄 Releer chats de hoy&quot;.
          </p>
          <Link href="/dashboard/menu-dia" className="self-start sm:self-auto shrink-0 px-5 py-2.5 rounded-xl bg-red-600 hover:bg-red-700 text-white font-bold">
            Cargar el menú
          </Link>
        </div>
      )}
      {avisoWhatsApp && (
        <div className="mb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl bg-amber-50 border border-amber-200">
          <p className="text-base font-semibold text-amber-900">💬 {avisoWhatsApp.texto}</p>
          <Link href="/dashboard/whatsapp" className="self-start sm:self-auto px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-bold">
            {avisoWhatsApp.boton}
          </Link>
        </div>
      )}
      {!conHorario && perfil.rol === 'ADMIN' && (
        <p className="mb-4 p-3 rounded-2xl bg-stone-100 border border-stone-300 text-sm text-stone-700">
          Ponle su hora de entrega a cada lugar en <Link href="/dashboard/lugares" className="font-bold underline">Lugares</Link> para que los pedidos salgan ordenados por hora.
        </p>
      )}

      <Urgentes pedidos={pedidos} sedes={sedes} zona={perfil.zona_horaria} avisar={avisar} recargar={recargar} />

      {bloques.length > 0 && (
        <section aria-label="Buscar un pedido de hoy" className="mb-4 space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center gap-2">
            <label className="flex-1 flex items-center gap-2 px-4 py-3 rounded-2xl bg-white border-2 border-stone-300 focus-within:border-orange-500">
              <span aria-hidden="true" className="text-xl">🔎</span>
              <input value={buscar} onChange={e => setBuscar(e.target.value)} type="search" aria-label="Buscar un pedido de hoy"
                placeholder="Buscar un pedido o un chat: nombre, teléfono, platillo, nota o lo que escribió"
                className="flex-1 min-w-0 bg-transparent text-lg text-stone-900 placeholder:text-stone-400 focus:outline-none" />
            </label>
            {buscando && (
              <button type="button" onClick={quitarBusqueda} className="px-5 py-3 rounded-2xl text-base font-semibold text-stone-700 bg-white border border-stone-300 hover:bg-stone-50">
                Quitar búsqueda
              </button>
            )}
          </div>

          {(faltan.numero + faltan.nombre + faltan.lugar > 0 || filtro) && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-base font-semibold text-stone-600">Falta saber quién es o a dónde va:</span>
              {FILTROS.filter(f => faltan[f.clave] > 0 || filtro === f.clave).map(f => (
                <button key={f.clave} type="button" aria-pressed={filtro === f.clave} onClick={() => setFiltro(filtro === f.clave ? null : f.clave)}
                  className={`px-4 py-2 rounded-xl border-2 text-base font-bold transition-colors ${
                    filtro === f.clave ? 'bg-sky-700 border-sky-700 text-white' : 'bg-white border-sky-300 text-sky-900 hover:bg-sky-50'}`}>
                  {f.icono} {f.texto} · {faltan[f.clave]}
                </button>
              ))}
            </div>
          )}

          {buscando && (
            <div className="space-y-3">
              <p className="text-base text-stone-700">
                {cuantos === 0 ? 'Ningún pedido de hoy tiene eso.' : <><strong>{cuantos}</strong> {cuantos === 1 ? 'pedido encontrado' : 'pedidos encontrados'}, en {encontrados.length} {encontrados.length === 1 ? 'lugar' : 'lugares'}:</>}
              </p>
              {filtro && cuantos > 0 && (
                <p className="p-3 rounded-2xl bg-sky-50 border border-sky-200 text-base text-sky-900">{FILTROS.find(f => f.clave === filtro)?.ayuda}</p>
              )}
              {chatsSinPedido.length > 0 && (
                <div className="p-4 rounded-2xl bg-red-50 border-2 border-red-300">
                  <p className="text-lg font-bold text-red-900">
                    💬 {chatsSinPedido.length === 1 ? 'Un chat de hoy dice eso y NO tiene pedido anotado' : `${chatsSinPedido.length} chats de hoy dicen eso y NO tienen pedido anotado`}:
                  </p>
                  <ul className="mt-2 space-y-2">
                    {chatsSinPedido.map(c => {
                      const numero = telefonoVisible(c.telefono);
                      return (
                        <li key={c.telefono} className="p-3 rounded-xl bg-white border border-red-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                          <div className="min-w-0">
                            <p className="text-lg font-bold">{numero ? `+${numero}` : 'Cliente sin número'}</p>
                            {c.mensaje && (
                              <p className="text-base text-stone-700">
                                Escribió{c.mensaje.ts ? ` a las ${horaLocal(c.mensaje.ts, perfil.zona_horaria)}` : ''}: “{c.mensaje.texto}”
                              </p>
                            )}
                          </div>
                          <div className="flex flex-wrap gap-2 shrink-0">
                            {numero && (
                              <a href={`https://wa.me/${numero}`} target="_blank" rel="noreferrer" className="px-4 py-2 rounded-xl bg-green-600 hover:bg-green-700 text-white font-bold">Abrir chat</a>
                            )}
                            <Link href={`/dashboard/nuevo-pedido?telefono=${encodeURIComponent(c.telefono)}`} className="px-4 py-2 rounded-xl bg-orange-600 hover:bg-orange-700 text-white font-bold">📝 Anotar su pedido</Link>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
              {cuantos === 0 && chatsSinPedido.length === 0 && buscar.trim() && (
                <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-base text-amber-900">
                  <p className="font-semibold">Si ese cliente sí pidió, puede que su pedido no se haya anotado.</p>
                  <p>Revisa los avisos rojos de abajo, búscalo por otro dato (su teléfono, lo que pidió o una palabra de lo que escribió) o anótalo a mano con &quot;➕ Nuevo pedido&quot;. Los pedidos cancelados no salen aquí.</p>
                </div>
              )}
              {encontrados.map(b => (
                <HojaLugar
                  key={`buscar-${b.clave}`} bloque={b} resultado zona={perfil.zona_horaria} hoy={hoy} lugares={lugares} fichas={fichas.disponible ? fichas.porCliente : {}}
                  platicas={platicas} ventasAbiertas={false} avisar={avisar} recargar={recargar}
                  alVincular={setVinculando} alAbrirFicha={setFichaAbierta}
                />
              ))}
            </div>
          )}
        </section>
      )}

      <SinPedido zona={perfil.zona_horaria} hoy={hoy} esAdmin={perfil.rol === 'ADMIN'} conPedido={conPedido} />
      <EnEspera zona={perfil.zona_horaria} esAdmin={perfil.rol === 'ADMIN'} avisar={avisar} />

      {/* Los números del día en una sola línea: lo que importa es la hoja */}
      <p className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-base text-stone-700">
        <span><strong className="text-stone-900">{resumen.total}</strong> {resumen.total === 1 ? 'pedido' : 'pedidos'} hoy</span>
        <span><strong className="text-stone-900">{resumen.entregados}</strong> ya salieron</span>
        {resumen.revisar > 0 && <span className="font-semibold text-red-800">⚠ {resumen.revisar} por revisar</span>}
        {ventas.abiertas ? (
          <button onClick={ventas.cerrar} title="Ocultar las ventas" className="px-3 py-1 rounded-lg border border-stone-300 bg-white text-sm font-semibold hover:bg-stone-50">
            🔓 Vendido {pesos(resumen.vendido)}{resumen.porCobrar ? ` · falta cobrar ${pesos(resumen.porCobrar)}` : ' · todo cobrado'}
          </button>
        ) : (
          <button onClick={() => setPidiendoClave(true)} title="Ver lo vendido (pide contraseña)" className="px-3 py-1 rounded-lg border border-stone-300 bg-white text-sm font-semibold hover:bg-stone-50">
            🔒 Ver lo vendido
          </button>
        )}
      </p>

      {(seAcabo.length > 0 || quedanPocos.length > 0) && (
        <section className="mb-4 flex flex-col gap-2">
          {seAcabo.length > 0 && <p className="p-3 rounded-2xl bg-red-50 border border-red-200 text-base text-red-900"><strong>Se acabó:</strong> {seAcabo.join(', ')}.</p>}
          {quedanPocos.length > 0 && <p className="p-3 rounded-2xl bg-amber-50 border border-amber-200 text-base text-amber-900"><strong>Quedan pocos:</strong> {quedanPocos.join(', ')}.</p>}
        </section>
      )}

      {bloques.length === 0 ? (
        <Vacio icono="🍽️" titulo="Todavía no hay pedidos" texto="Los pedidos aparecen aquí solos, acomodados por lugar y hora de salida." />
      ) : !buscando && (
        <div className="space-y-4">
          {/* Las "hojas" del cuaderno: una por lugar y hora, en el orden en que salen */}
          <nav aria-label="Lugares de entrega" className="flex flex-wrap gap-2">
            {bloques.map(b => {
              const faltan = b.pedidos.filter(p => p.estado !== 'ENTREGADO').length
              const activa = b.clave === hoja?.clave
              const conAviso = b.pedidos.some(p => p.estado !== 'ENTREGADO' && tieneRevisar(p.notas))
              const deUltimaHora = !!b.sede && ultimaHora.lugaresSinVer.has(b.sede.id)
              return (
                <button key={b.clave} type="button" onClick={() => setElegida(b.clave)} aria-pressed={activa}
                  className={`px-4 py-2.5 rounded-xl border-2 text-left leading-tight transition-colors ${deUltimaHora ? 'aro-vivo ' : ''}${
                    activa ? 'bg-orange-600 border-orange-600 text-white'
                      : b.porConfirmar ? 'bg-red-50 border-red-300 text-red-900 hover:bg-red-100'
                        : faltan === 0 ? 'bg-stone-100 border-stone-200 text-stone-400 hover:bg-stone-200'
                          : 'bg-white border-stone-300 text-stone-800 hover:bg-stone-50'}`}>
                  <span className="block text-sm font-semibold">{b.porConfirmar ? 'Sin lugar' : b.hora ? horaBonita(b.hora) : 'Sin hora'}</span>
                  <span className="block text-lg font-bold">
                    {b.porConfirmar ? '⚠ Por acomodar' : lugarCorto(b.sedeNombre)}
                    <span className="font-semibold"> · {faltan === 0 ? '✓' : faltan}</span>
                    {conAviso && !b.porConfirmar && <span aria-label="tiene avisos"> ⚠</span>}
                  </span>
                </button>
              )
            })}
          </nav>

          <LeyendaClave sopas={sopasDelDia(pedidos)} />

          {hoja && (
            <HojaLugar
              key={hoja.clave} bloque={hoja} zona={perfil.zona_horaria} hoy={hoy} lugares={lugares} fichas={fichas.disponible ? fichas.porCliente : {}}
              platicas={platicas} ventasAbiertas={ventas.abiertas} avisar={avisar} recargar={recargar}
              alVincular={setVinculando} alAbrirFicha={setFichaAbierta}
            />
          )}
        </div>
      )}

      {pidiendoClave && <VentanaCandado abrir={ventas.abrir} alCerrar={() => setPidiendoClave(false)} />}

      {vinculando?.cliente_telefono && (
        <VentanaVincular
          lid={vinculando.cliente_telefono}
          nombre={vinculando.cliente_nombre}
          avisar={avisar}
          alCerrar={cambio => { setVinculando(null); if (cambio) { recargar(); setVueltaFichas(n => n + 1); } }}
        />
      )}

      {fichaAbierta && fichas.porCliente[fichaAbierta] && (
        <VentanaFicha
          ficha={fichas.porCliente[fichaAbierta]}
          sedes={sedes}
          avisar={avisar}
          alCerrar={cambio => { setFichaAbierta(null); if (cambio) setVueltaFichas(n => n + 1); }}
        />
      )}

      {aviso}
    </>
  );
}
