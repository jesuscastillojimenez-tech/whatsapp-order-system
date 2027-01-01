"""Comandas directo a la impresora de tickets de la laptop, sin el cuadro de imprimir del navegador.

El panel manda la comanda ya armada (platillos sumados con su guarnición, lo mismo que antes se imprimía desde el
navegador) y aquí se convierte en órdenes ESC/POS, el idioma de las impresoras térmicas: letra grande y negritas de
la propia impresora, acentos con la tabla PC850 y renglones en blanco al final para cortar el papel.

Se manda "en crudo" (RAW) a la cola de Windows: así funciona con el controlador "Generic / Text Only" que ya trae
Windows (la Seafon PV-IMP-T58-SC no tiene controlador propio). Rollo de 58 mm = 32 letras por renglón; 80 mm = 48.
"""
from __future__ import annotations

import logging
import re
import sys
import textwrap
import time
import unicodedata
from datetime import datetime

logger = logging.getLogger(__name__)

# --- Órdenes ESC/POS ------------------------------------------------------------------------------------------------
REINICIAR = b"\x1b@"
TABLA_PC850 = b"\x1bt\x02"  # Acentos y ñ
CENTRO, IZQUIERDA = b"\x1ba\x01", b"\x1ba\x00"
NEGRITAS, SIN_NEGRITAS = b"\x1bE\x01", b"\x1bE\x00"
NORMAL = b"\x1d!\x00"
ALTA = b"\x1d!\x01"  # Doble de alto, mismo ancho: caben las mismas letras por renglón
GRANDE = b"\x1d!\x11"  # Doble de alto y de ancho: la mitad de letras por renglón
ESPACIO_ENTRE_RENGLONES = b"\x1b3\x46"  # 70 puntos (~9 mm) de renglón a renglón: aire entre platillos
ESPACIO_NORMAL = b"\x1b2"

COLUMNAS = {58: 32, 80: 48}


class ImpresoraError(Exception):
    """Algo que la dueña puede arreglar (prender la impresora, ponerle papel): el mensaje se le muestra tal cual."""


def _texto(t: str) -> bytes:
    # Lo que no existe en la tabla de la impresora (emojis, comillas tipográficas) sale como "?" en vez de tronar
    t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'").replace("–", "-").replace("—", "-")
    return t.encode("cp850", errors="replace")


def _partir(t: str, ancho: int, sangria: int = 0, inicio: int = 0) -> list[str]:
    """Parte un texto en renglones de `ancho` letras: el primero lleva `inicio` espacios y los de abajo `sangria`."""
    return textwrap.wrap(" ".join(t.split()), width=ancho, initial_indent=" " * inicio,
                         subsequent_indent=" " * sangria, break_long_words=True, break_on_hyphens=False) or [""]


# Cómo agrupa la cocinera (27/11): todo lo de pollo junto, luego res, cerdo, pescado y lo demás. Manda la carne que se
# nombra PRIMERO: "Empanadas de pollo rellenas de jamón" es pollo; "Bistec de cerdo" es cerdo.
GRUPOS = ("POLLO", "RES", "CERDO", "PESCADO", "OTROS")
_CARNES = {
    "POLLO": ("pollo", "pechuga", "muslo", "pierna", "alita", "nugget"),
    "RES": ("res", "bistec", "bisteck", "carne", "arrachera", "cecina", "milanesa", "albondiga", "picadillo",
            "barbacoa", "suadero", "molida"),
    "CERDO": ("cerdo", "puerco", "chuleta", "cochinita", "longaniza", "chicharron", "costilla", "carnitas", "pastor",
              "lomo", "chorizo"),
    "PESCADO": ("pescado", "filete", "camaron", "atun", "mojarra", "tilapia", "salmon", "marisco"),
}


def _sin_acentos(t: str) -> str:
    return unicodedata.normalize("NFD", t.lower()).encode("ascii", "ignore").decode()


def grupo_de(platillo: str) -> str:
    """POLLO, RES, CERDO, PESCADO u OTROS según la primera carne que se nombra."""
    t = _sin_acentos(platillo)
    # Si el nombre lo dice ("Bistec DE CERDO", "Chilaquiles CON CARNE asada"), manda eso
    dicho = re.search(r"\b(?:de|con) (pollo|res|carne|cerdo|puerco|pescado|atun|camaron)", t)
    if dicho:
        return next(g for g, palabras in _CARNES.items() if dicho.group(1) in palabras)
    mejor, donde = "OTROS", len(t) + 1
    for grupo, palabras in _CARNES.items():
        for palabra in palabras:
            m = re.search(rf"\b{palabra}", t)
            if m and m.start() < donde:
                mejor, donde = grupo, m.start()
    return mejor


def renglones_de_cocina(lineas: list[dict]) -> list[tuple[str, list[dict]]]:
    """Un renglón por cada platillo con su guarnición y su propia cuenta ("2 Tacos dorados de pollo con arroz",
    "1 Tacos dorados de pollo con espagueti"), SIN el total del platillo arriba: así lo anota la cocinera a mano.
    Juntos por carne y, dentro, por platillo."""
    juntos: dict[tuple[str, str, str], int] = {}
    for l in lineas:
        texto = " ".join((l.get("texto") or "").split())
        variantes = l.get("variantes") or [{"cantidad": l.get("cantidad", 0), "con": "", "prep": None}]
        for v in variantes:
            clave = (texto, " ".join((v.get("con") or "").split()), " ".join((v.get("prep") or "").split()).upper())
            juntos[clave] = juntos.get(clave, 0) + int(v.get("cantidad") or 0)
    grupos: dict[str, list[dict]] = {}
    for (texto, con, prep), cantidad in juntos.items():
        if cantidad > 0:
            grupos.setdefault(grupo_de(texto), []).append({"cantidad": cantidad, "texto": texto, "con": con, "prep": prep})
    return [(g, sorted(grupos[g], key=lambda r: (_sin_acentos(r["texto"]), _sin_acentos(r["con"]), r["prep"])))
            for g in GRUPOS if g in grupos]


# Abreviaturas como las escribe la dueña en el papelito (27/11, Jesús: "todo abreviado, cualquier cosa del menú"):
# SIEMPRE se abrevia. "P.asada", "P.rell.", "T.pollo", "Mila", "Chu.hawa", "Ch.rell.", "Alam. pollo".
_CONECTORES = {"de", "del", "con", "en", "a", "la", "al", "el", "y", "las", "los"}
# Se quitan: aquí todos los tacos son dorados y todos los chilaquiles verdes; la milanesa siempre es de res
_SE_QUITA = {"dorados", "doradas", "dorado", "dorada", "verdes", "estilo"}
_ABREVIATURAS = {
    # Las que van pegadas a la siguiente palabra ("P.asada", "T.pollo")
    "pechuga": "P.", "pechugas": "P.", "tacos": "T.", "taco": "T.", "chile": "Ch.", "chiles": "Ch.", "chuleta": "Chu.",
    "carne": "C.",
    # Las demás
    "milanesa": "Mila", "alambre": "Alam.", "relleno": "rell.", "rellena": "rell.", "rellenos": "rell.",
    "rellenas": "rell.", "empanizada": "empan.", "empanizado": "empan.", "encebollado": "enceb.", "encebollada": "enceb.",
    "hawaiana": "hawa", "mexicana": "mex.", "chilaquiles": "Chilaq.", "enchiladas": "Enchil.", "enmoladas": "Enmol.",
    "costilla": "Cost.", "costillas": "Cost.", "chicharron": "Chicharr.", "bistec": "Bist.", "bisteck": "Bist.",
    "empanadas": "Empan.", "albondigas": "Albónd.", "longaniza": "Longan.", "cochinita": "Cochin.", "tortitas": "Tort.",
    "ensalada": "Ens.", "filete": "Fil.", "pescado": "pesc.", "salsa": "s.", "gratinado": "gratin.", "chipotle": "chipot.",
    "poblano": "pobl.", "oriental": "orient.", "jitomate": "jitom.", "caldillo": "cald.",
    "espagueti": "espag.", "frijoles": "frij.", "verduras": "verd.",
}
_PEGADAS = {"P.", "T.", "Ch.", "Chu.", "C."}
_YA_ES_DE_RES = {"milanesa", "bistec", "bisteck", "carne"}


def abreviar(nombre: str, cabe: int = 14) -> str:
    """El platillo abreviado como en el papelito de la dueña: "Pechuga empanizada" → "P.empan.",
    "Tacos dorados de pollo" → "T.pollo", "Milanesa de res" → "Mila", "Chuleta a la hawaiana" → "Chu.hawa".
    Si aun así no cabe en `cabe` letras, se parte en dos renglones al imprimir."""
    originales = [p for p in " ".join(nombre.split()).split() if _sin_acentos(p) not in _CONECTORES | _SE_QUITA]
    if not originales:
        return " ".join(nombre.split())
    sale: list[str] = []
    pegar = False
    for n, p in enumerate(originales):
        llave = _sin_acentos(p)
        if llave == "res" and any(_sin_acentos(o) in _YA_ES_DE_RES for o in originales[:n]):
            continue  # "Milanesa de res" → "Mila"
        corta = _ABREVIATURAS.get(llave, p.lower() if sale else p)
        if corta in _PEGADAS and n == len(originales) - 1:
            corta = p.lower() if sale else p  # Al final no hay a qué pegarla: "Ensalada de pollo o de carne"
        if not sale:
            corta = corta[:1].upper() + corta[1:]
        if pegar:
            sale[-1] += corta
        else:
            sale.append(corta)
        pegar = corta in _PEGADAS
    return " ".join(sale)


def _guarnicion(con: str, cabe: int) -> str:
    """Sin el "con": "con arroz" → "arroz". Si no cabe en `cabe` letras, abreviada ("arroz y espag.") y, si aún no,
    con "+" ("arroz+espag.")."""
    palabras = " ".join(con.split()).split()
    if palabras and palabras[0].lower() == "con":
        palabras = palabras[1:]
    completa = " ".join(palabras)
    if len(completa) <= cabe:
        return completa
    corta = " ".join(_ABREVIATURAS[_sin_acentos(p)] if _sin_acentos(p) in ("espagueti", "frijoles", "ensalada", "verduras")
                     else "guarn." if _sin_acentos(p) == "guarnicion" else p for p in palabras)
    return corta if len(corta) <= cabe else corta.replace(" y ", "+")


def ticket_de_comanda(comanda: dict, negocio: str, columnas: int = 32, avance: int = 4,
                      ahora: datetime | None = None) -> bytes:
    """Un ticket corto, como el papelito de la dueña (27/11): arriba solo la estación en grande y luego un renglón por
    platillo y guarnición, en letra alta y negritas: "2 T.pollo / arroz". Lo de pollo, res, cerdo… va junto, pero
    sin títulos; lo de la cocinera, abajo ("* MUY DORADA"). `negocio` y la hora ya no se imprimen (ahorrar papel)."""
    sale = bytearray()
    sale += CENTRO + GRANDE + NEGRITAS
    for r in _partir((comanda.get("estacion") or "Cocina").upper(), columnas // 2):
        sale += _texto(r) + b"\n"
    sale += NORMAL + SIN_NEGRITAS + IZQUIERDA

    # Letra grandota (doble de alto Y de ancho, ya no "aplastada"), a todo el ancho que imprime el rollo (16 letras en
    # 58 mm), con más espacio entre renglones. "2 T.pollo/arroz" cabe en un renglón; lo que no, sigue abajo con sangría.
    grandes = columnas // 2
    sale += GRANDE + NEGRITAS + ESPACIO_ENTRE_RENGLONES
    for _grupo, renglones in renglones_de_cocina(comanda.get("lineas") or []):
        for r in renglones:
            cuantos = f"{r['cantidad']} "
            platillo = abreviar(r["texto"])
            # En un renglón si cabe ("2 T.pollo/arroz", "1 T.pollo/espag."); si no, la guarnición en el de abajo
            # ("1 P.asada/" + "  arroz y espag.")
            junto = cuantos + platillo + (f"/{_guarnicion(r['con'], grandes - len(cuantos) - len(platillo) - 1)}"
                                          if r["con"] else "")
            if len(junto) <= grandes:
                renglones_platillo = [junto]
            else:
                renglones_platillo = _partir(cuantos + platillo + ("/" if r["con"] else ""), grandes, len(cuantos))
                if r["con"]:
                    renglones_platillo += _partir(_guarnicion(r["con"], grandes - len(cuantos)), grandes, len(cuantos),
                                                  len(cuantos))
            for t in renglones_platillo:
                sale += _texto(t) + b"\n"
            if r["prep"]:
                for t in _partir(f"* {r['prep']}", grandes, len(cuantos) + 2, len(cuantos)):
                    sale += _texto(t) + b"\n"
    sale += NORMAL + SIN_NEGRITAS + ESPACIO_NORMAL + b"\n" * max(avance, 0)
    return bytes(sale)


def tickets_de_comandas(comandas: list[dict], negocio: str, ancho: int = 58, avance: int = 4,
                        ahora: datetime | None = None) -> bytes:
    columnas = COLUMNAS.get(ancho, 32)
    sale = REINICIAR + TABLA_PC850
    for c in comandas:
        if c.get("lineas"):
            sale += ticket_de_comanda(c, negocio, columnas, avance, ahora)
    return sale


# --- Cola de impresión de Windows -----------------------------------------------------------------------------------
_JOB_ERROR, _JOB_OFFLINE, _JOB_SIN_PAPEL, _JOB_ATORADO, _JOB_ATENCION = 0x2, 0x20, 0x40, 0x200, 0x400
_JOB_IMPRESO, _JOB_COMPLETO = 0x80, 0x1000


def _winspool():
    import ctypes
    from ctypes import wintypes

    ws = ctypes.WinDLL("winspool.drv", use_last_error=True)

    class DOC_INFO_1(ctypes.Structure):
        _fields_ = [("pDocName", wintypes.LPWSTR), ("pOutputFile", wintypes.LPWSTR), ("pDatatype", wintypes.LPWSTR)]

    class JOB_INFO_1(ctypes.Structure):
        _fields_ = [("JobId", wintypes.DWORD), ("pPrinterName", wintypes.LPWSTR), ("pMachineName", wintypes.LPWSTR),
                    ("pUserName", wintypes.LPWSTR), ("pDocument", wintypes.LPWSTR), ("pDatatype", wintypes.LPWSTR),
                    ("pStatus", wintypes.LPWSTR), ("Status", wintypes.DWORD), ("Priority", wintypes.DWORD),
                    ("Position", wintypes.DWORD), ("TotalPages", wintypes.DWORD), ("PagesPrinted", wintypes.DWORD),
                    ("Submitted", wintypes.WORD * 8)]

    ws.OpenPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    ws.OpenPrinterW.restype = wintypes.BOOL
    ws.ClosePrinter.argtypes = [wintypes.HANDLE]
    ws.StartDocPrinterW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(DOC_INFO_1)]
    ws.StartDocPrinterW.restype = wintypes.DWORD
    ws.StartPagePrinter.argtypes = [wintypes.HANDLE]
    ws.EndPagePrinter.argtypes = [wintypes.HANDLE]
    ws.EndDocPrinter.argtypes = [wintypes.HANDLE]
    ws.WritePrinter.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    ws.WritePrinter.restype = wintypes.BOOL
    ws.GetJobW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD)]
    ws.GetJobW.restype = wintypes.BOOL
    ws.SetJobW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    ws.SetJobW.restype = wintypes.BOOL
    return ctypes, wintypes, ws, DOC_INFO_1, JOB_INFO_1


def mandar_a_la_impresora(impresora: str, datos: bytes, documento: str = "Comanda", espera: float = 5.0) -> None:
    """Manda los bytes en crudo y espera a que la impresora los tome. Si se queda atorado (apagada, sin papel,
    desconectada), se quita de la cola para que no salga de sorpresa después y se avisa con `ImpresoraError`."""
    if sys.platform != "win32":
        raise ImpresoraError("La impresión directa solo funciona en la laptop del local (Windows)")
    ctypes, wintypes, ws, DOC_INFO_1, JOB_INFO_1 = _winspool()

    h = wintypes.HANDLE()
    if not ws.OpenPrinterW(impresora, ctypes.byref(h), None):
        raise ImpresoraError(f'No encontré la impresora "{impresora}" en Windows. Revisa que esté conectada por USB '
                             "y prendida")
    try:
        doc = DOC_INFO_1(documento, None, "RAW")
        trabajo = ws.StartDocPrinterW(h, 1, ctypes.byref(doc))
        if not trabajo:
            raise ImpresoraError(f"Windows no aceptó el ticket (error {ctypes.get_last_error()})")
        try:
            ws.StartPagePrinter(h)
            buf = ctypes.create_string_buffer(datos, len(datos))
            escritos = wintypes.DWORD(0)
            ok = ws.WritePrinter(h, buf, len(datos), ctypes.byref(escritos))
            ws.EndPagePrinter(h)
        finally:
            ws.EndDocPrinter(h)
        if not ok or escritos.value != len(datos):
            raise ImpresoraError(f"No se pudo mandar el ticket a la impresora (error {ctypes.get_last_error()})")

        # Esperar a que salga: si el trabajo desaparece de la cola o queda impreso, salió
        limite = time.monotonic() + espera
        estado = 0
        while time.monotonic() < limite:
            necesita = wintypes.DWORD(0)
            ws.GetJobW(h, trabajo, 1, None, 0, ctypes.byref(necesita))
            if not necesita.value:
                return  # Ya no está en la cola: se imprimió
            memoria = ctypes.create_string_buffer(necesita.value)
            if not ws.GetJobW(h, trabajo, 1, memoria, necesita.value, ctypes.byref(necesita)):
                return
            estado = ctypes.cast(memoria, ctypes.POINTER(JOB_INFO_1)).contents.Status
            if estado & (_JOB_IMPRESO | _JOB_COMPLETO):
                return
            time.sleep(0.3)
        if estado & (_JOB_ERROR | _JOB_OFFLINE | _JOB_SIN_PAPEL | _JOB_ATORADO | _JOB_ATENCION) or estado == 0:
            ws.SetJobW(h, trabajo, 0, None, 5)  # JOB_CONTROL_DELETE
            sin_papel = " (dice que no tiene papel)" if estado & _JOB_SIN_PAPEL else ""
            logger.warning("Impresora %s: el ticket se atoró (estado %s); se quitó de la cola", impresora, hex(estado))
            raise ImpresoraError(f"La impresora no respondió{sin_papel}. Revisa que esté prendida, con papel y con el "
                                 "cable USB puesto, y vuelve a tocar 🖨")
        # Sigue imprimiendo sin error (ticket largo): ya va saliendo
    finally:
        ws.ClosePrinter(h)
