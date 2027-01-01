"""Simula la lectura de los chats de HOY sin escribir nada: dice qué haría el bot con cada plática.

Sirve de "foto" para comparar antes y después de un cambio en el bot. Llama a `bot.anotar_desde_chat(..., simular=True)`
con cada chat que tiene mensajes de hoy e imprime la acción, el resumen y las notas.

Cómo se usa (desde la carpeta `backend`, DESPUÉS de las 16:00: gasta lecturas de la IA y antes compite con el servicio):

    venv\\Scripts\\python scripts\\simular_dia.py --salida datos\\simulacion-base --ia datos\\simulacion-ia.json
    (… se cambia el código …)
    venv\\Scripts\\python scripts\\simular_dia.py --salida datos\\simulacion-paso1 --ia datos\\simulacion-ia.json
    venv\\Scripts\\python scripts\\simular_dia.py --comparar datos\\simulacion-base.json datos\\simulacion-paso1.json

- `--salida PREFIJO` escribe `PREFIJO.txt` (para leer), `PREFIJO.json` (para comparar) y `PREFIJO.log` (registro).
- `--ia ARCHIVO` guarda lo que contestó la IA y las pláticas de días anteriores de cada chat. La siguiente corrida con
  el mismo archivo NO vuelve a preguntarle a la IA: usa lo guardado, así lo que cambie entre dos corridas se debe solo
  al código (la IA no contesta igual dos veces). Lo que falte en el archivo se le pregunta a la IA y se agrega.
  Si se cambian las instrucciones de la IA hay que usar un archivo nuevo.
- `--solo-historial` (con `--ia`) solo guarda las pláticas de días anteriores, sin gastar IA. Hay que correrlo con
  Evolution encendido: "Apagar CocinaEnOrden" también apaga Evolution y después ya no se pueden pedir.
- `--comparar A.json B.json` dice qué cambió entre dos corridas y marca los "corregiría" nuevos.
- `--codigo CARPETA` simula con OTRA copia del código (la de antes del cambio), sin tocar la carpeta de trabajo:
      git archive <commit> backend/app | tar -x -C <carpeta temporal>      →  --codigo <carpeta temporal>\\backend
  Lo más limpio es correr "antes" (con `--codigo`) y "después" AL MISMO TIEMPO, cada uno con su copia del archivo de
  `--ia`: si alguien cambia un nombre o un lugar en el panel entre una corrida y otra, sale como diferencia aunque el
  código no tenga nada que ver (pasó el 18/11 con dos chats).

Garantías: no escribe en la base (el cliente de Supabase queda en solo lectura: cualquier intento de escribir truena),
no toca `datos/lecturas.json`, `datos/agenda.json` ni `datos/mapa_lid.json`, y no reinicia ni llama al backend.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
os.chdir(BACKEND)                  # `backend/.env` se lee de la carpeta actual
sys.path.insert(0, str(BACKEND))

NO_HAY = object()
RPC_DE_LECTURA = {"cotizar_pedido", "catalogo_del_dia"}
ESCRITURAS = {"insert", "update", "upsert", "delete"}

_actual = threading.local()        # El chat que está leyendo este hilo (para saber de quién es cada respuesta de la IA)


# --- La base en solo lectura ---

class _TablaSoloLectura:
    def __init__(self, real, nombre: str):
        self._real, self._nombre = real, nombre

    def __getattr__(self, atributo):
        if atributo in ESCRITURAS:
            raise RuntimeError(f"La simulación no escribe en la base ({atributo} en {self._nombre})")
        return getattr(self._real, atributo)


class _SoloLectura:
    def __init__(self, real):
        self._real = real

    def table(self, nombre: str):
        return _TablaSoloLectura(self._real.table(nombre), nombre)

    from_ = table

    def rpc(self, nombre: str, *a, **k):
        if nombre not in RPC_DE_LECTURA:
            raise RuntimeError(f"La simulación no llama a la función {nombre} de la base")
        return self._real.rpc(nombre, *a, **k)

    def __getattr__(self, atributo):
        return getattr(self._real, atributo)


def _base_en_solo_lectura() -> None:
    from app.services import database

    crear_real = database.cliente_del_hilo
    por_hilo = threading.local()

    def cliente():
        if getattr(por_hilo, "cliente", None) is None:
            por_hilo.cliente = _SoloLectura(crear_real())
        return por_hilo.cliente

    database.cliente_del_hilo = cliente


# --- Lo que contesta la IA y las pláticas de días anteriores, guardados para repetir la corrida ---

class Grabacion:
    """{"dia", "chats": {teléfono: {"mensajes": n, "historial_anterior": [...], "ia": {"rapido" | "cuidadoso" |
    "costumbre": respuesta}}}}. Sin archivo no guarda nada (cada corrida le pregunta todo a la IA)."""

    def __init__(self, archivo: Path | None, dia: str):
        self.archivo, self._candado, self._pendientes = archivo, threading.Lock(), 0
        self.datos = {"dia": dia, "chats": {}}
        if archivo and archivo.exists():
            guardado = json.loads(archivo.read_text(encoding="utf-8"))
            if guardado.get("dia") != dia:
                raise SystemExit(f"{archivo} es del día {guardado.get('dia')}, no de hoy ({dia}): usa otro archivo")
            self.datos = guardado

    def _chat(self, telefono: str) -> dict:
        return self.datos["chats"].setdefault(telefono, {"ia": {}})

    def leer(self, telefono: str, que: str, de_ia: bool = True):
        with self._candado:
            chat = self._chat(telefono)
            donde = chat["ia"] if de_ia else chat
            return copy.deepcopy(donde[que]) if que in donde else NO_HAY

    def poner(self, telefono: str, que: str, valor, de_ia: bool = True) -> None:
        with self._candado:
            chat = self._chat(telefono)
            (chat["ia"] if de_ia else chat)[que] = copy.deepcopy(valor)
            self._pendientes += 1
            if self._pendientes >= 10:
                self._escribir()

    def guardar(self) -> None:
        with self._candado:
            self._escribir()

    def _escribir(self) -> None:
        self._pendientes = 0
        if not self.archivo:
            return
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(self.datos, ensure_ascii=False, default=str), encoding="utf-8")
        temporal.replace(self.archivo)


def _preparar(grab: Grabacion) -> None:
    """Deja el bot listo para simular: nada se escribe y la IA / Evolution pasan por la grabación."""
    from app.services import agenda, ai_service, bot
    from app.services import whatsapp_evolution as evolution

    _base_en_solo_lectura()
    bot._lecturas_vistas = {}                      # En memoria: todos los chats se leen y no se toca lecturas.json
    agenda._guardar = lambda: None                 # Lo que aprenda de nombres de perfil se queda en memoria
    agenda.refrescar = lambda *a, **k: 0           # La agenda, tal como está guardada (sin pedírsela a Evolution)
    mapa = evolution._leer_mapa_guardado()         # El mapa LID → número, de la copia propia (sin docker exec)
    evolution.mapa_lid_a_telefono = lambda *a, **k: mapa
    evolution._guardar_mapa = lambda *a, **k: None

    historial_real = evolution.historial_anterior

    def historial_anterior(instancia, jids, antes_de, *a, **k):
        telefono = _actual.telefono
        guardado = grab.leer(telefono, "historial_anterior", de_ia=False)
        if guardado is not NO_HAY:
            return guardado
        mensajes = historial_real(instancia, jids, antes_de, *a, **k)
        grab.poner(telefono, "historial_anterior", mensajes, de_ia=False)
        _actual.en_vivo.append("historial")
        return mensajes

    evolution.historial_anterior = historial_anterior

    extraer_real, resumir_real = ai_service.extraer_pedido, ai_service.resumir_costumbre

    def con_grabacion(que: str, modelo, llamar):
        telefono = _actual.telefono
        guardado = grab.leer(telefono, que)
        if guardado is not NO_HAY:
            _actual.ia.append(que)
            return modelo.model_validate(guardado) if guardado is not None else None
        respuesta = llamar()
        grab.poner(telefono, que, respuesta.model_dump() if respuesta is not None else None)
        with grab._candado:
            grab._chat(telefono)["mensajes"] = _actual.mensajes
        _actual.ia.append(que)
        _actual.en_vivo.append(que)
        return respuesta

    def extraer_pedido(negocio, ahora, catalogo, cliente, historial, anotado, anteriores=None, modelos=None):
        return con_grabacion("rapido" if modelos else "cuidadoso", ai_service.PedidoLeido,
                             lambda: extraer_real(negocio, ahora, catalogo, cliente, historial, anotado, anteriores, modelos=modelos))

    def resumir_costumbre(negocio, sedes, anteriores):
        return con_grabacion("costumbre", ai_service.CostumbreIA, lambda: resumir_real(negocio, sedes, anteriores))

    ai_service.extraer_pedido, ai_service.resumir_costumbre = extraer_pedido, resumir_costumbre


# --- Los chats de hoy ---

def chats_de_hoy(rid: str, zona: str, hoy: str) -> list[dict]:
    """Chats con al menos un mensaje del cliente hoy, en el orden en que escribieron, con su pedido anotado (si hay)."""
    from app.services import conversaciones, sin_pedido
    from app.services.database import supabase

    filas = (
        supabase.table("conversaciones").select("telefono, historial, borrador")
        .eq("restaurante_id", rid).gte("updated_at", sin_pedido._inicio_de_hoy_utc(zona)).execute().data or []
    )
    estados = {
        p["id"]: p for p in supabase.table("pedidos").select("id, folio, estado")
        .eq("restaurante_id", rid).eq("fecha_operacion", hoy).execute().data or []
    }
    chats = []
    for f in filas:
        de_hoy = conversaciones.de_hoy(f.get("historial") or [], zona)
        del_cliente = [h for h in de_hoy if h.get("rol") == "cliente"]
        if not del_cliente:
            continue
        borrador = f.get("borrador") if isinstance(f.get("borrador"), dict) else {}
        pedido = estados.get(borrador.get("pedido_id")) or {}
        chats.append({
            "telefono": f["telefono"], "mensajes": len(de_hoy), "primer_mensaje": del_cliente[0].get("ts") or "",
            "folio": pedido.get("folio"), "estado": pedido.get("estado"),
            "sin_anotar": borrador.get("sin_anotar") if borrador.get("fecha") == hoy else None,
        })
    chats.sort(key=lambda c: c["primer_mensaje"])
    return chats


def _leer_chat(cuenta, chat: dict, grab: Grabacion) -> dict:
    from app.services import bot

    _actual.telefono, _actual.mensajes, _actual.ia, _actual.en_vivo = chat["telefono"], chat["mensajes"], [], []
    inicio = time.monotonic()
    try:
        resultado = bot.anotar_desde_chat(cuenta, chat["telefono"], None, simular=True)
    except Exception as e:  # noqa: BLE001 - un chat que truena no detiene la corrida
        logging.getLogger("simular").exception("El chat %s tronó", chat["telefono"])
        resultado = {"accion": "excepcion", "motivo": f"{type(e).__name__}: {e}"}
    grabados = grab.leer(chat["telefono"], "mensajes", de_ia=False)
    return {**chat, "resultado": resultado, "ia": list(_actual.ia), "en_vivo": list(_actual.en_vivo),
            "platica_cambio": grabados is not NO_HAY and grabados != chat["mensajes"],
            "segundos": round(time.monotonic() - inicio, 1)}


def _solo_historial(cuenta, chat: dict, zona: str) -> int:
    from app.services import bot, pedidos

    _actual.telefono, _actual.mensajes, _actual.ia, _actual.en_vivo = chat["telefono"], chat["mensajes"], [], []
    ahora = pedidos.ahora_local(zona)
    inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return len(bot._antecedentes(cuenta, chat["telefono"], inicio, ahora.date().isoformat())["platica"])


# --- Salida ---

def _texto_de(lectura: dict) -> str:
    r = lectura["resultado"]
    pedido = f"pedido #{lectura['folio']} ({lectura['estado']})" if lectura.get("folio") else "sin pedido anotado"
    if lectura.get("sin_anotar"):
        pedido += f" · aviso en Hoy: {lectura['sin_anotar']}"
    lineas = [f"── {lectura['telefono']} · {pedido} · {lectura['mensajes']} mensajes de hoy"]
    accion = r.get("accion", "?") + (f" #{r['folio']}" if r.get("folio") else "")
    lineas.append(f"   acción: {accion}" + (f" — {r['motivo']}" if r.get("motivo") else ""))
    if r.get("cambios"):
        lineas.append(f"   cambios: {json.dumps(r['cambios'], ensure_ascii=False, default=str)}")
    if r.get("nombre"):
        lineas.append(f"   nombre: {r['nombre']}")
    if r.get("resumen"):
        lineas.append("   resumen:")
        lineas += [f"      {l}" for l in str(r["resumen"]).split("\n")]
    if r.get("notas"):
        lineas.append("   notas:")
        lineas += [f"      {l}" for l in str(r["notas"]).split("\n")]
    lectores = ", ".join(f"{q}{' (en vivo)' if q in lectura['en_vivo'] else ''}" for q in lectura["ia"]) or "no hizo falta"
    lineas.append(f"   IA: {lectores} · {lectura['segundos']} s"
                  + (" · OJO: la plática cambió desde que se guardó la respuesta de la IA" if lectura["platica_cambio"] else ""))
    return "\n".join(lineas)


def _resumen(lecturas: list[dict]) -> str:
    cuenta = Counter(l["resultado"].get("accion", "?") for l in lecturas)
    return " · ".join(f"{accion}: {n}" for accion, n in sorted(cuenta.items()))


def _lo_que_importa(lectura: dict) -> dict:
    r = lectura["resultado"]
    return {k: r.get(k) for k in ("accion", "folio", "motivo", "cambios", "resumen", "notas", "nombre")}


def comparar(archivo_a: Path, archivo_b: Path) -> int:
    a = json.loads(archivo_a.read_text(encoding="utf-8"))
    b = json.loads(archivo_b.read_text(encoding="utf-8"))
    de_a = {l["telefono"]: l for l in a["chats"]}
    de_b = {l["telefono"]: l for l in b["chats"]}
    print(f"A = {archivo_a.name} ({a['hecho']}): {_resumen(a['chats'])}")
    print(f"B = {archivo_b.name} ({b['hecho']}): {_resumen(b['chats'])}\n")
    distintos, corregiria_nuevos = 0, []
    for telefono in sorted(set(de_a) | set(de_b), key=lambda t: (de_a.get(t) or de_b.get(t))["primer_mensaje"]):
        la, lb = de_a.get(telefono), de_b.get(telefono)
        if not la or not lb:
            print(f"── {telefono}: solo está en {'A' if la else 'B'}\n")
            distintos += 1
            continue
        ia, ib = _lo_que_importa(la), _lo_que_importa(lb)
        if ia == ib:
            continue
        distintos += 1
        if ib["accion"] == "corregiria" and ia["accion"] != "corregiria":
            corregiria_nuevos.append(telefono)
        print(f"── {telefono} · pedido #{lb.get('folio')} ({lb.get('estado')})" if lb.get("folio") else f"── {telefono} · sin pedido")
        for campo in ia:
            if ia[campo] != ib[campo]:
                print(f"   {campo}:")
                print(f"      A: {json.dumps(ia[campo], ensure_ascii=False, default=str)}")
                print(f"      B: {json.dumps(ib[campo], ensure_ascii=False, default=str)}")
        en_vivo = [q for q in lb.get("en_vivo") or [] if q != "historial"]
        if en_vivo or lb.get("platica_cambio") or la.get("mensajes") != lb.get("mensajes"):
            print(f"   (ojo: en B la IA contestó en vivo {en_vivo or '—'}; mensajes de hoy A={la.get('mensajes')} B={lb.get('mensajes')})")
        print()
    print(f"{distintos} chats distintos de {len(set(de_a) | set(de_b))}.")
    print(f"\"corregiría\" NUEVOS en B: {len(corregiria_nuevos)}" + (f" → {', '.join(corregiria_nuevos)}" if corregiria_nuevos else ""))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Simula la lectura de los chats de hoy sin escribir nada.")
    parser.add_argument("--salida", help="Prefijo de los archivos de salida (.txt, .json y .log), p. ej. datos\\simulacion-base")
    parser.add_argument("--ia", help="Archivo donde se guardan (y de donde se repiten) las respuestas de la IA")
    parser.add_argument("--solo-historial", action="store_true", help="Solo guarda las pláticas de días anteriores (sin IA)")
    parser.add_argument("--hilos", type=int, default=2, help="Chats a la vez (por defecto 2)")
    parser.add_argument("--solo", nargs="*", default=[], help="Solo estos teléfonos (para revisar un chat a mano)")
    parser.add_argument("--comparar", nargs=2, metavar=("A.json", "B.json"), help="Compara dos corridas")
    parser.add_argument("--codigo", help="Carpeta con OTRA copia de `app` (p. ej. el código de antes de un cambio, sacado con "
                                         "`git archive`): se simula con ese código y con las llaves y los datos de siempre")
    args = parser.parse_args()
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(encoding="utf-8", errors="replace")
    if args.comparar:
        return comparar(Path(args.comparar[0]), Path(args.comparar[1]))
    if args.solo_historial and not args.ia:
        parser.error("--solo-historial necesita --ia ARCHIVO para guardar las pláticas")
    if args.codigo:
        otra = Path(args.codigo).resolve()
        if not (otra / "app" / "services" / "bot.py").exists():
            parser.error(f"{otra} no tiene app\\services\\bot.py")
        sys.path.insert(0, str(otra))
        # Ese código busca `datos/` junto a su propia carpeta: se le dice dónde están los de verdad
        for variable, archivo in (("MAPA_LID_ARCHIVO", "mapa_lid.json"), ("AGENDA_ARCHIVO", "agenda.json"), ("LECTURAS_ARCHIVO", "lecturas.json")):
            os.environ.setdefault(variable, str(BACKEND / "datos" / archivo))

    salida = Path(args.salida) if args.salida else None
    manejadores: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    manejadores[0].setLevel(logging.ERROR)
    if salida:
        salida.parent.mkdir(parents=True, exist_ok=True)
        manejadores.append(logging.FileHandler(salida.with_suffix(".log"), mode="w", encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, handlers=manejadores, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for ruidoso in ("httpx", "httpcore", "hpack", "google_genai"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)

    import app
    from app.services import pedidos
    from app.services import whatsapp_evolution as evolution

    codigo = Path(list(app.__path__)[0]).resolve().parent
    logging.getLogger("simular").info("Código usado: %s", codigo)
    print(f"Código usado: {codigo}", file=sys.stderr)
    cuentas = [c for c in (evolution.cuenta_por_instancia(i) for i in evolution.instancias_activas()) if c]
    if not cuentas:
        print("No hay ninguna cuenta de WhatsApp activa.")
        return 1
    todas: list[dict] = []
    for cuenta in cuentas:
        zona = pedidos.datos_restaurante(cuenta.restaurante_id).get("zona_horaria") or "America/Mexico_City"
        ahora = pedidos.ahora_local(zona)
        hoy = ahora.date().isoformat()
        grab = Grabacion(Path(args.ia) if args.ia else None, hoy)
        chats = chats_de_hoy(cuenta.restaurante_id, zona, hoy)
        _preparar(grab)   # Desde aquí la base queda en solo lectura
        if args.solo:
            chats = [c for c in chats if c["telefono"] in args.solo]
        print(f"{cuenta.instancia}: {len(chats)} chats con mensajes de hoy ({hoy}, {ahora.strftime('%H:%M')})", file=sys.stderr)

        if args.solo_historial:
            con_platicas = 0
            for n, chat in enumerate(chats, 1):
                try:
                    con_platicas += 1 if _solo_historial(cuenta, chat, zona) else 0
                except Exception as e:  # noqa: BLE001
                    print(f"  {chat['telefono']}: no se pudo ({e})", file=sys.stderr)
                if n % 20 == 0:
                    print(f"  {n} de {len(chats)}…", file=sys.stderr)
            grab.guardar()
            print(f"Pláticas de días anteriores guardadas: {con_platicas} de {len(chats)} chats las tienen → {args.ia}")
            continue

        hechas = 0

        def uno(chat: dict) -> dict:
            nonlocal hechas
            lectura = _leer_chat(cuenta, chat, grab)
            hechas += 1
            if hechas % 10 == 0:
                print(f"  {hechas} de {len(chats)}…", file=sys.stderr)
            return lectura

        with ThreadPoolExecutor(max_workers=max(1, args.hilos)) as grupo:
            lecturas = list(grupo.map(uno, chats))
        grab.guardar()
        todas += lecturas

    if args.solo_historial:
        return 0
    encabezado = (f"Simulación del {hoy} hecha a las {datetime.now().strftime('%H:%M:%S')} · {len(todas)} chats · "
                  f"código: {codigo}\n{_resumen(todas)}")
    texto = encabezado + "\n\n" + "\n\n".join(_texto_de(l) for l in todas) + "\n"
    if salida:
        salida.with_suffix(".txt").write_text(texto, encoding="utf-8")
        salida.with_suffix(".json").write_text(
            json.dumps({"dia": hoy, "hecho": datetime.now().isoformat(timespec="seconds"), "chats": todas},
                       ensure_ascii=False, default=str, indent=1), encoding="utf-8")
        print(f"{encabezado}\n→ {salida.with_suffix('.txt')}")
    else:
        print(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
