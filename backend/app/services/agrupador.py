"""Junta los mensajes que un cliente manda seguidos ("hola" / "quiero 2 corridas" / "para las 2")
y los entrega como uno solo a la cola de salida.

Vive en memoria: el backend debe correr con UN solo proceso (uvicorn sin --workers).
"""
import asyncio
import logging
from collections import defaultdict
from typing import Awaitable, Callable, Hashable, Optional

logger = logging.getLogger(__name__)


class AgrupadorMensajes:
    def __init__(self, espera_segundos: float, procesar: Callable[[Hashable, list], Awaitable[None]]):
        self._espera = espera_segundos
        self._procesar = procesar
        self._pendientes: dict[Hashable, list] = defaultdict(list)
        self._temporizadores: dict[Hashable, asyncio.Task] = {}
        self._candados: dict[Hashable, asyncio.Lock] = defaultdict(asyncio.Lock)

    def pendiente(self, clave: Hashable) -> bool:
        """True si ese chat ya está esperando su turno."""
        return bool(self._pendientes.get(clave))

    def agregar(self, clave: Hashable, evento, espera: Optional[float] = None) -> None:
        """`espera`: segundos que se espera después de ESTE mensaje (si no se da, la espera normal). Manda la del
        último mensaje: uno que ya trae el pedido completo se lee pronto; un saludo espera a lo que sigue."""
        self._pendientes[clave].append(evento)
        temporizador = self._temporizadores.get(clave)
        if temporizador and not temporizador.done():
            temporizador.cancel()  # Llegó otro mensaje: reiniciamos la espera
        self._temporizadores[clave] = asyncio.create_task(
            self._esperar_y_procesar(clave, self._espera if espera is None else espera))

    async def _esperar_y_procesar(self, clave: Hashable, espera: float) -> None:
        try:
            await asyncio.sleep(espera)
        except asyncio.CancelledError:
            return
        # A partir de aquí ya no se puede cancelar: sacamos la tarea antes de cualquier await
        self._temporizadores.pop(clave, None)
        eventos = self._pendientes.pop(clave, [])
        if not eventos:
            return
        async with self._candados[clave]:
            try:
                await self._procesar(clave, eventos)
            except Exception:
                logger.exception("Error procesando mensajes de %s", clave)
