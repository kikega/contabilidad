"""Utilidades compartidas de HTTP, redirecciones seguras y exportación CSV."""

import csv
import io
from typing import Any, Iterable, Optional, Sequence

from django.http import HttpRequest, HttpResponse
from django.utils.http import url_has_allowed_host_and_scheme

_PREFIJOS_FORMULA_CSV = ("=", "+", "-", "@", "\t", "\r")


def next_url_valida(request: HttpRequest, next_url: Optional[str]) -> Optional[str]:
    """Devuelve 'next_url' únicamente si es una URL interna segura (evita open redirects)."""
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return None


def sanitizar_celda_csv(valor: Any) -> Any:
    """Neutraliza fórmulas peligrosas (CSV Formula Injection) únicamente en cadenas de texto."""
    if isinstance(valor, str) and valor.startswith(_PREFIJOS_FORMULA_CSV):
        return f"'{valor}"
    return valor


def respuesta_csv(
    nombre_archivo: str,
    encabezados: Sequence[str],
    filas: Iterable[Sequence[Any]],
) -> HttpResponse:
    """Construye una HttpResponse CSV UTF-8 con BOM y delimitador ';' lista para Excel/LibreOffice."""
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([sanitizar_celda_csv(h) for h in encabezados])
    for fila in filas:
        writer.writerow([sanitizar_celda_csv(c) for c in fila])

    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{nombre_archivo}"'
    return response
