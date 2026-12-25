from django.shortcuts import render

from accounts.views import student_login_required

from .models import Fee, FeeReceipt


@student_login_required
def fee_receipt_view(request):
    student = request.user.student_profile
    fee_account = Fee.objects.filter(student=student).select_related("course").first()
    receipts = (
        FeeReceipt.objects.filter(student=student)
        .select_related("semester_fee", "created_by")
        .order_by("-payment_date", "-created_at")
    )

    return render(
        request,
        "fee_receipt.html",
        {
            "student": student,
            "active_page": "fee_receipt",
            "fee_account": fee_account,
            "receipts": receipts,
        },
    )


@student_login_required
def payable_fee_view(request):
    student = request.user.student_profile
    fee_account = Fee.objects.filter(student=student).select_related("course").first()
    semester_fees = (
        fee_account.semester_fees.all() if fee_account is not None else []
    )

    return render(
        request,
        "payable_fee.html",
        {
            "student": student,
            "active_page": "payable_fee",
            "fee_account": fee_account,
            "semester_fees": semester_fees,
        },
    )
