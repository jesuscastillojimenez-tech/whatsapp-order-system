"""Candado de las ventas: el total del día y el historial solo se ven con la contraseña del panel.

La contraseña vive en backend/.env (PANEL_CLAVE_VENTAS), no en el panel: así no queda a la vista en el navegador.
"""
import asyncio
import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import Personal, get_admin
from app.core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()


class ClaveIn(BaseModel):
    clave: str


@router.post("/abrir")
async def abrir_ventas(datos: ClaveIn, admin: Personal = Depends(get_admin)):
    esperada = settings.PANEL_CLAVE_VENTAS.strip()
    if not esperada:
        raise HTTPException(status_code=503, detail="Falta poner la contraseña de ventas (PANEL_CLAVE_VENTAS en backend/.env)")
    if not hmac.compare_digest(datos.clave.strip().encode(), esperada.encode()):
        logger.warning("Contraseña de ventas incorrecta (usuario %s)", admin.user_id)
        await asyncio.sleep(1)  # Frena a quien intente adivinar
        raise HTTPException(status_code=403, detail="Contraseña incorrecta")
    return {"abierto": True}
