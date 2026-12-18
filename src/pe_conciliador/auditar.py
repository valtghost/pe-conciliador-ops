"""Reglas de auditoría. Cada regla es una función independiente que devuelve hallazgos."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable

from .config import MONEDAS, TIPOS_DOC
from .normalizar import Movimiento

CENTAVO = Decimal("0.01")
TipoCambio = dict[date, tuple[Decimal, Decimal]]


@dataclass(frozen=True)
class Hallazgo:
    regla: str
    severidad: str  # alta | media | info
    linea_origen: int
    detalle: str
    clave: str = ""
    lineas_relacionadas: tuple[int, ...] = ()


def q2(x: Decimal) -> Decimal:
    return x.quantize(CENTAVO, ROUND_HALF_UP)


def buscar_tc(tc: TipoCambio, fecha: date, max_dias: int) -> tuple[Decimal, Decimal, date] | None:
    """TC de la fecha o, si falta, el del último día anterior (hasta max_dias hacia atrás)."""
    for atras in range(max_dias + 1):
        f = fecha - timedelta(days=atras)
        if f in tc:
            return (*tc[f], f)
    return None


def _monto_pen_ref(m: Movimiento) -> Decimal | None:
    if m.moneda == "PEN":
        return m.monto
    if m.moneda == "USD":
        return m.monto_pen
    return None


# ------------------------------------------------------------------ reglas
def regla_formato(movs, reglas, tc):
    """Convierte los problemas de formato detectados al normalizar en hallazgos."""
    for m in movs:
        for p in m.problemas:
            yield Hallazgo(p.regla, p.severidad, m.linea_origen, p.detalle, clave=p.campo)


def regla_coherencia_documento(movs, reglas, tc):
    umbral = reglas["umbral_boleta_dni"]
    for m in movs:
        if m.tipo_doc_contraparte not in TIPOS_DOC:
            continue  # ya se reportó como tipo_doc_invalido
        if m.tipo_comprobante == "01" and m.tipo_doc_contraparte != "6":
            yield Hallazgo("doc_incoherente", "media", m.linea_origen,
                           f"Factura emitida a documento tipo {m.tipo_doc_contraparte}; se espera RUC (6)")
        elif m.tipo_comprobante == "03":
            ref = _monto_pen_ref(m)
            if ref is not None and abs(ref) >= umbral and m.tipo_doc_contraparte not in ("1", "4", "7"):
                yield Hallazgo("doc_incoherente", "media", m.linea_origen,
                               f"Boleta por S/ {abs(ref)} (>= {umbral}) sin DNI/CE/pasaporte del cliente")


_RANGO = {"duplicado_exacto": 0, "duplicado_posible": 1, "desdoblamiento": 2}


def _clasificar_par(previo: Movimiento, m: Movimiento, ventana: timedelta) -> tuple[str, str] | None:
    if previo.tipo_movimiento != m.tipo_movimiento:
        return None  # signo opuesto: reversa legítima
    if previo.id_origen and m.id_origen and previo.id_origen != m.id_origen:
        return None  # el sistema de origen los distingue
    if previo.moneda == m.moneda and abs(previo.monto) == abs(m.monto):
        dias = abs(m.fecha_emision - previo.fecha_emision)
        if dias == timedelta(0):
            return ("duplicado_exacto", "alta")
        if dias <= ventana:
            return ("duplicado_posible", "media")
        return None
    return ("desdoblamiento", "info")


def regla_duplicados(movs, reglas, tc):
    ventana = timedelta(days=reglas["ventana_duplicado_dias"])
    validos = [m for m in movs
               if m.fecha_emision and m.monto is not None and m.contraparte_norm and m.moneda in MONEDAS]
    con_doc: dict[tuple, list[Movimiento]] = defaultdict(list)
    sin_doc: dict[tuple, list[Movimiento]] = defaultdict(list)
    for m in validos:
        if m.serie and m.numero:
            con_doc[(m.tipo_comprobante, m.serie, m.numero, m.contraparte_norm)].append(m)
        else:
            sin_doc[(m.fecha_emision, m.moneda, abs(m.monto), m.contraparte_norm, m.tipo_movimiento)].append(m)

    for clave, grupo in con_doc.items():
        etiqueta = "{}|{}-{}|{}".format(clave[0], clave[1], clave[2], clave[3])
        for j in range(1, len(grupo)):
            mejor = None
            for i in range(j):
                c = _clasificar_par(grupo[i], grupo[j], ventana)
                if c and (mejor is None or _RANGO[c[0]] < _RANGO[mejor[0][0]]):
                    mejor = (c, grupo[i])
            if mejor:
                (regla, sev), previo = mejor
                textos = {
                    "duplicado_exacto": "Mismo comprobante, fecha, monto y contraparte que la línea {}",
                    "duplicado_posible": "Mismo comprobante y monto que la línea {} con fecha a ±{} días",
                    "desdoblamiento": "Mismo comprobante que la línea {} con monto distinto (¿pago parcial?)",
                }
                detalle = textos[regla].format(previo.linea_origen, reglas["ventana_duplicado_dias"])
                yield Hallazgo(regla, sev, grupo[j].linea_origen, detalle, clave=etiqueta,
                               lineas_relacionadas=(previo.linea_origen,))

    for clave, grupo in sin_doc.items():
        for j in range(1, len(grupo)):
            previo = next((p for p in grupo[:j] if _clasificar_par(p, grupo[j], ventana)), None)
            if previo:
                yield Hallazgo("duplicado_posible", "media", grupo[j].linea_origen,
                               f"Misma fecha, monto y contraparte que la línea {previo.linea_origen}, sin comprobante",
                               clave=f"{clave[0]}|{clave[2]}|{clave[3]}",
                               lineas_relacionadas=(previo.linea_origen,))


def regla_montos(movs, reglas, tc):
    tol = reglas["tolerancia_redondeo"]
    for m in movs:
        if m.monto is not None and m.cantidad is not None and m.precio_unitario is not None:
            esperado = q2(m.cantidad * m.precio_unitario)
            dif = abs(abs(m.monto) - esperado)
            if dif > tol:
                yield Hallazgo("monto_inconsistente", "alta", m.linea_origen,
                               f"monto {abs(m.monto)} != cantidad x precio {esperado} (dif. {dif})",
                               clave="cantidad_precio")
            elif dif > 0:
                yield Hallazgo("redondeo", "info", m.linea_origen,
                               f"monto {abs(m.monto)} vs cantidad x precio {esperado} (dif. {dif})",
                               clave="cantidad_precio")
        if m.monto is not None and m.tipo_comprobante not in ("07", "08"):
            if (m.tipo_movimiento == "INGRESO" and m.monto < 0) or (m.tipo_movimiento == "EGRESO" and m.monto > 0):
                yield Hallazgo("signo_invertido", "media", m.linea_origen,
                               f"{m.tipo_movimiento} con monto {m.monto}")
        if (m.moneda == "PEN" and m.monto is not None and m.monto_pen is not None
                and m.monto_pen != m.monto):
            yield Hallazgo("moneda_inconsistente", "media", m.linea_origen,
                           f"Moneda PEN pero monto_pen {m.monto_pen} != monto {m.monto}")


def regla_tipo_cambio(movs, reglas, tc):
    tol, max_dias = reglas["tolerancia_redondeo"], reglas["max_dias_arrastre_tc"]
    for m in movs:
        if m.moneda != "USD" or m.monto is None or m.tipo_movimiento not in ("INGRESO", "EGRESO"):
            continue
        fecha = m.fecha_emision or m.fecha_contable
        if fecha is None:
            continue
        nota = "" if m.fecha_emision else " (usando fecha contable por falta de fecha de emisión)"
        if m.monto_pen is None:
            yield Hallazgo("monto_pen_faltante", "media", m.linea_origen,
                           "Movimiento en USD sin monto_pen; no se puede verificar la conversión")
            continue
        r = buscar_tc(tc, fecha, max_dias)
        if r is None:
            yield Hallazgo("tc_faltante", "alta", m.linea_origen,
                           f"Sin TC para {fecha} ni en los {max_dias} días previos{nota}")
            continue
        compra, venta, usada = r
        if usada != fecha:
            yield Hallazgo("tc_arrastrado", "info", m.linea_origen,
                           f"TC de {fecha} no existe; se usó el de {usada}{nota}")
        tipo = venta if m.tipo_movimiento == "EGRESO" else compra
        esperado = q2(abs(m.monto) * tipo)
        dif = abs(esperado - abs(m.monto_pen))
        if dif == 0:
            continue
        lado = "venta" if m.tipo_movimiento == "EGRESO" else "compra"
        detalle = (f"USD {abs(m.monto)} x TC {lado} {tipo} = S/ {esperado}; registrado S/ {abs(m.monto_pen)} "
                   f"(dif. {dif})")
        if dif <= tol:
            yield Hallazgo("redondeo", "info", m.linea_origen, detalle, clave="tc")
        else:
            yield Hallazgo("descuadre_tc", "alta", m.linea_origen, detalle, clave="tc")


AUDITORIAS: list[Callable] = [
    regla_formato,
    regla_coherencia_documento,
    regla_duplicados,
    regla_montos,
    regla_tipo_cambio,
]


def auditar(movs: list[Movimiento], reglas: dict, tc: TipoCambio) -> list[Hallazgo]:
    """Ejecuta todas las reglas y devuelve los hallazgos sin repetir (regla, línea, clave)."""
    vistos: set[tuple] = set()
    resultado: list[Hallazgo] = []
    for regla in AUDITORIAS:
        for h in regla(movs, reglas, tc):
            k = (h.regla, h.linea_origen, h.clave)
            if k not in vistos:
                vistos.add(k)
                resultado.append(h)
    resultado.sort(key=lambda h: (h.linea_origen, h.regla))
    return resultado
