from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from academics.models import Course
from accounts.models import Student

from .models import (
    Fee,
    FeeReceipt,
    FeeReversal,
    SemesterFee,
    add_months,
    create_fee_account_for_student,
    record_fee_payment,
    reverse_fee_receipt,
    seed_demo_receipts_for_fee,
)


class FeeManagementBackendTests(TestCase):
    def setUp(self):
        self.bca = Course.objects.create(
            code="BCA",
            name="Bachelor of Computer Applications",
            duration_years=3,
        )
        self.staff_user = User.objects.create_user(
            username="fee_admin",
            email="fee_admin@nobleuniversity.edu.in",
            password="StaffPassword#2026",
            is_staff=True,
        )
        self.student_user = User.objects.create_user(
            username="240430901",
            email="s901@example.com",
            password="StudentPassword#2026",
        )
        self.student = Student.objects.create(
            user=self.student_user,
            enrolment_number="240430901",
            full_name="Test Fee Student",
            course=self.bca,
            semester=5,
        )
        self.other_user = User.objects.create_user(
            username="240430902",
            email="s902@example.com",
            password="StudentPassword#2026",
        )
        self.other_student = Student.objects.create(
            user=self.other_user,
            enrolment_number="240430902",
            full_name="Other Fee Student",
            course=self.bca,
            semester=5,
        )

    def test_bca_fee_structure_and_six_semester_due_dates(self):
        admission = date(2024, 7, 15)
        fee = create_fee_account_for_student(self.student, admission_date=admission)

        self.assertEqual(fee.admission_fee, Decimal("5000.00"))
        self.assertEqual(fee.semester_fees.count(), 6)
        self.assertEqual(fee.regular_total_fee, Decimal("125000.00"))
        self.assertEqual(fee.total_payable, Decimal("125000.00"))
        self.assertEqual(fee.remaining_balance, Decimal("125000.00"))

        due_dates = list(fee.semester_fees.values_list("semester_number", "due_date"))
        expected = [(sem, add_months(admission, (sem - 1) * 6)) for sem in range(1, 7)]
        self.assertEqual(due_dates, expected)

    def test_admission_fee_payment_and_partial_authorization(self):
        fee = create_fee_account_for_student(self.student)

        # Partial admission rejected unless authorized
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_ADMISSION,
                amount_received=Decimal("2000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
            )

        # Authorize partial admission and pay in two parts
        fee.allow_partial_admission = True
        fee.save(update_fields=["allow_partial_admission"])

        r1 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("2000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
        )
        self.assertEqual(r1.payment_status, FeeReceipt.STATUS_PARTIAL)
        self.assertEqual(r1.previous_amount_paid, Decimal("0.00"))
        self.assertEqual(r1.remaining_amount_after, Decimal("3000.00"))
        self.assertEqual(fee.admission_status, "PARTIAL")

        r2 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("3000.00"),
            payment_method=FeeReceipt.METHOD_UPI,
            transaction_reference="UPI-ADM-1001",
        )
        self.assertEqual(r2.payment_status, FeeReceipt.STATUS_PAID)
        self.assertEqual(r2.previous_amount_paid, Decimal("2000.00"))
        self.assertEqual(r2.remaining_amount_after, Decimal("0.00"))
        self.assertEqual(fee.admission_status, "PAID")

        # Duplicate admission collection rejected
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_ADMISSION,
                amount_received=Decimal("5000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
            )

    def test_partial_semester_payments_generate_separate_receipts(self):
        fee = create_fee_account_for_student(self.student)
        sem1 = fee.semester_fees.get(semester_number=1)

        r1 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_SEMESTER,
            semester_fee=sem1,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
        )
        sem1.refresh_from_db()
        self.assertEqual(r1.amount_received, Decimal("5000.00"))
        self.assertEqual(r1.payment_status, FeeReceipt.STATUS_PARTIAL)
        self.assertEqual(sem1.status, SemesterFee.STATUS_PARTIAL)

        r2 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_SEMESTER,
            semester_fee=sem1,
            amount_received=Decimal("8000.00"),
            payment_method=FeeReceipt.METHOD_UPI,
            transaction_reference="UPI-SEM1-002",
        )
        sem1.refresh_from_db()
        self.assertEqual(r2.amount_received, Decimal("8000.00"))
        self.assertEqual(r2.previous_amount_paid, Decimal("5000.00"))
        self.assertEqual(r2.remaining_amount_after, Decimal("7000.00"))
        self.assertEqual(sem1.status, SemesterFee.STATUS_PARTIAL)

        r3 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_SEMESTER,
            semester_fee=sem1,
            amount_received=Decimal("7000.00"),
            payment_method=FeeReceipt.METHOD_BANK_TRANSFER,
            transaction_reference="NEFT-SEM1-003",
        )
        sem1.refresh_from_db()
        self.assertEqual(r3.amount_received, Decimal("7000.00"))
        self.assertEqual(r3.payment_status, FeeReceipt.STATUS_PAID)
        self.assertEqual(sem1.status, SemesterFee.STATUS_PAID)
        self.assertEqual(fee.receipts.count(), 3)
        self.assertEqual(fee.amount_received, Decimal("20000.00"))
        self.assertEqual(fee.remaining_balance, Decimal("105000.00"))

        # Other semesters stay UNPAID
        self.assertEqual(
            fee.semester_fees.filter(status=SemesterFee.STATUS_UNPAID).count(), 5
        )

    def test_discount_policy_single_transaction_and_seed_permanence(self):
        # Create 10 more students so total >= 10 BCA students for seed_fees
        for idx in range(3, 13):
            u = User.objects.create_user(
                username=f"2404309{idx:02d}",
                email=f"s9{idx:02d}@example.com",
                password="StudentPassword#2026",
            )
            Student.objects.create(
                user=u,
                enrolment_number=f"2404309{idx:02d}",
                full_name=f"Student {idx}",
                course=self.bca,
                semester=5,
            )

        call_command("seed_fees")
        first_eligible_ids = set(
            Fee.objects.filter(discount_eligible=True).values_list("id", flat=True)
        )
        self.assertEqual(len(first_eligible_ids), 10)

        # Running seed_fees again must never rerandomize
        call_command("seed_fees")
        second_eligible_ids = set(
            Fee.objects.filter(discount_eligible=True).values_list("id", flat=True)
        )
        self.assertEqual(first_eligible_ids, second_eligible_ids)

        eligible_fee = Fee.objects.filter(discount_eligible=True).first()
        ineligible_fee = Fee.objects.filter(discount_eligible=False).first()

        # Ineligible student cannot claim discount
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=ineligible_fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
                amount_received=Decimal("122000.00"),
                payment_method=FeeReceipt.METHOD_BANK_TRANSFER,
                transaction_reference="NEFT-INELIGIBLE",
            )

        # Eligible student cannot pay partial amount for discount
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=eligible_fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
                amount_received=Decimal("100000.00"),
                payment_method=FeeReceipt.METHOD_BANK_TRANSFER,
                transaction_reference="NEFT-PARTIAL-DISC",
            )

        # Eligible student paying full ₹1,22,000 in ONE transaction succeeds
        disc_receipt = record_fee_payment(
            fee=eligible_fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
            amount_received=Decimal("122000.00"),
            payment_method=FeeReceipt.METHOD_BANK_TRANSFER,
            transaction_reference="NEFT-DISC-FULL-01",
        )
        eligible_fee.refresh_from_db()
        self.assertTrue(eligible_fee.discount_claimed)
        self.assertEqual(disc_receipt.original_total_fee, Decimal("125000.00"))
        self.assertEqual(disc_receipt.discount_applied, Decimal("3000.00"))
        self.assertEqual(eligible_fee.total_payable, Decimal("122000.00"))
        self.assertEqual(eligible_fee.remaining_balance, Decimal("0.00"))
        self.assertEqual(
            eligible_fee.semester_fees.filter(status=SemesterFee.STATUS_PAID).count(), 6
        )

        # Duplicate discount claim is rejected
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=eligible_fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
                amount_received=Decimal("122000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
            )

        # Student with prior normal payment cannot claim discount later
        eligible_fee_2 = Fee.objects.filter(discount_eligible=True, discount_claimed=False).first()
        record_fee_payment(
            fee=eligible_fee_2,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
        )
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=eligible_fee_2,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
                amount_received=Decimal("122000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
            )

    def test_payment_validation_security_and_reversal_audit_history(self):
        fee = create_fee_account_for_student(self.student)
        sem1 = fee.semester_fees.get(semester_number=1)

        # Students cannot record or reverse payments
        with self.assertRaises(PermissionDenied):
            record_fee_payment(
                fee=fee,
                staff_user=self.student_user,
                component=FeeReceipt.COMPONENT_ADMISSION,
                amount_received=Decimal("5000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
            )

        # Zero / negative / overpayment rejected
        for bad_amt in (Decimal("0.00"), Decimal("-500.00"), Decimal("25000.00")):
            with self.assertRaises(ValidationError):
                record_fee_payment(
                    fee=fee,
                    staff_user=self.staff_user,
                    component=FeeReceipt.COMPONENT_SEMESTER,
                    semester_fee=sem1,
                    amount_received=bad_amt,
                    payment_method=FeeReceipt.METHOD_CASH,
                )

        r1 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_SEMESTER,
            semester_fee=sem1,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_UPI,
            transaction_reference="UPI-REV-001",
            receipt_number="REC-FIXED-001",
        )
        r2 = record_fee_payment(
            fee=fee,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_SEMESTER,
            semester_fee=sem1,
            amount_received=Decimal("15000.00"),
            payment_method=FeeReceipt.METHOD_UPI,
            transaction_reference="UPI-REV-002",
        )
        sem1.refresh_from_db()
        self.assertEqual(sem1.status, SemesterFee.STATUS_PAID)

        # Duplicate receipt number & transaction reference rejected
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_ADMISSION,
                amount_received=Decimal("5000.00"),
                payment_method=FeeReceipt.METHOD_CASH,
                receipt_number="REC-FIXED-001",
            )
        with self.assertRaises(ValidationError):
            record_fee_payment(
                fee=fee,
                staff_user=self.staff_user,
                component=FeeReceipt.COMPONENT_ADMISSION,
                amount_received=Decimal("5000.00"),
                payment_method=FeeReceipt.METHOD_UPI,
                transaction_reference="UPI-REV-001",
            )

        # Reversal requires a non-empty reason and staff permissions
        with self.assertRaises(PermissionDenied):
            reverse_fee_receipt(receipt=r2, reason="Wrong", staff_user=self.student_user)
        with self.assertRaises(ValidationError):
            reverse_fee_receipt(receipt=r2, reason="   ", staff_user=self.staff_user)

        reversal = reverse_fee_receipt(
            receipt=r2,
            reason="Entered under wrong student receipt",
            staff_user=self.staff_user,
        )
        self.assertIsInstance(reversal, FeeReversal)
        r2.refresh_from_db()
        sem1.refresh_from_db()
        self.assertTrue(r2.is_reversed)
        # Original receipt is never deleted
        self.assertEqual(FeeReceipt.objects.filter(pk=r2.pk).count(), 1)
        # Reversed amount no longer counts toward paid balance or semester status
        self.assertEqual(sem1.amount_paid, Decimal("5000.00"))
        self.assertEqual(sem1.status, SemesterFee.STATUS_PARTIAL)
        self.assertEqual(fee.amount_received, Decimal("5000.00"))
        self.assertEqual(fee.remaining_balance, Decimal("120000.00"))

        # Reversing the same receipt twice fails
        with self.assertRaises(ValidationError):
            reverse_fee_receipt(
                receipt=r2,
                reason="Duplicate reversal",
                staff_user=self.staff_user,
            )

    def test_student_views_enforce_ownership_and_isolation(self):
        fee_one = create_fee_account_for_student(self.student)
        fee_two = create_fee_account_for_student(self.other_student)

        record_fee_payment(
            fee=fee_one,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
            receipt_number="REC-OWN-001",
        )
        record_fee_payment(
            fee=fee_two,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
            receipt_number="REC-OTHER-002",
        )

        self.client.force_login(self.student_user)
        receipts_res = self.client.get(reverse("fees:fee_receipt"), HTTP_HOST="localhost")
        self.assertEqual(receipts_res.status_code, 200)
        self.assertEqual(list(receipts_res.context["receipts"].values_list("receipt_number", flat=True)), ["REC-OWN-001"])

        payable_res = self.client.get(reverse("fees:payable_fee"), HTTP_HOST="localhost")
        self.assertEqual(payable_res.status_code, 200)
        self.assertEqual(payable_res.context["fee_account"], fee_one)
        self.assertEqual(len(payable_res.context["semester_fees"]), 6)

    def test_batch_wise_demo_seeding_idempotency_and_balances(self):
        batches = [
            ("240430911", 2024, 6, "Semester 6", 6, "₹1,05,000", "₹20,000"),
            ("250430911", 2025, 4, "Semester 4", 5, "₹85,000", "₹40,000"),
            ("260430911", 2026, 2, "Semester 2", 3, "₹45,000", "₹80,000"),
            ("270430911", 2027, None, "Starting Soon – Your Batch", 1, "₹5,000", "₹1,20,000"),
        ]
        created_students = []
        for enrol, _, sem, _, _, _, _ in batches:
            user = User.objects.create_user(
                username=enrol,
                email=f"{enrol}@example.com",
                password="StudentPassword#2026",
            )
            st = Student.objects.create(
                user=user,
                enrolment_number=enrol,
                full_name=f"Batch {enrol[:2]} Student",
                course=self.bca,
                semester=sem,
            )
            create_fee_account_for_student(st)
            created_students.append((st, enrol))

        # Unsupported prefix student & unassigned student
        bad_prefix_user = User.objects.create_user(
            username="990430911",
            email="990430911@example.com",
            password="StudentPassword#2026",
        )
        bad_prefix_student = Student.objects.create(
            user=bad_prefix_user,
            enrolment_number="990430911",
            full_name="Unsupported Prefix Student",
            course=self.bca,
            semester=5,
        )
        bad_prefix_fee = create_fee_account_for_student(bad_prefix_student)

        no_fee_user = User.objects.create_user(
            username="240431999",
            email="nofee@example.com",
            password="StudentPassword#2026",
        )
        Student.objects.create(
            user=no_fee_user,
            enrolment_number="240431999",
            full_name="No Fee Student",
        )

        # Genuine receipt on self.student must stay is_demo=False and untouched
        create_fee_account_for_student(self.student)
        genuine = record_fee_payment(
            fee=self.student.fee_account,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_CASH,
            receipt_number="GEN-ADM-001",
        )
        self.assertFalse(genuine.is_demo)

        call_command("seed_demo_fees")
        total_after_first = FeeReceipt.objects.count()
        # Re-running must produce zero duplicates
        call_command("seed_demo_fees")
        self.assertEqual(FeeReceipt.objects.count(), total_after_first)

        # Unsupported prefix & unassigned got 0 demo receipts
        self.assertEqual(bad_prefix_fee.receipts.filter(is_demo=True).count(), 0)
        self.assertEqual(FeeReceipt.objects.filter(student__user=no_fee_user).count(), 0)

        # Genuine receipt remained untouched and is_demo=False
        genuine.refresh_from_db()
        self.assertFalse(genuine.is_demo)
        self.assertEqual(genuine.receipt_number, "GEN-ADM-001")
        self.assertEqual(
            self.student.fee_account.receipts.filter(
                component=FeeReceipt.COMPONENT_ADMISSION, is_demo=True
            ).count(),
            0,
        )

        # No Semester 6 demo receipt generated anywhere
        self.assertEqual(
            FeeReceipt.objects.filter(is_demo=True, semester_number=6).count(), 0
        )

        # Every demo receipt uses UPI, unique receipt_number & unique transaction_reference
        demo_receipts = FeeReceipt.objects.filter(is_demo=True)
        self.assertEqual(
            demo_receipts.exclude(payment_method=FeeReceipt.METHOD_UPI).count(), 0
        )
        rec_nums = list(demo_receipts.values_list("receipt_number", flat=True))
        tx_refs = list(demo_receipts.values_list("transaction_reference", flat=True))
        self.assertEqual(len(rec_nums), len(set(rec_nums)))
        self.assertEqual(len(tx_refs), len(set(tx_refs)))

        # Verify each batch's receipt count, dates, centralized academic status, and totals
        for st, enrol in created_students:
            st.refresh_from_db()
            batch_cfg = [b for b in batches if b[0] == enrol][0]
            _, batch_year, expected_sem, expected_label, expected_count, expected_paid, expected_rem = batch_cfg
            self.assertEqual(st.semester, expected_sem)

            self.assertEqual(st.fee_account.receipts.filter(is_demo=True).count(), expected_count)
            self.client.force_login(st.user)

            list_res = self.client.get(reverse("fees:fee_receipt"), HTTP_HOST="localhost")
            self.assertEqual(list_res.status_code, 200)
            self.assertEqual(list_res.context["academic_status"]["label"], expected_label)
            self.assertContains(list_res, expected_label)
            self.assertContains(list_res, f"{batch_year} Batch")
            if batch_year == 2027:
                self.assertNotContains(list_res, "Semester 1")
            self.assertNotContains(list_res, "DEMO – NOT VALID AS PROOF OF PAYMENT")
            self.assertNotContains(list_res, "demo-receipt-warning")
            self.assertNotContains(
                list_res,
                "Simulated demonstration receipts are displayed below for portal review",
            )
            self.assertNotContains(list_res, "badge-demo")
            self.assertEqual(list_res.context["receipts"].count(), expected_count)

            payable_res = self.client.get(reverse("fees:payable_fee"), HTTP_HOST="localhost")
            self.assertEqual(payable_res.status_code, 200)
            self.assertEqual(payable_res.context["academic_status"]["label"], expected_label)
            self.assertContains(payable_res, expected_label)
            self.assertContains(payable_res, "Semester 6")
            self.assertNotContains(payable_res, "DEMO – NOT VALID AS PROOF OF PAYMENT")
            self.assertNotContains(payable_res, "demo-receipt-warning")
            self.assertContains(payable_res, "₹1,20,000")
            self.assertContains(payable_res, "₹5,000")
            self.assertContains(payable_res, "₹1,25,000")
            self.assertContains(payable_res, expected_paid)
            self.assertContains(payable_res, expected_rem)
            self.assertContains(payable_res, "NOT PAID")

        # Verify exact batch dates on 2025, 2026, 2027 batches
        sem_dates_2025 = list(
            FeeReceipt.objects.filter(student__enrolment_number="250430911", is_demo=True)
            .order_by("payment_date", "semester_number")
            .values_list("component", "semester_number", "payment_date")
        )
        self.assertEqual(
            sem_dates_2025,
            [
                ("ADMISSION", None, date(2025, 6, 15)),
                ("SEMESTER", 1, date(2025, 11, 15)),
                ("SEMESTER", 2, date(2026, 5, 15)),
                ("SEMESTER", 3, date(2026, 11, 15)),
                ("SEMESTER", 4, date(2027, 5, 15)),
            ],
        )
        sem_dates_2026 = list(
            FeeReceipt.objects.filter(student__enrolment_number="260430911", is_demo=True)
            .order_by("payment_date", "semester_number")
            .values_list("component", "semester_number", "payment_date")
        )
        self.assertEqual(
            sem_dates_2026,
            [
                ("ADMISSION", None, date(2026, 6, 15)),
                ("SEMESTER", 1, date(2026, 11, 15)),
                ("SEMESTER", 2, date(2027, 5, 15)),
            ],
        )
        sem_dates_2027 = list(
            FeeReceipt.objects.filter(student__enrolment_number="270430911", is_demo=True)
            .values_list("component", "semester_number", "payment_date")
        )
        self.assertEqual(sem_dates_2027, [("ADMISSION", None, date(2027, 6, 15))])

    def test_receipt_detail_download_security_reversal_unassigned_and_demo_discount_isolation(self):
        fee_one = create_fee_account_for_student(self.student)
        fee_one.discount_eligible = True
        fee_one.save(update_fields=["discount_eligible"])
        create_fee_account_for_student(self.other_student)

        no_fee_user = User.objects.create_user(
            username="240431888",
            email="nofee2@example.com",
            password="StudentPassword#2026",
        )
        Student.objects.create(
            user=no_fee_user,
            enrolment_number="240431888",
            full_name="Unassigned Fee Student",
        )

        # Seed demo receipts for student & other_student
        seed_demo_receipts_for_fee(fee=fee_one, staff_user=self.staff_user)
        seed_demo_receipts_for_fee(fee=self.other_student.fee_account, staff_user=self.staff_user)

        # Demo receipts must NOT block genuine discount eligibility
        fee_one.refresh_from_db()
        self.assertTrue(fee_one.can_claim_discount())

        sample_demo = fee_one.receipts.filter(is_demo=True, semester_number=1).first()
        other_demo = self.other_student.fee_account.receipts.filter(is_demo=True).first()

        self.client.force_login(self.student_user)
        detail_res = self.client.get(
            reverse("fees:receipt_detail", args=[sample_demo.pk]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(detail_res.status_code, 200)
        self.assertNotContains(detail_res, "DEMO – NOT VALID AS PROOF OF PAYMENT")
        self.assertNotContains(detail_res, "demo-receipt-warning")
        self.assertContains(
            detail_res,
            "Simulated demonstration receipt — not valid as genuine proof of payment.",
        )
        self.assertContains(detail_res, sample_demo.receipt_number)
        self.assertContains(detail_res, sample_demo.transaction_reference)
        self.assertContains(detail_res, "UPI")
        self.assertContains(detail_res, "Semester 5")

        download_res = self.client.get(
            reverse("fees:receipt_download", args=[sample_demo.pk]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(download_res.status_code, 200)
        self.assertIn("attachment;", download_res.get("Content-Disposition", ""))
        self.assertNotContains(download_res, "DEMO – NOT VALID AS PROOF OF PAYMENT")
        self.assertContains(
            download_res,
            "Simulated demonstration receipt — not valid as genuine proof of payment.",
        )
        self.assertContains(download_res, sample_demo.receipt_number)

        # Cross-student receipt access must return 404
        forbidden_detail = self.client.get(
            reverse("fees:receipt_detail", args=[other_demo.pk]),
            HTTP_HOST="localhost",
        )
        forbidden_download = self.client.get(
            reverse("fees:receipt_download", args=[other_demo.pk]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(forbidden_detail.status_code, 404)
        self.assertEqual(forbidden_download.status_code, 404)

        # Reversed receipt must be excluded from completed receipt listing
        reverse_fee_receipt(
            receipt=sample_demo, reason="Demo test reversal", staff_user=self.staff_user
        )
        list_res = self.client.get(reverse("fees:fee_receipt"), HTTP_HOST="localhost")
        self.assertNotContains(list_res, sample_demo.receipt_number)

        # Genuine discount claim still succeeds because genuine_amount_received == 0
        disc_receipt = record_fee_payment(
            fee=fee_one,
            staff_user=self.staff_user,
            component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
            amount_received=Decimal("122000.00"),
            payment_method=FeeReceipt.METHOD_BANK_TRANSFER,
            transaction_reference="NEFT-GEN-DISC-1",
        )
        self.assertFalse(disc_receipt.is_demo)
        genuine_detail = self.client.get(
            reverse("fees:receipt_detail", args=[disc_receipt.pk]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(genuine_detail.status_code, 200)
        self.assertContains(genuine_detail, "Official university fee receipt.")
        self.assertNotContains(genuine_detail, "not valid as genuine proof of payment")
        self.assertNotContains(genuine_detail, "DEMO – NOT VALID AS PROOF OF PAYMENT")

        # Unassigned student sees clear message without errors
        self.client.force_login(no_fee_user)
        for url_name in ("fees:fee_receipt", "fees:payable_fee"):
            res = self.client.get(reverse(url_name), HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, "Your fee account has not yet been assigned.")
