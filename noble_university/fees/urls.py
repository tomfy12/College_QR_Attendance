from django.urls import path

from . import views

app_name = "fees"

urlpatterns = [
    path("receipts/", views.fee_receipt_view, name="fee_receipt"),
    path(
        "receipts/<int:receipt_id>/",
        views.fee_receipt_detail_view,
        name="receipt_detail",
    ),
    path(
        "receipts/<int:receipt_id>/download/",
        views.fee_receipt_download_view,
        name="receipt_download",
    ),
    path("payable/", views.payable_fee_view, name="payable_fee"),
]
