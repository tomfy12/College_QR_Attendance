from django.contrib import admin

from .models import Course, Subject, Timetable


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "duration_years")
    search_fields = ("code", "name")


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "course", "semester")
    list_filter = ("course", "semester")
    search_fields = ("code", "name")


@admin.register(Timetable)
class TimetableAdmin(admin.ModelAdmin):
    list_display = ("day_of_week", "subject", "start_time", "end_time", "classroom")
    list_filter = ("day_of_week", "subject__course", "subject__semester")
    search_fields = ("subject__code", "subject__name", "classroom")
