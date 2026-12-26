from collections import Counter

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from fees.models import Fee, seed_demo_receipts_for_fee


class Command(BaseCommand):
    help = (
        "Idempotently generates batch-wise simulated UPI demo receipts for assigned BCA "
        "students based on their enrolment number prefix (24/25/26/27)."
    )

    def handle(self, *args, **options):
        staff_user = (
            User.objects.filter(is_staff=True, is_active=True)
            .order_by("-is_superuser", "id")
            .first()
        )
        if staff_user is None:
            raise CommandError("At least one active staff user is required to seed demo receipts.")

        fee_accounts = Fee.objects.select_related("student", "course").order_by(
            "student__enrolment_number"
        )
        total_created = 0
        batch_student_counts = Counter()
        batch_receipt_counts = Counter()
        unsupported = []

        for fee in fee_accounts:
            created, batch = seed_demo_receipts_for_fee(fee=fee, staff_user=staff_user)
            if batch is None:
                unsupported.append(fee.student.enrolment_number)
                continue
            batch_student_counts[batch] += 1
            batch_receipt_counts[batch] += created
            total_created += created

        for enrolment_no in unsupported:
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped enrolment {enrolment_no}: unsupported admission batch prefix."
                )
            )

        summary_parts = [
            f"{batch} batch: {batch_student_counts[batch]} student(s), {batch_receipt_counts[batch]} new receipt(s)"
            for batch in sorted(batch_student_counts)
        ]
        summary_text = "; ".join(summary_parts) if summary_parts else "no eligible accounts"
        self.stdout.write(
            self.style.SUCCESS(
                f"Demo fee receipt seeding complete: {total_created} new receipt(s) ({summary_text})."
            )
        )
