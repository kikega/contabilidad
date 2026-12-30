from django.apps import AppConfig


class SegurosConfig(AppConfig):
    name = "seguros"

    def ready(self) -> None:
        from seguros import signals  # noqa: F401
