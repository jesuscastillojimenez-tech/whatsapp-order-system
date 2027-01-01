"""Cómo tiene guardado la dueña a cada cliente en su celular ("Kevin ACME"): de ahí sale su nombre y su lugar.

Evolution recibe la agenda del celular al vincular el WhatsApp, pero en cuanto un cliente escribe cambia ese nombre por
el de su perfil de WhatsApp ("Koko", "~", "."). Por eso aquí se guarda una copia propia (`datos/agenda.json`, con
teléfonos: no se sube a GitHub). Solo se acepta un nombre si NO es el nombre de perfil que ese cliente usa en sus
mensajes: así lo que se guarda es lo que escribió la dueña.
"""
import json
import logging
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Iterable, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

REFRESCO_SEGUNDOS = 300   # Cada cuánto se vuelve a leer la agenda de Evolution (al vincular llega completa)
PERFILES_POR_NUMERO = 6   # Nombres de perfil recordados por cliente (cambian poco)

_candado = threading.RLock()
_datos: Optional[dict] = None  # {"nombres": {número: nombre guardado}, "perfiles": {número: [nombres de perfil]}}
_refrescado: dict[str, float] = {}


def numero_normal(numero: Optional[str]) -> Optional[str]:
    """'5215512345678', '525512345678' y '5215512345678@s.whatsapp.net' son el mismo número. None si no es número."""
    limpio = (numero or "").split("@")[0].split(":")[0]
    if not limpio.isdigit():
        return None
    if limpio.startswith("52") and len(limpio) == 12:  # México sin el 1 de celular
        limpio = "521" + limpio[2:]
    return limpio


def _comparable(nombre: Optional[str]) -> str:
    sin_acentos = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", sin_acentos.lower()).split())


def _archivo() -> Path:
    return Path(settings.AGENDA_ARCHIVO)


def _cargar() -> dict:
    global _datos
    if _datos is None:
        try:
            datos = json.loads(_archivo().read_text(encoding="utf-8"))
            _datos = {"nombres": dict(datos.get("nombres") or {}), "perfiles": dict(datos.get("perfiles") or {})}
        except (OSError, ValueError, AttributeError):
            _datos = {"nombres": {}, "perfiles": {}}
    return _datos


def _guardar() -> None:
    archivo = _archivo()
    try:
        archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(_cargar(), ensure_ascii=False, sort_keys=True), encoding="utf-8")
        temporal.replace(archivo)
    except OSError as e:
        logger.warning("No se pudo guardar la copia de la agenda: %s", e)


def _es_perfil(datos: dict, numero: str, nombre: str) -> bool:
    return _comparable(nombre) in {_comparable(p) for p in datos["perfiles"].get(numero, [])}


def aprender_perfil(numero: Optional[str], nombre_perfil: Optional[str]) -> None:
    """El cliente escribió con este nombre de perfil: nunca se toma como el nombre guardado por la dueña."""
    numero, nombre_perfil = numero_normal(numero), (nombre_perfil or "").strip()
    if not numero or not _comparable(nombre_perfil):
        return
    with _candado:
        datos = _cargar()
        perfiles = datos["perfiles"].setdefault(numero, [])
        if _comparable(nombre_perfil) in {_comparable(p) for p in perfiles}:
            return
        perfiles.append(nombre_perfil)
        del perfiles[:-PERFILES_POR_NUMERO]
        if _comparable(datos["nombres"].get(numero)) == _comparable(nombre_perfil):
            datos["nombres"].pop(numero, None)  # Se había guardado su nombre de perfil como si fuera de la agenda
        _guardar()


def aprender_perfiles(numeros: Iterable[str], nombres: Iterable[Optional[str]]) -> None:
    nombres = [n for n in dict.fromkeys(nombres) if n]
    for numero in numeros:
        for nombre in nombres:
            aprender_perfil(numero, nombre)


def refrescar(instancia: str, forzar: bool = False) -> int:
    """Copia de Evolution los nombres de la agenda que todavía no son nombres de perfil. Devuelve cuántos cambiaron.

    Sin `forzar` (la consulta de cada rato) solo se AGREGAN contactos nuevos: un nombre ya guardado no se cambia, porque
    Evolution lo sustituye por el nombre de perfil en cuanto el cliente escribe y, si esa sustitución se lee antes de
    saber que es su perfil, se perdería "Kevin ACME" (y con él su lugar). Con `forzar` (al vincular el WhatsApp o al
    releer el día, cuando Evolution acaba de recibir la agenda del celular) sí se actualizan los nombres que la dueña
    haya cambiado.
    """
    from app.services import whatsapp_evolution as evolution

    if not forzar and time.monotonic() - _refrescado.get(instancia, 0) < REFRESCO_SEGUNDOS:
        return 0
    _refrescado[instancia] = time.monotonic()
    contactos = evolution.contactos(instancia, max_segundos=0 if forzar else REFRESCO_SEGUNDOS)
    cambios = 0
    with _candado:
        datos = _cargar()
        for c in contactos:
            numero, nombre = numero_normal(c.get("telefono")), (c.get("nombre") or "").strip()
            if not numero or not _comparable(nombre) or _es_perfil(datos, numero, nombre):
                continue
            guardado = datos["nombres"].get(numero)
            if guardado == nombre or (guardado and not forzar):
                continue
            datos["nombres"][numero] = nombre
            cambios += 1
        if cambios:
            _guardar()
    if cambios:
        logger.info("Agenda: %s nombres guardados por la dueña al día (%s en total)", cambios, len(datos["nombres"]))
    return cambios


def nombre_guardado(instancia: str, numeros: Iterable[str]) -> Optional[str]:
    """Cómo guardó la dueña a este cliente ("Kevin ACME"), o None si no lo tiene (o solo se conoce su perfil)."""
    numeros = [n for n in (numero_normal(x) for x in numeros) if n]
    if not numeros:
        return None
    try:
        refrescar(instancia)
    except Exception as e:  # noqa: BLE001 - sin Evolution se usa lo que ya se tenía
        logger.warning("Agenda: no se pudo leer de Evolution: %s", e)
    with _candado:
        datos = _cargar()
        return next((datos["nombres"][n] for n in numeros if datos["nombres"].get(n)), None)


# --- El lugar y el nombre dentro del nombre de contacto ---

_PALABRAS_GENERICAS = {"edificio", "torre", "oficina", "oficinas", "plaza", "corporativo"}


def claves_cortas(nombre_lugar: str) -> set[str]:
    """Cómo puede aparecer un lugar dentro de un nombre de contacto: "ACME Plaza Azul" → acme;
    "Notaría - Torre Laguna" → notaria, torre laguna, laguna; "LMN - Foro Verde - Local 14 (QRS)" → lmn, qrs…"""
    from app.services.pedidos import LUGAR_POR_CONFIRMAR

    if not nombre_lugar or nombre_lugar == LUGAR_POR_CONFIRMAR:
        return set()
    apodos = [a for grupo in re.findall(r"\(([^)]*)\)", nombre_lugar) for a in grupo.split(",")]
    sin_apodos = re.sub(r"\([^)]*\)", " ", nombre_lugar)
    tramos = [t for t in re.split(r"\s+-\s+|/|\|", sin_apodos) if t.strip()]
    claves: set[str] = set()
    for texto in [*tramos, *apodos]:
        clave = _comparable(texto)
        if not clave:
            continue
        claves.add(clave)
        palabras = clave.split()
        sin_genericas = " ".join(p for p in palabras if p not in _PALABRAS_GENERICAS)
        if sin_genericas:
            claves.add(sin_genericas)
        primera = re.sub(r"[^A-Za-z]", "", texto.strip().split()[0]) if texto.strip() else ""
        if len(primera) >= 3 and primera.isupper():  # Siglas al inicio: "ACME Plaza Azul" → acme
            claves.add(primera.lower())
    return {c for c in claves if len(c.replace(" ", "")) >= 3}


def sede_en_nombre(nombre: Optional[str], sedes: list[dict]) -> Optional[dict]:
    """La sede que trae el nombre de contacto ("Kevin ACME" → ACME Plaza Azul). None si no trae o hay duda."""
    texto = f" {_comparable(nombre)} "
    if not texto.strip():
        return None
    mejor: dict[str, tuple[int, dict]] = {}
    for s in sedes:
        for clave in claves_cortas(s.get("nombre") or ""):
            if f" {clave} " in texto and len(clave) > mejor.get(s["id"], (0, s))[0]:
                mejor[s["id"]] = (len(clave), s)
    if len(mejor) != 1:
        return None  # Ninguna o más de una: mejor que lo decida la dueña
    return next(iter(mejor.values()))[1]


def nombre_sin_lugar(nombre: Optional[str], sedes: list[dict]) -> Optional[str]:
    """"Kevin ACME" → "Kevin"; "Lic Talia Acme" → "Lic Talia"; "Jimena 🍒" → "Jimena". None si no queda un nombre."""
    if not nombre:
        return None
    claves = {c for s in sedes for c in claves_cortas(s.get("nombre") or "")}
    palabras = nombre.split()
    comparables = [_comparable(p) for p in palabras]
    quitar: set[int] = set()
    for clave in sorted(claves, key=len, reverse=True):
        partes = clave.split()
        for i in range(len(comparables) - len(partes) + 1):
            if comparables[i:i + len(partes)] == partes and not quitar & set(range(i, i + len(partes))):
                quitar |= set(range(i, i + len(partes)))
    restantes = [p for i, p in enumerate(palabras) if i not in quitar]
    limpio = " ".join(restantes)
    limpio = re.sub(r"^[^\wÁÉÍÓÚÑáéíóúñ]+|[^\wÁÉÍÓÚÑáéíóúñ.]+$", "", limpio).strip(" -|,")
    return limpio if re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{2,}", limpio) else None
