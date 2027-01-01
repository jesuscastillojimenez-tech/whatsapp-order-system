"""Perfil de cada cliente, calculado SOLO con los pedidos que pasaron por el sistema (por teléfono).

No se usa el historial viejo de WhatsApp. El perfil sirve para:
- Dar contexto a la IA (cuántos pedidos lleva, a qué hora suele pedir, qué extras pide).
- Completar datos que el cliente omite (lugar, sopa/consomé, arroz/espagueti) SOLO si la preferencia es clara.
El guisado nunca sale del perfil: cambia cada día.
"""
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from app.services.database import supabase

# "Preferencia clara": entre los últimos VENTANA pedidos que tienen ese dato, al menos MINIMO pedidos
# y el mismo valor en al menos PROPORCION de ellos (3 de 3, 4 de 4, 4 de 5, 5 de 5).
VENTANA = 5
MINIMO = 3
PROPORCION = 0.8

# Tiempos de la comida corrida que se pueden tomar del perfil. GUISADO nunca.
CATEGORIAS_DEL_PERFIL = {"SOPA": "sopa", "ARROZ": "arroz"}


def clave(texto: Optional[str]) -> str:
    """'Consomé ' y 'consome' son lo mismo."""
    sin_acentos = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", sin_acentos.lower()).split())


@dataclass
class Preferencia:
    valor: str          # Cómo se llama (tal como en el pedido más reciente)
    veces: int          # En cuántos de los pedidos recientes
    de: int             # De cuántos pedidos recientes con ese dato
    id: Optional[str] = None  # Para el lugar: id de la sede

    def texto(self) -> str:
        return f"{self.valor} ({self.veces} de {self.de})"


@dataclass
class PerfilCliente:
    pedidos: int = 0
    lugar: Optional[Preferencia] = None
    sopa: Optional[Preferencia] = None
    arroz: Optional[Preferencia] = None
    hora_frecuente: Optional[str] = None
    corridas_habituales: Optional[int] = None
    extras_frecuentes: list[str] = field(default_factory=list)

    @property
    def es_nuevo(self) -> bool:
        return self.pedidos == 0

    def preferencia_de(self, categoria: str) -> Optional[Preferencia]:
        return {"SOPA": self.sopa, "ARROZ": self.arroz}.get(categoria)

    def para_ia(self) -> dict:
        """Resumen corto para Gemini (sin guisados)."""
        if self.es_nuevo:
            return {"pedidos_anteriores": 0, "nota": "Cliente nuevo: pregunta lo que falte."}
        claras = {nombre: p.texto() for nombre, p in (("lugar", self.lugar), ("sopa", self.sopa), ("arroz", self.arroz)) if p}
        return {
            "pedidos_anteriores": self.pedidos,
            "preferencias_claras": claras or None,
            "suele_recibir_a_las": self.hora_frecuente,  # Hora de entrega más repetida
            "corridas_que_suele_pedir": self.corridas_habituales,
            "extras_frecuentes": self.extras_frecuentes or None,
        }


def preferencia(valores: list[tuple[str, Optional[str]]]) -> Optional[Preferencia]:
    """`valores`: (nombre, id) del más reciente al más viejo; solo pedidos que tienen ese dato."""
    recientes = [(n, i) for n, i in valores if n][:VENTANA]
    if len(recientes) < MINIMO:
        return None
    conteo = Counter(clave(n) for n, _ in recientes)
    ganador, veces = conteo.most_common(1)[0]
    if veces / len(recientes) < PROPORCION:
        return None
    nombre, ident = next((n, i) for n, i in recientes if clave(n) == ganador)
    return Preferencia(valor=nombre, veces=veces, de=len(recientes), id=ident)


def construir(pedidos: list[dict], zona: str) -> PerfilCliente:
    """`pedidos`: filas de la tabla pedidos (más reciente primero) con sede e items. Función pura."""
    lugares: list[tuple[str, Optional[str]]] = []
    sopas: list[tuple[str, Optional[str]]] = []
    arroces: list[tuple[str, Optional[str]]] = []
    horas: list[str] = []
    corridas: list[int] = []
    extras: Counter = Counter()

    for p in pedidos:
        sede = p.get("sedes_entrega") or {}
        if sede.get("nombre"):
            lugares.append((sede["nombre"], p.get("sede_id")))
        if p.get("hora_entrega_programada"):
            horas.append(datetime.fromisoformat(p["hora_entrega_programada"]).astimezone(ZoneInfo(zona)).strftime("%H:%M"))

        items = p.get("items_pedido") or []
        en_corrida = [i for i in items if i.get("pedido_paquete_id")]
        por_categoria = {}
        for i in en_corrida:
            pl = i.get("platillos") or {}
            por_categoria.setdefault(pl.get("categoria"), pl.get("nombre"))
        # Lo que el sistema puso por su cuenta ("no dijo sopa (se puso Consomé)", hasta el 18/11) no es costumbre del
        # cliente: si contara, tres rellenos seguidos se volverían "siempre pide consomé"
        notas = (p.get("notas") or "").lower()
        if por_categoria.get("SOPA") and "no dijo sopa (se puso" not in notas:
            sopas.append((por_categoria["SOPA"], None))
        if por_categoria.get("ARROZ") and "no dijo arroz (se puso" not in notas:
            arroces.append((por_categoria["ARROZ"], None))

        cuantas = sum(pp.get("cantidad", 1) for pp in (p.get("pedido_paquetes") or []))
        if cuantas:
            corridas.append(cuantas)
        sueltos = {(i.get("platillos") or {}).get("nombre") for i in items
                   if not i.get("pedido_paquete_id") and (i.get("platillos") or {}).get("categoria") != "GUISADO"}
        extras.update(n for n in sueltos if n)

    recientes = pedidos[:VENTANA]
    hora = Counter(horas[:VENTANA]).most_common(1)
    habituales = Counter(corridas[:VENTANA]).most_common(1)
    return PerfilCliente(
        pedidos=len(pedidos),
        lugar=preferencia(lugares),
        sopa=preferencia(sopas),
        arroz=preferencia(arroces),
        hora_frecuente=hora[0][0] if hora and hora[0][1] >= 2 else None,
        corridas_habituales=habituales[0][0] if habituales and habituales[0][1] >= 2 else None,
        extras_frecuentes=[n for n, veces in extras.most_common(3) if veces >= 2 and veces * 2 >= len(recientes)],
    )


def cargar(restaurante_id: str, telefono: str, zona: str) -> PerfilCliente:
    res = (
        supabase.table("pedidos")
        .select(
            "sede_id, hora_entrega_programada, notas, sedes_entrega(nombre), pedido_paquetes(cantidad), "
            "items_pedido(pedido_paquete_id, platillos(nombre, categoria))"
        )
        .eq("restaurante_id", restaurante_id)
        .eq("cliente_telefono", telefono)
        .neq("estado", "CANCELADO")
        .order("created_at", desc=True)
        .limit(30)
        .execute()
    )
    return construir(res.data or [], zona)
