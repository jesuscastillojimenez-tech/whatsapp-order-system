"""Imprimir comandas en la impresora de tickets de la laptop (la ven Comandas, ADMIN y COCINERO).

El panel puede estar abierto en cualquier aparato del local: quien imprime es la laptop, que tiene la impresora.
"""
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.auth import Personal, get_personal
from app.core.config import settings
from app.services.impresora import ImpresoraError, mandar_a_la_impresora, tickets_de_comandas

logger = logging.getLogger(__name__)
router = APIRouter()


class VarianteIn(BaseModel):
    cantidad: int = 0
    con: str = ""
    prep: str | None = None


class LineaIn(BaseModel):
    cantidad: int = 0
    texto: str = ""
    carta: bool = False
    variantes: list[VarianteIn] = Field(default_factory=list)


class ComandaIn(BaseModel):
    titulo: str = ""
    subtitulo: str | None = None
    estacion: str | None = None
    lineas: list[LineaIn] = Field(default_factory=list)


class ImprimirIn(BaseModel):
    comandas: list[ComandaIn]
    negocio: str = ""
    ancho: int = 58


@router.post("/comandas")
async def imprimir_comandas(datos: ImprimirIn, personal: Personal = Depends(get_personal)):
    comandas = [c.model_dump() for c in datos.comandas if c.lineas]
    if not comandas:
        raise HTTPException(status_code=400, detail="No hay nada que imprimir")
    bytes_ = tickets_de_comandas(comandas, datos.negocio, datos.ancho, settings.IMPRESORA_AVANCE_FINAL)
    try:
        await asyncio.to_thread(mandar_a_la_impresora, settings.IMPRESORA_COMANDAS, bytes_)
    except ImpresoraError as e:
        raise HTTPException(status_code=503, detail=str(e))
    total = sum(l.cantidad for c in datos.comandas for l in c.lineas)
    logger.info("Comanda impresa en %s: %s (%s porciones)", settings.IMPRESORA_COMANDAS,
                ", ".join(c.estacion or "Cocina" for c in datos.comandas if c.lineas), total)
    return {"impreso": True}
