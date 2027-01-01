"""Qué cuenta como "la misma comida" (firma), cuándo un pedido todavía se puede cambiar y cómo se dice qué cambió."""
from types import SimpleNamespace

import pytest

from app.services import pedidos

PLATILLOS = {
    "p-chile": ("Chile relleno", "GUISADO"), "p-crema": ("Pechuga en crema", "GUISADO"),
    "p-consome": ("Consomé", "SOPA"), "p-estrellita": ("Sopa de estrellita", "SOPA"),
    "p-arroz": ("Arroz", "ARROZ"), "p-espagueti": ("Espagueti", "ARROZ"), "p-naranja": ("Agua de naranja", "BEBIDA_DIA"),
    "p-asada": ("Pechuga asada", "CARTA"), "p-agua-extra": ("Agua extra", "GUARNICION"), "p-cubiertos": ("Cubiertos", "CARTA"),
}
TIEMPOS = {"SOPA": "t-sopa", "ARROZ": "t-arroz", "GUISADO": "t-guisado", "BEBIDA_DIA": "t-agua"}
CATALOGO = {
    "platillos": [{"id": i, "nombre": n, "categoria": c} for i, (n, c) in PLATILLOS.items() if c in ("CARTA", "GUARNICION")],
    "paquetes": [{"id": "pq-corrida", "nombre": "Comida corrida", "tiempos": [
        {"id": t, "nombre": c.title(), "categoria": c,
         "opciones": [{"id": i, "nombre": n} for i, (n, cat) in PLATILLOS.items() if cat == c]}
        for c, t in TIEMPOS.items()]}],
}


class Tabla:
    """Imita lo mínimo de supabase.table(...) sobre una lista de filas en memoria (solo lectura)."""

    def __init__(self, filas):
        self.filas, self._filtros = filas, []

    def select(self, *a):
        return self

    def eq(self, campo, valor):
        self._filtros.append(lambda f: f.get(campo) == valor)
        return self

    def limit(self, n):
        return self

    def execute(self):
        return SimpleNamespace(data=[f for f in self.filas if all(c(f) for c in self._filtros)])


def _corrida_guardada(fila, opciones, cantidad=1, notas=None, cocina="PENDIENTE", pedido="p1"):
    """Una comida corrida como queda en la base: su renglón en pedido_paquetes y un platillo por cada tiempo."""
    paquete = {"id": fila, "pedido_id": pedido, "paquete_id": "pq-corrida", "cantidad": cantidad, "notas": notas}
    items = [{
        "id": f"{fila}-{o}", "pedido_id": pedido, "pedido_paquete_id": fila, "platillo_id": o, "cantidad": cantidad,
        "estado_preparacion": cocina if PLATILLOS[o][1] == "GUISADO" else "LISTO",
        "modificadores_json": {"notas": notas, "modificadores": [], "paquete": "Comida corrida"},
        "platillos": {"nombre": PLATILLOS[o][0], "categoria": PLATILLOS[o][1]},
    } for o in opciones]
    return paquete, items


def _suelto_guardado(fila, platillo, cantidad=1, notas=None, estado="PENDIENTE", pedido="p1"):
    return {"id": fila, "pedido_id": pedido, "pedido_paquete_id": None, "platillo_id": platillo, "cantidad": cantidad,
            "estado_preparacion": estado, "modificadores_json": {"notas": notas, "modificadores": []},
            "platillos": {"nombre": PLATILLOS[platillo][0], "categoria": PLATILLOS[platillo][1]}}


def _base(monkeypatch, corridas=(), sueltos=(), estado="RECIBIDO", notas=None):
    datos = {
        "pedidos": [{"id": "p1", "estado": estado, "sede_id": "s-acme", "hora_entrega_programada": None,
                     "cliente_nombre": "Berta", "cliente_telefono": "5215511111111", "notas": notas, "created_at": None}],
        "pedido_paquetes": [c[0] for c in corridas],
        "items_pedido": [i for c in corridas for i in c[1]] + list(sueltos),
    }
    monkeypatch.setattr(pedidos.supabase, "table", lambda nombre: Tabla(datos[nombre]))
    return datos


def _corrida_cotizada(opciones, cantidad=1, notas=None):
    return {"tipo": "PAQUETE", "paquete_id": "pq-corrida", "nombre": "Comida corrida", "cantidad": cantidad, "notas": notas,
            "selecciones": [{"tiempo_id": TIEMPOS[PLATILLOS[o][1]], "platillo_id": o, "nombre": PLATILLOS[o][0]} for o in opciones]}


def _suelto_cotizado(platillo, cantidad=1, notas=None):
    return {"tipo": "PLATILLO", "platillo_id": platillo, "nombre": PLATILLOS[platillo][0], "cantidad": cantidad, "notas": notas}


def _firma(*lineas):
    return pedidos.firma_de_cotizacion({"lineas": list(lineas)})


CHILE = ["p-chile", "p-consome", "p-arroz", "p-naranja"]
CREMA = ["p-crema", "p-consome", "p-arroz", "p-naranja"]


# --- Firma: sumada por comida ---

def test_firma_igual_agrupada_o_separada():
    # La IA una vez dice "2 iguales" y otra "1 + 1": es la misma comida y el pedido no se debe rehacer
    assert _firma(_corrida_cotizada(CHILE, 2)) == _firma(_corrida_cotizada(CHILE), _corrida_cotizada(list(reversed(CHILE))))
    assert _firma(_suelto_cotizado("p-asada", 2)) == _firma(_suelto_cotizado("p-asada"), _suelto_cotizado("p-asada"))
    assert _firma(_corrida_cotizada(CHILE), _suelto_cotizado("p-asada")) == _firma(_suelto_cotizado("p-asada"), _corrida_cotizada(CHILE))
    # Lo que sí es otra comida sigue dando otra firma
    assert _firma(_corrida_cotizada(CHILE, 2)) != _firma(_corrida_cotizada(CHILE))
    assert _firma(_corrida_cotizada(CHILE, 2)) != _firma(_corrida_cotizada(CHILE), _corrida_cotizada(CREMA))
    assert _firma(_corrida_cotizada(CHILE)) != _firma(_corrida_cotizada(["p-chile", "p-estrellita", "p-arroz", "p-naranja"]))


@pytest.mark.parametrize("notas, guarnicion", [
    ("Con frijoles en vez de arroz", "frijoles"),
    ("Para Beto; con frijoles en lugar de arroz", "frijoles"),
    ("Frijoles en vez de arroz o espagueti.", "frijoles"),
    ("Con ensalada en vez de arroz", "ensalada"),
    ("Pide ensalada en lugar del espagueti; sin crema", "ensalada"),
    ("Verduras al vapor en vez de arroz", "verduras"),
    ("Lleva: consomé, arroz y agua", None),          # Es lo de siempre, no un cambio
    ("Con frijoles", None),                          # Sin "en vez de" no se sabe si es extra
    ("Arroz en lugar de consomé", None),             # Lo que cambió fue la sopa, no la guarnición
    ("Espagueti en vez de arroz", None),             # Eso ya va en la opción elegida
    ("Sin frijoles", None), ("", None), (None, None),
])
def test_guarnicion_cambiada(notas, guarnicion):
    assert pedidos.guarnicion_cambiada(notas) == guarnicion


def test_firma_cuenta_la_guarnicion_cambiada():
    sin_arroz = ["p-chile", "p-consome", "p-naranja"]
    frijoles = _firma(_corrida_cotizada(sin_arroz, notas="Con frijoles en vez de arroz"))
    assert frijoles != _firma(_corrida_cotizada(sin_arroz))                      # Antes eran "lo mismo" y se perdía
    assert frijoles == _firma(_corrida_cotizada(sin_arroz, notas="con frijoles en lugar de arroz; para Beto"))
    assert frijoles != _firma(_corrida_cotizada(sin_arroz, notas="Con ensalada en vez de arroz"))
    # La redacción de lo demás no cambia la firma
    assert _firma(_suelto_cotizado("p-asada", notas="Lleva: consomé, arroz y agua")) == \
        _firma(_suelto_cotizado("p-asada", notas="Lleva consomé y arroz, con agua"))
    assert _firma(_suelto_cotizado("p-asada", notas="Con ensalada en vez de arroz")) != _firma(_suelto_cotizado("p-asada"))


def test_nota_de_frijoles_ya_guardada_da_la_misma_firma(monkeypatch):
    # Guardado como "2 iguales" con su nota; la IA ahora lo lee como "1 + 1": sigue siendo el mismo pedido
    sin_arroz = ["p-chile", "p-consome", "p-naranja"]
    _base(monkeypatch, corridas=[_corrida_guardada("pp1", sin_arroz, cantidad=2, notas="Con frijoles en vez de arroz")],
          sueltos=[_suelto_guardado("i9", "p-agua-extra", estado="LISTO")])
    nota = "Con frijoles en vez de arroz"
    leido = {"lineas": [_corrida_cotizada(sin_arroz, notas=nota), _suelto_cotizado("p-agua-extra"),
                        _corrida_cotizada(sin_arroz, notas=f"Para Cris; {nota}")]}
    assert pedidos.guardado("p1")["firma"] == pedidos.firma_de_cotizacion(leido)
    sin_nota = {"lineas": [_corrida_cotizada(sin_arroz, 2), _suelto_cotizado("p-agua-extra")]}
    assert pedidos.guardado("p1")["firma"] != pedidos.firma_de_cotizacion(sin_nota)


def test_guardado_trae_las_lineas(monkeypatch):
    _base(monkeypatch, corridas=[_corrida_guardada("pp1", CREMA, cantidad=2, cocina="PEDIDO")],
          sueltos=[_suelto_guardado("i8", "p-asada", notas="Lleva: consomé y agua"), _suelto_guardado("i9", "p-agua-extra", estado="LISTO")])
    guardado = pedidos.guardado("p1")
    assert guardado["cliente_nombre"] == "Berta" and guardado["sede_id"] == "s-acme"   # Lo de siempre sigue viniendo
    por_fila = {l["fila"]: l for l in guardado["lineas"]}
    assert set(por_fila) == {"pp1", "i8", "i9"}
    corrida = por_fila["pp1"]
    assert corrida["cantidad"] == 2 and corrida["texto"] == "Pechuga en crema con arroz" and corrida["estado"] == "PEDIDO"
    assert por_fila["i8"]["texto"] == "Pechuga asada" and por_fila["i8"]["estado"] == "PENDIENTE"
    assert por_fila["i8"]["notas"] == "Lleva: consomé y agua"
    assert por_fila["i9"]["texto"] == "Agua extra" and por_fila["i9"]["estado"] is None   # No se cocina
    # La clave de cada renglón es la misma que sale de cotizarlo
    cotizadas = pedidos.lineas_de_cotizacion({"lineas": [_corrida_cotizada(CREMA, 2), _suelto_cotizado("p-asada"),
                                                         _suelto_cotizado("p-agua-extra")]}, CATALOGO)
    assert sorted(l["clave"] for l in cotizadas) == sorted(l["clave"] for l in guardado["lineas"])
    assert [l["texto"] for l in cotizadas] == ["Pechuga en crema con arroz", "Pechuga asada", "Agua extra"]


def test_pedido_que_no_existe(monkeypatch):
    _base(monkeypatch)
    assert pedidos.guardado("otro") is None and not pedidos.se_puede_cambiar("otro")


# --- ¿Todavía se puede cambiar? ---

def test_pedido_solo_de_extras_sigue_cambiable(monkeypatch):
    # No lleva nada que cocinar: nace con todo LISTO y el pedido en LISTO. Antes el bot ya no lo tocaba y lo que la
    # clienta pidió después se perdía (pedido #39 del 18/11)
    _base(monkeypatch, sueltos=[_suelto_guardado("i1", "p-agua-extra", estado="LISTO"),
                                 _suelto_guardado("i2", "p-cubiertos", estado="LISTO")], estado="LISTO")
    assert pedidos.se_puede_cambiar("p1")


@pytest.mark.parametrize("cocina, estado, se_puede", [
    ("PENDIENTE", "RECIBIDO", True),
    ("PENDIENTE", "PREPARANDO", True),    # La sopa y el agua nacen LISTO: el pedido dice PREPARANDO sin que cocina sepa nada
    ("PEDIDO", "PREPARANDO", False),      # La dueña ya tocó "Ya lo pedí"
    ("LISTO", "LISTO", False),            # Ya está empacado
    ("PENDIENTE", "ENTREGADO", False),
    ("PENDIENTE", "CANCELADO", False),
])
def test_se_puede_cambiar_segun_lo_que_ya_se_pidio_a_cocina(monkeypatch, cocina, estado, se_puede):
    _base(monkeypatch, corridas=[_corrida_guardada("pp1", CHILE, cocina=cocina)],
          sueltos=[_suelto_guardado("i9", "p-agua-extra", estado="LISTO")], estado=estado)
    assert pedidos.se_puede_cambiar("p1") is se_puede


def test_un_solo_platillo_pedido_cierra_todo_el_pedido(monkeypatch):
    _base(monkeypatch, corridas=[_corrida_guardada("pp1", CHILE)], sueltos=[_suelto_guardado("i8", "p-asada", estado="PEDIDO")])
    assert not pedidos.se_puede_cambiar("p1")


# --- Qué cambió, para el aviso ---

def _cotizadas(*lineas):
    return pedidos.lineas_de_cotizacion({"lineas": list(lineas)}, CATALOGO)


def test_diferencia_dice_que_se_quita_y_que_se_agrega(monkeypatch):
    _base(monkeypatch, corridas=[_corrida_guardada("pp1", ["p-chile", "p-consome", "p-naranja"])])
    guardadas = pedidos.guardado("p1")["lineas"]
    assert pedidos.diferencia(guardadas, _cotizadas(_corrida_cotizada(CREMA))) == \
        "quita 1 Chile relleno / agrega 1 Pechuga en crema con arroz"
    assert pedidos.diferencia(guardadas, _cotizadas(_corrida_cotizada(["p-chile", "p-consome", "p-naranja"]))) == ""
    # Solo agrega (lo demás sigue igual) y solo quita
    mas = _cotizadas(_corrida_cotizada(["p-chile", "p-consome", "p-naranja"]), _suelto_cotizado("p-agua-extra", 2))
    assert pedidos.diferencia(guardadas, mas) == "agrega 2 Agua extra"
    assert pedidos.diferencia(mas, guardadas) == "quita 2 Agua extra"


def test_diferencia_cuenta_por_comida_y_no_lleva_punto_y_coma():
    antes = _cotizadas(_corrida_cotizada(CHILE, 3), _suelto_cotizado("p-asada"))
    ahora = _cotizadas(_corrida_cotizada(CHILE), _suelto_cotizado("p-asada"), _corrida_cotizada(CHILE),
                       _corrida_cotizada(["p-crema", "p-consome", "p-naranja"], notas="Para Beto; con frijoles en vez de arroz"))
    texto = pedidos.diferencia(antes, ahora)
    assert texto == "quita 1 Chile relleno con arroz / agrega 1 Pechuga en crema con frijoles"
    assert ";" not in texto


def test_diferencia_si_solo_cambia_la_sopa_lo_dice():
    antes = _cotizadas(_corrida_cotizada(CHILE))
    ahora = _cotizadas(_corrida_cotizada(["p-chile", "p-estrellita", "p-arroz", "p-naranja"]))
    assert pedidos.diferencia(antes, ahora) == \
        "quita 1 Chile relleno con arroz (consomé) / agrega 1 Chile relleno con arroz (sopa de estrellita)"
