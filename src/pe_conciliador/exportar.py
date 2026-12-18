"""Exportación del reporte de hallazgos a CSV y/o JSON."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from . import db

COLUMNAS = ["corrida_id", "regla", "severidad", "linea_origen", "id_origen", "fecha_emision",
            "contraparte", "moneda", "monto", "monto_pen", "serie_numero",
            "lineas_relacionadas", "clave", "detalle"]


def exportar(conn, corrida_id: int, salida: str | Path, formato: str = "ambos",
             separador: str = ",") -> list[Path]:
    """Escribe hallazgos_corrida_NNNN.csv/.json en `salida`. Devuelve las rutas creadas."""
    if formato not in ("csv", "json", "ambos"):
        raise ValueError(f"Formato no soportado: {formato!r}")
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    filas = db.consultar(conn, "detalle_hallazgos", corrida=corrida_id)
    base = salida / f"hallazgos_corrida_{corrida_id:04d}"
    creados: list[Path] = []
    if formato in ("csv", "ambos"):
        ruta = base.with_suffix(".csv")
        with ruta.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel lee bien las tildes
            w = csv.DictWriter(f, fieldnames=COLUMNAS, delimiter=separador, extrasaction="ignore")
            w.writeheader()
            w.writerows(filas)
        creados.append(ruta)
    if formato in ("json", "ambos"):
        ruta = base.with_suffix(".json")
        r = db.resumen(conn, corrida_id)
        contenido = {
            "corrida": r["corrida"],
            "resumen": {"por_severidad": r["por_severidad"], "por_regla": r["por_regla"]},
            "hallazgos": filas,
        }
        ruta.write_text(json.dumps(contenido, ensure_ascii=False, indent=2), encoding="utf-8")
        creados.append(ruta)
    return creados
