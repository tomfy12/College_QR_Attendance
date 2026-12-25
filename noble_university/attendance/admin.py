from django.contrib import admin

from .models import Attendance


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "date", "status", "remarks", "marked_at")
    list_filter = ("status", "date")
    search_fields = ("student__enrolment_number", "student__full_name", "remarks")
