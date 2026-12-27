import calendar
import hmac
import json
import logging
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_POST,
    require_http_methods,
    require_safe,
)

from academics.models import Course, Subject
from accounts.models import BATCH_RULES, Student
from accounts.views import student_login_required
from config.middleware import ensure_portal_csrf_cookie, get_portal_cookie_user

from .forms import FacultyStudentRegistrationForm
from .models import Attendance, QRSession
from .qr_utils import (
    generate_qr_base64,
    generate_session_code,
    generate_session_token,
    hash_qr_token,
    normalize_session_code,
)

logger = logging.getLogger(__name__)

MAX_FAILED_ATTEMPTS = 5
ATTEMPT_LOCK_SECONDS = 300


def _is_authorized_superuser(user):
    """Verify user is an active staff superuser without a Student profile."""
    return (
        bool(user)
        and user.is_authenticated
        and user.is_active
        and user.is_staff
        and user.is_superuser
        and not hasattr(user, "student_profile")
    )


def _is_authorized_faculty(user):
    """Require active non-student staff status; superusers require explicit faculty role/permission."""
    if not user or not user.is_authenticated or not user.is_active or not user.is_staff:
        return False
    if hasattr(user, "student_profile"):
        return False
    if user.is_superuser:
        return (
            user.groups.filter(name="Faculty").exists()
            or user.user_permissions.filter(
                content_type__app_label__in=("attendance", "accounts"),
                codename__in=("add_qrsession", "add_student"),
            ).exists()
            or user.groups.filter(
                permissions__content_type__app_label__in=("attendance", "accounts"),
                permissions__codename__in=("add_qrsession", "add_student"),
            ).exists()
        )
    return True


def _has_faculty_student_registration_permission(user):
    """Require authorized faculty status plus explicit accounts.add_student assignment (no superuser bypass)."""
    if not _is_authorized_faculty(user):
        return False
    return (
        user.user_permissions.filter(
            content_type__app_label="accounts", codename="add_student"
        ).exists()
        or user.groups.filter(
            permissions__content_type__app_label="accounts",
            permissions__codename="add_student",
        ).exists()
    )


def faculty_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if _is_authorized_faculty(request.user):
            return view_func(request, *args, **kwargs)
        if request.user.is_authenticated:
            if not request.user.is_active:
                logout(request)
                return redirect("attendance:faculty_login")
            raise PermissionDenied(
                "You are not authorized to access the Faculty Portal."
            )
        if get_portal_cookie_user(request, settings.SESSION_COOKIE_NAME) is not None:
            raise PermissionDenied(
                "Students are not authorized to access the Faculty Portal."
            )
        return redirect("attendance:faculty_login")

    return wrapper


def faculty_student_registration_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated:
            if not request.user.is_active:
                logout(request)
                return redirect("attendance:faculty_login")
            if _has_faculty_student_registration_permission(request.user):
                return view_func(request, *args, **kwargs)
            raise PermissionDenied(
                "Explicit faculty student-registration permission is required."
            )
        if get_portal_cookie_user(request, settings.SESSION_COOKIE_NAME) is not None:
            raise PermissionDenied(
                "Students are not authorized to access faculty student registration."
            )
        return redirect("attendance:faculty_login")

    return wrapper


def _parse_month_year(request, today):
    try:
        month = int(request.GET.get("month", today.month))
        year = int(request.GET.get("year", today.year))
        date(year, month, 1)
        return month, year
    except (TypeError, ValueError):
        return today.month, today.year


def _adjacent_months(month, year):
    prev_month = 12 if month == 1 else month - 1
    prev_year = year - 1 if month == 1 else year
    next_month = 1 if month == 12 else month + 1
    next_year = year + 1 if month == 12 else year
    return prev_month, prev_year, next_month, next_year


def _attempt_cache_key(user_id):
    return f"attendance_failed_attempts:{user_id}"


def _record_failed_attempt(user_id):
    key = _attempt_cache_key(user_id)
    attempts = cache.get(key, 0) + 1
    cache.set(key, attempts, timeout=ATTEMPT_LOCK_SECONDS)
    return attempts


def _session_remarks(session):
    if session.subject is not None:
        return f"{session.subject.code} - {session.subject.name}"
    course = session.target_course
    sem = session.target_semester
    if course is not None and sem is not None:
        return f"{course.code} - Semester {sem} Daily Attendance"
    if sem is not None:
        return f"Semester {sem} Daily Attendance"
    return "Daily Attendance"


def _validate_student_session_eligibility(student, session):
    if not session.is_valid():
        return (
            "error",
            "This attendance session has expired or was closed.",
            400,
        )

    academic_status = student.academic_status
    if student.course is None or academic_status["status"] == "UNASSIGNED":
        return (
            "error",
            "Attendance cannot be marked because your student account has no assigned course.",
            403,
        )

    if academic_status["is_starting_soon"]:
        return (
            "error",
            "Attendance cannot be marked because your batch session has not started yet.",
            403,
        )

    student_semester = academic_status["semester"]
    if student_semester is None:
        return (
            "error",
            "Attendance cannot be marked because your account has no active semester assignment.",
            403,
        )

    session_course = session.target_course
    session_semester = session.target_semester
    if (
        session_course is None
        or session_semester is None
        or student.course_id != session_course.id
        or student_semester != session_semester
    ):
        return (
            "error",
            "This attendance session does not belong to your assigned course and semester.",
            403,
        )

    return None


def _mark_student_attendance(student, session):
    validation_error = _validate_student_session_eligibility(student, session)
    if validation_error is not None:
        return validation_error

    target_date = session.attendance_date or timezone.localdate(session.created_at)
    session_label = session.display_label

    try:
        with transaction.atomic():
            # Lock the student row so concurrent scan/code requests serialize even when
            # historical is_legacy_lecture=True rows exist outside the partial unique index.
            locked_student = Student.objects.select_for_update().get(pk=student.pk)

            if Attendance.objects.filter(student=locked_student, session=session).exists():
                return (
                    "info",
                    f"Attendance is already recorded for {session_label}.",
                    200,
                )

            existing_on_date = (
                Attendance.objects.filter(student=locked_student, date=target_date)
                .order_by("-marked_at")
                .first()
            )
            if existing_on_date is not None:
                if existing_on_date.status == Attendance.STATUS_PRESENT:
                    return (
                        "info",
                        f"Attendance is already marked Present for {target_date:%d %b %Y}.",
                        200,
                    )
                return (
                    "info",
                    f"Attendance is already recorded for {target_date:%d %b %Y}.",
                    200,
                )

            Attendance.objects.create(
                student=locked_student,
                subject=session.subject,
                session=session,
                date=target_date,
                status=Attendance.STATUS_PRESENT,
                is_legacy_lecture=False,
                remarks=_session_remarks(session),
            )
    except IntegrityError:
        return (
            "info",
            f"Attendance is already recorded for {target_date:%d %b %Y}.",
            200,
        )

    return (
        "success",
        f"Attendance marked successfully for {session_label}.",
        201,
    )


def _attendance_response(request, status_type, message, http_status):
    accept_header = request.headers.get("Accept", "")
    is_browser_form = (
        "text/html" in accept_header
        and request.content_type != "application/json"
        and request.headers.get("X-Requested-With") != "XMLHttpRequest"
    )
    if not is_browser_form:
        return JsonResponse(
            {"status": status_type, "message": message},
            status=http_status,
        )

    if status_type == "success":
        messages.success(request, message)
    elif status_type == "info":
        messages.info(request, message)
    else:
        messages.error(request, message)
    return redirect("attendance:attendance_home")


@student_login_required
@require_safe
def attendance_home(request):
    student = request.user.student_profile
    today = timezone.localdate()
    now = timezone.now()
    month, year = _parse_month_year(request, today)

    records = Attendance.objects.filter(student=student).select_related("subject")

    all_day_status = {}
    for record_date, record_status in records.values_list("date", "status"):
        if record_status == Attendance.STATUS_PRESENT:
            all_day_status[record_date] = "present"
        elif record_date not in all_day_status:
            all_day_status[record_date] = "absent"

    total_present = sum(1 for status in all_day_status.values() if status == "present")
    total_absent = sum(1 for status in all_day_status.values() if status == "absent")
    total_days = total_present + total_absent
    attendance_percentage = (
        round((total_present / total_days) * 100, 1) if total_days > 0 else 0.0
    )

    day_status_map = {
        record_date: status
        for record_date, status in all_day_status.items()
        if record_date.year == year and record_date.month == month
    }

    cal = calendar.Calendar(firstweekday=6)
    calendar_weeks = []
    for week in cal.monthdatescalendar(year, month):
        week_cells = []
        for day_obj in week:
            week_cells.append(
                {
                    "date": day_obj,
                    "day": day_obj.day,
                    "in_month": day_obj.month == month,
                    "is_today": day_obj == today,
                    "status": day_status_map.get(day_obj, ""),
                }
            )
        calendar_weeks.append(week_cells)

    prev_month, prev_year, next_month, next_year = _adjacent_months(month, year)

    academic_status = student.academic_status
    active_session = None
    if (
        student.course is not None
        and not academic_status["is_starting_soon"]
        and academic_status["semester"] is not None
    ):
        active_session = (
            QRSession.objects.filter(
                is_active=True,
                expires_at__gt=now,
            )
            .filter(
                Q(course=student.course, semester=academic_status["semester"])
                | Q(
                    subject__course=student.course,
                    subject__semester=academic_status["semester"],
                )
            )
            .select_related("course", "subject", "subject__course")
            .first()
        )
    already_marked_active = False
    if active_session is not None:
        active_date = active_session.attendance_date or timezone.localdate(
            active_session.created_at
        )
        already_marked_active = (
            Attendance.objects.filter(student=student)
            .filter(Q(session=active_session) | Q(date=active_date))
            .exists()
        )

    context = {
        "student": student,
        "academic_status": student.academic_status,
        "active_page": "attendance",
        "attendance_percentage": attendance_percentage,
        "total_present": total_present,
        "total_absent": total_absent,
        "month_name": calendar.month_name[month],
        "month": month,
        "year": year,
        "prev_month": prev_month,
        "prev_year": prev_year,
        "next_month": next_month,
        "next_year": next_year,
        "calendar_weeks": calendar_weeks,
        "history": records[:20],
        "active_session": active_session,
        "already_marked_active": already_marked_active,
    }
    return render(request, "attendance.html", context)


@student_login_required
@require_POST
def scan_qr_attendance(request):
    student = request.user.student_profile

    fail_key = _attempt_cache_key(request.user.id)
    if cache.get(fail_key, 0) >= MAX_FAILED_ATTEMPTS:
        return _attendance_response(
            request,
            "error",
            "Too many incorrect attempts. Please wait a few minutes before trying again.",
            429,
        )

    token = ""
    session_code = ""
    if request.content_type == "application/json":
        try:
            payload = json.loads(request.body.decode("utf-8"))
            token = str(payload.get("token", "")).strip()
            session_code = normalize_session_code(str(payload.get("session_code", "")))
        except (ValueError, UnicodeDecodeError):
            return _attendance_response(
                request, "error", "Invalid attendance request payload.", 400
            )
    else:
        token = request.POST.get("token", "").strip()
        session_code = normalize_session_code(request.POST.get("session_code", ""))

    if not token and not session_code:
        return _attendance_response(
            request,
            "error",
            "Please scan a QR code or enter a valid Session Code.",
            400,
        )

    session = None
    if session_code:
        submitted_code_hash = hash_qr_token(session_code)
        candidate = (
            QRSession.objects.select_related("course", "subject", "subject__course")
            .filter(session_code_hash=submitted_code_hash)
            .first()
        )
        if (
            candidate is not None
            and candidate.session_code_hash
            and hmac.compare_digest(candidate.session_code_hash, submitted_code_hash)
        ):
            session = candidate
    else:
        submitted_token_hash = hash_qr_token(token)
        candidate = (
            QRSession.objects.select_related("course", "subject", "subject__course")
            .filter(token_hash=submitted_token_hash)
            .first()
        )
        if candidate is not None and hmac.compare_digest(
            candidate.token_hash, submitted_token_hash
        ):
            session = candidate

    if session is None:
        _record_failed_attempt(request.user.id)
        return _attendance_response(
            request,
            "error",
            "Invalid QR code or Session Code. Session not found.",
            404,
        )

    status_type, message, http_status = _mark_student_attendance(student, session)
    if status_type in ("success", "info"):
        cache.delete(fail_key)
    return _attendance_response(request, status_type, message, http_status)


def _safe_next_url(request):
    candidate = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _post_login_redirect_for_staff(request, user):
    next_url = _safe_next_url(request)
    if _is_authorized_superuser(user):
        if next_url and (
            next_url.startswith("/admin/") or next_url.startswith("/university-admin/")
        ):
            return next_url
        if next_url and next_url.startswith("/attendance/faculty/") and _is_authorized_faculty(user):
            return next_url
        return reverse("university_admin:dashboard")

    if next_url and next_url.startswith("/attendance/faculty/"):
        if (
            next_url.startswith("/attendance/faculty/register-student/")
            and not _has_faculty_student_registration_permission(user)
        ):
            return reverse("attendance:faculty_dashboard")
        return next_url
    return reverse("attendance:faculty_dashboard")


@never_cache
@ensure_portal_csrf_cookie
@require_http_methods(["GET", "POST"])
def faculty_login_view(request):
    if _is_authorized_superuser(request.user) or _is_authorized_faculty(request.user):
        return redirect(_post_login_redirect_for_staff(request, request.user))

    if request.method == "POST":
        identifier = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=identifier, password=password)
        if user is None and "@" in identifier:
            candidates = list(
                User.objects.filter(
                    email__iexact=identifier, is_active=True, is_staff=True
                )[:2]
            )
            if len(candidates) == 1 and not hasattr(candidates[0], "student_profile"):
                user = authenticate(
                    request, username=candidates[0].username, password=password
                )

        if user is not None and (
            _is_authorized_superuser(user) or _is_authorized_faculty(user)
        ):
            login(request, user)
            return redirect(_post_login_redirect_for_staff(request, user))
        messages.error(request, "Invalid faculty/admin credentials.")

    return render(request, "faculty_login.html", {"next": _safe_next_url(request)})


@require_POST
def faculty_logout_view(request):
    logout(request)
    messages.info(request, "Faculty session logged out.")
    return redirect("attendance:faculty_login")


def _get_available_course_semesters():
    courses = list(Course.objects.order_by("code"))
    semesters_by_course = {c.id: set() for c in courses}

    for course_id, sem in Subject.objects.values_list("course_id", "semester"):
        if course_id in semesters_by_course and sem is not None:
            semesters_by_course[course_id].add(sem)

    for course_id, sem in Student.objects.filter(
        course__isnull=False, semester__isnull=False
    ).values_list("course_id", "semester"):
        if course_id in semesters_by_course and sem is not None:
            semesters_by_course[course_id].add(sem)

    all_semesters = sorted(
        {sem for sem_set in semesters_by_course.values() for sem in sem_set}
    )
    return courses, semesters_by_course, all_semesters


def _close_session_and_mark_absentees(session_id, user):
    with transaction.atomic():
        filters = {"id": session_id}
        if not user.is_superuser:
            filters["created_by"] = user
        session_to_close = get_object_or_404(
            QRSession.objects.select_for_update(of=("self",)).select_related(
                "course", "subject", "subject__course"
            ),
            **filters,
        )
        if not session_to_close.is_active:
            return session_to_close, 0, False

        target_course = session_to_close.target_course
        target_semester = session_to_close.target_semester
        if target_course is None or target_semester is None:
            session_to_close.is_active = False
            session_to_close.save(update_fields=["is_active"])
            return session_to_close, 0, True

        eligible_students = Student.objects.filter(
            course=target_course,
            semester=target_semester,
        )
        session_date = session_to_close.attendance_date or timezone.localdate(
            session_to_close.created_at
        )
        # Skip students who already have any attendance record (daily or legacy) for this session or date.
        marked_student_ids = set(
            Attendance.objects.filter(student__in=eligible_students)
            .filter(Q(session=session_to_close) | Q(date=session_date))
            .values_list("student_id", flat=True)
        )
        remarks = _session_remarks(session_to_close)
        absent_records = [
            Attendance(
                student=student,
                subject=session_to_close.subject,
                session=session_to_close,
                date=session_date,
                status=Attendance.STATUS_ABSENT,
                is_legacy_lecture=False,
                remarks=remarks,
            )
            for student in eligible_students
            if student.id not in marked_student_ids
        ]
        if absent_records:
            Attendance.objects.bulk_create(absent_records, ignore_conflicts=True)

        session_to_close.is_active = False
        session_to_close.save(update_fields=["is_active"])
        return session_to_close, len(absent_records), True


@faculty_required
@require_http_methods(["GET", "POST"])
def faculty_dashboard(request):
    courses, semesters_by_course, all_semesters = _get_available_course_semesters()

    if request.method == "POST":
        action = request.POST.get("action", "create")

        if action == "close":
            session_id = request.POST.get("session_id", "").strip()
            if not session_id.isdigit():
                raise Http404("Attendance session not found.")
            session_to_close, absent_count, closed_now = (
                _close_session_and_mark_absentees(int(session_id), request.user)
            )
            request.session.pop(f"qr_preview_{session_to_close.id}", None)
            request.session.pop(f"qr_code_text_{session_to_close.id}", None)
            if closed_now:
                messages.info(
                    request,
                    f"Attendance session closed. Marked {absent_count} student(s) absent.",
                )
            else:
                messages.info(request, "This attendance session is already closed.")
            return redirect(f"{request.path}?session={session_to_close.id}")

        try:
            duration_minutes = int(request.POST.get("duration_minutes", 5))
        except (TypeError, ValueError):
            duration_minutes = 5
        duration_minutes = max(1, min(duration_minutes, 60))

        course_id = request.POST.get("course_id", "").strip()
        semester_raw = request.POST.get("semester", "").strip()

        course = None
        semester = None
        if semester_raw.isdigit():
            semester = int(semester_raw)
            if course_id.isdigit():
                course = next((c for c in courses if c.id == int(course_id)), None)
            elif len(courses) == 1:
                course = courses[0]
            else:
                matching = [
                    c for c in courses if semester in semesters_by_course.get(c.id, set())
                ]
                if len(matching) == 1:
                    course = matching[0]

        if (
            course is None
            or semester is None
            or semester not in semesters_by_course.get(course.id, set())
        ):
            messages.error(request, "Please select a valid course and active semester.")
            return redirect("attendance:faculty_dashboard")

        # Close older active sessions by this faculty for the same course & semester.
        QRSession.objects.filter(
            created_by=request.user,
            is_active=True,
        ).filter(
            Q(course=course, semester=semester)
            | Q(subject__course=course, subject__semester=semester)
        ).update(is_active=False)

        raw_token = generate_session_token()
        session_code = generate_session_code()
        session_code_hash = hash_qr_token(session_code)
        while QRSession.objects.filter(session_code_hash=session_code_hash).exists():
            session_code = generate_session_code()
            session_code_hash = hash_qr_token(session_code)

        today = timezone.localdate()
        new_session = QRSession.objects.create(
            course=course,
            semester=semester,
            subject=None,
            attendance_date=today,
            created_by=request.user,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=session_code_hash,
            expires_at=timezone.now() + timedelta(minutes=duration_minutes),
            is_active=True,
        )
        # Render QR image & code once into the faculty session; raw values are never saved to DB.
        request.session[f"qr_preview_{new_session.id}"] = generate_qr_base64(raw_token)
        request.session[f"qr_code_text_{new_session.id}"] = session_code
        messages.success(
            request,
            f"Daily attendance session generated for {course.code} Semester {semester} ({duration_minutes} min).",
        )
        return redirect(f"{request.path}?session={new_session.id}")

    own_sessions = QRSession.objects.filter(created_by=request.user).select_related(
        "course", "subject", "subject__course", "created_by"
    )
    recent_sessions = own_sessions[:10]

    selected_session = None
    session_param = (request.GET.get("session") or "").strip()
    if session_param.isdigit():
        selected_session = own_sessions.filter(id=int(session_param)).first()
    if selected_session is None:
        selected_session = own_sessions.filter(
            is_active=True, expires_at__gt=timezone.now()
        ).first()
    if selected_session is None:
        selected_session = recent_sessions.first()

    qr_code_data_uri = ""
    session_code_display = ""
    attendees = []
    if selected_session is not None:
        preview_key = f"qr_preview_{selected_session.id}"
        code_key = f"qr_code_text_{selected_session.id}"
        if selected_session.is_valid():
            qr_code_data_uri = request.session.get(preview_key, "")
            session_code_display = request.session.get(code_key, "")
        else:
            request.session.pop(preview_key, None)
            request.session.pop(code_key, None)
        attendees = (
            Attendance.objects.filter(session=selected_session)
            .select_related("student")
            .order_by("marked_at")
        )

    context = {
        "courses": courses,
        "available_semesters": all_semesters,
        "selected_session": selected_session,
        "qr_code_data_uri": qr_code_data_uri,
        "session_code_display": session_code_display,
        "attendees": attendees,
        "recent_sessions": recent_sessions,
        "can_register_students": _has_faculty_student_registration_permission(
            request.user
        ),
    }
    return render(request, "faculty_dashboard.html", context)


@faculty_student_registration_required
@ensure_portal_csrf_cookie
@require_http_methods(["GET", "POST"])
def faculty_register_student_view(request):
    form = FacultyStudentRegistrationForm(
        request.POST or None, faculty_user=request.user
    )
    if request.method == "POST" and form.is_valid():
        enrol = form.cleaned_data["enrolment_number"]
        email = form.cleaned_data["email"]
        full_name = form.cleaned_data["full_name"]
        course = form.cleaned_data["course"]
        batch = form.cleaned_data["batch"]
        semester = form.cleaned_data["semester"]
        student_password = form.cleaned_data["student_password"]

        try:
            with transaction.atomic():
                if (
                    Student.objects.filter(enrolment_number__iexact=enrol).exists()
                    or User.objects.filter(username__iexact=enrol).exists()
                ):
                    form.add_error(
                        "enrolment_number",
                        "This enrolment number is already registered.",
                    )
                elif User.objects.filter(email__iexact=email).exists():
                    form.add_error(
                        "email",
                        "This email address is already registered.",
                    )
                else:
                    student_user = User.objects.create_user(
                        username=enrol,
                        email=email,
                        password=student_password,
                        first_name=full_name[:150],
                        is_staff=False,
                        is_superuser=False,
                        is_active=True,
                    )
                    student = Student.objects.create(
                        user=student_user,
                        enrolment_number=enrol,
                        full_name=full_name,
                        course=course,
                        semester=semester,
                    )
                    logger.info(
                        "Faculty %s registered student %s (course=%s, batch=%s, semester=%s)",
                        request.user.username,
                        student.enrolment_number,
                        course.code,
                        batch,
                        semester,
                    )
                    messages.success(
                        request,
                        f"Student {student.full_name} ({student.enrolment_number}) registered successfully.",
                    )
                    return redirect("attendance:faculty_register_student")
        except IntegrityError:
            form.add_error(
                None,
                "Duplicate submission detected: this enrolment number or email is already registered.",
            )

    batch_summary = [
        {
            "prefix": prefix,
            "batch_year": rule["batch_year"],
            "label": rule["label"],
        }
        for prefix, rule in sorted(BATCH_RULES.items())
    ]
    return render(
        request,
        "faculty_register_student.html",
        {
            "form": form,
            "batch_summary": batch_summary,
        },
    )
