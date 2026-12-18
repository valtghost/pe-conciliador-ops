"""Fixtures de aislamiento: cada test trabaja en un directorio temporal propio."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from pe_conciliador.generar_datos import COLUMNAS_MOVIMIENTOS

RAIZ = Path(__file__).resolve().parents[1]


def _foto_proyecto() -> set[str]:
    """Archivos que los tests nunca deben crear en la raíz ni en output/."""
    bases = {str(p) for p in RAIZ.glob("*.db")}
    salidas = {str(p) for p in (RAIZ / "output").glob("*") if p.name != ".gitkeep"}
    return bases | salidas


@pytest.fixture(scope="session", autouse=True)
def proyecto_intacto():
    antes = _foto_proyecto()
    yield
    assert _foto_proyecto() == antes, "Los tests ensuciaron la DB o output/ del proyecto"


@pytest.fixture(autouse=True)
def aislar_entorno(tmp_path, monkeypatch):
    """Las rutas relativas por defecto caen en tmp_path y no hay DB heredada del entorno."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PE_CONCILIADOR_DB", raising=False)


@pytest.fixture
def db_path(tmp_path) -> Path:
    return tmp_path / "prueba.db"


@pytest.fixture
def dir_salida(tmp_path) -> Path:
    return tmp_path / "salida"


def escribir_csv(ruta: Path, columnas, filas, *, sep=",", encoding="utf-8-sig", newline="") -> Path:
    with ruta.open("w", encoding=encoding, newline=newline) as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=sep)
        w.writeheader()
        w.writerows(filas)
    return ruta


def fila_movimiento(**kw) -> dict:
    """Fila válida mínima (egreso en PEN con factura); los tests sobrescriben lo que necesiten."""
    base = {
        "id_origen": "", "fecha_emision": "2026-01-13", "fecha_contable": "2026-01-13",
        "tipo_movimiento": "EGRESO", "tipo_comprobante": "01", "serie_numero": "F123-100",
        "tipo_doc_contraparte": "6", "doc_contraparte": "20512345671", "contraparte": "Proveedor Uno S.A.C.",
        "moneda": "PEN", "cantidad": "2", "precio_unitario": "50.00", "monto": "-100.00",
        "monto_pen": "-100.00", "descripcion": "x",
    }
    base.update(kw)
    return base


@pytest.fixture
def referencia_csv(tmp_path) -> Path:
    filas = [{"tipo": "TC", "clave": f"2026-01-{d:02d}", "valor": "3.700", "valor2": "3.710"}
             for d in (12, 13, 14, 15, 16)]
    return escribir_csv(tmp_path / "ref.csv", ["tipo", "clave", "valor", "valor2"], filas)


@pytest.fixture
def movimientos_csv(tmp_path) -> Path:
    return escribir_csv(tmp_path / "mov.csv", COLUMNAS_MOVIMIENTOS, [fila_movimiento()])
