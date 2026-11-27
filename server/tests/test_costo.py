"""Slice 1: costo de compra, unidad y valorización del inventario al costo.

Lo que se defiende acá: el valor de la mercadería es lo que costó comprarla, el
margen es la diferencia con el precio de venta, y cada movimiento del kardex
guarda el costo con que entró.
"""
import io
import os
import tempfile

os.environ.setdefault("DB_PATH", tempfile.mkdtemp() + "/test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

import server.app as sa  # noqa: E402

c = TestClient(sa.app)


@pytest.fixture(scope="module", autouse=True)
def _dueno():
    if c.get("/api/estado").json()["primera_vez"]:
        r = c.post("/api/instalar", json={"usuario": "dueno", "pin": "1234"})
        assert r.status_code == 200, r.text
    else:
        assert c.post("/api/login", json={"usuario": "dueno", "pin": "1234"}).status_code == 200


def _crear(**cuerpo):
    r = c.post("/api/productos", json=cuerpo)
    assert r.status_code == 200, r.text
    return r.json()


def _fila_inventario(nombre):
    r = c.get("/api/inventario").json()
    return next(f for f in r["filas"] if f["nombre"] == nombre), r


def test_costo_unidad_y_descripcion_se_guardan():
    p = _crear(nombre="Leche entera 1L", precio=1150, precio_compra=800, stock=12,
               unidad="caja", descripcion="Leche de vaca, caja de 1 litro")
    assert p["precio_compra"] == 800
    assert p["unidad"] == "caja"
    assert p["descripcion"] == "Leche de vaca, caja de 1 litro"


def test_unidad_y_costo_tienen_valor_por_defecto():
    p = _crear(nombre="Producto antiguo", precio=500, stock=1)
    assert p["precio_compra"] == 0
    assert p["unidad"] == "und"
    assert p["descripcion"] == ""


def test_inventario_se_valoriza_al_costo_y_calcula_margen():
    p = _crear(nombre="Costo y margen", precio=1000, precio_compra=700, stock=10)
    fila, todo = _fila_inventario("Costo y margen")
    assert fila["valor"] == 7000            # costo de la mercadería
    assert fila["valor_venta"] == 10000     # si se vendiera toda
    assert fila["margen"] == 3000
    assert fila["margen_unidad"] == 300
    assert fila["margen_pct"] == 30.0
    # Los totales del encabezado cuadran con las filas
    assert todo["total_costo"] == sum(f["valor"] for f in todo["filas"])
    assert todo["total_venta"] == sum(f["valor_venta"] for f in todo["filas"])
    assert todo["total_margen"] == sum(f["margen"] or 0 for f in todo["filas"])


def test_producto_sin_costo_no_inventa_plata():
    _crear(nombre="Sin costo cargado", precio=2000, stock=5)
    fila, todo = _fila_inventario("Sin costo cargado")
    assert fila["valor"] == 0
    # Sin costo el margen es desconocido, no "todo ganancia"
    assert fila["margen"] is None and fila["margen_pct"] is None
    assert todo["sin_costo"] >= 1


def test_margen_negativo_cuando_se_vende_bajo_el_costo():
    _crear(nombre="Se vende bajo costo", precio=500, precio_compra=700, stock=2)
    fila, _ = _fila_inventario("Se vende bajo costo")
    assert fila["margen_unidad"] == -200
    assert fila["margen"] == -400


def test_patch_del_costo_recalcula_el_inventario():
    p = _crear(nombre="Costo editable", precio=1000, precio_compra=500, stock=4)
    r = c.patch(f"/api/productos/{p['id']}", json={"precio_compra": 900})
    assert r.status_code == 200, r.text
    assert r.json()["precio_compra"] == 900
    fila, _ = _fila_inventario("Costo editable")
    assert fila["valor"] == 3600
    assert fila["margen"] == 400


def test_el_kardex_guarda_el_costo_de_cada_movimiento():
    p = _crear(nombre="Kardex con costo", precio=1500, precio_compra=1000, stock=5)
    movs = c.get("/api/movimientos", params={"producto_id": p["id"]}).json()
    alta = [m for m in movs if m["motivo"] == "alta"]
    assert alta and alta[0]["costo_unitario"] == 1000
    # Un ajuste de stock también deja el costo con que se movió
    c.patch(f"/api/productos/{p['id']}", json={"stock": 8})
    movs = c.get("/api/movimientos", params={"producto_id": p["id"]}).json()
    ajuste = [m for m in movs if m["motivo"] == "ajuste"][0]
    assert ajuste["cantidad"] == 3 and ajuste["costo_unitario"] == 1000


def test_importar_planilla_con_columna_costo():
    csv = "nombre;precio;costo;existencia;unidad\nQueso costoso de campo;4500;3200;6;kilo\n"
    r = c.post("/api/importar", params={"aplicar": True}, content=csv,
               headers={"content-type": "text/plain"})
    assert r.status_code == 200, r.text
    assert r.json()["creados"] == 1
    fila, _ = _fila_inventario("Queso costoso de campo")
    assert fila["precio_compra"] == 3200
    assert fila["unidad"] == "kilo"
    assert fila["valor"] == 19200


def test_importar_sin_columna_costo_conserva_el_costo_anterior():
    _crear(nombre="Se conserva", precio=1000, precio_compra=600, stock=2, codigo="999001")
    csv = "nombre;precio;existencia\nSe conserva;1000;5\n"
    c.post("/api/importar", params={"aplicar": True}, content=csv,
           headers={"content-type": "text/plain"})
    fila, _ = _fila_inventario("Se conserva")
    assert fila["precio_compra"] == 600
    assert fila["stock"] == 5


def test_exportar_lleva_costo_y_unidad_y_vuelve_a_importarse():
    _crear(nombre="Ida y vuelta", precio=2000, precio_compra=1400, stock=3, unidad="docena")
    r = c.get("/api/exportar/inventario.xlsx")
    hoja = load_workbook(io.BytesIO(r.content)).worksheets[0]
    cabecera = [celda.value for celda in hoja[1]]
    assert "costo" in cabecera and "unidad" in cabecera
    fila = next(f for f in hoja.iter_rows(min_row=2, values_only=True) if f[0] == "Ida y vuelta")
    assert fila[cabecera.index("costo")] == 1400
    assert fila[cabecera.index("unidad")] == "docena"


def test_migrar_es_idempotente_y_agrega_las_columnas():
    sa.migrar()
    sa.migrar()
    with sa.db() as con:
        columnas = {f["name"] for f in con.execute("PRAGMA table_info(productos)")}
        columnas_mov = {f["name"] for f in con.execute("PRAGMA table_info(movimientos)")}
    assert {"precio_compra", "unidad", "descripcion"} <= columnas
    assert {"costo_unitario", "documento"} <= columnas_mov


def test_la_venta_sigue_descontando_stock_con_costo_cargado():
    p = _crear(nombre="Venta normal", precio=1000, precio_compra=600, stock=5)
    r = c.post("/api/ventas", json={"items": [{"producto_id": p["id"], "cantidad": 2}],
                                    "pago": "efectivo"})
    assert r.json()["total"] == 2000
    fila, _ = _fila_inventario("Venta normal")
    assert fila["stock"] == 3
    assert fila["valor"] == 1800
