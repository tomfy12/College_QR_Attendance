from django.contrib import admin
from django.urls import include, path

from accounts.views import home_view

urlpatterns = [
    path("admin/", admin.site.urls),
    path("university-admin/", include("university_admin.urls")),
    path("", home_view, name="home"),
    path("accounts/", include("accounts.urls")),
    path("attendance/", include("attendance.urls")),
    path("academics/", include("academics.urls")),
    path("fees/", include("fees.urls")),
]
