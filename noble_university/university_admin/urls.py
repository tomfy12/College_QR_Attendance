from django.urls import path

from . import views

app_name = "university_admin"

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    # Student Management
    path("students/", views.student_list_view, name="student_list"),
    path("students/add/", views.student_add_view, name="student_add"),
    path("students/<int:student_id>/", views.student_detail_view, name="student_detail"),
    path("students/<int:student_id>/edit/", views.student_edit_view, name="student_edit"),
    path(
        "students/<int:student_id>/toggle-status/",
        views.student_toggle_active_view,
        name="student_toggle",
    ),
    # Faculty Management
    path("faculty/", views.faculty_list_view, name="faculty_list"),
    path("faculty/add/", views.faculty_add_view, name="faculty_add"),
    path("faculty/<int:user_id>/edit/", views.faculty_edit_view, name="faculty_edit"),
    path(
        "faculty/<int:user_id>/toggle-status/",
        views.faculty_toggle_active_view,
        name="faculty_toggle",
    ),
    # Course Management
    path("courses/", views.course_list_view, name="course_list"),
    path("courses/add/", views.course_add_view, name="course_add"),
    path("courses/<int:course_id>/edit/", views.course_edit_view, name="course_edit"),
    # Batch & Semester Management
    path("batches/", views.batch_list_view, name="batch_list"),
    path("batches/sync/", views.batch_sync_view, name="batch_sync"),
    # Subject Management
    path("subjects/", views.subject_list_view, name="subject_list"),
    path("subjects/add/", views.subject_add_view, name="subject_add"),
    path("subjects/<int:subject_id>/edit/", views.subject_edit_view, name="subject_edit"),
    # Timetable Management
    path("timetable/", views.timetable_list_view, name="timetable_list"),
    path("timetable/add/", views.timetable_add_view, name="timetable_add"),
    path("timetable/<int:slot_id>/edit/", views.timetable_edit_view, name="timetable_edit"),
    path(
        "timetable/<int:slot_id>/delete/",
        views.timetable_delete_view,
        name="timetable_delete",
    ),
    # Attendance & QR Sessions (read-only)
    path("attendance/", views.attendance_list_view, name="attendance_list"),
    path("qr-sessions/", views.qr_session_list_view, name="qr_session_list"),
    path(
        "qr-sessions/<int:session_id>/",
        views.qr_session_detail_view,
        name="qr_session_detail",
    ),
    # Fee Management & Receipts (read-only)
    path("fees/", views.fee_list_view, name="fee_list"),
    path("fees/<int:fee_id>/", views.fee_detail_view, name="fee_detail"),
    path("receipts/", views.receipt_list_view, name="receipt_list"),
    path("receipts/<int:receipt_id>/", views.receipt_detail_view, name="receipt_detail"),
    path(
        "receipts/<int:receipt_id>/download/",
        views.receipt_download_view,
        name="receipt_download",
    ),
    # Account Management
    path("accounts/", views.account_list_view, name="account_list"),
    path(
        "accounts/<int:user_id>/toggle-status/",
        views.account_toggle_active_view,
        name="account_toggle",
    ),
]
