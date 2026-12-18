"""Lectura de CSV (UTF-8 con/sin BOM, separadores , ; tab, CRLF/LF) y de la referencia."""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .config import REGLAS_DEFECTO
from .normalizar import ErrorFormato, parsear_fecha, parsear_monto

COLUMNAS_MOVIMIENTOS_REQUERIDAS = ("fecha_emision", "tipo_movimiento", "moneda", "monto", "contraparte")
COLUMNAS_REFERENCIA = ("tipo", "clave", "valor", "valor2")


class ErrorCarga(Exception):
    """Archivo ausente, ilegible o con estructura inválida."""


@dataclass
class Referencia:
    tc: dict[date, tuple[Decimal, Decimal]]  # fecha -> (compra, venta)
    reglas: dict[str, Decimal | int]


def sha256_archivo(ruta: str | Path) -> str:
    ruta = Path(ruta)
    if not ruta.is_file():
        raise ErrorCarga(f"No existe el archivo: {ruta}")
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def detectar_separador(primera_linea: str) -> str:
    cuentas = {sep: primera_linea.count(sep) for sep in (",", ";", "\t")}
    mejor = max(cuentas, key=lambda s: cuentas[s])
    return mejor if cuentas[mejor] else ","


def leer_csv(ruta: str | Path, *, encoding: str = "utf-8-sig", separador: str | None = None,
             requeridas: tuple[str, ...] = ()) -> list[tuple[int, dict[str, str]]]:
    """Devuelve [(número_de_línea, fila_dict)]. Las cabeceras se pasan a minúsculas."""
    ruta = Path(ruta)
    if not ruta.is_file():
        raise ErrorCarga(f"No existe el archivo: {ruta}")
    try:
        texto = ruta.read_text(encoding=encoding)
    except UnicodeDecodeError as exc:
        raise ErrorCarga(
            f"{ruta.name} no está en {encoding}. Si viene de Excel, pruebe --encoding cp1252."
        ) from exc
    if texto.startswith("\ufeff"):  # BOM con una codificación que no lo quita (p. ej. utf-8)
        texto = texto[1:]
    primera = texto.split("\n", 1)[0]
    sep = separador or detectar_separador(primera)
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=sep)
    cabecera: list[str] | None = None
    filas: list[tuple[int, dict[str, str]]] = []
    for fila in lector:
        if not any(c.strip() for c in fila):
            continue
        if cabecera is None:
            cabecera = [c.strip().lower() for c in fila]
            faltan = [c for c in requeridas if c not in cabecera]
            if faltan:
                raise ErrorCarga(f"{ruta.name}: faltan columnas obligatorias: {', '.join(faltan)} "
                                 f"(separador usado: {sep!r})")
            continue
        filas.append((lector.line_num, {h: (fila[i] if i < len(fila) else "") for i, h in enumerate(cabecera)}))
    if cabecera is None:
        raise ErrorCarga(f"{ruta.name}: archivo vacío")
    return filas


def cargar_movimientos(ruta, *, encoding="utf-8-sig", separador=None):
    return leer_csv(ruta, encoding=encoding, separador=separador, requeridas=COLUMNAS_MOVIMIENTOS_REQUERIDAS)


def cargar_referencia(ruta, *, encoding="utf-8-sig", separador=None) -> Referencia:
    """Tabla con filas `TC` (clave=fecha, valor=compra, valor2=venta) y `REGLA` (clave, valor)."""
    ruta = Path(ruta)
    filas = leer_csv(ruta, encoding=encoding, separador=separador, requeridas=COLUMNAS_REFERENCIA)
    tc: dict[date, tuple[Decimal, Decimal]] = {}
    reglas: dict[str, Decimal | int] = dict(REGLAS_DEFECTO)
    for linea, f in filas:
        tipo = f["tipo"].strip().upper()
        try:
            if tipo == "TC":
                fecha = parsear_fecha(f["clave"])
                compra = parsear_monto(f["valor"], 3, tres_decimales=True)
                venta = parsear_monto(f["valor2"], 3, tres_decimales=True)
                if fecha is None or compra is None or venta is None or compra <= 0 or venta <= 0:
                    raise ErrorFormato("TC incompleto o no positivo")
                tc[fecha] = (compra, venta)
            elif tipo == "REGLA":
                clave = f["clave"].strip()
                if clave not in REGLAS_DEFECTO:
                    raise ErrorFormato(f"regla desconocida: {clave!r}")
                valor = parsear_monto(f["valor"], 4)
                if valor is None or valor < 0:
                    raise ErrorFormato("valor de regla vacío o negativo")
                reglas[clave] = int(valor) if isinstance(REGLAS_DEFECTO[clave], int) else valor
            else:
                raise ErrorFormato(f"tipo de fila desconocido: {f['tipo']!r}")
        except ErrorFormato as e:
            raise ErrorCarga(f"{ruta.name}, línea {linea}: {e}") from e
    if not tc:
        raise ErrorCarga(f"{ruta.name}: no contiene filas TC")
    return Referencia(tc=tc, reglas=reglas)
