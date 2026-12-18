"""Orquestación: cargar -> normalizar -> auditar -> persistir -> exportar."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import db
from .auditar import auditar
from .cargar import cargar_movimientos, cargar_referencia, sha256_archivo
from .config import VERSION_REGLAS
from .exportar import exportar
from .normalizar import normalizar_fila


@dataclass
class ResultadoCorrida:
    corrida_id: int | None
    omitida: bool = False
    corrida_previa: int | None = None
    total_movimientos: int = 0
    total_hallazgos: int = 0
    archivos: list[Path] = field(default_factory=list)


def ejecutar(movimientos, referencia, db_ruta, salida, *, forzar=False, separador=None,
             encoding="utf-8-sig", formato="ambos") -> ResultadoCorrida:
    inicio = datetime.now()
    sha_mov, sha_ref = sha256_archivo(movimientos), sha256_archivo(referencia)  # falla pronto si faltan
    conn = db.conectar(db_ruta)
    try:
        previa = db.corrida_equivalente(conn, sha_mov, sha_ref, VERSION_REGLAS)
        if previa and not forzar:
            return ResultadoCorrida(corrida_id=previa, omitida=True, corrida_previa=previa)

        ref = cargar_referencia(referencia, encoding=encoding, separador=separador)
        crudos = cargar_movimientos(movimientos, encoding=encoding, separador=separador)
        movs = [normalizar_fila(linea, raw) for linea, raw in crudos]
        hallazgos = auditar(movs, ref.reglas, ref.tc)

        corrida_id = db.guardar_corrida(
            conn, archivo_mov=movimientos, archivo_ref=referencia, sha_mov=sha_mov, sha_ref=sha_ref,
            reglas=ref.reglas, tc=ref.tc, movimientos=movs, hallazgos=hallazgos, inicio=inicio)
        archivos = []
        if formato != "ninguno":
            archivos = exportar(conn, corrida_id, salida, formato, separador=",")
        return ResultadoCorrida(corrida_id, False, previa, len(movs), len(hallazgos), archivos)
    finally:
        conn.close()
