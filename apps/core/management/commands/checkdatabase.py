from django.core.management.base import BaseCommand

from config.database import check_database_connection


class Command(BaseCommand):
    help = "Verify PostgreSQL 17 is reachable without displaying credentials."

    def handle(self, *args, **options):
        check_database_connection()
        self.stdout.write(self.style.SUCCESS("PostgreSQL 17 connection is ready."))
