from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from config.middleware import ensure_portal_csrf_cookie

from .forms import StudentLoginForm, StudentSignUpForm
from .models import Student


def student_login_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not hasattr(
            request.user, "student_profile"
        ):
            return redirect("accounts:login")
        return view_func(request, *args, **kwargs)

    return wrapper


@never_cache
def home_view(request):
    if request.user.is_authenticated and hasattr(request.user, "student_profile"):
        return redirect("attendance:attendance_home")
    return render(request, "home.html")


@never_cache
@ensure_portal_csrf_cookie
def login_view(request):
    if request.user.is_authenticated and hasattr(request.user, "student_profile"):
        return redirect("attendance:attendance_home")

    form = StudentLoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        enrolment_number = form.cleaned_data["enrolment_number"]
        password = form.cleaned_data["password"]
        user = authenticate(request, username=enrolment_number, password=password)

        if user is not None and hasattr(user, "student_profile"):
            login(request, user)
            return redirect("attendance:attendance_home")

        messages.error(request, "Invalid enrolment number or password.")

    return render(request, "login.html", {"form": form})


@never_cache
@ensure_portal_csrf_cookie
def signup_view(request):
    if request.user.is_authenticated and hasattr(request.user, "student_profile"):
        return redirect("attendance:attendance_home")

    form = StudentSignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = User.objects.create_user(
                username=form.cleaned_data["enrolment_number"],
                email=form.cleaned_data["email"],
                password=form.cleaned_data["password"],
                first_name=form.cleaned_data["full_name"],
            )
            Student.objects.create(
                user=user,
                enrolment_number=form.cleaned_data["enrolment_number"],
                full_name=form.cleaned_data["full_name"],
            )

        messages.success(
            request,
            "Registration successful! Please log in with your enrolment number.",
        )
        return redirect("accounts:login")

    return render(request, "signup.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("accounts:login")
