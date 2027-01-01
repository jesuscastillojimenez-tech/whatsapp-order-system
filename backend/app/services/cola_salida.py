"""Cola de salida: un solo "empleado" contesta a los clientes de uno en uno y con ritmo humano.

Secuencia por cliente: ¿se puede contestar? → "lee" (pausa y palomitas azules) → la IA piensa →
"escribiendo…" → manda (en 1-3 burbujas) → descansa antes del siguiente cliente.
Vive en memoria: el backend debe correr con UN solo proceso.
"""
import asyncio
import logging
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Optional

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.services import bot, conversaciones, humano, pedidos
from app.services import whatsapp_evolution as evolution

logger = logging.getLogger(__name__)


@dataclass
class Trabajo:
    instancia: str
    telefono: str
    remote_jid: str
    mensajes: list = field(default_factory=list)
    aviso: Optional[str] = None       # Retomar la plática sin mensaje nuevo (la IA sigue el aviso)
    texto_fijo: Optional[str] = None  # Mandar este texto tal cual, sin IA


def _zona(restaurante_id: str) -> str:
    return pedidos.datos_restaurante(restaurante_id).get("zona_horaria") or "America/Mexico_City"


class ColaSalida:
    def __init__(self, fusible: humano.Fusible):
        self._fusible = fusible
        self._pendientes: "OrderedDict[tuple, Trabajo]" = OrderedDict()
        self._hay_trabajo = asyncio.Event()
        self._tarea: Optional[asyncio.Task] = None
        self._ids_bot: deque = deque(maxlen=2000)  # Ids de lo que mandó el bot (para no confundirlo con la dueña)
        self._enviando: set[str] = set()           # Chats donde el bot está mandando un mensaje justo ahora

    # --- Ciclo de vida ---

    def iniciar(self) -> None:
        if self._tarea is None or self._tarea.done():
            self._hay_trabajo = asyncio.Event()  # Nuevo por si cambió el event loop (pruebas, reinicios)
            if self._pendientes:
                self._hay_trabajo.set()
            self._tarea = asyncio.create_task(self._trabajar())

    async def detener(self) -> None:
        """Al apagar se descarta lo pendiente: mejor no contestar que contestar a destiempo."""
        if self._tarea:
            self._tarea.cancel()
            try:
                await self._tarea
            except asyncio.CancelledError:
                pass
            self._tarea = None
        if self._pendientes:
            logger.info("Se descartan %d respuestas pendientes al apagar", len(self._pendientes))
            self._pendientes.clear()

    # --- API ---

    def encolar(self, trabajo: Trabajo) -> None:
        """Si el cliente ya estaba formado, sus mensajes nuevos se juntan con los anteriores (una sola respuesta)."""
        clave = (trabajo.instancia, trabajo.telefono)
        if clave in self._pendientes:
            existente = self._pendientes[clave]
            existente.mensajes.extend(trabajo.mensajes)
            existente.remote_jid = trabajo.remote_jid
            existente.aviso = trabajo.aviso or existente.aviso
            existente.texto_fijo = trabajo.texto_fijo or existente.texto_fijo
        else:
            self._pendientes[clave] = trabajo
        self._hay_trabajo.set()

    def es_del_bot(self, mensaje_id: Optional[str], remote_jid: Optional[str], telefono: Optional[str] = None) -> bool:
        if mensaje_id is not None and mensaje_id in self._ids_bot:
            return True
        return remote_jid in self._enviando or (telefono is not None and telefono in self._enviando)

    async def mandar_aviso(self, cuenta: evolution.CuentaWhatsApp, telefono: str, remote_jid: str, texto: str,
                           etiqueta: str = "Aviso desde Empaque") -> bool:
        """Manda un texto fijo (el "baja por tu pedido" que pide la dueña desde Empaque, o el "con gusto" de la hora
        pico, ver `acuse`), sin IA ni cola. Queda como mensaje del bot: cuando WhatsApp lo regresa como "lo escribió
        la dueña", no se vuelve a leer el chat. `etiqueta`: cómo queda marcado en la plática, para saber que no lo
        escribió ella. Antes sale "escribiendo…" un momento, como lo haría una persona (27/11)."""
        import random

        self._enviando.update((remote_jid, telefono))
        try:
            await run_in_threadpool(evolution.mostrar_escribiendo, cuenta, remote_jid, random.randint(1000, 1600))
            mensaje_id = await run_in_threadpool(evolution.enviar_texto, cuenta, remote_jid, texto)
        finally:
            self._enviando.difference_update((remote_jid, telefono))
        if mensaje_id is None:
            return False
        if mensaje_id:
            self._ids_bot.append(mensaje_id)
            # Así, al releer el día desde Evolution, este mensaje ya cuenta como visto
            await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, mensaje_id, cuenta.restaurante_id)
        await run_in_threadpool(conversaciones.anotar, cuenta.restaurante_id, telefono, "duena",
                                f"({etiqueta}) {texto}", mensaje_id or None)
        return True

    @property
    def pendientes(self) -> int:
        return len(self._pendientes)

    # --- Trabajo ---

    async def _trabajar(self) -> None:
        while True:
            await self._hay_trabajo.wait()
            if not self._pendientes:
                self._hay_trabajo.clear()
                continue
            _, trabajo = self._pendientes.popitem(last=False)
            contesto = False
            try:
                contesto = await self._atender(trabajo)
            except Exception:
                logger.exception("Error atendiendo a %s", trabajo.telefono)
            if contesto:
                await asyncio.sleep(humano.hueco_entre_respuestas())

    async def _sigue_permitido(self, cuenta: evolution.CuentaWhatsApp, zona: str, telefono: str) -> bool:
        if not humano.en_horario(cuenta.horario, zona):
            logger.info("Fuera de horario: no se contesta a %s", telefono)
            return False
        if await run_in_threadpool(conversaciones.esta_pausado, cuenta.restaurante_id, telefono):
            logger.info("La dueña está atendiendo a %s: el bot no contesta", telefono)
            return False
        return True

    async def _atender(self, t: Trabajo) -> bool:
        # Se vuelve a leer la cuenta: el interruptor o el horario pudieron cambiar mientras esperaba
        cuenta = await run_in_threadpool(evolution.cuenta_por_instancia, t.instancia)
        if not cuenta or not cuenta.bot_activo:
            return False
        zona = await run_in_threadpool(_zona, cuenta.restaurante_id)
        if not await self._sigue_permitido(cuenta, zona, t.telefono):
            return False
        if not self._fusible.permitir(t.instancia, t.telefono):
            logger.warning("Fusible activado (%s / %s): el bot deja de contestar por ahora", t.instancia, t.telefono)
            return False

        # "Lee" el chat (si hay mensajes nuevos)
        if t.mensajes:
            await asyncio.sleep(humano.pausa_lectura())
            await run_in_threadpool(evolution.marcar_leido, cuenta, t.remote_jid, [m.wa_message_id for m in t.mensajes])

        # "Piensa" (o manda el texto fijo que pidió la dueña)
        if t.texto_fijo:
            respuesta = bot.Respuesta(t.texto_fijo)
        elif t.aviso:
            respuesta = await run_in_threadpool(bot.atender, cuenta, t.telefono, t.mensajes, t.aviso)
        else:
            respuesta = await run_in_threadpool(bot.atender, cuenta, t.telefono, t.mensajes)
        texto = respuesta.texto if isinstance(respuesta, bot.Respuesta) else respuesta

        # "Escribe" y manda
        enviados = 0
        for i, burbuja in enumerate(humano.partir_en_burbujas(texto)):
            if i:
                await asyncio.sleep(humano.pausa_entre_burbujas())
            escribiendo_ms = int(humano.duracion_escritura(burbuja) * 1000)
            await run_in_threadpool(evolution.mostrar_escribiendo, cuenta, t.remote_jid, escribiendo_ms)
            # Mientras "escribía" pudo cerrar el horario o contestar la dueña
            if not await self._sigue_permitido(cuenta, zona, t.telefono):
                break
            self._enviando.update((t.remote_jid, t.telefono))
            try:
                mensaje_id = await run_in_threadpool(evolution.enviar_texto, cuenta, t.remote_jid, burbuja)
            finally:
                self._enviando.difference_update((t.remote_jid, t.telefono))
            if mensaje_id is None:
                break
            if mensaje_id:
                self._ids_bot.append(mensaje_id)
            enviados += 1

        if enviados:
            self._fusible.registrar(t.instancia, t.telefono)
            if t.texto_fijo:
                await run_in_threadpool(conversaciones.anotar, cuenta.restaurante_id, t.telefono, "asistente", t.texto_fijo)
            if isinstance(respuesta, bot.Respuesta) and respuesta.pausar_minutos:
                # Se pausa DESPUÉS de enviar el aviso; si no, la propia pausa lo bloquearía
                await run_in_threadpool(conversaciones.pausar, cuenta.restaurante_id, t.telefono, respuesta.pausar_minutos)
        return enviados > 0


cola = ColaSalida(humano.Fusible(
    max_hora=settings.BOT_MAX_POR_HORA,
    max_dia=settings.BOT_MAX_POR_DIA,
    max_cliente_hora=settings.BOT_MAX_POR_CLIENTE_HORA,
))
