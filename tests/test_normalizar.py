from datetime import date
from decimal import Decimal

import pytest

from pe_conciliador.generar_datos import EMPRESAS
from pe_conciliador.normalizar import (ErrorFormato, digito_verificador_ruc, normalizar_contraparte,
                                       normalizar_fila, parsear_fecha, parsear_monto,
                                       separar_serie_numero, validar_documento)
from conftest import fila_movimiento


@pytest.mark.parametrize("texto", ["2026-01-05", "05/01/2026", "05-01-2026", " 2026-01-05 "])
def test_fecha_formatos_validos(texto):
    assert parsear_fecha(texto) == date(2026, 1, 5)


@pytest.mark.parametrize("texto", ["31/02/2026", "ayer", "2026/01/05", "2026-13-01"])
def test_fecha_invalida(texto):
    with pytest.raises(ErrorFormato):
        parsear_fecha(texto)


def test_fecha_vacia_es_none():
    assert parsear_fecha("") is None


@pytest.mark.parametrize("texto,esperado", [
    ("1234.56", "1234.56"), ("1,234.56", "1234.56"), ("1.234,56", "1234.56"), ("1234,56", "1234.56"),
    ("S/ 100", "100.00"), ("-1,234.56", "-1234.56"), ("(50.00)", "-50.00"), ("1.234.567", "1234567.00"),
    ("0.125", "0.13"),
])
def test_monto_validos(texto, esperado):
    assert parsear_monto(texto) == Decimal(esperado)


@pytest.mark.parametrize("texto", ["12,34,56", "1,234", "abc", "1.2.3,4", "12."])
def test_monto_ambiguo_o_malformado(texto):
    with pytest.raises(ErrorFormato):
        parsear_monto(texto)


def test_contraparte_normalizada():
    assert normalizar_contraparte("Distribuidora  Andina S.A.C.") == "DISTRIBUIDORA ANDINA"
    assert normalizar_contraparte("distribuidora andina SAC") == "DISTRIBUIDORA ANDINA"
    assert normalizar_contraparte("Pacífico E.I.R.L.") == "PACIFICO"
    assert normalizar_contraparte("Tecnologías Altiplano S.A.") == "TECNOLOGIAS ALTIPLANO"


def test_serie_numero_sin_ceros():
    assert separar_serie_numero("f001-00012") == ("F001", "12")
    assert separar_serie_numero("F001 - 12") == ("F001", "12")
    assert separar_serie_numero("F001-00000000") == ("F001", "0")
    with pytest.raises(ErrorFormato):
        separar_serie_numero("F001/12")


def test_ruc_sinteticos_son_validos():
    for _, tipo, ruc in EMPRESAS:
        assert validar_documento(tipo, ruc) is None


def test_ruc_digito_incorrecto():
    ruc = EMPRESAS[0][2]
    malo = ruc[:10] + str((int(ruc[10]) + 1) % 10)
    assert validar_documento("6", malo)[0] == "ruc_invalido"
    assert digito_verificador_ruc(ruc[:10]) == int(ruc[10])


def test_documentos_por_tipo():
    assert validar_documento("1", "12345678") is None
    assert validar_documento("1", "1234567")[0] == "doc_formato"
    assert validar_documento("7", "AB123456") is None
    assert validar_documento("0", "") is None  # no domiciliado: no se valida


def test_fila_valida_no_tiene_problemas():
    m = normalizar_fila(2, fila_movimiento())
    assert m.problemas == []
    assert m.serie == "F123" and m.numero == "100"
    assert m.monto == Decimal("-100.00")


def test_fila_con_varios_problemas():
    m = normalizar_fila(2, fila_movimiento(fecha_emision="ayer", moneda="EUR", tipo_doc_contraparte="9"))
    reglas = {p.regla for p in m.problemas}
    assert {"formato_fecha", "formato_moneda", "tipo_doc_invalido"} <= reglas
