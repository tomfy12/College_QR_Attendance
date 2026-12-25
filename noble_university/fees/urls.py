from django.urls import path

from . import views

app_name = "fees"

urlpatterns = [
    path("receipts/", views.fee_receipt_view, name="fee_receipt"),
    path("payable/", views.payable_fee_view, name="payable_fee"),
]
