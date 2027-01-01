'use client';

import { useCallback, useEffect, useState } from 'react';
import { llamarApi } from '../../../../lib/api';
import { Encabezado, Interruptor, Tarjeta, estiloBoton, useAviso } from '../../../../components/ui';
import { Horario, HorarioOperacion } from '../../../../components/HorarioOperacion';

interface EstadoWhatsApp {
  configurado: boolean;
  conectado: boolean;
  estado?: string; // 'open' | 'connecting' | 'close' | 'sin_instancia' | 'desconocido'
  numero?: string;
  nombre?: string;
  bot_activo?: boolean;
  horario_texto?: string;
  horario?: Horario; // Días (1 = lunes … 7 = domingo) y horas en que el sistema lee los chats
}

const REGLAS = [
  'Nunca le escribe a nadie: tú contestas a mano, como siempre.',
  'Lee cada chat (lo que dice el cliente y lo que contestas tú) y anota el pedido solo, en unos 30 segundos.',
  'Si el cliente cambia algo, corrige el pedido mientras cocina no lo haya terminado.',
  'Si falta algo (lugar, sopa o arroz), lo anota igual y lo marca en amarillo “⚠ Revisar”.',
  'No marca los mensajes como leídos y nunca lee grupos, estados ni listas de difusión.',
];

export default function PantallaWhatsApp() {
  const [wa, setWa] = useState<EstadoWhatsApp | null>(null);
  const [sinServidor, setSinServidor] = useState(false);
  const [qr, setQr] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const { avisar, aviso } = useAviso();

  const consultar = useCallback(() => llamarApi<EstadoWhatsApp>('/api/v1/admin/whatsapp/estado'), []);

  const recargar = useCallback(async () => {
    try {
      const d = await consultar();
      setWa(d);
      setSinServidor(false);
      return d;
    } catch {
      setSinServidor(true);
      return null;
    }
  }, [consultar]);

  useEffect(() => {
    let activo = true;
    consultar()
      .then(d => { if (activo) { setWa(d); setSinServidor(false); } })
      .catch(() => { if (activo) setSinServidor(true); });
    return () => { activo = false; };
  }, [consultar]);

  // Mientras se ve el QR, revisamos cada 3 s si ya lo escanearon
  useEffect(() => {
    if (!qr) return;
    const intervalo = setInterval(async () => {
      try {
        const d = await consultar();
        setWa(d);
        if (d.conectado) {
          setQr(null);
          avisar('¡WhatsApp conectado!');
        }
      } catch {
        /* Se reintenta en la siguiente vuelta */
      }
    }, 3000);
    return () => clearInterval(intervalo);
  }, [qr, consultar, avisar]);

  async function conectar() {
    setOcupado(true);
    try {
      const res = await llamarApi<{ conectado: boolean; qr: string | null }>('/api/v1/admin/whatsapp/conectar', { metodo: 'POST' });
      if (res.conectado) {
        setQr(null);
        avisar('El WhatsApp ya está conectado');
      } else if (res.qr) {
        setQr(res.qr.startsWith('data:') ? res.qr : `data:image/png;base64,${res.qr}`);
      } else {
        avisar('No llegó el código QR. Intenta de nuevo.', 'error');
      }
      await recargar();
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo conectar el WhatsApp', 'error');
    } finally {
      setOcupado(false);
    }
  }

  async function desconectar() {
    if (!window.confirm('¿Desconectar el WhatsApp? El bot dejará de anotar pedidos hasta que vuelvas a escanear el código.'
      + '\n\nCiérrale también la sesión en el celular: WhatsApp → Dispositivos vinculados → Cocina en Orden → Cerrar sesión.')) return;
    setOcupado(true);
    try {
      await llamarApi('/api/v1/admin/whatsapp/desconectar', { metodo: 'POST' });
      setQr(null);
      avisar('WhatsApp desconectado');
      await recargar();
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo desconectar', 'error');
    } finally {
      setOcupado(false);
    }
  }

  async function cambiarBot() {
    if (!wa) return;
    const nuevo = !wa.bot_activo;
    try {
      await llamarApi('/api/v1/admin/whatsapp/bot', { metodo: 'PUT', cuerpo: { bot_activo: nuevo } });
      setWa({ ...wa, bot_activo: nuevo });
      avisar(nuevo ? 'Bot encendido: anotará los pedidos de WhatsApp' : 'Bot apagado: los pedidos de WhatsApp ya no se anotan solos');
    } catch (err) {
      avisar(err instanceof Error ? err.message : 'No se pudo cambiar el bot', 'error');
    }
  }

  const estadoTexto = !wa
    ? 'Revisando…'
    : wa.conectado
      ? 'Conectado'
      : wa.estado === 'connecting'
        ? 'Esperando que escanees el código'
        : 'Sin conectar';

  return (
    <>
      <Encabezado titulo="WhatsApp" descripcion="El bot lee los chats de tu número y anota los pedidos solo. No le contesta a nadie." />

      {sinServidor && (
        <p className="mb-6 p-4 rounded-2xl bg-red-50 border border-red-200 text-base text-red-900">
          No hay comunicación con el servidor. Revisa que el backend y Evolution estén encendidos.
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Tarjeta className="lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm font-semibold text-stone-500">Estado</p>
              <p className={`text-2xl font-bold ${wa?.conectado ? 'text-green-700' : 'text-red-700'}`}>{estadoTexto}</p>
              {wa?.numero && <p className="text-base text-stone-600">{wa.numero}{wa.nombre ? ` · ${wa.nombre}` : ''}</p>}
            </div>
            {wa?.conectado ? (
              <button onClick={desconectar} disabled={ocupado} className={estiloBoton.peligro}>Desconectar</button>
            ) : (
              <button onClick={conectar} disabled={ocupado || sinServidor} className={estiloBoton.principal}>
                {ocupado ? 'Generando código…' : qr ? 'Nuevo código' : 'Conectar WhatsApp'}
              </button>
            )}
          </div>

          {qr && !wa?.conectado && (
            <div className="mt-6 pt-6 border-t border-stone-200 flex flex-col sm:flex-row items-center gap-6">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={qr} alt="Código QR para vincular WhatsApp" className="h-60 w-60 rounded-2xl border border-stone-200 bg-white p-2" />
              <ol className="text-base text-stone-700 space-y-3 list-decimal list-inside">
                <li>Abre <strong>WhatsApp Business</strong> en el celular del negocio.</li>
                <li>Entra a <strong>Configuración → Dispositivos vinculados → Vincular un dispositivo</strong>.</li>
                <li>Escanea este código. Si caduca, presiona <strong>Nuevo código</strong>.</li>
                <li className="text-stone-500">Tu celular sigue funcionando normal.</li>
              </ol>
            </div>
          )}
        </Tarjeta>

        <Tarjeta>
          <p className="text-sm font-semibold text-stone-500">Bot</p>
          <div className="mt-1 flex items-center justify-between gap-3">
            <p className={`text-2xl font-bold ${wa?.bot_activo ? 'text-green-700' : 'text-stone-500'}`}>
              {wa?.bot_activo ? 'Encendido' : 'Apagado'}
            </p>
            {wa?.configurado && <Interruptor encendido={!!wa.bot_activo} onCambiar={cambiarBot} etiqueta="Encender o apagar el bot" />}
          </div>
          <p className="mt-4 text-base text-stone-500">
            Encendido: anota solo los pedidos de los chats de hoy. Apagado: no anota nada. En ningún caso contesta.
          </p>
        </Tarjeta>
      </div>

      {wa?.configurado && wa.horario && (
        <HorarioOperacion key={`${wa.horario.dias.join()}-${wa.horario.inicio}-${wa.horario.fin}`} horario={wa.horario} avisar={avisar} alGuardar={recargar} />
      )}

      <Tarjeta className="mt-4">
        <h2 className="text-xl font-bold mb-3">Cómo se cuida tu número</h2>
        <ul className="space-y-2 text-base text-stone-700">
          {REGLAS.map(r => <li key={r} className="flex gap-2"><span aria-hidden="true">✅</span>{r}</li>)}
        </ul>
        <p className="mt-4 p-3 rounded-xl bg-amber-50 border border-amber-200 text-base text-amber-900">
          No mandes el menú en masa ni uses listas de difusión desde este número: eso fue lo que causó el bloqueo.
        </p>
      </Tarjeta>

      {aviso}
    </>
  );
}
