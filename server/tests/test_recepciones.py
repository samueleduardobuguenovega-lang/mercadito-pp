"""Slice 3: recepción de mercadería por lote, con documento y costo promedio.

El caso real: llega el camión con 100 leches. Se recibe una vez, con la factura,
y el sistema sube las 100, deja el movimiento con su costo y recalcula cuánto
vale cada unidad mezclando lo viejo con lo nuevo.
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


def _producto(nombre, precio=1500, costo=0, stock=0):
    r = c.post("/api/productos", json={"nombre": nombre, "precio": precio,
                                       "precio_compra": costo, "stock": stock})
    assert r.status_code == 200, r.text
    return r.json()


def _proveedor(nombre):
    r = c.post("/api/proveedores", json={"nombre": nombre})
    assert r.status_code == 200, r.text
    return r.json()


def _recibir(items, **extra):
    cuerpo = {"items": items}
    cuerpo.update(extra)
    return c.post("/api/recepciones", json=cuerpo)


def test_recibir_cien_leches_en_una_sola_operacion():
    p = _producto("Leche entera 1L", precio=1300, stock=3)
    r = _recibir([{"producto_id": p["id"], "cantidad": 100, "costo_unitario": 900}],
                 documento="F-1001")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["recepcion"]["unidades"] == 100
    assert d["recepcion"]["total_costo"] == 90000
    assert d["recepcion"]["documento"] == "F-1001"
    assert d["productos"][0]["stock"] == 103
    # El costo pasa a ser el de la compra porque antes no había costo cargado
    assert d["productos"][0]["costo_nuevo"] == 900
    inv = c.get("/api/inventario", params={"buscar": "Leche entera 1L"}).json()
    fila = inv["filas"][0]
    assert fila["stock"] == 103 and fila["precio_compra"] == 900
    assert fila["valor"] == 103 * 900


def test_deja_el_movimiento_compra_con_costo_y_documento():
    p = _producto("Yogur natural", precio=800, stock=0)
    r = _recibir([{"producto_id": p["id"], "cantidad": 12, "costo_unitario": 500}],
                 documento="F-2002")
    assert r.status_code == 200
    movs = c.get("/api/movimientos", params={"producto_id": p["id"]}).json()
    compra = next(m for m in movs if m["motivo"] == "compra")
    assert compra["cantidad"] == 12
    assert compra["costo_unitario"] == 500
    assert compra["documento"] == "F-2002"


def test_costo_promedio_ponderado():
    # 10 unidades a $1.000 + 10 a $2.000 dan $1.500
    p = _producto("Café 250g", precio=3000, costo=1000, stock=10)
    r = _recibir([{"producto_id": p["id"], "cantidad": 10, "costo_unitario": 2000}])
    assert r.status_code == 200, r.text
    d = r.json()["productos"][0]
    assert d["costo_anterior"] == 1000 and d["costo_nuevo"] == 1500
    # 20 a $1.500 + 30 a $1.750 => 1650
    r2 = _recibir([{"producto_id": p["id"], "cantidad": 30, "costo_unitario": 1750}])
    assert r2.json()["productos"][0]["costo_nuevo"] == 1650


def test_sin_costo_no_toca_el_costo_que_ya_habia():
    p = _producto("Té en saquitos", precio=900, costo=600, stock=5)
    r = _recibir([{"producto_id": p["id"], "cantidad": 5}])
    assert r.status_code == 200
    assert r.json()["productos"][0]["costo_nuevo"] == 600


def test_un_solo_documento_para_varios_productos():
    prov = _proveedor("Distribuidora Andina")
    a = _producto("Azúcar 1kg", precio=1200)
    b = _producto("Arroz 1kg", precio=1400)
    r = _recibir([{"producto_id": a["id"], "cantidad": 20, "costo_unitario": 800},
                  {"producto_id": b["id"], "cantidad": 15, "costo_unitario": 950}],
                 proveedor_id=prov["id"], documento="G-777", notas="Camión de la mañana")
    assert r.status_code == 200, r.text
    d = r.json()["recepcion"]
    assert d["unidades"] == 35
    assert d["total_costo"] == 20 * 800 + 15 * 950
    assert d["proveedor"] == "Distribuidora Andina"
    assert len(d["lineas"]) == 2
    # El producto queda asociado a quien lo trajo
    inv = c.get("/api/inventario", params={"buscar": "Azúcar 1kg"}).json()["filas"][0]
    assert inv["proveedor"] == "Distribuidora Andina"


def test_el_mismo_producto_en_dos_lineas_se_suma():
    p = _producto("Galletas surtidas", precio=1000)
    r = _recibir([{"producto_id": p["id"], "cantidad": 10, "costo_unitario": 400},
                  {"producto_id": p["id"], "cantidad": 10, "costo_unitario": 600}])
    assert r.status_code == 200
    d = r.json()["recepcion"]
    assert d["unidades"] == 20 and len(d["lineas"]) == 1
    assert d["lineas"][0]["cantidad"] == 20
    assert d["lineas"][0]["costo_unitario"] == 500


def test_no_se_recibe_dos_veces_el_mismo_documento_del_mismo_proveedor():
    prov = _proveedor("Proveedor Documentos")
    p = _producto("Fideos 400g", precio=900)
    assert _recibir([{"producto_id": p["id"], "cantidad": 5, "costo_unitario": 500}],
                    proveedor_id=prov["id"], documento="BOLETA-9").status_code == 200
    r = _recibir([{"producto_id": p["id"], "cantidad": 5, "costo_unitario": 500}],
                 proveedor_id=prov["id"], documento="boleta-9")
    assert r.status_code == 409
    # El mismo documento de otro proveedor sí entra: cada uno numera a su manera
    otro = _proveedor("Otro Proveedor Documentos")
    assert _recibir([{"producto_id": p["id"], "cantidad": 1, "costo_unitario": 500}],
                    proveedor_id=otro["id"], documento="BOLETA-9").status_code == 200


def test_recepcion_vacia_o_con_producto_inexistente_se_rechaza():
    assert _recibir([]).status_code == 400
    assert _recibir([{"producto_id": 999999, "cantidad": 1}]).status_code == 404
    p = _producto("Azúcar flor", precio=800)
    assert _recibir([{"producto_id": p["id"], "cantidad": 0}]).status_code == 422


def test_listar_y_ver_una_recepcion():
    p = _producto("Harina 1kg", precio=1100)
    creada = _recibir([{"producto_id": p["id"], "cantidad": 8, "costo_unitario": 700}] * 1,
                      documento="H-1").json()["recepcion"]
    lista = c.get("/api/recepciones").json()["recepciones"]
    assert any(x["id"] == creada["id"] for x in lista)
    detalle = c.get(f"/api/recepciones/{creada['id']}").json()
    assert detalle["lineas"][0]["producto"] == "Harina 1kg"
    assert detalle["lineas"][0]["costo_nuevo"] == 700
    assert c.get("/api/recepciones/999999").status_code == 404


def test_la_venta_usa_el_costo_promedio_no_el_ultimo():
    p = _producto("Detergente 1L", precio=2500, costo=1000, stock=10)
    _recibir([{"producto_id": p["id"], "cantidad": 10, "costo_unitario": 2000}])
    fila = c.get("/api/inventario", params={"buscar": "Detergente 1L"}).json()["filas"][0]
    assert fila["precio_compra"] == 1500
    assert fila["margen_unidad"] == 2500 - 1500
