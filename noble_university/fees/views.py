from decimal import Decimal

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string

from accounts.views import student_login_required

from .models import (
    BCA_TOTAL_SEMESTERS,
    Fee,
    FeeReceipt,
    get_admission_batch,
)


@student_login_required
def fee_receipt_view(request):
    student = request.user.student_profile
    fee_account = Fee.objects.filter(student=student).select_related("course").first()
    receipts = (
        FeeReceipt.objects.filter(student=student, is_reversed=False)
        .select_related("semester_fee", "created_by")
        .order_by("-payment_date", "-created_at")
    )
    has_demo_receipts = receipts.filter(is_demo=True).exists()
    admission_batch = get_admission_batch(student.enrolment_number)
    fee_current_semester = (
        (student.semester or BCA_TOTAL_SEMESTERS) if fee_account is not None else None
    )

    return render(
        request,
        "fee_receipt.html",
        {
            "student": student,
            "active_page": "fee_receipt",
            "fee_account": fee_account,
            "receipts": receipts,
            "has_demo_receipts": has_demo_receipts,
            "admission_batch": admission_batch,
            "fee_current_semester": fee_current_semester,
        },
    )


@student_login_required
def fee_receipt_detail_view(request, receipt_id):
    student = request.user.student_profile
    receipt = get_object_or_404(
        FeeReceipt.objects.select_related(
            "student", "fee__course", "semester_fee", "created_by"
        ),
        pk=receipt_id,
        student=student,
    )
    admission_batch = get_admission_batch(student.enrolment_number)

    return render(
        request,
        "fee_receipt_detail.html",
        {
            "student": student,
            "active_page": "fee_receipt",
            "receipt": receipt,
            "admission_batch": admission_batch,
            "fee_current_semester": student.semester or BCA_TOTAL_SEMESTERS,
        },
    )


@student_login_required
def fee_receipt_download_view(request, receipt_id):
    student = request.user.student_profile
    receipt = get_object_or_404(
        FeeReceipt.objects.select_related(
            "student", "fee__course", "semester_fee", "created_by"
        ),
        pk=receipt_id,
        student=student,
    )
    admission_batch = get_admission_batch(student.enrolment_number)
    html_content = render_to_string(
        "fee_receipt_download.html",
        {
            "student": student,
            "receipt": receipt,
            "admission_batch": admission_batch,
            "fee_current_semester": student.semester or BCA_TOTAL_SEMESTERS,
        },
    )
    safe_number = "".join(
        ch for ch in receipt.receipt_number if ch.isalnum() or ch in ("-", "_")
    )
    response = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="Noble_University_Receipt_{safe_number}.html"'
    )
    return response


@student_login_required
def payable_fee_view(request):
    student = request.user.student_profile
    fee_account = Fee.objects.filter(student=student).select_related("course").first()
    semester_fees = (
        list(fee_account.semester_fees.all()) if fee_account is not None else []
    )
    admission_receipt = None
    has_demo_receipts = False
    course_fee_total = Decimal("0.00")

    if fee_account is not None:
        admission_receipt = (
            fee_account.valid_receipts()
            .filter(component=FeeReceipt.COMPONENT_ADMISSION)
            .order_by("-payment_date", "-created_at")
            .first()
        )
        has_demo_receipts = fee_account.valid_receipts().filter(is_demo=True).exists()
        course_fee_total = fee_account.course_fee_total

    admission_batch = get_admission_batch(student.enrolment_number)
    fee_current_semester = (
        (student.semester or BCA_TOTAL_SEMESTERS) if fee_account is not None else None
    )

    return render(
        request,
        "payable_fee.html",
        {
            "student": student,
            "active_page": "payable_fee",
            "fee_account": fee_account,
            "semester_fees": semester_fees,
            "course_fee_total": course_fee_total,
            "admission_payment_date": (
                admission_receipt.payment_date if admission_receipt else None
            ),
            "has_demo_receipts": has_demo_receipts,
            "admission_batch": admission_batch,
            "fee_current_semester": fee_current_semester,
        },
    )
