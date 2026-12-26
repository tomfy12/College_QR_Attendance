import calendar
import secrets
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from academics.models import Course
from accounts.models import Student

DEFAULT_ADMISSION_FEE = Decimal("5000.00")
DEFAULT_SEMESTER_FEE = Decimal("20000.00")
DEFAULT_DISCOUNT_AMOUNT = Decimal("3000.00")
BCA_TOTAL_SEMESTERS = 6
SEMESTER_GAP_MONTHS = 6

BATCH_PREFIX_MAP = {
    "24": 2024,
    "25": 2025,
    "26": 2026,
    "27": 2027,
}

# Batch-wise simulated payment dates (Admission + Semesters paid to date)
DEMO_PAYMENT_SCHEDULES = {
    2024: [
        ("ADMISSION", None, date(2024, 6, 15), DEFAULT_ADMISSION_FEE),
        ("SEMESTER", 1, date(2024, 11, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 2, date(2025, 5, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 3, date(2025, 11, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 4, date(2026, 5, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 5, date(2026, 11, 15), DEFAULT_SEMESTER_FEE),
    ],
    2025: [
        ("ADMISSION", None, date(2025, 6, 15), DEFAULT_ADMISSION_FEE),
        ("SEMESTER", 1, date(2025, 11, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 2, date(2026, 5, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 3, date(2026, 11, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 4, date(2027, 5, 15), DEFAULT_SEMESTER_FEE),
    ],
    2026: [
        ("ADMISSION", None, date(2026, 6, 15), DEFAULT_ADMISSION_FEE),
        ("SEMESTER", 1, date(2026, 11, 15), DEFAULT_SEMESTER_FEE),
        ("SEMESTER", 2, date(2027, 5, 15), DEFAULT_SEMESTER_FEE),
    ],
    2027: [
        ("ADMISSION", None, date(2027, 6, 15), DEFAULT_ADMISSION_FEE),
    ],
}


def get_admission_batch(enrolment_number):
    cleaned = (enrolment_number or "").strip()
    if len(cleaned) < 2 or not cleaned[:2].isdigit():
        return None
    return BATCH_PREFIX_MAP.get(cleaned[:2])


def add_months(source_date, months):
    month_index = source_date.month - 1 + months
    year = source_date.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(source_date.day, last_day))


def generate_receipt_number():
    today_str = timezone.localdate().strftime("%Y%m%d")
    suffix = secrets.token_hex(3).upper()
    return f"NU-FEE-{today_str}-{suffix}"


class Fee(models.Model):
    student = models.OneToOneField(
        Student,
        on_delete=models.CASCADE,
        related_name="fee_account",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="fee_accounts",
    )
    admission_date = models.DateField(default=timezone.localdate)
    admission_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=DEFAULT_ADMISSION_FEE,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    allow_partial_admission = models.BooleanField(default=False)
    discount_eligible = models.BooleanField(default=False)
    discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=DEFAULT_DISCOUNT_AMOUNT,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    discount_claimed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["student__enrolment_number"]

    def valid_receipts(self):
        return self.receipts.filter(is_reversed=False)

    def genuine_receipts(self):
        return self.receipts.filter(is_reversed=False, is_demo=False)

    @property
    def course_fee_total(self):
        return self.semester_fees.aggregate(total=Sum("scheduled_amount"))[
            "total"
        ] or Decimal("0.00")

    @property
    def regular_total_fee(self):
        return self.admission_fee + self.course_fee_total

    @property
    def effective_discount(self):
        if self.discount_eligible and self.discount_claimed:
            return self.discount_amount
        return Decimal("0.00")

    @property
    def discounted_total_fee(self):
        if not self.discount_eligible:
            return self.regular_total_fee
        return max(self.regular_total_fee - self.discount_amount, Decimal("0.00"))

    @property
    def total_payable(self):
        return max(self.regular_total_fee - self.effective_discount, Decimal("0.00"))

    @property
    def genuine_amount_received(self):
        return self.genuine_receipts().aggregate(total=Sum("amount_received"))[
            "total"
        ] or Decimal("0.00")

    @property
    def amount_received(self):
        if (
            self.discount_claimed
            and self.genuine_receipts()
            .filter(component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM)
            .exists()
        ):
            return self.genuine_amount_received
        return self.valid_receipts().aggregate(total=Sum("amount_received"))[
            "total"
        ] or Decimal("0.00")

    @property
    def remaining_balance(self):
        return max(self.total_payable - self.amount_received, Decimal("0.00"))

    @property
    def admission_paid(self):
        if (
            self.discount_claimed
            and self.genuine_receipts()
            .filter(component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM)
            .exists()
        ):
            return self.admission_fee
        return self.valid_receipts().filter(
            component=FeeReceipt.COMPONENT_ADMISSION
        ).aggregate(total=Sum("amount_received"))["total"] or Decimal("0.00")

    @property
    def admission_remaining(self):
        return max(self.admission_fee - self.admission_paid, Decimal("0.00"))

    @property
    def admission_status(self):
        if self.admission_remaining == Decimal("0.00"):
            return "PAID"
        if self.admission_paid > Decimal("0.00"):
            return "PARTIAL"
        return "UNPAID"

    def can_claim_discount(self):
        return (
            self.discount_eligible
            and not self.discount_claimed
            and self.genuine_amount_received == Decimal("0.00")
        )

    def __str__(self):
        return f"Fee Account: {self.student.enrolment_number} ({self.course.code})"


class SemesterFee(models.Model):
    STATUS_UNPAID = "UNPAID"
    STATUS_PARTIAL = "PARTIAL"
    STATUS_PAID = "PAID"
    STATUS_CHOICES = [
        (STATUS_UNPAID, "Unpaid"),
        (STATUS_PARTIAL, "Partial"),
        (STATUS_PAID, "Paid"),
    ]

    fee = models.ForeignKey(
        Fee,
        on_delete=models.CASCADE,
        related_name="semester_fees",
    )
    semester_number = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(BCA_TOTAL_SEMESTERS)]
    )
    scheduled_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=DEFAULT_SEMESTER_FEE,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    due_date = models.DateField()
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=STATUS_UNPAID,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["semester_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["fee", "semester_number"],
                name="unique_fee_semester",
            ),
            models.CheckConstraint(
                condition=Q(semester_number__gte=1, semester_number__lte=6),
                name="semester_number_1_to_6",
            ),
        ]

    @property
    def amount_paid(self):
        if (
            self.fee.discount_claimed
            and self.fee.genuine_receipts()
            .filter(component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM)
            .exists()
        ):
            return self.scheduled_amount
        return self.receipts.filter(
            is_reversed=False,
            component=FeeReceipt.COMPONENT_SEMESTER,
        ).aggregate(total=Sum("amount_received"))["total"] or Decimal("0.00")

    @property
    def remaining_amount(self):
        return max(self.scheduled_amount - self.amount_paid, Decimal("0.00"))

    def recalculate_status(self):
        paid = self.amount_paid
        if paid >= self.scheduled_amount:
            new_status = self.STATUS_PAID
        elif paid > Decimal("0.00"):
            new_status = self.STATUS_PARTIAL
        else:
            new_status = self.STATUS_UNPAID

        if self.status != new_status:
            self.status = new_status
            self.save(update_fields=["status", "updated_at"])
        return self.status

    def __str__(self):
        return f"{self.fee.student.enrolment_number} - Sem {self.semester_number} ({self.status})"


class FeeReceipt(models.Model):
    COMPONENT_ADMISSION = "ADMISSION"
    COMPONENT_SEMESTER = "SEMESTER"
    COMPONENT_DISCOUNT_LUMP_SUM = "DISCOUNT_LUMP_SUM"
    COMPONENT_CHOICES = [
        (COMPONENT_ADMISSION, "Admission Fee"),
        (COMPONENT_SEMESTER, "Semester Fee"),
        (COMPONENT_DISCOUNT_LUMP_SUM, "Full Course Discounted Lump-Sum"),
    ]

    METHOD_CASH = "CASH"
    METHOD_UPI = "UPI"
    METHOD_BANK_TRANSFER = "BANK_TRANSFER"
    METHOD_CHEQUE = "CHEQUE"
    METHOD_OTHER = "OTHER"
    METHOD_CHOICES = [
        (METHOD_CASH, "Cash"),
        (METHOD_UPI, "UPI"),
        (METHOD_BANK_TRANSFER, "Bank Transfer"),
        (METHOD_CHEQUE, "Cheque"),
        (METHOD_OTHER, "Other"),
    ]

    STATUS_PARTIAL = "PARTIAL"
    STATUS_PAID = "PAID"
    STATUS_CHOICES = [
        (STATUS_PARTIAL, "Partial"),
        (STATUS_PAID, "Paid"),
    ]

    receipt_number = models.CharField(max_length=40, unique=True)
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="fee_receipts",
    )
    fee = models.ForeignKey(
        Fee,
        on_delete=models.PROTECT,
        related_name="receipts",
    )
    component = models.CharField(max_length=25, choices=COMPONENT_CHOICES)
    semester_fee = models.ForeignKey(
        SemesterFee,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="receipts",
    )
    semester_number = models.PositiveSmallIntegerField(null=True, blank=True)
    amount_received = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    payment_date = models.DateField(default=timezone.localdate)
    payment_method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    transaction_reference = models.CharField(max_length=80, blank=True, default="")
    previous_amount_paid = models.DecimalField(max_digits=10, decimal_places=2)
    remaining_amount_after = models.DecimalField(max_digits=10, decimal_places=2)
    payment_status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    original_total_fee = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    discount_applied = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    is_demo = models.BooleanField(default=False)
    is_reversed = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="recorded_fee_receipts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_received__gt=Decimal("0.00")),
                name="fee_receipt_positive_amount",
            ),
            models.UniqueConstraint(
                fields=["transaction_reference"],
                condition=~Q(transaction_reference=""),
                name="unique_nonempty_tx_reference",
            ),
        ]

    def __str__(self):
        return f"{self.receipt_number} - {self.student.enrolment_number} (₹{self.amount_received})"


class FeeReversal(models.Model):
    receipt = models.OneToOneField(
        FeeReceipt,
        on_delete=models.PROTECT,
        related_name="reversal",
    )
    reason = models.TextField()
    reversed_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="fee_reversals",
    )
    reversed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-reversed_at"]

    def clean(self):
        if not (self.reason or "").strip():
            raise ValidationError({"reason": "A reversal reason is required."})

    def __str__(self):
        return f"Reversal for {self.receipt.receipt_number}"


def create_fee_account_for_student(student, admission_date=None):
    if student.course is None:
        raise ValidationError("Student must be assigned a course before creating a fee account.")

    base_date = admission_date or timezone.localdate(student.created_at)
    with transaction.atomic():
        fee, _ = Fee.objects.get_or_create(
            student=student,
            defaults={
                "course": student.course,
                "admission_date": base_date,
                "admission_fee": DEFAULT_ADMISSION_FEE,
                "discount_amount": DEFAULT_DISCOUNT_AMOUNT,
            },
        )
        for sem in range(1, BCA_TOTAL_SEMESTERS + 1):
            SemesterFee.objects.get_or_create(
                fee=fee,
                semester_number=sem,
                defaults={
                    "scheduled_amount": DEFAULT_SEMESTER_FEE,
                    "due_date": add_months(fee.admission_date, (sem - 1) * SEMESTER_GAP_MONTHS),
                },
            )
    return fee


def _validate_staff_and_payment_inputs(
    staff_user, amount_received, payment_method, transaction_reference, receipt_number
):
    if not staff_user or not staff_user.is_authenticated or not staff_user.is_staff:
        raise PermissionDenied("Only authorized staff can record or reverse fee payments.")

    try:
        amount = Decimal(amount_received)
    except Exception as exc:
        raise ValidationError("Invalid payment amount.") from exc

    if amount <= Decimal("0.00"):
        raise ValidationError("Payment amount must be greater than zero.")

    valid_methods = {choice[0] for choice in FeeReceipt.METHOD_CHOICES}
    if payment_method not in valid_methods:
        raise ValidationError("Invalid payment method.")

    tx_ref = (transaction_reference or "").strip()
    if payment_method in {
        FeeReceipt.METHOD_UPI,
        FeeReceipt.METHOD_BANK_TRANSFER,
        FeeReceipt.METHOD_CHEQUE,
    } and not tx_ref:
        raise ValidationError(
            "Transaction/reference number is required for UPI, Bank Transfer, and Cheque payments."
        )

    if tx_ref and FeeReceipt.objects.filter(transaction_reference=tx_ref).exists():
        raise ValidationError("This transaction/reference number has already been used.")

    rec_no = (receipt_number or "").strip() or generate_receipt_number()
    while FeeReceipt.objects.filter(receipt_number=rec_no).exists():
        if receipt_number:
            raise ValidationError("This receipt number already exists.")
        rec_no = generate_receipt_number()

    return amount, tx_ref, rec_no


def record_fee_payment(
    *,
    fee,
    staff_user,
    component,
    amount_received,
    payment_method,
    semester_fee=None,
    transaction_reference="",
    payment_date=None,
    receipt_number="",
):
    amount, tx_ref, rec_no = _validate_staff_and_payment_inputs(
        staff_user, amount_received, payment_method, transaction_reference, receipt_number
    )
    pay_date = payment_date or timezone.localdate()

    with transaction.atomic():
        locked_fee = (
            Fee.objects.select_for_update()
            .select_related("student", "course")
            .get(pk=fee.pk)
        )

        if component == FeeReceipt.COMPONENT_ADMISSION:
            if semester_fee is not None:
                raise ValidationError(
                    "Admission fee payment cannot be combined with a semester fee."
                )
            if locked_fee.discount_claimed:
                raise ValidationError(
                    "Full discounted course fee has already been paid."
                )
            prev_paid = locked_fee.admission_paid
            remaining_before = locked_fee.admission_remaining
            if remaining_before <= Decimal("0.00"):
                raise ValidationError("Admission fee has already been paid in full.")
            if amount > remaining_before:
                raise ValidationError(
                    f"Payment exceeds remaining admission fee (₹{remaining_before})."
                )
            if amount < remaining_before and not locked_fee.allow_partial_admission:
                raise ValidationError(
                    "Partial admission fee payment is not authorized for this student."
                )
            remaining_after = remaining_before - amount
            status = (
                FeeReceipt.STATUS_PAID
                if remaining_after == Decimal("0.00")
                else FeeReceipt.STATUS_PARTIAL
            )
            receipt = FeeReceipt.objects.create(
                receipt_number=rec_no,
                student=locked_fee.student,
                fee=locked_fee,
                component=FeeReceipt.COMPONENT_ADMISSION,
                semester_fee=None,
                semester_number=None,
                amount_received=amount,
                payment_date=pay_date,
                payment_method=payment_method,
                transaction_reference=tx_ref,
                previous_amount_paid=prev_paid,
                remaining_amount_after=remaining_after,
                payment_status=status,
                created_by=staff_user,
            )
            return receipt

        if component == FeeReceipt.COMPONENT_SEMESTER:
            if semester_fee is None:
                raise ValidationError("A semester fee record is required.")
            if locked_fee.discount_claimed:
                raise ValidationError(
                    "Full discounted course fee has already been paid."
                )
            locked_sem = SemesterFee.objects.select_for_update().get(pk=semester_fee.pk)
            if locked_sem.fee_id != locked_fee.id:
                raise ValidationError(
                    "Selected semester fee does not belong to this student's fee account."
                )
            prev_paid = locked_sem.amount_paid
            remaining_before = locked_sem.scheduled_amount - prev_paid
            if remaining_before <= Decimal("0.00"):
                raise ValidationError(
                    f"Semester {locked_sem.semester_number} fee is already fully paid."
                )
            if amount > remaining_before:
                raise ValidationError(
                    f"Payment exceeds remaining Semester {locked_sem.semester_number} balance (₹{remaining_before})."
                )
            remaining_after = remaining_before - amount
            status = (
                FeeReceipt.STATUS_PAID
                if remaining_after == Decimal("0.00")
                else FeeReceipt.STATUS_PARTIAL
            )
            try:
                receipt = FeeReceipt.objects.create(
                    receipt_number=rec_no,
                    student=locked_fee.student,
                    fee=locked_fee,
                    component=FeeReceipt.COMPONENT_SEMESTER,
                    semester_fee=locked_sem,
                    semester_number=locked_sem.semester_number,
                    amount_received=amount,
                    payment_date=pay_date,
                    payment_method=payment_method,
                    transaction_reference=tx_ref,
                    previous_amount_paid=prev_paid,
                    remaining_amount_after=remaining_after,
                    payment_status=status,
                    created_by=staff_user,
                )
            except IntegrityError as exc:
                raise ValidationError(
                    "Duplicate receipt number or transaction reference."
                ) from exc
            locked_sem.recalculate_status()
            return receipt

        if component == FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM:
            if semester_fee is not None:
                raise ValidationError(
                    "Lump-sum discount payment cannot be mixed with an individual semester."
                )
            if not locked_fee.discount_eligible:
                raise ValidationError("This student is not eligible for the discount.")
            if locked_fee.discount_claimed:
                raise ValidationError("This discount has already been claimed.")
            if locked_fee.genuine_amount_received > Decimal("0.00"):
                raise ValidationError(
                    "Students with existing partial or semester payments cannot claim the lump-sum discount."
                )
            expected_amount = locked_fee.discounted_total_fee
            if amount != expected_amount:
                raise ValidationError(
                    f"Discounted lump-sum payment must be the exact full amount of ₹{expected_amount} in one transaction."
                )

            receipt = FeeReceipt.objects.create(
                receipt_number=rec_no,
                student=locked_fee.student,
                fee=locked_fee,
                component=FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM,
                semester_fee=None,
                semester_number=None,
                amount_received=amount,
                payment_date=pay_date,
                payment_method=payment_method,
                transaction_reference=tx_ref,
                previous_amount_paid=Decimal("0.00"),
                remaining_amount_after=Decimal("0.00"),
                payment_status=FeeReceipt.STATUS_PAID,
                original_total_fee=locked_fee.regular_total_fee,
                discount_applied=locked_fee.discount_amount,
                created_by=staff_user,
            )
            locked_fee.discount_claimed = True
            locked_fee.save(update_fields=["discount_claimed", "updated_at"])
            locked_fee.semester_fees.update(status=SemesterFee.STATUS_PAID)
            return receipt

        raise ValidationError("Unsupported payment component.")


def reverse_fee_receipt(*, receipt, reason, staff_user):
    if not staff_user or not staff_user.is_authenticated or not staff_user.is_staff:
        raise PermissionDenied("Only authorized staff can reverse fee payments.")

    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise ValidationError("A reversal reason is required.")

    with transaction.atomic():
        locked_receipt = FeeReceipt.objects.select_for_update().get(pk=receipt.pk)
        locked_fee = Fee.objects.select_for_update().get(pk=locked_receipt.fee_id)

        if locked_receipt.is_reversed or hasattr(locked_receipt, "reversal"):
            raise ValidationError("This receipt has already been reversed.")

        reversal = FeeReversal.objects.create(
            receipt=locked_receipt,
            reason=cleaned_reason,
            reversed_by=staff_user,
        )
        locked_receipt.is_reversed = True
        locked_receipt.save(update_fields=["is_reversed"])

        if locked_receipt.component == FeeReceipt.COMPONENT_DISCOUNT_LUMP_SUM:
            locked_fee.discount_claimed = False
            locked_fee.save(update_fields=["discount_claimed", "updated_at"])
            for sem_fee in locked_fee.semester_fees.all():
                sem_fee.recalculate_status()
        elif locked_receipt.semester_fee is not None:
            locked_receipt.semester_fee.recalculate_status()

        return reversal


def seed_demo_receipts_for_fee(*, fee, staff_user):
    if not staff_user or not staff_user.is_authenticated or not staff_user.is_staff:
        raise PermissionDenied("Only authorized staff can seed demo fee receipts.")

    batch = get_admission_batch(fee.student.enrolment_number)
    if batch is None:
        return 0, None

    schedule = DEMO_PAYMENT_SCHEDULES.get(batch, [])
    created_count = 0

    with transaction.atomic():
        locked_fee = (
            Fee.objects.select_for_update()
            .select_related("student", "course")
            .get(pk=fee.pk)
        )
        if locked_fee.discount_claimed:
            return 0, batch

        enrol = locked_fee.student.enrolment_number.strip().upper()

        for component, sem_num, pay_date, amount in schedule:
            suffix = "ADM" if sem_num is None else f"S{sem_num}"
            rec_no = f"DEMO-{enrol}-{suffix}"
            tx_ref = f"DEMO-UPI-{enrol}-{suffix}"

            if FeeReceipt.objects.filter(
                Q(receipt_number=rec_no) | Q(transaction_reference=tx_ref)
            ).exists():
                continue

            if FeeReceipt.objects.filter(
                fee=locked_fee,
                component=component,
                semester_number=sem_num,
                is_reversed=False,
            ).exists():
                continue

            sem_fee = None
            if component == FeeReceipt.COMPONENT_SEMESTER:
                sem_fee = (
                    locked_fee.semester_fees.select_for_update()
                    .filter(semester_number=sem_num)
                    .first()
                )
                if sem_fee is None or sem_fee.amount_paid >= sem_fee.scheduled_amount:
                    continue
                if amount > sem_fee.remaining_amount:
                    continue
                prev_paid = sem_fee.amount_paid
                remaining_after = sem_fee.scheduled_amount - prev_paid - amount
            else:
                if locked_fee.admission_remaining <= Decimal("0.00"):
                    continue
                if amount > locked_fee.admission_remaining:
                    continue
                prev_paid = locked_fee.admission_paid
                remaining_after = locked_fee.admission_remaining - amount

            status = (
                FeeReceipt.STATUS_PAID
                if remaining_after == Decimal("0.00")
                else FeeReceipt.STATUS_PARTIAL
            )
            FeeReceipt.objects.create(
                receipt_number=rec_no,
                student=locked_fee.student,
                fee=locked_fee,
                component=component,
                semester_fee=sem_fee,
                semester_number=sem_num,
                amount_received=amount,
                payment_date=pay_date,
                payment_method=FeeReceipt.METHOD_UPI,
                transaction_reference=tx_ref,
                previous_amount_paid=prev_paid,
                remaining_amount_after=remaining_after,
                payment_status=status,
                is_demo=True,
                created_by=staff_user,
            )
            if sem_fee is not None:
                sem_fee.recalculate_status()
            created_count += 1

    return created_count, batch
