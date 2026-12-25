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
