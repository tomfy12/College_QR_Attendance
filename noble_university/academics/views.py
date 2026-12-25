from django.shortcuts import render

from accounts.views import student_login_required

from .models import Subject, Timetable


@student_login_required
def timetable_view(request):
    student = request.user.student_profile
    slots = []
    grouped_days = []

    if student.course is not None:
        slots_qs = Timetable.objects.filter(
            subject__course=student.course
        ).select_related("subject")
        if student.semester is not None:
            slots_qs = slots_qs.filter(subject__semester=student.semester)

        slots = sorted(
            slots_qs,
            key=lambda slot: (
                Timetable.DAY_ORDER.get(slot.day_of_week, 99),
                slot.start_time,
            ),
        )

        day_map = {}
        for slot in slots:
            day_map.setdefault(slot.day_of_week, []).append(slot)
        for day_code, day_name in Timetable.DAYS:
            if day_code in day_map:
                grouped_days.append((day_name, day_map[day_code]))

    return render(
        request,
        "timetable.html",
        {
            "student": student,
            "active_page": "timetable",
            "course": student.course,
            "semester": student.semester,
            "timetable_slots": slots,
            "grouped_days": grouped_days,
        },
    )


@student_login_required
def course_view(request):
    student = request.user.student_profile
    subjects = Subject.objects.none()

    if student.course is not None:
        subjects = student.course.subjects.all()
        if student.semester is not None:
            subjects = subjects.filter(semester=student.semester)

    return render(
        request,
        "course.html",
        {
            "student": student,
            "active_page": "course",
            "course": student.course,
            "semester": student.semester,
            "subjects": subjects,
        },
    )


@student_login_required
def contact_view(request):
    return render(
        request,
        "contact.html",
        {
            "student": request.user.student_profile,
            "active_page": "contact",
        },
    )


@student_login_required
def about_view(request):
    return render(
        request,
        "about.html",
        {
            "student": request.user.student_profile,
            "active_page": "about",
        },
    )
