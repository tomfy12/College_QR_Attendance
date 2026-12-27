from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_http_methods, require_safe

from config.middleware import ensure_portal_csrf_cookie, get_portal_cookie_user

from .forms import StudentLoginForm


def is_authorized_student(user):
    """Verify user is an active, non-staff, non-superuser account with a Student profile."""
    return (
        bool(user)
        and user.is_authenticated
        and user.is_active
        and not user.is_staff
        and not user.is_superuser
        and hasattr(user, "student_profile")
    )


def student_login_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if is_authorized_student(request.user):
            return view_func(request, *args, **kwargs)
        if request.user.is_authenticated:
            if not request.user.is_active:
                logout(request)
                return redirect("accounts:login")
            raise PermissionDenied(
                "Student portal access is restricted to active student accounts."
            )
        if (
            get_portal_cookie_user(
                request,
                getattr(settings, "STAFF_SESSION_COOKIE_NAME", "staff_sessionid"),
            )
            is not None
        ):
            raise PermissionDenied(
                "Faculty and administrator accounts cannot access student-only pages."
            )
        return redirect("accounts:login")

    return wrapper


@never_cache
@require_safe
def home_view(request):
    if is_authorized_student(request.user):
        return redirect("attendance:attendance_home")
    return render(request, "home.html")


@never_cache
@ensure_portal_csrf_cookie
@require_http_methods(["GET", "POST"])
def login_view(request):
    if is_authorized_student(request.user):
        return redirect("attendance:attendance_home")

    form = StudentLoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        enrolment_number = form.cleaned_data["enrolment_number"]
        password = form.cleaned_data["password"]
        user = authenticate(request, username=enrolment_number, password=password)

        if user is not None and is_authorized_student(user):
            login(request, user)
            return redirect("attendance:attendance_home")

        messages.error(request, "Invalid enrolment number or password.")

    return render(request, "login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("accounts:login")
