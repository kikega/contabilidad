"""Señales para mantener sincronizados los PDFs de pólizas de seguro tras commit."""

from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from seguros.models import Seguro


def _programar_borrado(storage: Any, nombre: str) -> None:
    if storage and nombre:
        transaction.on_commit(lambda s=storage, n=nombre: s.delete(n))


@receiver(post_delete, sender=Seguro)
def borrar_poliza_al_eliminar(sender: type, instance: Seguro, **kwargs: Any) -> None:
    if instance.documento_poliza and instance.documento_poliza.name:
        _programar_borrado(instance.documento_poliza.storage, instance.documento_poliza.name)


@receiver(pre_save, sender=Seguro)
def capturar_poliza_anterior(sender: type, instance: Seguro, **kwargs: Any) -> None:
    instance._poliza_anterior = None
    if not instance.pk:
        return
    anterior = Seguro.objects.filter(pk=instance.pk).values_list("documento_poliza", flat=True).first()
    actual = instance.documento_poliza
    if anterior and anterior != (actual.name if actual else ""):
        instance._poliza_anterior = (actual.storage, anterior)


@receiver(post_save, sender=Seguro)
def borrar_poliza_sustituida(sender: type, instance: Seguro, **kwargs: Any) -> None:
    prev = getattr(instance, "_poliza_anterior", None)
    if hasattr(instance, "_poliza_anterior"):
        delattr(instance, "_poliza_anterior")
    if prev:
        storage, nombre = prev
        _programar_borrado(storage, nombre)
