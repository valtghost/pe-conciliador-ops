"""Normalización de registros crudos del CSV.

Convierte texto libre a tipos estrictos (fechas, Decimal, catálogos) y
registra como `Problema` todo lo que no cumple el formato. Aquí solo
hay validaciones de formato; las reglas de negocio están en `auditar`.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import NamedTuple

from .config import COMPROBANTES, COMPROBANTES_CON_SERIE, TIPOS_DOC, TIPOS_MOVIMIENTO


class ErrorFormato(ValueError):
    """Valor que no se puede interpretar con seguridad."""


class Problema(NamedTuple):
    regla: str
    severidad: str
    detalle: str
    campo: str = ""


@dataclass
class Movimiento:
    linea_origen: int
    id_origen: str = ""
    fecha_emision: date | None = None
    fecha_contable: date | None = None
    tipo_movimiento: str = ""
    tipo_comprobante: str = "00"
    serie: str = ""
    numero: str = ""
    tipo_doc_contraparte: str = "0"
    doc_contraparte: str = ""
    contraparte: str = ""
    contraparte_norm: str = ""
    moneda: str = ""
    cantidad: Decimal | None = None
    precio_unitario: Decimal | None = None
    monto: Decimal | None = None
    monto_pen: Decimal | None = None
    descripcion: str = ""
    problemas: list[Problema] = field(default_factory=list)

    @property
    def serie_numero(self) -> str:
        return f"{self.serie}-{self.numero}" if self.serie and self.numero else ""


# ---------------------------------------------------------------- fechas
FORMATOS_FECHA = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")


def parsear_fecha(texto: str | None) -> date | None:
    """Devuelve la fecha, None si el texto está vacío, o lanza ErrorFormato."""
    t = (texto or "").strip()
    if not t:
        return None
    for formato in FORMATOS_FECHA:
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            continue
    raise ErrorFormato(f"Fecha no reconocida: {texto!r}")


# ---------------------------------------------------------------- montos
_RE_MILES = {",": re.compile(r"\d{1,3}(?:,\d{3})+"), ".": re.compile(r"\d{1,3}(?:\.\d{3})+")}


def parsear_monto(texto: str | None, decimales: int = 2, *, tres_decimales: bool = False) -> Decimal | None:
    """Interpreta '1,234.56', '1.234,56', '1234,56', 'S/ 100', '(50.00)', etc.

    Devuelve None si está vacío. Lanza ErrorFormato si es ambiguo
    (por ejemplo '1,234') o malformado (por ejemplo '12,34,56').
    Con `tres_decimales=True` (tipos de cambio, p. ej. '3.714') un único
    separador seguido de 3 dígitos se lee como decimal, no como miles.
    """
    t = (texto or "").strip()
    if not t:
        return None
    s = re.sub(r"(?i)s/\.?|us\$|\$|pen|usd|\s", "", t)
    negativo = False
    if s.startswith("(") and s.endswith(")"):
        negativo, s = True, s[1:-1]
    if s.startswith("-"):
        negativo, s = True, s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if not s or not re.fullmatch(r"[0-9.,]+", s):
        raise ErrorFormato(f"Monto no numérico: {texto!r}")

    tiene_coma, tiene_punto = "," in s, "." in s
    if tiene_coma and tiene_punto:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        mil = "." if dec == "," else ","
        if s.count(dec) != 1:
            raise ErrorFormato(f"Monto malformado: {texto!r}")
        entero, frac = s.split(dec)
        if not _RE_MILES[mil].fullmatch(entero) or not frac.isdigit():
            raise ErrorFormato(f"Monto malformado: {texto!r}")
        numero = entero.replace(mil, "") + "." + frac
    elif tiene_coma or tiene_punto:
        sep = "," if tiene_coma else "."
        if s.count(sep) > 1:
            if not _RE_MILES[sep].fullmatch(s):
                raise ErrorFormato(f"Monto malformado: {texto!r}")
            numero = s.replace(sep, "")
        else:
            izq, der = s.split(sep)
            if not der.isdigit() or (izq and not izq.isdigit()):
                raise ErrorFormato(f"Monto malformado: {texto!r}")
            if len(der) == 3 and izq not in ("", "0") and not tres_decimales:
                raise ErrorFormato(f"Monto ambiguo (¿miles o decimales?): {texto!r}")
            numero = (izq or "0") + "." + der
    else:
        numero = s

    try:
        valor = Decimal(numero).quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP)
    except InvalidOperation as exc:  # pragma: no cover - defensivo
        raise ErrorFormato(f"Monto inválido: {texto!r}") from exc
    return -valor if negativo else valor


# ---------------------------------------------------------------- texto
_SUFIJOS = re.compile(r"\s(?:S A C|S A A|S R L|E I R L|SAC|SAA|SRL|EIRL|S A|SA)$")


def normalizar_contraparte(texto: str | None) -> str:
    """Mayúsculas, sin tildes ni puntuación, espacios colapsados y sin S.A.C./S.R.L./etc."""
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).upper()
    t = re.sub(r"[^A-Z0-9]+", " ", t).strip()
    previo = None
    while previo != t:
        previo = t
        t = _SUFIJOS.sub("", t).strip()
    return t


_ALIAS_MONEDA = {
    "PEN": "PEN", "S/": "PEN", "S/.": "PEN", "SOL": "PEN", "SOLES": "PEN",
    "USD": "USD", "US$": "USD", "$": "USD", "DOLARES": "USD",
}


# ---------------------------------------------------------------- documentos
_PESOS_RUC = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_PREFIJOS_RUC = ("10", "15", "17", "20")


def digito_verificador_ruc(base10: str) -> int:
    suma = sum(int(d) * p for d, p in zip(base10, _PESOS_RUC))
    return (11 - suma % 11) % 10


def validar_documento(tipo: str, doc: str) -> tuple[str, str] | None:
    """Valida el documento según su tipo. Devuelve (regla, mensaje) o None si es válido."""
    if tipo == "0":
        return None  # sin documento / no domiciliado: no se valida
    if not doc:
        return ("doc_formato", f"Documento vacío para tipo {tipo}")
    if tipo == "6":
        if not re.fullmatch(r"\d{11}", doc):
            return ("ruc_invalido", f"RUC debe tener 11 dígitos: {doc!r}")
        if doc[:2] not in _PREFIJOS_RUC:
            return ("ruc_invalido", f"Prefijo de RUC no válido: {doc!r}")
        if int(doc[10]) != digito_verificador_ruc(doc[:10]):
            return ("ruc_invalido", f"Dígito verificador de RUC incorrecto: {doc!r}")
    elif tipo == "1":
        if not re.fullmatch(r"\d{8}", doc):
            return ("doc_formato", f"DNI debe tener 8 dígitos: {doc!r}")
    elif tipo in ("4", "7"):
        if not re.fullmatch(r"[A-Z0-9]{6,12}", doc):
            return ("doc_formato", f"Documento tipo {tipo} con formato inválido: {doc!r}")
    return None


_RE_SERIE_NUMERO = re.compile(r"^([A-Z0-9]{1,4})\s*-\s*(\d{1,8})$")
_SERIE_POR_TIPO = {
    "01": re.compile(r"F[A-Z0-9]{3}"),
    "03": re.compile(r"B[A-Z0-9]{3}"),
    "07": re.compile(r"[FB][A-Z0-9]{3}"),
    "08": re.compile(r"[FB][A-Z0-9]{3}"),
}


def separar_serie_numero(texto: str | None) -> tuple[str, str] | None:
    """'f001-00012' -> ('F001', '12'). None si está vacío; ErrorFormato si no encaja."""
    t = (texto or "").strip().upper()
    if not t:
        return None
    m = _RE_SERIE_NUMERO.match(t)
    if not m:
        raise ErrorFormato(f"Serie-número mal formado: {texto!r}")
    return m.group(1), m.group(2).lstrip("0") or "0"


# ---------------------------------------------------------------- fila completa
def normalizar_fila(linea: int, raw: dict[str, str]) -> Movimiento:
    def g(clave: str) -> str:
        return (raw.get(clave) or "").strip()

    m = Movimiento(linea_origen=linea, id_origen=g("id_origen"), descripcion=g("descripcion"))
    prob = m.problemas

    # Fechas
    try:
        m.fecha_emision = parsear_fecha(g("fecha_emision"))
        if m.fecha_emision is None:
            prob.append(Problema("formato_fecha", "alta", "Falta fecha_emision", "fecha_emision"))
    except ErrorFormato as e:
        prob.append(Problema("formato_fecha", "alta", str(e), "fecha_emision"))
    try:
        m.fecha_contable = parsear_fecha(g("fecha_contable"))
    except ErrorFormato as e:
        prob.append(Problema("formato_fecha", "media", str(e), "fecha_contable"))

    # Tipo de movimiento y moneda
    tipo = g("tipo_movimiento").upper()
    if tipo in TIPOS_MOVIMIENTO:
        m.tipo_movimiento = tipo
    else:
        m.tipo_movimiento = tipo
        prob.append(Problema("formato_tipo_mov", "alta",
                             f"Tipo de movimiento no válido: {g('tipo_movimiento')!r}", "tipo_movimiento"))
    crudo = g("moneda").upper()
    m.moneda = _ALIAS_MONEDA.get(crudo, crudo)
    if crudo not in _ALIAS_MONEDA:
        prob.append(Problema("formato_moneda", "alta", f"Moneda no soportada: {g('moneda')!r}", "moneda"))

    # Importes
    for campo, decimales, sev in (("cantidad", 4, "media"), ("precio_unitario", 4, "media"),
                                  ("monto", 2, "alta"), ("monto_pen", 2, "media")):
        try:
            setattr(m, campo, parsear_monto(g(campo), decimales))
        except ErrorFormato as e:
            prob.append(Problema("formato_monto", sev, f"{campo}: {e}", campo))
    if m.monto is None and not any(p.campo == "monto" for p in prob):
        prob.append(Problema("formato_monto", "alta", "Falta monto", "monto"))

    # Comprobante
    comp = g("tipo_comprobante")
    comp = comp.zfill(2) if comp.isdigit() else comp
    m.tipo_comprobante = comp or "00"
    if m.tipo_comprobante not in COMPROBANTES:
        prob.append(Problema("comprobante_formato", "media",
                             f"Tipo de comprobante no válido: {comp!r}", "tipo_comprobante"))
    sn = g("serie_numero")
    if m.tipo_comprobante in COMPROBANTES_CON_SERIE:
        if not sn:
            prob.append(Problema("comprobante_formato", "media",
                                 f"Falta serie-número para comprobante {m.tipo_comprobante}", "serie_numero"))
        else:
            try:
                m.serie, m.numero = separar_serie_numero(sn)  # type: ignore[misc]
                patron = _SERIE_POR_TIPO[m.tipo_comprobante]
                if not patron.fullmatch(m.serie):
                    prob.append(Problema("comprobante_formato", "media",
                                         f"Serie {m.serie!r} no corresponde al comprobante {m.tipo_comprobante}",
                                         "serie_numero"))
            except ErrorFormato as e:
                prob.append(Problema("comprobante_formato", "media", str(e), "serie_numero"))
    elif sn:
        try:
            m.serie, m.numero = separar_serie_numero(sn)  # type: ignore[misc]
        except ErrorFormato:
            pass  # comprobante "00": formato libre

    # Contraparte y su documento
    m.contraparte = g("contraparte")
    m.contraparte_norm = normalizar_contraparte(m.contraparte)
    if not m.contraparte_norm:
        prob.append(Problema("formato_contraparte", "media", "Falta contraparte", "contraparte"))
    tipo_doc = g("tipo_doc_contraparte") or "0"
    m.tipo_doc_contraparte = tipo_doc
    m.doc_contraparte = re.sub(r"[\s\-]", "", g("doc_contraparte")).upper()
    if tipo_doc not in TIPOS_DOC:
        prob.append(Problema("tipo_doc_invalido", "alta",
                             f"Tipo de documento fuera de catálogo: {tipo_doc!r}", "tipo_doc_contraparte"))
    else:
        error = validar_documento(tipo_doc, m.doc_contraparte)
        if error:
            sev = "alta" if error[0] == "ruc_invalido" else "media"
            prob.append(Problema(error[0], sev, error[1], "doc_contraparte"))
    return m
