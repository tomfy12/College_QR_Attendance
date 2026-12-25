from django.contrib import admin

from .models import Student


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("enrolment_number", "full_name", "get_email", "created_at")
    search_fields = ("enrolment_number", "full_name", "user__email")

    @admin.display(description="Email", ordering="user__email")
    def get_email(self, obj):
        return obj.user.email
