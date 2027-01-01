import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import orders
from app.api.v1.impresora import router as impresora_router
from app.api.v1.menu import router as menu_router
from app.api.v1.ventas import router as ventas_router
from app.api.v1.webhooks import releer_al_encender, router as webhooks_router
from app.api.v1.whatsapp import router as whatsapp_router
from app.core.config import settings
from app.services.cola_salida import cola

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    cola.iniciar()  # El "empleado" que contesta WhatsApp de uno en uno
    if settings.hay_claude:
        logging.getLogger(__name__).info("IA: Claude (rápido %s, cuidadoso %s)%s", settings.lista_modelos_rapidos,
                                         settings.lista_modelos, " con Gemini de respaldo" if settings.USAR_GEMINI else "")
    else:
        logging.getLogger(__name__).info("IA: Gemini (rápido %s, cuidadoso %s); para usar Claude falta ANTHROPIC_API_KEY "
                                         "en backend/.env", settings.lista_modelos_rapidos, settings.lista_modelos)
    # Al encender: en cuanto el WhatsApp esté conectado, se relee todo lo de hoy (lo que llegó con la laptop apagada)
    relectura = asyncio.create_task(releer_al_encender())
    yield
    relectura.cancel()
    # Al apagar se descarta lo pendiente: mejor no contestar que contestar a destiempo
    await cola.detener()


app = FastAPI(title="CocinaEnOrden API", version="2.0.0", lifespan=ciclo_de_vida)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.lista_cors,
    allow_origin_regex=settings.patron_cors,
    allow_credentials=False,  # El panel manda el JWT en el header, no en cookies
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(orders.router, prefix="/api/v1/admin", tags=["POS Manual"])
app.include_router(whatsapp_router, prefix="/api/v1/admin/whatsapp", tags=["WhatsApp Admin"])
app.include_router(menu_router, prefix="/api/v1/admin/menu", tags=["Menú por foto"])
app.include_router(ventas_router, prefix="/api/v1/admin/ventas", tags=["Ventas"])
app.include_router(impresora_router, prefix="/api/v1/admin/impresora", tags=["Impresora de tickets"])
app.include_router(webhooks_router, prefix="/api/v1/webhooks", tags=["Webhooks"])


@app.get("/")
def salud():
    return {"estado": "activo", "servicio": "CocinaEnOrden API"}
