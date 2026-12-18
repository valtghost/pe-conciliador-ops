"""Configuración y valores por defecto.

Ninguna función del paquete lee rutas globales: todo recibe rutas por
parámetro y este módulo solo aporta los valores por defecto de la CLI.
"""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

VERSION_REGLAS = "1.0.0"
MONEDA_BASE = "PEN"
MONEDAS = frozenset({"PEN", "USD"})

# Catálogos (códigos SUNAT simplificados)
TIPOS_DOC = frozenset({"6", "1", "4", "7", "0"})  # RUC, DNI, CE, pasaporte, sin doc/exterior
COMPROBANTES = frozenset({"00", "01", "03", "07", "08"})
COMPROBANTES_CON_SERIE = frozenset({"01", "03", "07", "08"})
TIPOS_MOVIMIENTO = frozenset({"INGRESO", "EGRESO"})

SEVERIDADES = ("alta", "media", "info")

# Parámetros de las reglas. Se pueden sobrescribir con filas tipo REGLA
# en data/referencia_tc_reglas.csv. El tipo del valor por defecto define
# cómo se interpreta el valor del CSV.
REGLAS_DEFECTO = {
    "tolerancia_redondeo": Decimal("0.05"),   # S/ — hasta aquí es redondeo, más es descuadre
    "umbral_boleta_dni": Decimal("700"),      # S/ — desde aquí la boleta exige documento
    "max_dias_arrastre_tc": 5,                # días hacia atrás para buscar TC
    "ventana_duplicado_dias": 3,              # ± días para "posible duplicado"
}

ENV_DB = "PE_CONCILIADOR_DB"
RUTA_MOVIMIENTOS_DEFECTO = Path("data") / "movimientos_ejemplo.csv"
RUTA_REFERENCIA_DEFECTO = Path("data") / "referencia_tc_reglas.csv"
DIR_DATOS_DEFECTO = Path("data")
DIR_SALIDA_DEFECTO = Path("output")


def ruta_db_defecto() -> Path:
    """Ruta de la base de datos: variable de entorno o ./pe_conciliador.db."""
    return Path(os.environ.get(ENV_DB) or "pe_conciliador.db")
