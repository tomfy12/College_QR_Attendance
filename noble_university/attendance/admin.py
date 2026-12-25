from django.contrib import admin

from .models import Attendance, QRSession


@admin.register(QRSession)
class QRSessionAdmin(admin.ModelAdmin):
    list_display = ("subject", "created_by", "created_at", "expires_at", "is_active")
    list_filter = ("is_active", "subject")
    search_fields = ("subject__code", "subject__name")
    readonly_fields = ("token_hash", "session_code_hash", "created_at")


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "date", "status", "remarks", "marked_at")
    list_filter = ("status", "date", "subject")
    search_fields = ("student__enrolment_number", "student__full_name", "remarks")
