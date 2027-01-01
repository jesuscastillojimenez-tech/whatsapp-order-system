import logging
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.services.database import supabase

logger = logging.getLogger(__name__)
security = HTTPBearer()


@dataclass
class Personal:
    user_id: str
    restaurante_id: str
    rol: str


def get_personal(credentials: HTTPAuthorizationCredentials = Depends(security)) -> Personal:
    """Valida el JWT de Supabase y devuelve el negocio y rol del usuario. Sin fallbacks."""
    try:
        user_res = supabase.auth.get_user(credentials.credentials)
    except Exception:
        logger.info("Token rechazado por Supabase")
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    if not user_res or not user_res.user:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")

    perfil = (
        supabase.table("perfiles_usuarios")
        .select("restaurante_id, rol")
        .eq("user_id", user_res.user.id)
        .limit(1)
        .execute()
    )
    if not perfil.data:
        raise HTTPException(status_code=403, detail="Usuario sin negocio asignado")

    return Personal(
        user_id=user_res.user.id,
        restaurante_id=str(perfil.data[0]["restaurante_id"]),
        rol=str(perfil.data[0]["rol"]).upper(),
    )


def get_admin(personal: Personal = Depends(get_personal)) -> Personal:
    if personal.rol != "ADMIN":
        raise HTTPException(status_code=403, detail="Solo el administrador puede hacer esto")
    return personal
