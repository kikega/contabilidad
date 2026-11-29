"""Lector e intérprete de hojas de cálculo ODS para recibos de Comunidad de Propietarios.

Utiliza únicamente la biblioteca estándar de Python (``zipfile`` y ``xml.etree.ElementTree``)
para leer archivos OpenDocument Spreadsheet (``.ods``), incluyendo filas agrupadas o
plegadas mediante esquemas de LibreOffice Calc (``<table:table-row-group>``).
"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator, List, Optional, Sequence, Tuple

from comunidad.models import ReciboComunidad

NS = {
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
}
T_NAME = f"{{{NS['table']}}}name"
T_REP_R = f"{{{NS['table']}}}number-rows-repeated"
T_REP_C = f"{{{NS['table']}}}number-columns-repeated"
T_FORMULA = f"{{{NS['table']}}}formula"
O_VTYPE = f"{{{NS['office']}}}value-type"
O_VAL = f"{{{NS['office']}}}value"
O_DVAL = f"{{{NS['office']}}}date-value"

MAX_COLS = 15
FORMATOS_FECHA = ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%Y-%m-%d")
RE_ANIO_RESUMEN = re.compile(r"^AÑO\s+(\d{4})$", re.IGNORECASE)
RE_TRIMESTRE = re.compile(r"^([1-4])\s*(?:º|er|o)?\s*TRIM(?:ESTRE|\.)?\s*(\d{4})?$", re.IGNORECASE)
RE_LIQUIDADO = re.compile(r"LIQUIDADO\s*(\d{4})?", re.IGNORECASE)


@dataclass
class CeldaODS:
    texto: str = ""
    tipo: str = ""
    valor: Optional[str] = None
    formula: str = ""


@dataclass
class ReciboImportado:
    fila_ods: int
    ejercicio: int
    tipo: str
    trimestre: Optional[int]
    concepto: str
    importe: Decimal
    fecha_emision: Optional[date]
    fecha_pago: Optional[date]
    observaciones: str = ""
    importe_pago_hoja: Optional[Decimal] = None


@dataclass
class ResumenAnualODS:
    ejercicio: int
    fila_ods: int
    gastado_hoja: Optional[Decimal]
    liquidado_hoja: bool
    emitido_calculado: Decimal = Decimal("0.00")
    pagado_calculado: Decimal = Decimal("0.00")
    pendiente_calculado: Decimal = Decimal("0.00")


@dataclass
class ResultadoLecturaODS:
    nombre_hoja: str
    recibos: List[ReciboImportado] = field(default_factory=list)
    resumenes_anuales: List[ResumenAnualODS] = field(default_factory=list)
    saldo_hoja: Optional[Decimal] = None
    avisos: List[str] = field(default_factory=list)

    @property
    def total_emitido(self) -> Decimal:
        return sum((r.importe for r in self.recibos), Decimal("0.00"))

    @property
    def total_pagado(self) -> Decimal:
        return sum((r.importe for r in self.recibos if r.fecha_pago is not None), Decimal("0.00"))

    @property
    def saldo_pendiente(self) -> Decimal:
        return sum((r.importe for r in self.recibos if r.fecha_pago is None), Decimal("0.00"))


def _iter_table_rows(elemento: ET.Element) -> Iterator[ET.Element]:
    """Recorre en orden todas las filas, incluidas las anidadas en grupos plegados."""
    for hijo in list(elemento):
        tag = hijo.tag.rsplit("}", 1)[-1]
        if tag == "table-row":
            yield hijo
        elif tag in ("table-row-group", "table-header-rows", "table-rows"):
            yield from _iter_table_rows(hijo)


def _leer_fila(tr: ET.Element) -> List[CeldaODS]:
    celdas: List[CeldaODS] = []
    for tc in list(tr):
        tag = tc.tag.rsplit("}", 1)[-1]
        rep_c = int(tc.attrib.get(T_REP_C, "1"))
        if tag == "covered-table-cell":
            celda = CeldaODS()
        else:
            vtype = tc.attrib.get(O_VTYPE, "")
            val = tc.attrib.get(O_VAL) or tc.attrib.get(O_DVAL)
            txt = " ".join("".join(p.itertext()) for p in tc.findall(".//text:p", NS)).strip()
            formula = tc.attrib.get(T_FORMULA, "")
            celda = CeldaODS(texto=txt, tipo=vtype, valor=val, formula=formula)
        if len(celdas) >= MAX_COLS:
            break
        repeticiones = min(rep_c, MAX_COLS - len(celdas))
        celdas.extend(celda for _ in range(repeticiones))
    while len(celdas) < MAX_COLS:
        celdas.append(CeldaODS())
    return celdas


def _parsear_fecha(celda: CeldaODS) -> Optional[date]:
    if celda.tipo == "date" and celda.valor:
        return date.fromisoformat(celda.valor[:10])
    texto = celda.texto.strip()
    if not texto or texto == "?":
        return None
    for fmt in FORMATOS_FECHA:
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Formato de fecha no reconocido: {texto!r}")


def _parsear_importe(celda: CeldaODS) -> Optional[Decimal]:
    if celda.valor is not None and celda.valor != "":
        return Decimal(celda.valor).quantize(Decimal("0.01"))
    texto = celda.texto.replace("€", "").strip()
    if not texto or texto == "?":
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return Decimal(texto).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Importe no válido: {celda.texto!r}") from exc


def _clasificar_concepto(concepto_raw: str) -> Tuple[str, Optional[int], Optional[int], str]:
    """Devuelve (tipo, trimestre, anio_en_concepto, concepto_limpio)."""
    limpio = re.sub(r"\s+", " ", concepto_raw).strip()
    if not limpio or limpio == "?":
        return ReciboComunidad.Tipo.OTROS, None, None, "Importe pendiente por identificar"

    # Normaliza casos sin espacio como '1 TRIMESTRE2012'
    limpio_norm = re.sub(r"(TRIMESTRE)(\d{4})", r"\1 \2", limpio, flags=re.IGNORECASE)
    m_trim = RE_TRIMESTRE.match(limpio_norm)
    if m_trim:
        trimestre = int(m_trim.group(1))
        anio = int(m_trim.group(2)) if m_trim.group(2) else None
        return ReciboComunidad.Tipo.CUOTA, trimestre, anio, limpio_norm

    if "derrama" in limpio.lower():
        return ReciboComunidad.Tipo.DERRAMA, None, None, limpio

    return ReciboComunidad.Tipo.OTROS, None, None, limpio


def _es_cabecera(celdas: Sequence[CeldaODS]) -> bool:
    c0 = celdas[0].texto.strip().upper()
    c1 = celdas[1].texto.strip().upper()
    c2 = celdas[2].texto.strip().upper()
    return c0 == "FECHA" and c1.startswith("CONCEPT") and c2 == "IMPORTE"


def _seleccionar_hoja(root: ET.Element, nombre_hoja: Optional[str]) -> ET.Element:
    hojas = root.findall(".//table:table", NS)
    if not hojas:
        raise ValueError("El archivo ODS no contiene ninguna hoja.")
    if nombre_hoja:
        for h in hojas:
            if h.attrib.get(T_NAME) == nombre_hoja:
                return h
        disponibles = ", ".join(h.attrib.get(T_NAME, "") for h in hojas)
        raise ValueError(f"No existe la hoja {nombre_hoja!r}. Hojas disponibles: {disponibles}")

    # Detección automática: busca la hoja cuya primera fila tenga FECHA / CONCEPTO / IMPORTE
    for h in hojas:
        for tr in _iter_table_rows(h):
            celdas = _leer_fila(tr)
            if any(c.texto or c.valor for c in celdas):
                if _es_cabecera(celdas):
                    return h
                break
    return hojas[0]


def leer_ods_comunidad(ruta_ods: str | Path, nombre_hoja: Optional[str] = None) -> ResultadoLecturaODS:
    """Lee un archivo ODS de control de comunidad y devuelve los recibos y resúmenes anuales."""
    ruta = Path(ruta_ods)
    if not ruta.is_file():
        raise FileNotFoundError(f"No se encontró el archivo ODS en: {ruta}")

    try:
        with zipfile.ZipFile(ruta) as zf:
            xml_bytes = zf.read("content.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError(f"El archivo {ruta} no es un documento ODS válido.") from exc

    root = ET.fromstring(xml_bytes)
    hoja = _seleccionar_hoja(root, nombre_hoja)
    resultado = ResultadoLecturaODS(nombre_hoja=hoja.attrib.get(T_NAME, ""))

    # 1. Extraer filas con contenido relevante (ignorando filas que solo arrastran la fórmula de SALDO)
    filas_utiles: List[Tuple[int, List[CeldaODS]]] = []
    num_fila = 1
    for tr in _iter_table_rows(hoja):
        rep_r = int(tr.attrib.get(T_REP_R, "1"))
        celdas = _leer_fila(tr)
        tiene_datos = any(
            i != 6 and (celdas[i].texto != "" or celdas[i].valor is not None)
            for i in range(MAX_COLS)
        )
        if tiene_datos:
            filas_utiles.append((num_fila, celdas))
        num_fila += rep_r

    # 2. Agrupar en bloques delimitados por las filas resumen "AÑO YYYY"
    bloques: List[Tuple[Optional[int], Optional[int], List[Tuple[int, List[CeldaODS]]], Optional[Decimal], bool]] = []
    actual: List[Tuple[int, List[CeldaODS]]] = []
    liquidados_sueltos: set[int] = set()

    for fila_n, celdas in filas_utiles:
        if _es_cabecera(celdas):
            if celdas[6].texto.strip().upper() == "SALDO":
                resultado.saldo_hoja = _parsear_importe(celdas[7])
            continue

        m_anio = RE_ANIO_RESUMEN.match(celdas[0].texto.strip())
        if m_anio:
            anio_bloque = int(m_anio.group(1))
            gastado_hoja = _parsear_importe(celdas[7])
            liq = bool(RE_LIQUIDADO.search(celdas[7].texto) or RE_LIQUIDADO.search(celdas[8].texto))
            bloques.append((anio_bloque, fila_n, actual, gastado_hoja, liq))
            actual = []
            continue

        # Detectar marcas "LIQUIDADO YYYY" colocadas en filas normales (p. ej. 2007 y 2008)
        for col_extra in (celdas[7], celdas[8]):
            m_liq = RE_LIQUIDADO.search(col_extra.texto)
            if m_liq and m_liq.group(1):
                liquidados_sueltos.add(int(m_liq.group(1)))

        actual.append((fila_n, celdas))

    if actual:
        bloques.append((None, None, actual, None, False))

    # 3. Convertir filas de cada bloque en ReciboImportado
    datos_intermedios: List[Tuple[ReciboImportado, str, List[str]]] = []
    anio_previo: Optional[int] = None

    for anio_bloque, fila_resumen, filas_bloque, gastado_hoja, liq_bloque in bloques:
        cubre_varios_anios = (
            anio_bloque is not None and anio_previo is not None and (anio_bloque - anio_previo > 1)
        )
        for fila_n, celdas in filas_bloque:
            importe_emi = _parsear_importe(celdas[2])
            if importe_emi is None:
                continue

            fecha_emi = _parsear_fecha(celdas[0])
            concepto_raw = celdas[1].texto.strip()
            fecha_pago = _parsear_fecha(celdas[3])
            concepto_pago = celdas[4].texto.strip()
            importe_pago = _parsear_importe(celdas[5])

            tipo, trimestre, anio_concepto, concepto = _clasificar_concepto(concepto_raw)

            if anio_bloque is None:
                ejercicio = anio_concepto or (fecha_emi.year if fecha_emi else ((anio_previo or 2000) + 1))
            elif cubre_varios_anios:
                ejercicio = anio_concepto or (fecha_emi.year if fecha_emi else anio_bloque)
            else:
                ejercicio = anio_bloque

            notas_extra: List[str] = []
            for idx_col in range(7, MAX_COLS):
                c_extra = celdas[idx_col]
                if c_extra.texto and not c_extra.formula and not RE_LIQUIDADO.search(c_extra.texto):
                    notas_extra.append(c_extra.texto)

            recibo = ReciboImportado(
                fila_ods=fila_n,
                ejercicio=ejercicio,
                tipo=tipo,
                trimestre=trimestre,
                concepto=concepto,
                importe=importe_emi,
                fecha_emision=fecha_emi,
                fecha_pago=fecha_pago,
                importe_pago_hoja=importe_pago,
            )
            datos_intermedios.append((recibo, concepto_pago, notas_extra))

        if anio_bloque is not None and fila_resumen is not None:
            if cubre_varios_anios and anio_previo is not None:
                for a_intermedio in range(anio_previo + 1, anio_bloque):
                    resultado.resumenes_anuales.append(
                        ResumenAnualODS(
                            ejercicio=a_intermedio,
                            fila_ods=fila_resumen,
                            gastado_hoja=None,
                            liquidado_hoja=a_intermedio in liquidados_sueltos,
                        )
                    )
            resultado.resumenes_anuales.append(
                ResumenAnualODS(
                    ejercicio=anio_bloque,
                    fila_ods=fila_resumen,
                    gastado_hoja=gastado_hoja,
                    liquidado_hoja=liq_bloque or (anio_bloque in liquidados_sueltos),
                )
            )
            anio_previo = anio_bloque

    # 4. Resolver pagos conjuntos (cuando una transferencia liquida la fila actual y anteriores sin fecha_pago)
    notas_pago_conjunto: dict[int, str] = {}
    for idx, (curr, concepto_pago, _) in enumerate(datos_intermedios):
        if (
            curr.fecha_pago is not None
            and curr.importe_pago_hoja is not None
            and curr.importe > Decimal("0.00")
            and curr.importe_pago_hoja > curr.importe
        ):
            acumulado = curr.importe
            vinculados: List[ReciboImportado] = []
            j = idx - 1
            while j >= 0 and datos_intermedios[j][0].fecha_pago is None:
                prev_rec = datos_intermedios[j][0]
                acumulado += prev_rec.importe
                vinculados.append(prev_rec)
                if abs(acumulado - curr.importe_pago_hoja) <= Decimal("1.00"):
                    break
                j -= 1

            if vinculados and abs(acumulado - curr.importe_pago_hoja) <= Decimal("1.00"):
                dif = curr.importe_pago_hoja - acumulado
                detalle = f"Pago conjunto el {curr.fecha_pago:%d/%m/%Y} ({curr.importe_pago_hoja:.2f} €)"
                if concepto_pago:
                    detalle += f": {concepto_pago}"
                if dif != Decimal("0.00"):
                    detalle += f" [diferencia de {dif:+.2f} € respecto a los recibos ({acumulado:.2f} €)]"
                    resultado.avisos.append(
                        f"Fila {curr.fila_ods}: el importe pagado ({curr.importe_pago_hoja:.2f} €) difiere en "
                        f"{dif:+.2f} € de la suma de recibos ({acumulado:.2f} €)."
                    )
                for prev_rec in vinculados:
                    prev_rec.fecha_pago = curr.fecha_pago
                    notas_pago_conjunto[prev_rec.fila_ods] = detalle
                notas_pago_conjunto[curr.fila_ods] = detalle

    # 5. Componer observaciones finales de cada recibo
    for recibo, concepto_pago, notas_extra in datos_intermedios:
        partes: List[str] = []
        if recibo.fila_ods in notas_pago_conjunto:
            partes.append(notas_pago_conjunto[recibo.fila_ods])
        elif (
            concepto_pago
            and concepto_pago not in ("?",)
            and concepto_pago.lower() != "pag"
            and re.sub(r"\s+", " ", concepto_pago).lower() != recibo.concepto.lower()
        ):
            partes.append(f"Concepto pago: {concepto_pago}")

        partes.extend(notas_extra)
        recibo.observaciones = " | ".join(partes)
        resultado.recibos.append(recibo)

    # 6. Calcular totales por ejercicio para cuadrar con las filas "AÑO YYYY"
    por_anio: dict[int, List[ReciboImportado]] = {}
    for r in resultado.recibos:
        por_anio.setdefault(r.ejercicio, []).append(r)

    anios_resumen = {res.ejercicio for res in resultado.resumenes_anuales}
    for anio_extra in sorted(set(por_anio) - anios_resumen):
        resultado.resumenes_anuales.append(
            ResumenAnualODS(
                ejercicio=anio_extra,
                fila_ods=por_anio[anio_extra][-1].fila_ods,
                gastado_hoja=None,
                liquidado_hoja=anio_extra in liquidados_sueltos,
            )
        )
    resultado.resumenes_anuales.sort(key=lambda x: x.ejercicio)

    for res in resultado.resumenes_anuales:
        items = por_anio.get(res.ejercicio, [])
        res.emitido_calculado = sum((x.importe for x in items), Decimal("0.00"))
        res.pagado_calculado = sum((x.importe for x in items if x.fecha_pago is not None), Decimal("0.00"))
        res.pendiente_calculado = sum((x.importe for x in items if x.fecha_pago is None), Decimal("0.00"))
        if res.gastado_hoja is not None and res.gastado_hoja != res.pagado_calculado:
            resultado.avisos.append(
                f"Ejercicio {res.ejercicio}: gastado en hoja ({res.gastado_hoja:.2f} €) != "
                f"pagado calculado ({res.pagado_calculado:.2f} €)."
            )

    return resultado
