from django.shortcuts import render

from accounts.views import student_login_required


@student_login_required
def fee_receipt_view(request):
    return render(
        request,
        "fee_receipt.html",
        {
            "student": request.user.student_profile,
            "active_page": "fee_receipt",
        },
    )


@student_login_required
def payable_fee_view(request):
    return render(
        request,
        "payable_fee.html",
        {
            "student": request.user.student_profile,
            "active_page": "payable_fee",
        },
    )
