"""Interfaz de línea de comandos: generar-datos, ejecutar, resumen, exportar."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import db, pipeline
from .cargar import ErrorCarga
from .config import (DIR_DATOS_DEFECTO, DIR_SALIDA_DEFECTO, RUTA_MOVIMIENTOS_DEFECTO,
                     RUTA_REFERENCIA_DEFECTO, ruta_db_defecto)
from .exportar import exportar
from .generar_datos import generar


def _separador(valor: str | None) -> str | None:
    if valor is None:
        return None
    return "\t" if valor.lower() in ("tab", "\\t") else valor


def _tabla(filas: list[dict], titulo: str) -> None:
    print(f"\n{titulo}")
    if not filas:
        print("  (sin datos)")
        return
    cols = list(filas[0])
    anchos = [max(len(c), *(len(str(f[c])) for f in filas)) for c in cols]
    print("  " + "  ".join(c.ljust(a) for c, a in zip(cols, anchos)))
    print("  " + "  ".join("-" * a for a in anchos))
    for f in filas:
        print("  " + "  ".join(str(f[c]).ljust(a) for c, a in zip(cols, anchos)))


def _resolver_corrida(conn, pedida: int | None) -> int | None:
    return pedida if pedida is not None else db.ultima_corrida(conn)


def cmd_generar(args) -> int:
    for ruta in generar(args.salida):
        print(f"Generado: {ruta}")
    return 0


def cmd_ejecutar(args) -> int:
    r = pipeline.ejecutar(args.movimientos, args.referencia, args.db, args.salida, forzar=args.forzar,
                          separador=_separador(args.separador), encoding=args.encoding, formato=args.formato)
    if r.omitida:
        print(f"Sin cambios: ya existe la corrida {r.corrida_previa} con los mismos archivos y reglas. "
              "Use --forzar para crear una corrida nueva.")
        return 0
    print(f"Corrida {r.corrida_id}: {r.total_movimientos} movimientos, {r.total_hallazgos} hallazgos.")
    for ruta in r.archivos:
        print(f"Reporte: {ruta}")
    print(f"Base de datos: {args.db}")
    return 0


def cmd_resumen(args) -> int:
    conn = db.conectar(args.db)
    try:
        corrida = _resolver_corrida(conn, args.corrida)
        if corrida is None:
            print("No hay corridas en la base de datos. Ejecute primero: python -m pe_conciliador ejecutar")
            return 1
        r = db.resumen(conn, corrida)
        if r["corrida"] is None:
            print(f"No existe la corrida {corrida}.")
            return 1
        c = r["corrida"]
        print(f"Corrida {c['id']} ({c['inicio']}) - {c['archivo_movimientos']}")
        print(f"Movimientos: {c['total_movimientos']}  Hallazgos: {c['total_hallazgos']}  "
              f"Reglas v{c['version_reglas']}")
        _tabla(r["por_severidad"], "Hallazgos por severidad")
        _tabla(r["por_regla"], "Hallazgos por regla")
        _tabla(r["por_moneda"], "Movimientos por moneda")
        _tabla(r["contrapartes"], "Contrapartes con más hallazgos (alta/media)")
        if args.contra is not None:
            _tabla(db.consultar(conn, "comparar_corridas", corrida_a=corrida, corrida_b=args.contra),
                   f"Comparación por regla: A={corrida} vs B={args.contra}")
        return 0
    finally:
        conn.close()


def cmd_exportar(args) -> int:
    conn = db.conectar(args.db)
    try:
        corrida = _resolver_corrida(conn, args.corrida)
        if corrida is None:
            print("No hay corridas para exportar.")
            return 1
        for ruta in exportar(conn, corrida, args.salida, args.formato, separador=_separador(args.separador) or ","):
            print(f"Reporte: {ruta}")
        return 0
    finally:
        conn.close()


def construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pe_conciliador",
                                description="Conciliación y auditoría de movimientos (Perú).")
    sub = p.add_subparsers(dest="comando", required=True)

    g = sub.add_parser("generar-datos", help="Genera los CSV sintéticos de ejemplo")
    g.add_argument("--salida", type=Path, default=DIR_DATOS_DEFECTO)
    g.set_defaults(func=cmd_generar)

    e = sub.add_parser("ejecutar", help="Carga, normaliza, audita, guarda y exporta")
    e.add_argument("--movimientos", type=Path, default=RUTA_MOVIMIENTOS_DEFECTO)
    e.add_argument("--referencia", type=Path, default=RUTA_REFERENCIA_DEFECTO)
    e.add_argument("--db", type=Path, default=ruta_db_defecto())
    e.add_argument("--salida", type=Path, default=DIR_SALIDA_DEFECTO)
    e.add_argument("--formato", choices=["csv", "json", "ambos", "ninguno"], default="ambos")
    e.add_argument("--separador", help="Separador de los CSV de entrada (por defecto se detecta: , ; tab)")
    e.add_argument("--encoding", default="utf-8-sig", help="Codificación de entrada (p. ej. cp1252)")
    e.add_argument("--forzar", action="store_true", help="Crear corrida nueva aunque los archivos no hayan cambiado")
    e.set_defaults(func=cmd_ejecutar)

    r = sub.add_parser("resumen", help="Resumen de una corrida (por defecto, la última)")
    r.add_argument("--db", type=Path, default=ruta_db_defecto())
    r.add_argument("--corrida", type=int)
    r.add_argument("--contra", type=int, help="Id de otra corrida para comparar hallazgos por regla")
    r.set_defaults(func=cmd_resumen)

    x = sub.add_parser("exportar", help="Reexporta el reporte de una corrida")
    x.add_argument("--db", type=Path, default=ruta_db_defecto())
    x.add_argument("--corrida", type=int)
    x.add_argument("--salida", type=Path, default=DIR_SALIDA_DEFECTO)
    x.add_argument("--formato", choices=["csv", "json", "ambos"], default="ambos")
    x.add_argument("--separador", default=",", help="Separador del CSV de salida (',' o ';')")
    x.set_defaults(func=cmd_exportar)
    return p


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = construir_parser().parse_args(argv)
    try:
        return args.func(args)
    except ErrorCarga as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
