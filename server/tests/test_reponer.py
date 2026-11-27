"""Slice 5: punto de reorden y pantalla "Reponer".

La cuenta que hace un almacén profesional: si vendo 4 al día y el proveedor demora
5 días, tengo que pedir cuando me queden 20 (más el colchón de stock mínimo), no
cuando se acabe.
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


def _producto(nombre, precio=1500, costo=900, stock=10, minimo=0, **extra):
    cuerpo = {"nombre": nombre, "precio": precio, "precio_compra": costo,
              "stock": stock, "stock_minimo": minimo}
    cuerpo.update(extra)
    r = c.post("/api/productos", json=cuerpo)
    assert r.status_code == 200, r.text
    return r.json()


def _proveedor(nombre, plazo_entrega=5):
    r = c.post("/api/proveedores", json={"nombre": nombre, "plazo_entrega": plazo_entrega})
    assert r.status_code == 200, r.text
    return r.json()


def _vender_ayer(pid, cantidad, dias_atras=10):
    """Deja ventas históricas: la demanda se mide hacia atrás, no con lo de hoy."""
    with sa.db() as con:
        cur = con.execute(
            """INSERT INTO ventas (total, pago, usuario_id, creado_en)
               VALUES (0, 'efectivo', 1, datetime('now', ?))""", (f"-{dias_atras} days",))
        con.execute(
            """INSERT INTO venta_lineas (venta_id, producto_id, nombre, precio, cantidad)
               VALUES (?, ?, 'x', 1500, ?)""", (cur.lastrowid, pid, cantidad))


def _fila(pid):
    d = c.get("/api/reponer").json()
    return next((f for f in d["productos"] if f["id"] == pid), None)


def test_el_punto_de_reorden_usa_venta_diaria_por_plazo_mas_colchon():
    prov = _proveedor("Proveedor ROP", plazo_entrega=5)
    # 300 unidades en 30 días = 10 al día; plazo 5 días = 50; colchón 20 => ROP 70
    p = _producto("Fideos ROP", stock=100, minimo=20, proveedor_id=prov["id"])
    _vender_ayer(p["id"], 300)
    f = _fila(p["id"])
    assert f["venta_diaria"] == 10
    assert f["plazo"] == 5
    assert f["rop"] == 70
    # 100 en stock con ROP 70: todavía no hay que pedir
    assert f["urgente"] is False


def test_marca_urgente_cuando_el_stock_ya_esta_bajo_el_reorden():
    prov = _proveedor("Proveedor Urgente", plazo_entrega=3)
    p = _producto("Arroz ROP", stock=15, minimo=10, proveedor_id=prov["id"])
    _vender_ayer(p["id"], 60)      # 2 al día => ROP = 6 + 10 = 16
    f = _fila(p["id"])
    assert f["rop"] == 16
    assert f["urgente"] is True
    assert f["dias"] == 8          # 15 unidades a 2 por día
    assert f["pedir"] > 0


def test_sin_proveedor_el_plazo_es_cero_y_manda_el_colchon():
    p = _producto("Sin proveedor ROP", stock=2, minimo=5)
    f = _fila(p["id"])
    assert f["rop"] == 5 and f["plazo"] == 0
    assert f["urgente"] is True


def test_lo_que_no_se_vende_ni_tiene_colchon_no_aparece():
    p = _producto("Perfume caro ROP", stock=50, minimo=0)
    assert _fila(p["id"]) is None


def test_cuanto_pedir_cubre_plazo_mas_cobertura():
    prov = _proveedor("Proveedor Pedido", plazo_entrega=4)
    p = _producto("Aceite ROP", stock=10, minimo=5, costo=1000, proveedor_id=prov["id"])
    _vender_ayer(p["id"], 60)      # 2 al día
    f = _fila(p["id"])
    # objetivo = 2 * (4 + 15) + 5 = 43 ; pedir = 43 - 10 = 33
    assert f["objetivo"] == 43
    assert f["pedir"] == 33
    assert f["costo_reposicion"] == 33000


def test_el_resumen_cuenta_urgentes_y_costo_total():
    d = c.get("/api/reponer").json()
    assert d["urgentes"] == sum(1 for f in d["productos"] if f["urgente"])
    assert d["costo_total"] == sum(f["costo_reposicion"] for f in d["productos"])
    # Los urgentes van primero
    urgencias = [f["urgente"] for f in d["productos"]]
    assert urgencias == sorted(urgencias, reverse=True)


def test_el_plazo_sale_del_proveedor_del_producto():
    prov = _proveedor("Proveedor Lento", plazo_entrega=12)
    p = _producto("Harina ROP", stock=5, minimo=0, proveedor_id=prov["id"])
    _vender_ayer(p["id"], 30)      # 1 al día => ROP 12
    f = _fila(p["id"])
    assert f["plazo"] == 12 and f["rop"] == 12
