import calendar
import hmac
import json
from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from academics.models import Subject
from accounts.models import Student
from accounts.views import student_login_required
from config.middleware import ensure_portal_csrf_cookie

from .models import Attendance, QRSession
from .qr_utils import (
    generate_qr_base64,
    generate_session_code,
    generate_session_token,
    hash_qr_token,
    normalize_session_code,
)

MAX_FAILED_ATTEMPTS = 5
ATTEMPT_LOCK_SECONDS = 300


def faculty_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            return redirect("attendance:faculty_login")
        return view_func(request, *args, **kwargs)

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


def _mark_student_attendance(student, session):
    if not session.is_valid():
        return (
            "error",
            "This attendance session has expired or was closed.",
            400,
        )

    if Attendance.objects.filter(student=student, session=session).exists():
        return (
            "info",
            f"Attendance is already recorded for {session.subject.name}.",
            200,
        )

    try:
        with transaction.atomic():
            Attendance.objects.create(
                student=student,
                subject=session.subject,
                session=session,
                date=timezone.localdate(),
                status=Attendance.STATUS_PRESENT,
                remarks=f"{session.subject.code} - {session.subject.name}",
            )
    except IntegrityError:
        return (
            "info",
            f"Attendance is already recorded for {session.subject.name}.",
            200,
        )

    return (
        "success",
        f"Attendance marked successfully for {session.subject.name}.",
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

    active_session = (
        QRSession.objects.filter(is_active=True, expires_at__gt=now)
        .select_related("subject")
        .first()
    )
    already_marked_active = False
    if active_session is not None:
        already_marked_active = Attendance.objects.filter(
            student=student, session=active_session
        ).exists()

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
            QRSession.objects.select_related("subject")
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
            QRSession.objects.select_related("subject")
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


@never_cache
@ensure_portal_csrf_cookie
def faculty_login_view(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect("attendance:faculty_dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None and user.is_staff:
            login(request, user)
            return redirect("attendance:faculty_dashboard")
        messages.error(request, "Invalid faculty/admin credentials.")

    return render(request, "faculty_login.html")


@require_POST
def faculty_logout_view(request):
    logout(request)
    messages.info(request, "Faculty session logged out.")
    return redirect("attendance:faculty_login")


def _close_session_and_mark_absentees(session_id, user):
    with transaction.atomic():
        filters = {"id": session_id}
        if not user.is_superuser:
            filters["created_by"] = user
        session_to_close = get_object_or_404(
            QRSession.objects.select_for_update().select_related(
                "subject", "subject__course"
            ),
            **filters,
        )
        if not session_to_close.is_active:
            return session_to_close, 0, False

        eligible_students = Student.objects.filter(
            course=session_to_close.subject.course,
            semester=session_to_close.subject.semester,
        )
        marked_student_ids = set(
            Attendance.objects.filter(session=session_to_close).values_list(
                "student_id", flat=True
            )
        )
        session_date = timezone.localdate(session_to_close.created_at)
        absent_records = [
            Attendance(
                student=student,
                subject=session_to_close.subject,
                session=session_to_close,
                date=session_date,
                status=Attendance.STATUS_ABSENT,
                remarks=f"{session_to_close.subject.code} - {session_to_close.subject.name}",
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
def faculty_dashboard(request):
    if request.method == "POST":
        action = request.POST.get("action", "create")

        if action == "close":
            session_id = request.POST.get("session_id")
            session_to_close, absent_count, closed_now = (
                _close_session_and_mark_absentees(session_id, request.user)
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

        subject_id = request.POST.get("subject_id")
        try:
            duration_minutes = int(request.POST.get("duration_minutes", 5))
        except (TypeError, ValueError):
            duration_minutes = 5
        duration_minutes = max(1, min(duration_minutes, 60))

        subject = Subject.objects.filter(id=subject_id).first()
        if subject is None:
            messages.error(request, "Please select a valid subject.")
            return redirect("attendance:faculty_dashboard")

        # Close older active sessions by this faculty for the same subject to keep one active session.
        QRSession.objects.filter(
            created_by=request.user,
            subject=subject,
            is_active=True,
        ).update(is_active=False)

        raw_token = generate_session_token()
        session_code = generate_session_code()
        session_code_hash = hash_qr_token(session_code)
        while QRSession.objects.filter(session_code_hash=session_code_hash).exists():
            session_code = generate_session_code()
            session_code_hash = hash_qr_token(session_code)

        new_session = QRSession.objects.create(
            subject=subject,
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
            f"Attendance session generated for {subject.code} ({duration_minutes} min).",
        )
        return redirect(f"{request.path}?session={new_session.id}")

    subjects = Subject.objects.select_related("course").all()
    recent_sessions = QRSession.objects.select_related("subject", "created_by")[:10]

    selected_session = None
    session_param = request.GET.get("session")
    if session_param:
        selected_session = QRSession.objects.select_related("subject").filter(
            id=session_param
        ).first()
    if selected_session is None:
        selected_session = (
            QRSession.objects.filter(is_active=True, expires_at__gt=timezone.now())
            .select_related("subject")
            .first()
        )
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
        "subjects": subjects,
        "selected_session": selected_session,
        "qr_code_data_uri": qr_code_data_uri,
        "session_code_display": session_code_display,
        "attendees": attendees,
        "recent_sessions": recent_sessions,
    }
    return render(request, "faculty_dashboard.html", context)
