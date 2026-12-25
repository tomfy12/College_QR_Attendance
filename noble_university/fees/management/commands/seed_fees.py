import random

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import Student
from fees.models import Fee, create_fee_account_for_student


class Command(BaseCommand):
    help = (
        "Initializes BCA fee accounts and 6 semester fees for applicable BCA students, "
        "and permanently selects 10 random eligible students once for the ₹3,000 discount."
    )

    def handle(self, *args, **options):
        bca_students = Student.objects.filter(course__code="BCA").select_related(
            "course"
        )
        created_accounts = 0

        for student in bca_students:
            existed = Fee.objects.filter(student=student).exists()
            create_fee_account_for_student(student)
            if not existed:
                created_accounts += 1

        # Permanently select 10 students once; never rerandomize or replace if already chosen.
        newly_selected = 0
        with transaction.atomic():
            existing_eligible = Fee.objects.select_for_update().filter(
                discount_eligible=True
            )
            if not existing_eligible.exists():
                candidate_ids = list(
                    Fee.objects.filter(course__code="BCA")
                    .order_by("id")
                    .values_list("id", flat=True)
                )
                if len(candidate_ids) >= 10:
                    chosen_ids = random.SystemRandom().sample(candidate_ids, 10)
                    Fee.objects.filter(id__in=chosen_ids).update(
                        discount_eligible=True
                    )
                    newly_selected = len(chosen_ids)

        total_fees = Fee.objects.count()
        total_eligible = Fee.objects.filter(discount_eligible=True).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Fee setup complete: {created_accounts} new fee account(s), "
                f"{total_fees} total fee account(s), "
                f"{total_eligible} discount-eligible student(s) ({newly_selected} newly selected)."
            )
        )
