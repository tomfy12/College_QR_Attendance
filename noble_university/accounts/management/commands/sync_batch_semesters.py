from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import sync_batch_semesters


class Command(BaseCommand):
    help = (
        "Synchronizes Student.semester for assigned students using enrolment prefixes "
        "(24->Sem 6, 25->Sem 4, 26->Sem 2, 27->None/Starting Soon), leaving unassigned students unchanged."
    )

    def handle(self, *args, **options):
        with transaction.atomic():
            updated = sync_batch_semesters()
        self.stdout.write(
            self.style.SUCCESS(
                f"Batch semester synchronization complete: {updated} student record(s) updated."
            )
        )
