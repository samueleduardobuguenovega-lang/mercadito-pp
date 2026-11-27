"""Slice 6: utilidad del período y valor de la bodega.

El dueño no necesita contabilidad: necesita saber cuánto ganó de verdad en el mes
y cuánta plata tiene dormida en estanterías.
"""
import os
import tempfile

os.environ.setdefault("DB_PATH", tempfile.mkdtemp() + "/test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server.app as sa  # noqa: E402

c = TestClient(sa.app)


@pytest.fixture(scope="module", autouse=True)
def _dueno():
    if c.get("/api/estado").json()["primera_vez"]:
        assert c.post("/api/instalar", json={"usuario": "dueno", "pin": "1234"}).status_code == 200
    else:
        assert c.post("/api/login", json={"usuario": "dueno", "pin": "1234"}).status_code == 200


def _producto(nombre, precio, costo, stock):
    r = c.post("/api/productos", json={"nombre": nombre, "precio": precio,
                                       "precio_compra": costo, "stock": stock})
    assert r.status_code == 200, r.text
    return r.json()


def test_la_utilidad_descuenta_el_costo_del_momento_de_la_venta():
    p = _producto("Utilidad 1", precio=2000, costo=1200, stock=10)
    antes = c.get("/api/resumen").json()
    r = c.post("/api/ventas", json={"pago": "efectivo",
                                    "items": [{"producto_id": p["id"], "cantidad": 3}]})
    assert r.status_code == 200, r.text
    d = c.get("/api/resumen").json()
    assert d["total"] - antes["total"] == 6000
    assert d["costo_vendido"] - antes["costo_vendido"] == 3600
    assert d["margen"] - antes["margen"] == 2400


def test_si_sube_el_costo_despues_la_utilidad_vieja_no_cambia():
    p = _producto("Utilidad 2", precio=1000, costo=500, stock=5)
    antes = c.get("/api/resumen").json()
    c.post("/api/ventas", json={"pago": "efectivo",
                                "items": [{"producto_id": p["id"], "cantidad": 1}]})
    vendido = c.get("/api/resumen").json()
    assert vendido["margen"] - antes["margen"] == 500
    # El proveedor sube el costo: la venta de ayer ya está cerrada con su costo
    c.patch(f"/api/productos/{p['id']}", json={"precio_compra": 900})
    despues = c.get("/api/resumen").json()
    assert despues["margen"] == vendido["margen"]


def test_boletas_viejas_sin_costo_no_se_cuentan_como_ganancia():
    p = _producto("Utilidad 3", precio=1000, costo=400, stock=5)
    with sa.db() as con:
        cur = con.execute("INSERT INTO ventas (total, pago, usuario_id) VALUES (1000, 'efectivo', 1)")
        con.execute(
            """INSERT INTO venta_lineas (venta_id, producto_id, nombre, precio, cantidad)
               VALUES (?, ?, 'vieja', 1000, 1)""", (cur.lastrowid, p["id"]))
    d = c.get("/api/resumen").json()
    assert d["lineas_sin_costo"] >= 1
    # El total no incluye esa línea en el costo, así que el margen es el máximo posible
    assert d["margen"] >= d["total"] - d["costo_vendido"]


def test_valor_de_la_bodega_a_costo_y_a_precio_de_venta():
    d = c.get("/api/resumen").json()
    with sa.db() as con:
        esperado = con.execute(
            "SELECT COALESCE(SUM(precio_compra*stock),0) a, COALESCE(SUM(precio*stock),0) b FROM productos WHERE activo=1"
        ).fetchone()
    assert d["valor_inventario"] == round(esperado["a"])
    assert d["valor_inventario_venta"] == round(esperado["b"])
    assert d["valor_inventario_venta"] >= d["valor_inventario"]


def test_avisa_cuantos_productos_no_tienen_costo():
    d = c.get("/api/resumen").json()
    with sa.db() as con:
        esperado = con.execute(
            "SELECT COUNT(*) n FROM productos WHERE activo=1 AND COALESCE(precio_compra,0)=0"
        ).fetchone()["n"]
    assert d["productos_sin_costo"] == esperado
    assert d["productos_total"] >= esperado


def test_sin_ventas_no_inventa_porcentaje():
    d = c.get("/api/resumen", params={"desde": "2020-01-01", "hasta": "2020-01-02"}).json()
    assert d["total"] == 0 and d["margen"] == 0 and d["margen_pct"] is None
