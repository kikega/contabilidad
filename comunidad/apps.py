from django.apps import AppConfig


class ComunidadConfig(AppConfig):
    name = "comunidad"
    verbose_name = "Comunidad de propietarios"

    def ready(self) -> None:
        from comunidad import signals  # noqa: F401
