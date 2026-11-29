"""Señales para mantener sincronizados los PDFs almacenados con los registros de la comunidad.

- Al eliminar un recibo o acta se borra su fichero asociado.
- Al sustituir o quitar el fichero de un registro se borra el fichero anterior.
"""

from typing import Any

from django.db.models.signals import post_delete, pre_save
from django.dispatch import receiver

from comunidad.models import ActaComunidad, ReciboComunidad

CAMPOS_FICHERO = {
    ReciboComunidad: "justificante",
    ActaComunidad: "documento",
}


def _borrar_fichero(fichero: Any) -> None:
    if fichero and fichero.name:
        fichero.storage.delete(fichero.name)


@receiver(post_delete, sender=ReciboComunidad)
@receiver(post_delete, sender=ActaComunidad)
def borrar_fichero_al_eliminar(sender: type, instance: Any, **kwargs: Any) -> None:
    _borrar_fichero(getattr(instance, CAMPOS_FICHERO[sender]))


@receiver(pre_save, sender=ReciboComunidad)
@receiver(pre_save, sender=ActaComunidad)
def borrar_fichero_sustituido(sender: type, instance: Any, **kwargs: Any) -> None:
    if not instance.pk:
        return
    campo = CAMPOS_FICHERO[sender]
    anterior = sender.objects.filter(pk=instance.pk).values_list(campo, flat=True).first()
    actual = getattr(instance, campo)
    if anterior and anterior != (actual.name if actual else ""):
        actual.storage.delete(anterior)
