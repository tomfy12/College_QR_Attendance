from django.contrib import admin

from .models import Student


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = (
        "enrolment_number",
        "full_name",
        "course",
        "semester",
        "get_email",
        "created_at",
    )
    list_filter = ("course", "semester")
    search_fields = ("enrolment_number", "full_name", "user__email")

    @admin.display(description="Email", ordering="user__email")
    def get_email(self, obj):
        return obj.user.email

    def has_add_permission(self, request):
        # Student creation is restricted exclusively to authorized Faculty Portal accounts.
        return False
