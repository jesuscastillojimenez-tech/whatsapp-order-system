from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class ModificadorSchema(BaseModel):
    nombre: str = Field(..., description="Nombre exacto del extra. Ej: 'Extra queso'")


class ItemPedidoSchema(BaseModel):
    platillo_id: str = Field(..., description="UUID del platillo")
    cantidad: int = Field(..., ge=1, le=50)
    modificadores: List[ModificadorSchema] = Field(default_factory=list)
    notas: Optional[str] = Field(default=None, description="Aclaración para la cocina")


class SeleccionTiempoSchema(BaseModel):
    tiempo_id: str
    platillo_id: str


class PaquetePedidoSchema(BaseModel):
    paquete_id: str = Field(..., description="UUID de la comida corrida")
    cantidad: int = Field(..., ge=1, le=50)
    selecciones: List[SeleccionTiempoSchema] = Field(default_factory=list)
    notas: Optional[str] = None


class CotizacionSchema(BaseModel):
    items: List[ItemPedidoSchema] = Field(default_factory=list)
    paquetes: List[PaquetePedidoSchema] = Field(default_factory=list)


class OrderCreateSchema(CotizacionSchema):
    """Pedido capturado en mostrador o por teléfono desde el panel."""
    sede_id: str = Field(..., description="UUID de la sede de entrega")
    cliente_telefono: Optional[str] = None
    cliente_nombre: Optional[str] = None
    hora_programada: Optional[str] = Field(default=None, description="Hora local HH:MM; vacío = lo antes posible")
    metodo_pago: Optional[str] = None
    notas: Optional[str] = None
    canal: Literal["MOSTRADOR", "WHATSAPP"] = Field(default="MOSTRADOR", description="Por dónde llegó el pedido")
