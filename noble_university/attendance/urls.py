from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.attendance_home, name="attendance_home"),
    path("scan/", views.scan_qr_attendance, name="scan_qr"),
    path("faculty/login/", views.faculty_login_view, name="faculty_login"),
    path("faculty/logout/", views.faculty_logout_view, name="faculty_logout"),
    path(
        "faculty/register-student/",
        views.faculty_register_student_view,
        name="faculty_register_student",
    ),
    path("faculty/", views.faculty_dashboard, name="faculty_dashboard"),
]
