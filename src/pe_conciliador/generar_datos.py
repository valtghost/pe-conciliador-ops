"""Generador de datos sintéticos (ficticios y reproducibles, semilla fija).

Todas las empresas, RUC y DNI son inventados. Los RUC se construyen con
dígito verificador válido solo para que las filas "limpias" pasen la
validación; no corresponden a contribuyentes reales.

Además de ~55 filas limpias, se siembran errores conocidos (duplicados,
montos inconsistentes, formatos inválidos, TC faltante, redondeos, etc.)
para poder probar cada regla de auditoría.
"""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .auditar import buscar_tc, q2
from .config import COMPROBANTES_CON_SERIE, REGLAS_DEFECTO
from .normalizar import digito_verificador_ruc

SEMILLA = 20260101

COLUMNAS_MOVIMIENTOS = [
    "id_origen", "fecha_emision", "fecha_contable", "tipo_movimiento", "tipo_comprobante",
    "serie_numero", "tipo_doc_contraparte", "doc_contraparte", "contraparte", "moneda",
    "cantidad", "precio_unitario", "monto", "monto_pen", "descripcion",
]


def _ruc(base10: str) -> str:
    return base10 + str(digito_verificador_ruc(base10))


EMPRESAS = [(n, "6", _ruc(b)) for n, b in [
    ("Distribuidora Andina S.A.C.", "2051234567"),
    ("Servicios Logísticos del Sur S.R.L.", "2049876543"),
    ("Comercial Pacífico E.I.R.L.", "2060123456"),
    ("Tecnologías Altiplano S.A.", "2055667788"),
    ("Agroexportadora Valle Verde S.A.C.", "2043321098"),
    ("Ferretería Los Cedros S.A.C.", "2058776655"),
    ("Consultores Integrales Lima S.A.C.", "2061122334"),
    ("Transportes Rápidos del Norte S.R.L.", "2047889900"),
]]
PERSONAS = [
    ("Juan Pérez Quispe", "1", "45678123"),
    ("María Rojas Huamán", "1", "41236789"),
    ("Luis Torres Mendoza", "1", "70123456"),
    ("Carmen Flores Díaz", "1", "08765432"),
]
EXTERIOR = [("Cloud Hosting Inc.", "0", ""), ("Global Design Ltd", "0", "")]
DESCRIPCIONES = ["Servicio mensual", "Compra de insumos", "Flete", "Licencia de software",
                 "Mantenimiento", "Venta de mercadería", "Asesoría", "Alquiler de equipos"]


def D(y: int, m: int, d: int) -> date:
    return date(y, m, d)


class _Ctx:
    def __init__(self, rng: random.Random, tc: dict):
        self.rng, self.tc = rng, tc
        self.n_id = 0
        self.contadores: dict[str, int] = {}

    def siguiente_id(self) -> str:
        self.n_id += 1
        return f"ERP-{self.n_id:06d}"

    def siguiente_numero(self, serie: str) -> int:
        self.contadores[serie] = self.contadores.get(serie, 0) + self.rng.randint(1, 30)
        return self.contadores[serie]


def construir(ctx: _Ctx, *, fecha: date, tercero, tipo_mov="EGRESO", comprobante="01", moneda="PEN",
              cantidad=2, precio="100.00", serie=None, numero=None, con_id=True,
              fmt_fecha="iso", fmt_num="plano", fmt_monto="plano", ajuste_pen="0", **over) -> dict:
    """Arma una fila coherente (monto = cantidad x precio, TC aplicado) y luego aplica `over`."""
    precio_d, ajuste = Decimal(precio), Decimal(ajuste_pen)
    monto_abs = q2(Decimal(cantidad) * precio_d)
    signo = -1 if tipo_mov == "EGRESO" else 1
    monto = signo * monto_abs
    if moneda == "USD":
        r = buscar_tc(ctx.tc, fecha, 5)
        tasa = (r[1] if tipo_mov == "EGRESO" else r[0]) if r else Decimal("3.750")
        monto_pen = signo * (q2(monto_abs * tasa) + ajuste)
        pen_txt = str(monto_pen)
    else:
        monto_pen = monto
        pen_txt = str(monto) if ctx.rng.random() < 0.5 else ""
    if comprobante in COMPROBANTES_CON_SERIE and serie is None:
        serie = ("B" if comprobante == "03" else "F") + (tercero[2][-3:] or "001")
    if serie and numero is None:
        numero = ctx.siguiente_numero(serie)
    sn = ""
    if serie:
        sn = f"{serie}-{numero:08d}" if fmt_num == "ceros" else f"{serie}-{numero}"
    fila = {
        "id_origen": ctx.siguiente_id() if con_id else "",
        "fecha_emision": fecha.isoformat() if fmt_fecha == "iso" else fecha.strftime("%d/%m/%Y"),
        "fecha_contable": (fecha + timedelta(days=ctx.rng.randint(0, 2))).isoformat(),
        "tipo_movimiento": tipo_mov,
        "tipo_comprobante": comprobante,
        "serie_numero": sn,
        "tipo_doc_contraparte": tercero[1],
        "doc_contraparte": tercero[2],
        "contraparte": tercero[0],
        "moneda": moneda,
        "cantidad": str(cantidad),
        "precio_unitario": str(precio_d),
        "monto": f"{monto:,.2f}" if fmt_monto == "miles" else str(monto),
        "monto_pen": pen_txt,
        "descripcion": ctx.rng.choice(DESCRIPCIONES),
    }
    fila.update(over)
    return fila


def construir_tc(rng: random.Random) -> dict[date, tuple[Decimal, Decimal]]:
    """TC de días hábiles ene-mar 2026, con un hueco (10-20 feb) para probar 'TC faltante'."""
    tc: dict[date, tuple[Decimal, Decimal]] = {}
    valor, d = Decimal("3.720"), D(2026, 1, 2)
    while d <= D(2026, 3, 31):
        if d.weekday() < 5 and not (D(2026, 2, 10) <= d <= D(2026, 2, 20)):
            valor = (valor + Decimal(rng.randint(-6, 6)) / 1000).quantize(Decimal("0.001"))
            tc[d] = (valor, valor + Decimal("0.008"))
        d += timedelta(days=1)
    return tc


def construir_filas(ctx: _Ctx) -> list[dict]:
    rng, tc = ctx.rng, ctx.tc
    fechas = sorted(tc)
    filas: list[dict] = []

    # ---- filas limpias (deben pasar todas las reglas)
    for _ in range(55):
        u = rng.random()
        comun = dict(fecha=rng.choice(fechas),
                     tipo_mov=rng.choice(["EGRESO"] * 3 + ["INGRESO"] * 2),
                     fmt_fecha="iso" if rng.random() < 0.85 else "latam",
                     fmt_num=rng.choice(["plano", "ceros"]),
                     fmt_monto="miles" if rng.random() < 0.2 else "plano")
        if u < 0.10:
            filas.append(construir(ctx, tercero=rng.choice(EXTERIOR), comprobante="00", moneda="USD",
                                   cantidad=rng.randint(1, 12), precio=Decimal(rng.randint(2000, 30000)) / 100,
                                   **comun))
        elif u < 0.25:
            filas.append(construir(ctx, tercero=rng.choice(PERSONAS), comprobante="03", moneda="PEN",
                                   cantidad=rng.randint(1, 3), precio=Decimal(rng.randint(500, 15000)) / 100,
                                   **comun))
        else:
            filas.append(construir(ctx, tercero=rng.choice(EMPRESAS), comprobante="01",
                                   moneda="USD" if rng.random() < 0.25 else "PEN",
                                   cantidad=rng.randint(1, 20), precio=Decimal(rng.randint(1000, 50000)) / 100,
                                   **comun))

    E, P = EMPRESAS, PERSONAS
    a = filas.append

    # ---- duplicados exactos (mismo id_origen, distinto formato de fecha/nombre/número)
    r = construir(ctx, fecha=D(2026, 1, 13), tercero=E[0], numero=90001, cantidad=4, precio="125.50")
    a(r)
    a(dict(r, contraparte="DISTRIBUIDORA ANDINA SAC", fecha_emision="13/01/2026",
           serie_numero=r["serie_numero"].split("-")[0] + "-00090001"))
    r = construir(ctx, fecha=D(2026, 2, 4), tercero=E[3], moneda="USD", numero=90002, cantidad=6, precio="40.00")
    a(r)
    a(dict(r, contraparte=E[3][0].lower()))
    # ---- posibles duplicados
    for _ in range(2):  # sin comprobante, mismo día/monto/contraparte
        a(construir(ctx, fecha=D(2026, 2, 23), tercero=E[1], comprobante="00", con_id=False,
                    cantidad=1, precio="480.00"))
    a(construir(ctx, fecha=D(2026, 1, 20), tercero=E[2], numero=90100, con_id=False))  # mismo doc, +2 días
    a(construir(ctx, fecha=D(2026, 1, 22), tercero=E[2], numero=90100, con_id=False))
    # ---- desdoblamiento (mismo comprobante, montos distintos)
    a(construir(ctx, fecha=D(2026, 3, 3), tercero=E[4], numero=90200, con_id=False, cantidad=3, precio="200.00"))
    a(construir(ctx, fecha=D(2026, 3, 17), tercero=E[4], numero=90200, con_id=False, cantidad=1, precio="80.00"))
    # ---- idénticos pero con id_origen distinto: NO se marcan (el origen los distingue)
    a(construir(ctx, fecha=D(2026, 1, 27), tercero=E[5], numero=90300))
    a(construir(ctx, fecha=D(2026, 1, 27), tercero=E[5], numero=90300))

    # ---- montos
    a(construir(ctx, fecha=D(2026, 1, 14), tercero=E[6], cantidad=3, precio="50.00",
                monto="-160.00", monto_pen="-160.00"))                      # monto_inconsistente
    a(construir(ctx, fecha=D(2026, 1, 15), tercero=E[7], tipo_mov="INGRESO", cantidad=5, precio="20.00",
                monto="90.00", monto_pen="90.00"))                          # monto_inconsistente
    a(construir(ctx, fecha=D(2026, 1, 16), tercero=E[0], cantidad=3, precio="33.33",
                monto="-100.01", monto_pen="-100.01"))                      # redondeo (cantidad x precio)
    a(construir(ctx, fecha=D(2026, 1, 21), tercero=E[1], cantidad=1, precio="85.00",
                monto="85.00", monto_pen="85.00"))                          # signo_invertido
    a(construir(ctx, fecha=D(2026, 1, 30), tercero=E[2], cantidad=2, precio="100.00",
                monto="-200.00", monto_pen="-203.00"))                      # moneda_inconsistente

    # ---- formatos inválidos
    a(construir(ctx, fecha=D(2026, 1, 8), tercero=E[3], fecha_emision="31/02/2026"))
    a(construir(ctx, fecha=D(2026, 1, 9), tercero=E[4], fecha_emision="ayer"))
    a(construir(ctx, fecha=D(2026, 1, 12), tercero=E[5], fecha_contable="2026-13-01"))
    a(construir(ctx, fecha=D(2026, 2, 2), tercero=E[6], monto="12,34,56"))
    a(construir(ctx, fecha=D(2026, 2, 3), tercero=E[7], monto="1,234"))
    a(construir(ctx, fecha=D(2026, 2, 5), tercero=E[0], moneda="EUR"))
    ruc_malo = E[2][2][:10] + str((int(E[2][2][10]) + 1) % 10)
    a(construir(ctx, fecha=D(2026, 2, 6), tercero=(E[2][0], "6", ruc_malo), numero=90400))
    a(construir(ctx, fecha=D(2026, 2, 9), tercero=(E[3][0], "6", E[3][2][:9]), numero=90401))
    a(construir(ctx, fecha=D(2026, 2, 24), tercero=(P[0][0], "1", "4567812"), comprobante="03"))
    a(construir(ctx, fecha=D(2026, 2, 25), tercero=(E[4][0], "9", E[4][2]), numero=90402))
    a(construir(ctx, fecha=D(2026, 3, 4), tercero=E[5], serie_numero="X001-123"))
    a(construir(ctx, fecha=D(2026, 3, 5), tercero=P[2], comprobante="03", serie_numero="F001-55"))

    # ---- coherencia documento / comprobante
    a(construir(ctx, fecha=D(2026, 3, 6), tercero=P[1], comprobante="01"))   # factura a DNI
    a(construir(ctx, fecha=D(2026, 3, 9), tercero=("Cliente Varios", "0", ""), comprobante="03",
                tipo_mov="INGRESO", cantidad=1, precio="850.00"))             # boleta >= 700 sin documento

    # ---- tipo de cambio
    for dia, aj in ((D(2026, 2, 3), "0.01"), (D(2026, 2, 5), "-0.01"), (D(2026, 2, 6), "0.02")):
        a(construir(ctx, fecha=dia, tercero=E[5], moneda="USD", cantidad=10, precio="75.00",
                    ajuste_pen=aj))                                           # redondeo
    a(construir(ctx, fecha=D(2026, 3, 10), tercero=E[6], moneda="USD", cantidad=10, precio="75.00",
                ajuste_pen="5.00"))                                           # descuadre_tc
    a(construir(ctx, fecha=D(2026, 3, 11), tercero=E[7], moneda="USD", tipo_mov="INGRESO", cantidad=4,
                precio="300.00", ajuste_pen="-12.40"))                        # descuadre_tc
    a(construir(ctx, fecha=D(2026, 1, 17), tercero=E[0], moneda="USD", cantidad=2, precio="90.00"))  # sábado
    a(construir(ctx, fecha=D(2026, 3, 8), tercero=E[1], moneda="USD", cantidad=2, precio="90.00"))   # domingo
    a(construir(ctx, fecha=D(2026, 2, 18), tercero=E[2], moneda="USD", tipo_mov="INGRESO", cantidad=3,
                precio="150.00"))                                             # tc_faltante
    a(construir(ctx, fecha=D(2026, 2, 26), tercero=E[3], moneda="USD", monto_pen=""))  # monto_pen_faltante
    a(construir(ctx, fecha=D(2026, 3, 12), tercero=E[4], moneda="USD", fecha_emision="",
                fecha_contable="2026-03-12"))                                 # sin emisión: usa contable
    return filas


def _referencia_filas(tc) -> list[dict]:
    filas = [{"tipo": "REGLA", "clave": k, "valor": str(v), "valor2": ""} for k, v in REGLAS_DEFECTO.items()]
    filas += [{"tipo": "TC", "clave": f.isoformat(), "valor": str(c), "valor2": str(v)}
              for f, (c, v) in sorted(tc.items())]
    return filas


def _escribir(ruta: Path, columnas: list[str], filas: list[dict]) -> None:
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)


def generar(salida: str | Path) -> list[Path]:
    """Escribe movimientos_ejemplo.csv y referencia_tc_reglas.csv en `salida` (reproducible)."""
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEMILLA)
    tc = construir_tc(rng)
    filas = construir_filas(_Ctx(rng, tc))
    r_mov, r_ref = salida / "movimientos_ejemplo.csv", salida / "referencia_tc_reglas.csv"
    _escribir(r_mov, COLUMNAS_MOVIMIENTOS, filas)
    _escribir(r_ref, ["tipo", "clave", "valor", "valor2"], _referencia_filas(tc))
    return [r_mov, r_ref]
