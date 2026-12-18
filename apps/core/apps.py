from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"

    def ready(self) -> None:
        from django.db.backends.signals import connection_created

        from config.database import require_postgresql17

        connection_created.connect(
            require_postgresql17, dispatch_uid="vaani-postgresql17", weak=False
        )
