from datetime import date
from decimal import Decimal

from conftest import fila_movimiento
from pe_conciliador.auditar import auditar, buscar_tc
from pe_conciliador.config import REGLAS_DEFECTO
from pe_conciliador.normalizar import normalizar_fila

TC = {date(2026, 1, d): (Decimal("3.700"), Decimal("3.710")) for d in (12, 13, 14, 15, 16)}


def correr(*filas, tc=TC):
    movs = [normalizar_fila(i + 2, f) for i, f in enumerate(filas)]
    return auditar(movs, dict(REGLAS_DEFECTO), tc)


def reglas_de(hallazgos):
    return [h.regla for h in hallazgos]


def test_fila_limpia_sin_hallazgos():
    assert correr(fila_movimiento()) == []


def test_duplicado_exacto_con_normalizacion():
    a = fila_movimiento(id_origen="X1")
    b = fila_movimiento(id_origen="X1", serie_numero="f123-000100", contraparte="PROVEEDOR UNO SAC",
                        fecha_emision="13/01/2026")
    h = correr(a, b)
    assert reglas_de(h) == ["duplicado_exacto"]
    assert h[0].linea_origen == 3 and h[0].lineas_relacionadas == (2,)


def test_distinto_id_origen_no_es_duplicado():
    assert correr(fila_movimiento(id_origen="A"), fila_movimiento(id_origen="B")) == []


def test_posible_duplicado_fecha_cercana_y_desdoblamiento():
    h = correr(fila_movimiento(), fila_movimiento(fecha_emision="2026-01-15", fecha_contable="2026-01-15"))
    assert reglas_de(h) == ["duplicado_posible"]
    h = correr(fila_movimiento(), fila_movimiento(cantidad="1", monto="-50.00", monto_pen="-50.00"))
    assert reglas_de(h) == ["desdoblamiento"] and h[0].severidad == "info"


def test_ingreso_y_egreso_mismo_documento_es_reversa():
    h = correr(fila_movimiento(), fila_movimiento(tipo_movimiento="INGRESO", monto="100.00", monto_pen="100.00"))
    assert "duplicado_exacto" not in reglas_de(h)


def test_posible_duplicado_sin_comprobante():
    base = dict(tipo_comprobante="00", serie_numero="")
    assert reglas_de(correr(fila_movimiento(**base), fila_movimiento(**base))) == ["duplicado_posible"]


def test_monto_inconsistente_y_redondeo_cantidad_precio():
    assert reglas_de(correr(fila_movimiento(monto="-110.00", monto_pen="-110.00"))) == ["monto_inconsistente"]
    h = correr(fila_movimiento(monto="-100.02", monto_pen="-100.02"))
    assert reglas_de(h) == ["redondeo"]


def test_signo_invertido():
    assert reglas_de(correr(fila_movimiento(monto="100.00", monto_pen="100.00"))) == ["signo_invertido"]


def test_nota_de_credito_no_valida_signo():
    f = fila_movimiento(tipo_comprobante="07", serie_numero="F123-5", monto="100.00", monto_pen="100.00")
    assert correr(f) == []


def test_ruc_no_aplica_a_exterior_ni_a_dni():
    ext = fila_movimiento(tipo_comprobante="00", serie_numero="", tipo_doc_contraparte="0", doc_contraparte="")
    dni = fila_movimiento(tipo_comprobante="03", serie_numero="B123-9", tipo_doc_contraparte="1",
                          doc_contraparte="12345678", fecha_emision="2026-01-14", contraparte="Otro")
    assert correr(ext, dni) == []


def test_factura_a_dni_y_boleta_alta_sin_documento():
    f1 = fila_movimiento(tipo_doc_contraparte="1", doc_contraparte="12345678")
    f2 = fila_movimiento(tipo_comprobante="03", serie_numero="B001-1", tipo_doc_contraparte="0",
                         doc_contraparte="", cantidad="1", precio_unitario="850.00", monto="-850.00",
                         monto_pen="-850.00", contraparte="Otro")
    assert reglas_de(correr(f1)) == ["doc_incoherente"]
    assert reglas_de(correr(f2)) == ["doc_incoherente"]


def usd(**kw):
    base = dict(moneda="USD", cantidad="10", precio_unitario="10.00", monto="-100.00", monto_pen="-371.00")
    base.update(kw)
    return fila_movimiento(**base)


def test_tc_exacto_usa_venta_en_egreso():
    assert correr(usd()) == []  # 100 x 3.710 = 371.00


def test_tc_ingreso_usa_compra():
    f = usd(tipo_movimiento="INGRESO", monto="100.00", monto_pen="370.00")
    assert correr(f) == []


def test_redondeo_y_descuadre_tc():
    assert reglas_de(correr(usd(monto_pen="-371.03"))) == ["redondeo"]
    h = correr(usd(monto_pen="-380.00"))
    assert reglas_de(h) == ["descuadre_tc"] and h[0].severidad == "alta"


def test_tc_arrastrado_y_faltante():
    sabado = usd(fecha_emision="2026-01-17", fecha_contable="2026-01-17")  # sábado -> TC del viernes 16
    assert reglas_de(correr(sabado)) == ["tc_arrastrado"]
    lejano = usd(fecha_emision="2026-02-20", fecha_contable="2026-02-20")
    assert reglas_de(correr(lejano)) == ["tc_faltante"]


def test_tc_sin_emision_usa_contable():
    h = correr(usd(fecha_emision="", fecha_contable="2026-01-13"))
    assert reglas_de(h) == ["formato_fecha"]


def test_usd_sin_monto_pen_y_pen_sin_tc():
    assert "monto_pen_faltante" in reglas_de(correr(usd(monto_pen="")))
    assert correr(fila_movimiento(fecha_emision="2026-12-01", fecha_contable="2026-12-01")) == []


def test_buscar_tc_respeta_limite():
    assert buscar_tc(TC, date(2026, 1, 21), 5)[2] == date(2026, 1, 16)
    assert buscar_tc(TC, date(2026, 1, 22), 5) is None
