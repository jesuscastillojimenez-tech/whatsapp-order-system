"""Clientes que pidieron entrega en un lugar que no está en la lista: la dueña decide desde el panel.

- "Sí llegamos": el lugar entra a la lista, el bot retoma la plática y le manda al cliente su pedido para confirmar.
- "No llegamos": se le avisa al cliente con amabilidad y el bot vuelve a atenderlo (por si elige otro lugar).
"""
from dataclasses import dataclass
from typing import Optional

from app.services import conversaciones
from app.services.bot import AVISO_LUGAR_NUEVO
from app.services.database import supabase
from app.services.perfil_cliente import clave
from app.services.whatsapp_evolution import cuenta_por_restaurante


class SinLugarPendiente(Exception):
    pass


class WhatsAppSinConectar(Exception):
    pass


@dataclass
class Decision:
    instancia: str
    telefono: str
    lugar: str
    aviso: Optional[str] = None       # Para "sí llegamos": la IA retoma el pedido
    texto_fijo: Optional[str] = None  # Para "no llegamos": se manda tal cual


def lugar_pendiente(historial: list[dict]) -> Optional[str]:
    """El lugar del último "Déjame confirmar si llegamos a X y ahorita te aviso"."""
    ultimo = next((h.get("texto") or "" for h in reversed(historial) if h.get("rol") == "asistente"), "")
    if not ultimo.startswith(AVISO_LUGAR_NUEVO):
        return None
    resto = ultimo[len(AVISO_LUGAR_NUEVO):]
    fin = resto.rfind(" y ahorita")
    lugar = (resto[:fin] if fin >= 0 else resto).strip()
    return lugar or None


def asegurar_lugar(restaurante_id: str, nombre: str) -> dict:
    """Deja el lugar activo en la lista: lo reactiva si existía apagado o lo crea."""
    todos = supabase.table("sedes_entrega").select("id, nombre, activa").eq("restaurante_id", restaurante_id).execute().data or []
    existente = next((s for s in todos if clave(s["nombre"]) == clave(nombre)), None)
    if existente:
        if not existente.get("activa"):
            supabase.table("sedes_entrega").update({"activa": True}).eq("id", existente["id"]).execute()
        return {"id": existente["id"], "nombre": existente["nombre"]}
    nueva = supabase.table("sedes_entrega").insert({"restaurante_id": restaurante_id, "nombre": nombre, "activa": True}).execute()
    return {"id": nueva.data[0]["id"], "nombre": nombre}


def _preparar(restaurante_id: str, telefono: str) -> tuple[str, str]:
    cuenta = cuenta_por_restaurante(restaurante_id)
    if not cuenta:
        raise WhatsAppSinConectar("Primero conecta el WhatsApp")
    conv = conversaciones.cargar(restaurante_id, telefono)
    lugar = lugar_pendiente(conv.historial)
    if not lugar:
        raise SinLugarPendiente("Este cliente no está esperando confirmación de un lugar")
    return cuenta.instancia, lugar


def si_llegamos(restaurante_id: str, telefono: str) -> Decision:
    instancia, lugar = _preparar(restaurante_id, telefono)
    sede = asegurar_lugar(restaurante_id, lugar)
    conversaciones.reanudar(restaurante_id, telefono)
    aviso = (
        f"La dueña confirmó que SÍ entregan en \"{sede['nombre']}\" (ya está en la lista de sedes). "
        "Usa PROPONER_PEDIDO con el pedido que el cliente pidió hoy en esta conversación, con ese lugar y lo que haya "
        "acordado con la dueña (el sistema lo anota de inmediato). Empieza el mensaje con \"¡Sí llegamos!\". "
        "Si falta algún dato, pregúntalo."
    )
    return Decision(instancia, telefono, sede["nombre"], aviso=aviso)


def no_llegamos(restaurante_id: str, telefono: str) -> Decision:
    instancia, lugar = _preparar(restaurante_id, telefono)
    conversaciones.reanudar(restaurante_id, telefono)
    texto = f"Una disculpa 🙏 por ahora no llegamos a {lugar}. Si te queda bien otro lugar, dime y con gusto te lo llevamos."
    return Decision(instancia, telefono, lugar, texto_fijo=texto)
