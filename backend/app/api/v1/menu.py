"""Panel: cargar el menú del día desde una foto."""
import base64
import binascii
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core.auth import Personal, get_admin
from app.services import menu_foto

router = APIRouter()

MIMES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
MAX_BYTES = 8 * 1024 * 1024


class FotoIn(BaseModel):
    imagen_base64: str = Field(description="La imagen en base64 (con o sin el prefijo data:...)")
    mime: str = "image/jpeg"


class AplicarIn(BaseModel):
    fecha: date
    platillos: list[menu_foto.PlatilloLeido]
    comida_corrida: Optional[menu_foto.ComidaCorridaLeida] = None


@router.post("/leer-foto")
async def leer_foto(datos: FotoIn, admin: Personal = Depends(get_admin)):
    """Lee la foto con IA y devuelve la lista para revisar. No guarda nada."""
    mime = datos.mime.lower().strip()
    if mime not in MIMES:
        raise HTTPException(status_code=400, detail="Sube una foto (JPG, PNG o WEBP)")
    try:
        imagen = base64.b64decode(re.sub(r"^data:[^,]*,", "", datos.imagen_base64), validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="La imagen llegó dañada; vuelve a subirla")
    if not imagen or len(imagen) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="La foto pesa demasiado (máximo 8 MB)")
    try:
        return await run_in_threadpool(menu_foto.leer_foto, imagen, mime)
    except menu_foto.FotoIlegible as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/aplicar")
async def aplicar_menu(datos: AplicarIn, admin: Personal = Depends(get_admin)):
    """Guarda la lista revisada: crea/actualiza platillos y los pone en el menú de la fecha."""
    menu = menu_foto.normalizar(menu_foto.MenuLeido(platillos=datos.platillos, comida_corrida=datos.comida_corrida, dudas=None))
    platillos, corrida = menu.platillos, menu.comida_corrida
    if not platillos and not corrida:
        raise HTTPException(status_code=400, detail="No hay platillos para guardar")
    return await run_in_threadpool(menu_foto.aplicar, admin.restaurante_id, datos.fecha.isoformat(), platillos, corrida)


@router.post("/borrar-todo")
async def borrar_todo(admin: Personal = Depends(get_admin)):
    """Borra todos los platillos del negocio para cargar el menú de nuevo. Los que tienen pedidos quedan como "se acabó"."""
    return await run_in_threadpool(menu_foto.borrar_todo, admin.restaurante_id)
