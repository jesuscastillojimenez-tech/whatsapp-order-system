from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import Personal, get_admin, get_personal
from app.schemas.order import CotizacionSchema, OrderCreateSchema
from app.services import pedidos

router = APIRouter()


def _a_dicts(datos: CotizacionSchema) -> tuple[list[dict], list[dict]]:
    return (
        [i.model_dump() for i in datos.items],
        [p.model_dump() for p in datos.paquetes],
    )


@router.post("/pedidos/cotizar")
def cotizar_pedido(datos: CotizacionSchema, personal: Personal = Depends(get_personal)):
    items, paquetes = _a_dicts(datos)
    try:
        return pedidos.cotizar(personal.restaurante_id, items, paquetes)
    except pedidos.PedidoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/manual-order")
def recibir_pedido_manual(pedido: OrderCreateSchema, personal: Personal = Depends(get_personal)):
    items, paquetes = _a_dicts(pedido)
    zona = pedidos.datos_restaurante(personal.restaurante_id).get("zona_horaria")
    try:
        creado = pedidos.crear(
            restaurante_id=personal.restaurante_id,
            sede_id=pedido.sede_id,
            telefono=pedido.cliente_telefono,
            nombre=pedido.cliente_nombre,
            items=items,
            paquetes=paquetes,
            hora_programada=pedidos.hora_a_timestamp(pedido.hora_programada, zona),
            metodo_pago=pedido.metodo_pago,
            canal=pedido.canal,
            notas=pedido.notas,
        )
    except pedidos.PedidoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"mensaje": "Pedido registrado", **creado}


@router.post("/pedidos/{pedido_id}/cancelar")
def cancelar_pedido(pedido_id: str, admin: Personal = Depends(get_admin)):
    """La dueña cancela un pedido desde Hoy (regresa sus porciones al menú del día)."""
    if not pedidos.cancelar(admin.restaurante_id, pedido_id):
        raise HTTPException(status_code=400, detail="Ese pedido ya estaba entregado o cancelado")
    return {"cancelado": True}
