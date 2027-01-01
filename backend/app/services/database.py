"""Conexión a Supabase: un cliente por hilo.

El cliente de Supabase usa UNA conexión HTTP/2 y no aguanta que varios hilos la usen a la vez: con varias lecturas de
chats al mismo tiempo (releer el día, varios clientes escribiendo) la conexión se rompía con WinError 10035/10053/10054
y se perdían lecturas. Cada hilo tiene ahora su propio cliente; el resto del código sigue usando `supabase` igual.
"""
import threading

from supabase import Client, create_client

from app.core.config import settings

_por_hilo = threading.local()


def cliente_del_hilo() -> Client:
    cliente = getattr(_por_hilo, "cliente", None)
    if cliente is None:
        cliente = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY)
        _por_hilo.cliente = cliente
    return cliente


class _SupabasePorHilo:
    """Se usa igual que el cliente de Supabase (`supabase.table(...)`, `supabase.rpc(...)`, `supabase.auth...`)."""

    def __getattr__(self, nombre):
        return getattr(cliente_del_hilo(), nombre)


supabase: Client = _SupabasePorHilo()  # type: ignore[assignment]
