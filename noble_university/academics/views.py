from django.shortcuts import render

from accounts.views import student_login_required


@student_login_required
def timetable_view(request):
    return render(
        request,
        "timetable.html",
        {
            "student": request.user.student_profile,
            "active_page": "timetable",
        },
    )


@student_login_required
def course_view(request):
    return render(
        request,
        "course.html",
        {
            "student": request.user.student_profile,
            "active_page": "course",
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
