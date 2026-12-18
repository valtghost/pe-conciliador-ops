import json
import shutil
import sqlite3

import pytest

from conftest import RAIZ, escribir_csv, fila_movimiento
from pe_conciliador import cli, db, pipeline
from pe_conciliador.cargar import ErrorCarga, cargar_movimientos
from pe_conciliador.generar_datos import COLUMNAS_MOVIMIENTOS, generar


@pytest.fixture
def datos(tmp_path):
    mov, ref = generar(tmp_path / "datos")
    return mov, ref


def correr(datos, db_path, dir_salida, **kw):
    return pipeline.ejecutar(datos[0], datos[1], db_path, dir_salida, **kw)


def hallazgos_por_regla(db_path, corrida):
    conn = db.conectar(db_path)
    try:
        return {f["regla"]: f["n"] for f in conn.execute(
            "SELECT regla, COUNT(*) n FROM hallazgos WHERE corrida_id = ? GROUP BY regla", (corrida,))}
    finally:
        conn.close()


def test_generador_es_reproducible(tmp_path):
    a = generar(tmp_path / "a")[0].read_bytes()
    b = generar(tmp_path / "b")[0].read_bytes()
    assert a == b


def test_pipeline_detecta_errores_sembrados(datos, db_path, dir_salida):
    r = correr(datos, db_path, dir_salida)
    assert not r.omitida and r.total_movimientos > 90
    por_regla = hallazgos_por_regla(db_path, r.corrida_id)
    esperadas = {"duplicado_exacto": 2, "duplicado_posible": 2, "desdoblamiento": 1, "monto_inconsistente": 2,
                 "signo_invertido": 1, "moneda_inconsistente": 1, "tc_faltante": 1, "descuadre_tc": 2,
                 "tc_arrastrado": 2, "monto_pen_faltante": 1, "ruc_invalido": 2, "tipo_doc_invalido": 1,
                 "formato_moneda": 1, "doc_incoherente": 2, "comprobante_formato": 2}
    for regla, n in esperadas.items():
        assert por_regla.get(regla) == n, (regla, por_regla)
    assert por_regla["redondeo"] == 4  # 3 de TC + 1 de cantidad x precio
    assert por_regla["formato_fecha"] == 4 and por_regla["formato_monto"] == 2
    assert por_regla["doc_formato"] == 1


def test_integridad_referencial(datos, db_path, dir_salida):
    correr(datos, db_path, dir_salida)
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


def test_reejecutar_mismo_csv_no_duplica(datos, db_path, dir_salida):
    r1 = correr(datos, db_path, dir_salida)
    r2 = correr(datos, db_path, dir_salida)
    assert r2.omitida and r2.corrida_previa == r1.corrida_id
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM corridas").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM movimientos").fetchone()[0] == r1.total_movimientos
    finally:
        conn.close()


def test_forzar_crea_corrida_nueva_sin_mezclar(datos, db_path, dir_salida):
    r1 = correr(datos, db_path, dir_salida)
    r2 = correr(datos, db_path, dir_salida, forzar=True)
    assert r2.corrida_id == r1.corrida_id + 1
    assert hallazgos_por_regla(db_path, r1.corrida_id) == hallazgos_por_regla(db_path, r2.corrida_id)


def test_cambio_de_archivo_genera_nueva_corrida(datos, db_path, dir_salida):
    correr(datos, db_path, dir_salida)
    with datos[0].open("a", encoding="utf-8", newline="") as f:
        f.write(",".join([""] * len(COLUMNAS_MOVIMIENTOS)) + "\r\n")  # fila vacía: cambia el hash
    assert not correr(datos, db_path, dir_salida).omitida


def test_exporta_csv_y_json(datos, db_path, dir_salida):
    r = correr(datos, db_path, dir_salida)
    nombres = sorted(p.name for p in r.archivos)
    assert nombres == [f"hallazgos_corrida_{r.corrida_id:04d}.csv", f"hallazgos_corrida_{r.corrida_id:04d}.json"]
    contenido = json.loads(r.archivos[1].read_text(encoding="utf-8"))
    assert len(contenido["hallazgos"]) == r.total_hallazgos
    assert r.archivos[0].read_bytes().startswith(b"\xef\xbb\xbf")  # BOM para Excel


@pytest.mark.parametrize("sep,encoding,newline", [(";", "utf-8-sig", "\r\n"), ("\t", "utf-8", "\n"), (",", "utf-8", "")])
def test_csv_con_distintos_separadores_bom_y_saltos(tmp_path, sep, encoding, newline):
    ruta = escribir_csv(tmp_path / "m.csv", COLUMNAS_MOVIMIENTOS, [fila_movimiento(contraparte="Peña Ñandú")],
                        sep=sep, encoding=encoding, newline=newline)
    filas = cargar_movimientos(ruta)
    assert len(filas) == 1 and filas[0][1]["contraparte"] == "Peña Ñandú"
    assert "fecha_emision" in filas[0][1]  # sin BOM pegado a la primera cabecera (id_origen)
    assert "id_origen" in filas[0][1]


def test_encoding_incorrecto_da_error_claro(tmp_path):
    ruta = tmp_path / "m.csv"
    ruta.write_bytes("fecha_emision;tipo_movimiento;moneda;monto;contraparte\r\n"
                     "2026-01-01;EGRESO;PEN;1;Peña\r\n".encode("cp1252"))
    with pytest.raises(ErrorCarga, match="cp1252"):
        cargar_movimientos(ruta)
    assert cargar_movimientos(ruta, encoding="cp1252")[0][1]["contraparte"] == "Peña"


def test_columnas_faltantes(tmp_path):
    ruta = escribir_csv(tmp_path / "m.csv", ["a", "b"], [{"a": 1, "b": 2}])
    with pytest.raises(ErrorCarga, match="faltan columnas"):
        cargar_movimientos(ruta)


def test_error_de_carga_no_deja_corrida_a_medias(movimientos_csv, tmp_path, db_path, dir_salida):
    ref_mala = escribir_csv(tmp_path / "ref_mala.csv", ["tipo", "clave", "valor", "valor2"],
                            [{"tipo": "TC", "clave": "no-fecha", "valor": "3.7", "valor2": "3.8"}])
    with pytest.raises(ErrorCarga):
        pipeline.ejecutar(movimientos_csv, ref_mala, db_path, dir_salida)
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM corridas").fetchone()[0] == 0
    finally:
        conn.close()


def test_cli_de_punta_a_punta(datos, db_path, dir_salida, capsys):
    base = ["--db", str(db_path)]
    assert cli.main(["ejecutar", "--movimientos", str(datos[0]), "--referencia", str(datos[1]),
                     "--salida", str(dir_salida), *base]) == 0
    assert cli.main(["resumen", *base]) == 0
    salida = capsys.readouterr().out
    assert "Hallazgos por severidad" in salida and "duplicado_exacto" in salida
    assert cli.main(["exportar", "--salida", str(dir_salida), "--formato", "csv", "--separador", ";", *base]) == 0
    assert cli.main(["ejecutar", "--movimientos", str(datos[0] / "no_existe.csv"),
                     "--referencia", str(datos[1]), *base]) == 2


def test_variable_de_entorno_define_la_db(monkeypatch, tmp_path, datos, dir_salida):
    destino = tmp_path / "desde_env.db"
    monkeypatch.setenv("PE_CONCILIADOR_DB", str(destino))
    assert cli.main(["ejecutar", "--movimientos", str(datos[0]), "--referencia", str(datos[1]),
                     "--salida", str(dir_salida)]) == 0
    assert destino.exists()


def test_datos_versionados_estan_al_dia(tmp_path):
    """Si existen, data/*.csv del proyecto deben coincidir con lo que genera el generador."""
    versionado = RAIZ / "data" / "movimientos_ejemplo.csv"
    if not versionado.exists():
        pytest.skip("aún no se generaron los datos de ejemplo")
    nuevo = generar(tmp_path / "x")[0]
    assert versionado.read_bytes() == nuevo.read_bytes()
