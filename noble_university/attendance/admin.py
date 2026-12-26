from django.contrib import admin

from .models import Attendance, QRSession


@admin.register(QRSession)
class QRSessionAdmin(admin.ModelAdmin):
    list_display = (
        "session_target",
        "course",
        "semester",
        "subject",
        "attendance_date",
        "created_by",
        "created_at",
        "expires_at",
        "is_active",
    )
    list_filter = ("is_active", "course", "semester", "attendance_date")
    search_fields = (
        "course__code",
        "course__name",
        "subject__code",
        "subject__name",
        "created_by__username",
    )
    readonly_fields = ("token_hash", "session_code_hash", "created_at")

    @admin.display(description="Session")
    def session_target(self, obj):
        return obj.display_label


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = (
        "student",
        "date",
        "status",
        "is_legacy_lecture",
        "subject",
        "remarks",
        "marked_at",
    )
    list_filter = ("status", "is_legacy_lecture", "date", "subject")
    search_fields = (
        "student__enrolment_number",
        "student__full_name",
        "remarks",
        "subject__code",
    )
