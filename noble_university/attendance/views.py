from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render


@login_required
def attendance_home(request):
    student = getattr(request.user, "student_profile", None)
    if student is None:
        return redirect("accounts:login")
    return render(request, "attendance.html", {"student": student})
