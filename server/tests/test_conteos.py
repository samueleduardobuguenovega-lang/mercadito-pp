"""Slice 4: motivos cerrados, conteo físico y kardex filtrable.

La idea que viene de las empresas grandes: el stock no se "edita", se explica.
Cada diferencia tiene un motivo (merma, robo, conteo) y cada movimiento queda en
el kardex con su costo y su documento.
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


def _producto(nombre, precio=1000, costo=600, stock=10):
    r = c.post("/api/productos", json={"nombre": nombre, "precio": precio,
                                       "precio_compra": costo, "stock": stock})
    assert r.status_code == 200, r.text
    return r.json()


def test_los_motivos_son_un_catalogo_cerrado():
    codigos = {m["codigo"] for m in c.get("/api/motivos").json()["motivos"]}
    assert {"compra", "venta", "merma", "robo", "conteo", "ajuste", "devolucion"} <= codigos
    p = _producto("Motivos 1")
    r = c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": 1,
                                         "motivo": "porque si"})
    assert r.status_code == 400
    assert "motivo" in r.text.lower()


def test_una_merma_no_puede_sumar_stock_ni_una_compra_restar():
    p = _producto("Motivos 2", stock=10)
    r = c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": 5, "motivo": "merma"})
    assert r.status_code == 400
    r = c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": -5, "motivo": "compra"})
    assert r.status_code == 400
    # La merma que resta sí pasa, y deja su costo para valorizar la pérdida
    r = c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": -2, "motivo": "merma"})
    assert r.status_code == 200 and r.json()["stock"] == 8
    mov = c.get("/api/movimientos", params={"producto_id": p["id"]}).json()[0]
    assert mov["motivo"] == "merma" and mov["costo_unitario"] == 600
    assert mov["valor"] == -1200


def test_conteo_fisico_deja_la_diferencia_como_movimiento():
    a = _producto("Conteo A", costo=1000, stock=10)
    b = _producto("Conteo B", costo=500, stock=7)
    r = c.post("/api/conteos", json={"notas": "Conteo de la tarde", "items": [
        {"producto_id": a["id"], "contado": 8},
        {"producto_id": b["id"], "contado": 7},
    ]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["unidades_sistema"] == 17 and d["unidades_contadas"] == 15
    assert d["diferencia"] == -2
    assert d["valor_diferencia"] == -2000          # 2 unidades menos a $1.000
    assert d["productos"][0]["diferencia"] == -2
    assert d["productos"][1]["diferencia"] == 0
    # El stock queda en lo contado y el kardex explica por qué bajó
    inv = c.get("/api/inventario", params={"buscar": "Conteo A"}).json()["filas"][0]
    assert inv["stock"] == 8
    movs = c.get("/api/movimientos", params={"producto_id": a["id"]}).json()
    assert movs[0]["motivo"] == "conteo" and movs[0]["cantidad"] == -2
    # Al producto sin diferencia no se le inventa un movimiento
    assert all(m["motivo"] != "conteo"
               for m in c.get("/api/movimientos", params={"producto_id": b["id"]}).json())


def test_el_conteo_sube_stock_cuando_hay_mas_de_lo_anotado():
    p = _producto("Conteo C", costo=300, stock=4)
    r = c.post("/api/conteos", json={"items": [{"producto_id": p["id"], "contado": 6}]})
    assert r.status_code == 200
    assert r.json()["diferencia"] == 2 and r.json()["valor_diferencia"] == 600
    assert c.get("/api/inventario", params={"buscar": "Conteo C"}).json()["filas"][0]["stock"] == 6


def test_conteo_vacio_o_con_producto_inexistente_se_rechaza():
    assert c.post("/api/conteos", json={"items": []}).status_code == 400
    assert c.post("/api/conteos", json={"items": [{"producto_id": 999999, "contado": 1}]}).status_code == 404


def test_listar_conteos_muestra_cuantos_tuvieron_diferencia():
    p = _producto("Conteo D", stock=5)
    c.post("/api/conteos", json={"items": [{"producto_id": p["id"], "contado": 5}]})
    lista = c.get("/api/conteos").json()["conteos"]
    assert lista[0]["lineas"] == 1
    assert lista[0]["con_diferencia"] == 0


def test_kardex_filtra_por_motivo_y_por_fecha():
    p = _producto("Kardex 1", stock=10)
    c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": 5, "motivo": "compra"})
    c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": -1, "motivo": "robo"})
    compras = c.get("/api/movimientos", params={"producto_id": p["id"], "motivo": "compra"}).json()
    assert len(compras) == 1 and compras[0]["cantidad"] == 5
    robos = c.get("/api/movimientos", params={"motivo": "robo"}).json()
    assert all(m["motivo"] == "robo" for m in robos) and len(robos) >= 1
    # Un rango que no incluye hoy no devuelve nada
    viejo = c.get("/api/movimientos", params={"producto_id": p["id"],
                                             "desde": "2020-01-01", "hasta": "2020-01-02"}).json()
    assert viejo == []


def test_el_kardex_dice_quien_lo_hizo():
    p = _producto("Kardex 2", stock=10)
    c.post("/api/movimientos", json={"producto_id": p["id"], "cantidad": 1, "motivo": "ajuste"})
    mov = c.get("/api/movimientos", params={"producto_id": p["id"]}).json()[0]
    assert mov["usuario"] == "dueno"


def test_todo_movimiento_usa_un_motivo_del_catalogo():
    """Guardia: si alguien escribe un motivo suelto, el kardex deja de ser confiable."""
    p = _producto("Kardex 3", precio=1000, costo=500, stock=5)
    v = c.post("/api/ventas", json={"pago": "efectivo",
                                    "items": [{"producto_id": p["id"], "cantidad": 1}]}).json()
    c.post(f"/api/ventas/{v['venta_id']}/anular")
    motivos = {m["motivo"] for m in c.get("/api/movimientos", params={"producto_id": p["id"]}).json()}
    assert motivos <= set(sa.MOTIVOS), f"motivos fuera del catálogo: {motivos - set(sa.MOTIVOS)}"
    assert "anulacion" in motivos
