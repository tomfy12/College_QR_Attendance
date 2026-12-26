from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from .models import (
    Fee,
    FeeReceipt,
    FeeReversal,
    SemesterFee,
    record_fee_payment,
    reverse_fee_receipt,
)


class SemesterFeeInline(admin.TabularInline):
    model = SemesterFee
    extra = 0
    readonly_fields = ("semester_number", "amount_paid_display", "status", "updated_at")
    fields = (
        "semester_number",
        "scheduled_amount",
        "due_date",
        "amount_paid_display",
        "status",
    )

    @admin.display(description="Amount Paid")
    def amount_paid_display(self, obj):
        return f"₹{obj.amount_paid}"

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Fee)
class FeeAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "course",
        "total_payable_display",
        "amount_received_display",
        "remaining_balance_display",
        "admission_status_display",
        "discount_eligible",
        "discount_claimed",
    )
    list_filter = (
        "course",
        "discount_eligible",
        "discount_claimed",
        "allow_partial_admission",
    )
    search_fields = ("student__enrolment_number", "student__full_name")
    readonly_fields = (
        "discount_eligible",
        "discount_claimed",
        "total_payable_display",
        "amount_received_display",
        "remaining_balance_display",
        "admission_status_display",
        "created_at",
        "updated_at",
    )
    inlines = [SemesterFeeInline]

    @admin.display(description="Total Payable")
    def total_payable_display(self, obj):
        return f"₹{obj.total_payable}"

    @admin.display(description="Amount Received")
    def amount_received_display(self, obj):
        return f"₹{obj.amount_received}"

    @admin.display(description="Remaining Balance")
    def remaining_balance_display(self, obj):
        return f"₹{obj.remaining_balance}"

    @admin.display(description="Admission Status")
    def admission_status_display(self, obj):
        return obj.admission_status


class FeeReceiptAdminForm(forms.ModelForm):
    class Meta:
        model = FeeReceipt
        fields = (
            "fee",
            "component",
            "semester_fee",
            "amount_received",
            "payment_date",
            "payment_method",
            "transaction_reference",
            "receipt_number",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["receipt_number"].required = False
        self.fields["receipt_number"].help_text = (
            "Leave blank to auto-generate a unique receipt number."
        )

    def clean(self):
        cleaned = super().clean()
        if self.instance and self.instance.pk:
            return cleaned
        fee = cleaned.get("fee")
        component = cleaned.get("component")
        semester_fee = cleaned.get("semester_fee")
        if component == FeeReceipt.COMPONENT_SEMESTER and semester_fee is None:
            raise ValidationError("Select a Semester Fee for semester payments.")
        if (
            component == FeeReceipt.COMPONENT_SEMESTER
            and fee is not None
            and semester_fee is not None
            and semester_fee.fee_id != fee.id
        ):
            raise ValidationError(
                "Selected Semester Fee does not belong to the chosen Fee Account."
            )
        return cleaned


@admin.register(FeeReceipt)
class FeeReceiptAdmin(admin.ModelAdmin):
    form = FeeReceiptAdminForm
    list_display = (
        "receipt_number",
        "student",
        "component",
        "semester_number",
        "amount_received",
        "payment_date",
        "payment_method",
        "payment_status",
        "is_demo",
        "is_reversed",
        "created_by",
    )
    list_filter = (
        "component",
        "payment_method",
        "payment_status",
        "is_demo",
        "is_reversed",
        "payment_date",
    )
    search_fields = (
        "receipt_number",
        "student__enrolment_number",
        "student__full_name",
        "transaction_reference",
    )

    def get_readonly_fields(self, request, obj=None):
        if obj is not None:
            return (
                "receipt_number",
                "student",
                "fee",
                "component",
                "semester_fee",
                "semester_number",
                "amount_received",
                "payment_date",
                "payment_method",
                "transaction_reference",
                "previous_amount_paid",
                "remaining_amount_after",
                "payment_status",
                "original_total_fee",
                "discount_applied",
                "is_demo",
                "is_reversed",
                "created_by",
                "created_at",
            )
        return ()

    def save_model(self, request, obj, form, change):
        if change:
            return
        created = record_fee_payment(
            fee=form.cleaned_data["fee"],
            staff_user=request.user,
            component=form.cleaned_data["component"],
            semester_fee=form.cleaned_data.get("semester_fee"),
            amount_received=form.cleaned_data["amount_received"],
            payment_date=form.cleaned_data["payment_date"],
            payment_method=form.cleaned_data["payment_method"],
            transaction_reference=form.cleaned_data.get("transaction_reference", ""),
            receipt_number=form.cleaned_data.get("receipt_number", ""),
        )
        obj.pk = created.pk

    def has_delete_permission(self, request, obj=None):
        return False


class FeeReversalAdminForm(forms.ModelForm):
    class Meta:
        model = FeeReversal
        fields = ("receipt", "reason")

    def clean_receipt(self):
        receipt = self.cleaned_data["receipt"]
        if receipt.is_reversed or hasattr(receipt, "reversal"):
            raise ValidationError("This receipt has already been reversed.")
        return receipt

    def clean_reason(self):
        reason = (self.cleaned_data.get("reason") or "").strip()
        if not reason:
            raise ValidationError("A reversal reason is required.")
        return reason


@admin.register(FeeReversal)
class FeeReversalAdmin(admin.ModelAdmin):
    form = FeeReversalAdminForm
    list_display = ("receipt", "reason", "reversed_by", "reversed_at")
    search_fields = (
        "receipt__receipt_number",
        "receipt__student__enrolment_number",
        "reason",
    )
    readonly_fields = ("reversed_by", "reversed_at")

    def save_model(self, request, obj, form, change):
        if change:
            return
        created = reverse_fee_receipt(
            receipt=form.cleaned_data["receipt"],
            reason=form.cleaned_data["reason"],
            staff_user=request.user,
        )
        obj.pk = created.pk

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
