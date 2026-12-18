"""ASGI entrypoint for the Django backend (not the voice worker)."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_asgi_application()

from config.database import check_database_connection  # noqa: E402

check_database_connection()
