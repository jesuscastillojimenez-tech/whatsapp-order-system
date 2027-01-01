"""Reglas para que el bot se comporte como una persona contestando WhatsApp.

Todo aquí es lógica pura (sin red ni base de datos) para poder probarla.
Los tiempos siempre llevan aleatoriedad: nunca hay intervalos fijos.
"""
import random
import time
from collections import defaultdict, deque
from datetime import datetime, time as hora_del_dia
from typing import Optional
from zoneinfo import ZoneInfo

HORARIO_DEFAULT = {"dias": [1, 2, 3, 4, 5], "inicio": "09:30", "fin": "19:00"}

# Solo chats privados: número normal o el identificador anónimo nuevo de WhatsApp (LID)
SUFIJOS_PRIVADOS = ("@s.whatsapp.net", "@lid")


# --- Horario ---

def _hora(texto: str) -> hora_del_dia:
    h, m = texto.strip().split(":")
    return hora_del_dia(int(h), int(m))


def en_horario(horario: Optional[dict], zona: str, ahora: Optional[datetime] = None) -> bool:
    """True si `ahora` cae en un día y hora de atención (en la zona del restaurante). El fin no se incluye."""
    horario = horario or HORARIO_DEFAULT
    local = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona))
    if local.isoweekday() not in set(horario.get("dias") or HORARIO_DEFAULT["dias"]):
        return False
    inicio = _hora(horario.get("inicio") or HORARIO_DEFAULT["inicio"])
    fin = _hora(horario.get("fin") or HORARIO_DEFAULT["fin"])
    return inicio <= local.time().replace(tzinfo=None) < fin


def inicio_de_hoy(horario: Optional[dict], zona: str, ahora: Optional[datetime] = None) -> datetime:
    """Hora de apertura de HOY (en la zona del restaurante), aunque hoy no sea día de atención."""
    horario = horario or HORARIO_DEFAULT
    local = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona))
    inicio = _hora(horario.get("inicio") or HORARIO_DEFAULT["inicio"])
    return local.replace(hour=inicio.hour, minute=inicio.minute, second=0, microsecond=0)


def whatsapp_mudo(horario: Optional[dict], zona: str, ultimo_mensaje: Optional[float],
                  ahora: Optional[datetime] = None, minutos: int = 90) -> bool:
    """True si en horario de servicio no ha entrado NINGÚN mensaje en `minutos` (y ya pasó ese tiempo desde la apertura).

    Pasa cuando WhatsApp deja de entregar mensajes a la vinculación aunque diga "conectado": hay que volver a vincular.
    """
    local = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona))
    if not en_horario(horario, zona, local):
        return False
    if (local - inicio_de_hoy(horario, zona, local)).total_seconds() < minutos * 60:
        return False  # Recién abrieron: todavía es normal que no haya mensajes
    return ultimo_mensaje is None or local.timestamp() - ultimo_mensaje > minutos * 60


def horario_valido(dias: list, inicio: str, fin: str) -> Optional[dict]:
    """El horario listo para guardar ({"dias": [1..7], "inicio": "HH:MM", "fin": "HH:MM"}) o None si no sirve: sin días,
    una hora mal escrita o el cierre antes de la apertura. Los días van de 1 (lunes) a 7 (domingo). Función pura."""
    try:
        dias_ok = sorted({int(d) for d in dias or []})
        abre, cierra = _hora(inicio), _hora(fin)
    except (ValueError, TypeError, AttributeError):
        return None
    if not dias_ok or any(d < 1 or d > 7 for d in dias_ok) or abre >= cierra:
        return None
    return {"dias": dias_ok, "inicio": abre.strftime("%H:%M"), "fin": cierra.strftime("%H:%M")}


def describir_horario(horario: Optional[dict]) -> str:
    horario = horario or HORARIO_DEFAULT
    nombres = {1: "L", 2: "M", 3: "Mi", 4: "J", 5: "V", 6: "S", 7: "D"}
    dias = sorted(horario.get("dias") or [])
    if dias == [1, 2, 3, 4, 5]:
        texto_dias = "L-V"
    elif dias == [1, 2, 3, 4, 5, 6]:
        texto_dias = "L-S"
    elif dias == list(range(1, 8)):
        texto_dias = "Todos los días"
    else:
        texto_dias = ", ".join(nombres[d] for d in dias)
    return f"{texto_dias} {horario.get('inicio')}–{horario.get('fin')}"


# --- Tiempos humanos (segundos) ---

def pausa_lectura() -> float:
    """Lo que tarda una persona en tomar el celular y abrir el chat."""
    return random.uniform(2.0, 8.0)


def duracion_escritura(texto: str) -> float:
    """Tiempo de "escribiendo…": unos 4-6 caracteres por segundo, con tope para no desesperar al cliente."""
    segundos = len(texto) / random.uniform(4.0, 6.0) + random.uniform(0.5, 1.5)
    return min(14.0, max(2.0, segundos))


def pausa_entre_burbujas() -> float:
    return random.uniform(0.8, 2.5)


def hueco_entre_respuestas() -> float:
    """Descanso entre un cliente y el siguiente (nunca dos respuestas pegadas)."""
    return random.uniform(4.0, 12.0)


# --- Forma de los mensajes ---

def partir_en_burbujas(texto: str, largo_minimo: int = 280) -> list[str]:
    """Una persona manda los textos largos en 2-3 mensajes. Corta solo en párrafos (nunca a media frase)."""
    texto = (texto or "").strip()
    parrafos = [p.strip() for p in texto.split("\n\n") if p.strip()]
    if len(texto) <= largo_minimo or len(parrafos) < 2:
        return [texto] if texto else []
    if len(parrafos) <= 3:
        return parrafos
    # Primer párrafo, el cuerpo junto (p. ej. el resumen del pedido) y la pregunta final
    return [parrafos[0], "\n\n".join(parrafos[1:-1]), parrafos[-1]]


# --- Identificar chats ---

def es_chat_privado(remote_jid: Optional[str]) -> bool:
    """Descarta grupos (@g.us), estados (status@broadcast), canales (@newsletter) y difusiones (@broadcast)."""
    return bool(remote_jid) and remote_jid.endswith(SUFIJOS_PRIVADOS) and not remote_jid.startswith("status@")


def telefono_de_key(key: dict) -> Optional[str]:
    """Teléfono real del cliente. Con LID el número viene aparte (remoteJidAlt / senderPn)."""
    jid = key.get("remoteJid") or ""
    if jid.endswith("@lid"):
        jid = key.get("remoteJidAlt") or key.get("senderPn") or ""
        if not jid or jid.endswith("@lid"):
            return None
    numero = jid.split("@")[0].split(":")[0]
    return numero if numero.isdigit() else None


# --- Límites de volumen ---

class Fusible:
    """Red de seguridad: si el bot se desboca (bucle, ataque, error), deja de contestar."""

    def __init__(self, max_hora: int, max_dia: int, max_cliente_hora: int):
        self.max_hora = max_hora
        self.max_dia = max_dia
        self.max_cliente_hora = max_cliente_hora
        self._envios: dict[str, deque] = defaultdict(deque)            # instancia -> tiempos
        self._por_cliente: dict[tuple, deque] = defaultdict(deque)     # (instancia, cliente) -> tiempos

    @staticmethod
    def _limpiar(cola: deque, ventana: float, ahora: float) -> None:
        while cola and ahora - cola[0] >= ventana:
            cola.popleft()

    def permitir(self, instancia: str, cliente: str, ahora: Optional[float] = None) -> bool:
        ahora = time.monotonic() if ahora is None else ahora
        envios = self._envios[instancia]
        self._limpiar(envios, 86400, ahora)
        ultima_hora = sum(1 for t in envios if ahora - t < 3600)
        del_cliente = self._por_cliente[(instancia, cliente)]
        self._limpiar(del_cliente, 3600, ahora)
        return len(envios) < self.max_dia and ultima_hora < self.max_hora and len(del_cliente) < self.max_cliente_hora

    def registrar(self, instancia: str, cliente: str, ahora: Optional[float] = None) -> None:
        ahora = time.monotonic() if ahora is None else ahora
        self._envios[instancia].append(ahora)
        self._por_cliente[(instancia, cliente)].append(ahora)
