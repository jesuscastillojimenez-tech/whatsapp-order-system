"""¿WhatsApp le está entregando mensajes al sistema? Aviso rápido para el panel.

El 25/11 a las 15:45 la conexión con WhatsApp se cortó, se reconectó sola dos veces y quedó "conectada" pero MUDA: no
entró ningún mensaje hasta que la dueña volvió a vincular (27 minutos después, porque un cliente reclamó). Ya había
pasado el 16-17/11. El aviso viejo (`humano.whatsapp_mudo`) tardaba 90 minutos. Este módulo avisa en minutos:

- Cada corte y cada reconexión que manda Evolution (`connection.update`) se apunta aquí (`anotar_conexion`), y cada
  mensaje que llega (`llego_mensaje`).
- `revisar` (función pura) decide qué decirle a la dueña:
  · ALERTA si la conexión lleva caída más de un momento en horario de servicio;
  · AVISO en cuanto la conexión se reconecta SOLA (sin que nadie la haya pedido), y ALERTA si después de eso pasan
    unos minutos sin que llegue ningún mensaje (así empezó el 25/11);
  · ALERTA si en la hora fuerte pasan varios minutos sin ningún mensaje, aunque no se haya visto ningún corte.
  Los minutos dependen de la hora: en la hora fuerte llegan mensajes sin parar; temprano es normal que no llegue nada.

Medido del 13 al 25/11 (días hábiles): de 11:30 a 14:30 el hueco entre mensajes es de 12 s a la mitad, el 99% es menor
a 6 min y solo 2 veces pasó de 12 min; de 9:00 a 11:30 hay huecos normales de 30 a 70 min.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from app.services import humano

# (desde, hasta, minutos sin mensajes tras una reconexión sola → alerta, minutos de silencio a secas → alerta)
FRANJAS = (
    ("10:30", "11:30", 15, 30),
    ("11:30", "15:30", 3, 10),
    ("15:30", "16:00", 6, 15),
)
# Un corte de menos de esto no se avisa: la conexión suele regresar sola en un par de segundos
SEGUNDOS_DE_GRACIA_CAIDA = 45
# Después de tocar Conectar o Desconectar en el panel, lo que pase en este rato es la dueña vinculando, no una falla
MINUTOS_DE_VINCULACION = 10

_candado = threading.Lock()
# instancia -> {"estado", "cayo", "reconexion", "ultimo_mensaje"} (epoch; se pierde al reiniciar el backend)
_registro: dict[str, dict] = {}


def _de(instancia: str) -> dict:
    return _registro.setdefault(instancia, {"estado": None, "cayo": None, "reconexion": None, "ultimo_mensaje": None, "pedida": None})


def anotar_conexion(instancia: str, estado: Optional[str], ahora: Optional[float] = None) -> None:
    """Evolution avisó que la conexión cambió ("open", "connecting", "close")."""
    ahora = ahora or time.time()
    with _candado:
        r = _de(instancia)
        if estado == "open":
            pedida = r["pedida"] is not None and ahora - r["pedida"] < MINUTOS_DE_VINCULACION * 60
            if r["cayo"] is not None and not pedida and r["reconexion"] is None:
                # Se había caído y regresó sola: desde aquí hay que ver que lleguen mensajes. Si se vuelve a caer y a
                # reconectar sin que llegue nada, la cuenta sigue desde la PRIMERA vez (el 25/11 fueron dos seguidas)
                r["reconexion"] = ahora
            r["cayo"] = None
        elif estado in ("close", "connecting") and r["cayo"] is None:
            r["cayo"] = ahora
        r["estado"] = estado


def llego_mensaje(instancia: str, ahora: Optional[float] = None) -> None:
    """Llegó un mensaje en vivo (de un cliente o escrito por la dueña en su celular): la conexión sí entrega."""
    with _candado:
        r = _de(instancia)
        r["ultimo_mensaje"] = ahora or time.time()
        r["reconexion"] = None  # Ya llegó algo después de la reconexión: está sana


def conexion_pedida(instancia: str) -> None:
    """La dueña tocó Conectar o Desconectar en el panel: los cortes y la conexión de los próximos minutos no son una
    falla, es ella vinculando (escanear el QR tarda)."""
    with _candado:
        r = _de(instancia)
        r["cayo"], r["reconexion"], r["pedida"] = None, None, time.time()


def registro_de(instancia: str) -> dict:
    with _candado:
        return dict(_de(instancia))


def _franja(local: datetime) -> Optional[tuple]:
    hhmm = local.strftime("%H:%M")
    return next((f for f in FRANJAS if f[0] <= hhmm < f[1]), None)


def _a_las(epoch: float, zona: str) -> str:
    return datetime.fromtimestamp(epoch, ZoneInfo(zona)).strftime("%H:%M")


def revisar(horario: Optional[dict], zona: str, estado: Optional[str], registro: dict, ultimo_guardado: Optional[float] = None,
            ahora: Optional[datetime] = None) -> dict:
    """Qué decirle a la dueña: {"nivel": "bien" | "aviso" | "alerta", "titulo", "detalle", "que_hacer"}.

    `estado`: el de la conexión ahora mismo. `registro`: lo apuntado de esa instancia. `ultimo_guardado`: el mensaje más
    reciente que Evolution tiene guardado (sirve cuando el backend acaba de reiniciar y no ha visto llegar ninguno).
    Función pura."""
    local = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona))
    bien = {"nivel": "bien", "titulo": "", "detalle": "", "que_hacer": ""}
    if not humano.en_horario(horario, zona, local):
        return bien
    t = local.timestamp()
    ultimo = max((x for x in (registro.get("ultimo_mensaje"), ultimo_guardado) if x), default=None)
    relink = "Desconecta y vuelve a conectar: WhatsApp → Desconectar → Conectar → escanear el QR."
    probar = ("Manda un mensaje de prueba al WhatsApp del negocio desde otro celular. Si no aparece aquí en un minuto, "
              "desconecta y vuelve a conectar (WhatsApp → Desconectar → Conectar → QR).")

    if estado and estado != "open":
        cayo = registro.get("cayo")
        if cayo is None or t - cayo >= SEGUNDOS_DE_GRACIA_CAIDA:
            desde = f" desde las {_a_las(cayo, zona)}" if cayo else ""
            return {"nivel": "alerta", "titulo": "WhatsApp está DESCONECTADO",
                    "detalle": f"El sistema no está recibiendo pedidos{desde}.", "que_hacer": "Conéctalo: WhatsApp → Conectar → escanear el QR."}
        return bien

    franja = _franja(local)
    reconexion = registro.get("reconexion")
    if reconexion and (ultimo is None or ultimo < reconexion):
        # Se reconectó sola y desde entonces no ha llegado nada
        minutos = int((t - reconexion) // 60)
        limite = franja[2] if franja else None
        if limite is not None and t - reconexion >= limite * 60:
            return {"nivel": "alerta", "titulo": "WhatsApp NO está recibiendo mensajes",
                    "detalle": f"Se reconectó solo a las {_a_las(reconexion, zona)} y en {minutos} min no ha llegado ningún mensaje.",
                    "que_hacer": relink}
        espera = f"Si en {limite} min no llega ningún mensaje, sale la alerta roja." if limite is not None else ""
        return {"nivel": "aviso", "titulo": f"WhatsApp se reconectó solo a las {_a_las(reconexion, zona)}",
                "detalle": f"Todavía no llega ningún mensaje desde entonces. {espera}".strip(), "que_hacer": probar}

    if franja and ultimo is not None:
        # Solo cuenta el silencio DENTRO de la franja: a las 11:30 no se reclama lo que no llegó a las 11:00
        inicio = local.replace(hour=int(franja[0][:2]), minute=int(franja[0][3:]), second=0, microsecond=0).timestamp()
        callado = t - max(ultimo, inicio)
        if callado >= franja[3] * 60:
            return {"nivel": "alerta", "titulo": "WhatsApp lleva rato sin recibir mensajes",
                    "detalle": f"El último mensaje llegó a las {_a_las(ultimo, zona)} (hace {int((t - ultimo) // 60)} min). A esta hora es raro.",
                    "que_hacer": probar}
    if ultimo is not None and humano.whatsapp_mudo(horario, zona, ultimo, local):
        return {"nivel": "alerta", "titulo": "WhatsApp NO está recibiendo mensajes",
                "detalle": "Lleva más de hora y media sin llegar ningún mensaje.", "que_hacer": relink}
    return bien
