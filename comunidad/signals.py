"""Señales para mantener sincronizados los PDFs almacenados con los registros de la comunidad.

- Al eliminar un recibo o acta se borra su fichero asociado una vez confirmada la transacción.
- Al sustituir o quitar el fichero de un registro se borra el fichero anterior tras confirmarse el guardado.
"""

from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from comunidad.models import ActaComunidad, ReciboComunidad

CAMPOS_FICHERO = {
    ReciboComunidad: "justificante",
    ActaComunidad: "documento",
}


def _programar_borrado(storage: Any, nombre: str) -> None:
    if storage and nombre:
        transaction.on_commit(lambda s=storage, n=nombre: s.delete(n))


@receiver(post_delete, sender=ReciboComunidad)
@receiver(post_delete, sender=ActaComunidad)
def borrar_fichero_al_eliminar(sender: type, instance: Any, **kwargs: Any) -> None:
    fichero = getattr(instance, CAMPOS_FICHERO[sender])
    if fichero and fichero.name:
        _programar_borrado(fichero.storage, fichero.name)


@receiver(pre_save, sender=ReciboComunidad)
@receiver(pre_save, sender=ActaComunidad)
def capturar_fichero_anterior(sender: type, instance: Any, **kwargs: Any) -> None:
    instance._fichero_anterior = None
    if not instance.pk:
        return
    campo = CAMPOS_FICHERO[sender]
    anterior = sender.objects.filter(pk=instance.pk).values_list(campo, flat=True).first()
    actual = getattr(instance, campo)
    if anterior and anterior != (actual.name if actual else ""):
        instance._fichero_anterior = (actual.storage, anterior)


@receiver(post_save, sender=ReciboComunidad)
@receiver(post_save, sender=ActaComunidad)
def borrar_fichero_sustituido(sender: type, instance: Any, **kwargs: Any) -> None:
    prev = getattr(instance, "_fichero_anterior", None)
    if hasattr(instance, "_fichero_anterior"):
        delattr(instance, "_fichero_anterior")
    if prev:
        storage, nombre = prev
        _programar_borrado(storage, nombre)
