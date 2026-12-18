"""Persistencia SQLite: esquema, guardado transaccional y consultas de resumen."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from importlib import resources
from pathlib import Path

from .config import VERSION_REGLAS


def _leer_sql(nombre: str) -> str:
    return resources.files("pe_conciliador").joinpath("sql", nombre).read_text(encoding="utf-8")


def conectar(ruta: str | Path) -> sqlite3.Connection:
    ruta = Path(ruta)
    if ruta.parent and not ruta.parent.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ruta)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite lo trae desactivado por defecto
    conn.executescript(_leer_sql("schema.sql"))
    return conn


def cargar_consultas() -> dict[str, str]:
    consultas: dict[str, list[str]] = {}
    actual = None
    for linea in _leer_sql("resumenes.sql").splitlines():
        if linea.startswith("-- name:"):
            actual = linea.split(":", 1)[1].strip()
            consultas[actual] = []
        elif actual:
            consultas[actual].append(linea)
    return {k: "\n".join(v).strip() for k, v in consultas.items()}


def consultar(conn: sqlite3.Connection, nombre: str, **params) -> list[dict]:
    sql = cargar_consultas()[nombre]
    return [dict(f) for f in conn.execute(sql, params)]


def corrida_equivalente(conn, sha_mov: str, sha_ref: str, version: str = VERSION_REGLAS) -> int | None:
    """Id de una corrida previa con los mismos archivos (por hash) y la misma versión de reglas."""
    fila = conn.execute(
        "SELECT id FROM corridas WHERE sha256_movimientos = ? AND sha256_referencia = ? "
        "AND version_reglas = ? ORDER BY id DESC LIMIT 1", (sha_mov, sha_ref, version)).fetchone()
    return fila["id"] if fila else None


def ultima_corrida(conn) -> int | None:
    fila = conn.execute("SELECT MAX(id) AS id FROM corridas").fetchone()
    return fila["id"]


def _txt(valor) -> str | None:
    return None if valor is None else str(valor)


def guardar_corrida(conn, *, archivo_mov, archivo_ref, sha_mov, sha_ref, reglas, tc,
                    movimientos, hallazgos, inicio: datetime) -> int:
    """Guarda corrida, movimientos, TC y hallazgos en UNA transacción (todo o nada)."""
    parametros = json.dumps({k: str(v) for k, v in reglas.items()}, sort_keys=True)
    with conn:
        cur = conn.execute(
            "INSERT INTO corridas (inicio, archivo_movimientos, archivo_referencia, sha256_movimientos, "
            "sha256_referencia, version_reglas, parametros_json, estado) VALUES (?, ?, ?, ?, ?, ?, ?, 'completada')",
            (inicio.isoformat(timespec="seconds"), str(archivo_mov), str(archivo_ref), sha_mov, sha_ref,
             VERSION_REGLAS, parametros))
        corrida_id = cur.lastrowid
        ids: dict[int, int] = {}
        for m in movimientos:
            cur = conn.execute(
                "INSERT INTO movimientos (corrida_id, linea_origen, id_origen, fecha_emision, fecha_contable, "
                "tipo_movimiento, tipo_comprobante, serie, numero, tipo_doc_contraparte, doc_contraparte, "
                "contraparte, contraparte_norm, moneda, cantidad, precio_unitario, monto, monto_pen, descripcion) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (corrida_id, m.linea_origen, m.id_origen,
                 m.fecha_emision.isoformat() if m.fecha_emision else None,
                 m.fecha_contable.isoformat() if m.fecha_contable else None,
                 m.tipo_movimiento, m.tipo_comprobante, m.serie, m.numero, m.tipo_doc_contraparte,
                 m.doc_contraparte, m.contraparte, m.contraparte_norm, m.moneda, _txt(m.cantidad),
                 _txt(m.precio_unitario), _txt(m.monto), _txt(m.monto_pen), m.descripcion))
            ids[m.linea_origen] = cur.lastrowid
        for h in hallazgos:
            conn.execute(
                "INSERT INTO hallazgos (corrida_id, movimiento_id, regla, severidad, clave, "
                "lineas_relacionadas, detalle) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (corrida_id, ids[h.linea_origen], h.regla, h.severidad, h.clave,
                 ",".join(map(str, h.lineas_relacionadas)), h.detalle))
        for fecha, (compra, venta) in sorted(tc.items()):
            conn.execute("INSERT INTO tipo_cambio (corrida_id, fecha, compra, venta) VALUES (?, ?, ?, ?)",
                         (corrida_id, fecha.isoformat(), str(compra), str(venta)))
        conn.execute("UPDATE corridas SET fin = ?, total_movimientos = ?, total_hallazgos = ? WHERE id = ?",
                     (datetime.now().isoformat(timespec="seconds"), len(movimientos), len(hallazgos), corrida_id))
    return corrida_id


def resumen(conn, corrida_id: int) -> dict:
    return {
        "corrida": (consultar(conn, "corrida", corrida=corrida_id) or [None])[0],
        "por_severidad": consultar(conn, "hallazgos_por_severidad", corrida=corrida_id),
        "por_regla": consultar(conn, "hallazgos_por_regla", corrida=corrida_id),
        "por_moneda": consultar(conn, "movimientos_por_moneda", corrida=corrida_id),
        "contrapartes": consultar(conn, "contrapartes_con_mas_hallazgos", corrida=corrida_id),
    }
