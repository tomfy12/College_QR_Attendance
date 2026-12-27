from datetime import date
from decimal import Decimal
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.models import Permission, User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_POST,
    require_http_methods,
    require_safe,
)

from academics.models import Course, Subject, Timetable
from accounts.models import BATCH_RULES, Student, sync_batch_semesters
from attendance.models import Attendance, QRSession
from config.middleware import get_portal_cookie_user
from fees.models import Fee, FeeReceipt

from .forms import (
    AdminCourseForm,
    AdminFacultyForm,
    AdminStudentForm,
    AdminSubjectForm,
    AdminTimetableForm,
)


def superuser_required(view_func):
    @never_cache
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            if get_portal_cookie_user(request, settings.SESSION_COOKIE_NAME) is not None:
                raise PermissionDenied("Administrator access is restricted to active superusers.")
            login_url = reverse("attendance:faculty_login")
            query = urlencode({"next": request.get_full_path()})
            return redirect(f"{login_url}?{query}")
        if (
            not request.user.is_active
            or not request.user.is_staff
            or not request.user.is_superuser
            or hasattr(request.user, "student_profile")
        ):
            if not request.user.is_active:
                logout(request)
            raise PermissionDenied("Superuser permission is required.")
        return view_func(request, *args, **kwargs)

    return wrapper


def _can_deactivate_user(acting_user, target_user):
    if target_user.pk == acting_user.pk:
        return False, "You cannot deactivate your own superuser account."
    if target_user.is_superuser and target_user.is_active:
        other_active = (
            User.objects.filter(is_superuser=True, is_active=True)
            .exclude(pk=target_user.pk)
            .count()
        )
        if other_active == 0:
            return False, "Cannot deactivate the last active superuser account."
    return True, ""


def _build_batch_summaries():
    assigned_students = Student.objects.filter(course__isnull=False)
    summaries = []
    for prefix, rule in sorted(BATCH_RULES.items()):
        count = assigned_students.filter(enrolment_number__startswith=prefix).count()
        summaries.append(
            {
                "prefix": prefix,
                "batch_year": rule["batch_year"],
                "semester": rule["semester"],
                "label": rule["label"],
                "count": count,
            }
        )
    unassigned_count = Student.objects.filter(course__isnull=True).count()
    return summaries, unassigned_count


@superuser_required
@require_safe
def dashboard_view(request):
    today = timezone.localdate()
    total_students = Student.objects.count()
    active_students = Student.objects.filter(user__is_active=True).count()
    total_faculty = User.objects.filter(is_staff=True, is_superuser=False).count()
    total_courses = Course.objects.count()

    batch_summaries, unassigned_count = _build_batch_summaries()
    active_batches_count = sum(1 for b in batch_summaries if b["count"] > 0)

    today_attendance = Attendance.objects.filter(date=today)
    today_present = today_attendance.filter(status=Attendance.STATUS_PRESENT).count()
    today_absent = today_attendance.filter(status=Attendance.STATUS_ABSENT).count()

    total_fee_collection = (
        FeeReceipt.objects.filter(is_reversed=False).aggregate(
            total=Sum("amount_received")
        )["total"]
        or Decimal("0.00")
    )
    all_fees = Fee.objects.select_related("student", "course").prefetch_related(
        "semester_fees", "receipts"
    )
    pending_fee_total = sum(
        (fee.remaining_balance for fee in all_fees), Decimal("0.00")
    )

    recent_students = Student.objects.select_related("user", "course").order_by(
        "-created_at"
    )[:6]
    recent_attendance = Attendance.objects.select_related(
        "student", "subject", "session"
    ).order_by("-marked_at")[:8]

    return render(
        request,
        "university_admin/dashboard.html",
        {
            "active_section": "dashboard",
            "total_students": total_students,
            "active_students": active_students,
            "total_faculty": total_faculty,
            "total_courses": total_courses,
            "active_batches_count": active_batches_count,
            "batch_summaries": batch_summaries,
            "unassigned_count": unassigned_count,
            "today": today,
            "today_present": today_present,
            "today_absent": today_absent,
            "today_total": today_present + today_absent,
            "total_fee_collection": total_fee_collection,
            "pending_fee_total": pending_fee_total,
            "recent_students": recent_students,
            "recent_attendance": recent_attendance,
        },
    )


# ---------------------------------------------------------------------------
# Student Management
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def student_list_view(request):
    query = request.GET.get("q", "").strip()
    batch_filter = request.GET.get("batch", "").strip()
    sem_filter = request.GET.get("semester", "").strip()
    status_filter = request.GET.get("status", "").strip()

    students = Student.objects.select_related("user", "course").all()

    if query:
        students = students.filter(
            Q(full_name__icontains=query)
            | Q(enrolment_number__icontains=query)
            | Q(user__email__icontains=query)
        )
    if batch_filter == "unassigned":
        students = students.filter(course__isnull=True)
    elif batch_filter in BATCH_RULES:
        students = students.filter(
            course__isnull=False, enrolment_number__startswith=batch_filter
        )

    if sem_filter == "starting_soon":
        students = students.filter(
            course__isnull=False, enrolment_number__startswith="27", semester__isnull=True
        )
    elif sem_filter.isdigit():
        students = students.filter(semester=int(sem_filter))

    if status_filter == "active":
        students = students.filter(user__is_active=True)
    elif status_filter == "inactive":
        students = students.filter(user__is_active=False)

    return render(
        request,
        "university_admin/students_list.html",
        {
            "active_section": "students",
            "students": students,
            "query": query,
            "batch_filter": batch_filter,
            "sem_filter": sem_filter,
            "status_filter": status_filter,
            "batch_rules": sorted(BATCH_RULES.items()),
            "semester_choices": [1, 2, 3, 4, 5, 6],
        },
    )


@superuser_required
@require_safe
def student_detail_view(request, student_id):
    student = get_object_or_404(
        Student.objects.select_related("user", "course"), pk=student_id
    )
    fee_account = Fee.objects.filter(student=student).select_related("course").first()
    receipts = FeeReceipt.objects.filter(student=student).order_by(
        "-payment_date", "-created_at"
    )
    attendance_records = Attendance.objects.filter(student=student).select_related(
        "subject", "session"
    )[:15]
    present_count = Attendance.objects.filter(
        student=student, status=Attendance.STATUS_PRESENT
    ).count()
    absent_count = Attendance.objects.filter(
        student=student, status=Attendance.STATUS_ABSENT
    ).count()

    return render(
        request,
        "university_admin/student_detail.html",
        {
            "active_section": "students",
            "student_obj": student,
            "fee_account": fee_account,
            "receipts": receipts,
            "attendance_records": attendance_records,
            "present_count": present_count,
            "absent_count": absent_count,
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def student_edit_view(request, student_id):
    student = get_object_or_404(
        Student.objects.select_related("user", "course"), pk=student_id
    )
    form = AdminStudentForm(request.POST or None, student=student)
    if request.method == "POST" and form.is_valid():
        desired_active = form.cleaned_data["is_active"]
        if not desired_active:
            allowed, err = _can_deactivate_user(request.user, student.user)
            if not allowed:
                messages.error(request, err)
                return redirect("university_admin:student_edit", student_id=student.pk)

        with transaction.atomic():
            user = student.user
            user.username = form.cleaned_data["enrolment_number"]
            user.email = form.cleaned_data["email"]
            user.first_name = form.cleaned_data["full_name"]
            user.is_active = desired_active
            if form.cleaned_data["password"]:
                user.set_password(form.cleaned_data["password"])
            user.save()

            student.enrolment_number = form.cleaned_data["enrolment_number"]
            student.full_name = form.cleaned_data["full_name"]
            student.course = form.cleaned_data["course"]
            student.semester = form.cleaned_data["semester"]
            student.save()

        messages.success(
            request, f"Updated student {student.full_name} ({student.enrolment_number})."
        )
        return redirect("university_admin:student_detail", student_id=student.pk)

    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "students",
            "page_title": f"Edit Student – {student.enrolment_number}",
            "page_subtitle": "Update student profile, academic assignment, or status",
            "form": form,
            "submit_label": "Save Changes",
            "cancel_url": reverse("university_admin:student_detail", args=[student.pk]),
        },
    )


@superuser_required
@require_POST
def student_toggle_active_view(request, student_id):
    student = get_object_or_404(Student.objects.select_related("user"), pk=student_id)
    target = student.user
    if target.is_active:
        allowed, err = _can_deactivate_user(request.user, target)
        if not allowed:
            messages.error(request, err)
            return redirect("university_admin:student_list")
    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])
    state_label = "activated" if target.is_active else "deactivated"
    messages.success(
        request,
        f"Student account {student.enrolment_number} has been {state_label}.",
    )
    return redirect(request.POST.get("next") or "university_admin:student_list")


# ---------------------------------------------------------------------------
# Faculty Management
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def faculty_list_view(request):
    query = request.GET.get("q", "").strip()
    status_filter = request.GET.get("status", "").strip()

    faculty = User.objects.filter(is_staff=True, is_superuser=False).order_by(
        "username"
    )
    if query:
        faculty = faculty.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )
    if status_filter == "active":
        faculty = faculty.filter(is_active=True)
    elif status_filter == "inactive":
        faculty = faculty.filter(is_active=False)

    return render(
        request,
        "university_admin/faculty_list.html",
        {
            "active_section": "faculty",
            "faculty_list": faculty,
            "query": query,
            "status_filter": status_filter,
        },
    )


def _sync_faculty_student_reg_permission(faculty_user, allowed):
    perm = Permission.objects.filter(
        content_type__app_label="accounts", codename="add_student"
    ).first()
    if perm is None:
        return
    if allowed:
        faculty_user.user_permissions.add(perm)
    else:
        faculty_user.user_permissions.remove(perm)


@superuser_required
@require_http_methods(["GET", "POST"])
def faculty_add_view(request):
    form = AdminFacultyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.create_user(
            username=form.cleaned_data["username"],
            email=form.cleaned_data["email"],
            password=form.cleaned_data["password"],
            first_name=form.cleaned_data["first_name"],
            last_name=form.cleaned_data["last_name"],
            is_staff=True,
            is_superuser=False,
            is_active=form.cleaned_data["is_active"],
        )
        _sync_faculty_student_reg_permission(
            user, form.cleaned_data.get("can_register_students", False)
        )
        messages.success(request, f"Faculty account {user.username} created.")
        return redirect("university_admin:faculty_list")

    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "faculty",
            "page_title": "Add Faculty Member",
            "page_subtitle": "Create a staff/faculty account for QR attendance",
            "form": form,
            "submit_label": "Create Faculty",
            "cancel_url": reverse("university_admin:faculty_list"),
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def faculty_edit_view(request, user_id):
    faculty_user = get_object_or_404(
        User, pk=user_id, is_staff=True, is_superuser=False
    )
    form = AdminFacultyForm(request.POST or None, faculty_user=faculty_user)
    if request.method == "POST" and form.is_valid():
        faculty_user.username = form.cleaned_data["username"]
        faculty_user.first_name = form.cleaned_data["first_name"]
        faculty_user.last_name = form.cleaned_data["last_name"]
        faculty_user.email = form.cleaned_data["email"]
        faculty_user.is_active = form.cleaned_data["is_active"]
        if form.cleaned_data["password"]:
            faculty_user.set_password(form.cleaned_data["password"])
        faculty_user.save()
        _sync_faculty_student_reg_permission(
            faculty_user, form.cleaned_data.get("can_register_students", False)
        )
        messages.success(request, f"Faculty account {faculty_user.username} updated.")
        return redirect("university_admin:faculty_list")

    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "faculty",
            "page_title": f"Edit Faculty – {faculty_user.username}",
            "page_subtitle": "Update faculty profile or activation status",
            "form": form,
            "submit_label": "Save Changes",
            "cancel_url": reverse("university_admin:faculty_list"),
        },
    )


@superuser_required
@require_POST
def faculty_toggle_active_view(request, user_id):
    faculty_user = get_object_or_404(
        User, pk=user_id, is_staff=True, is_superuser=False
    )
    faculty_user.is_active = not faculty_user.is_active
    faculty_user.save(update_fields=["is_active"])
    state_label = "activated" if faculty_user.is_active else "deactivated"
    messages.success(
        request, f"Faculty account {faculty_user.username} has been {state_label}."
    )
    return redirect("university_admin:faculty_list")


# ---------------------------------------------------------------------------
# Academic Management: Courses, Batches, Subjects, Timetable
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def course_list_view(request):
    courses = Course.objects.annotate(
        subject_count=Count("subjects", distinct=True),
        student_count=Count("students", distinct=True),
    )
    return render(
        request,
        "university_admin/courses_list.html",
        {"active_section": "courses", "courses": courses},
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def course_add_view(request):
    form = AdminCourseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        course = form.save()
        messages.success(request, f"Course {course.code} created.")
        return redirect("university_admin:course_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "courses",
            "page_title": "Add Course",
            "page_subtitle": "Create a new academic course",
            "form": form,
            "submit_label": "Create Course",
            "cancel_url": reverse("university_admin:course_list"),
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def course_edit_view(request, course_id):
    course = get_object_or_404(Course, pk=course_id)
    form = AdminCourseForm(request.POST or None, instance=course)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Course {course.code} updated.")
        return redirect("university_admin:course_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "courses",
            "page_title": f"Edit Course – {course.code}",
            "page_subtitle": "Update academic course details",
            "form": form,
            "submit_label": "Save Changes",
            "cancel_url": reverse("university_admin:course_list"),
        },
    )


@superuser_required
@require_safe
def batch_list_view(request):
    batch_summaries, unassigned_count = _build_batch_summaries()
    semester_subject_counts = {
        row["semester"]: row["total"]
        for row in Subject.objects.values("semester").annotate(total=Count("id"))
    }
    for item in batch_summaries:
        sem = item["semester"]
        item["subject_count"] = semester_subject_counts.get(sem, 0) if sem else 0

    return render(
        request,
        "university_admin/batches_list.html",
        {
            "active_section": "batches",
            "batch_summaries": batch_summaries,
            "unassigned_count": unassigned_count,
        },
    )


@superuser_required
@require_POST
def batch_sync_view(request):
    with transaction.atomic():
        updated = sync_batch_semesters()
    messages.success(
        request,
        f"Batch semesters synchronized from enrolment prefixes ({updated} student record(s) updated).",
    )
    return redirect("university_admin:batch_list")


@superuser_required
@require_safe
def subject_list_view(request):
    course_filter = request.GET.get("course", "").strip()
    sem_filter = request.GET.get("semester", "").strip()
    query = request.GET.get("q", "").strip()

    subjects = Subject.objects.select_related("course").all()
    if course_filter.isdigit():
        subjects = subjects.filter(course_id=int(course_filter))
    if sem_filter.isdigit():
        subjects = subjects.filter(semester=int(sem_filter))
    if query:
        subjects = subjects.filter(
            Q(code__icontains=query) | Q(name__icontains=query)
        )

    return render(
        request,
        "university_admin/subjects_list.html",
        {
            "active_section": "subjects",
            "subjects": subjects,
            "courses": Course.objects.all(),
            "course_filter": course_filter,
            "sem_filter": sem_filter,
            "query": query,
            "semester_choices": [1, 2, 3, 4, 5, 6],
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def subject_add_view(request):
    form = AdminSubjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        subject = form.save()
        messages.success(request, f"Subject {subject.code} created.")
        return redirect("university_admin:subject_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "subjects",
            "page_title": "Add Subject",
            "page_subtitle": "Add a subject to an existing course and semester",
            "form": form,
            "submit_label": "Create Subject",
            "cancel_url": reverse("university_admin:subject_list"),
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def subject_edit_view(request, subject_id):
    subject = get_object_or_404(Subject, pk=subject_id)
    form = AdminSubjectForm(request.POST or None, instance=subject)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Subject {subject.code} updated.")
        return redirect("university_admin:subject_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "subjects",
            "page_title": f"Edit Subject – {subject.code}",
            "page_subtitle": "Update subject name, code, or semester",
            "form": form,
            "submit_label": "Save Changes",
            "cancel_url": reverse("university_admin:subject_list"),
        },
    )


@superuser_required
@require_safe
def timetable_list_view(request):
    course_filter = request.GET.get("course", "").strip()
    sem_filter = request.GET.get("semester", "").strip()
    day_filter = request.GET.get("day", "").strip()

    slots_qs = Timetable.objects.select_related("subject", "subject__course").all()
    if course_filter.isdigit():
        slots_qs = slots_qs.filter(subject__course_id=int(course_filter))
    if sem_filter.isdigit():
        slots_qs = slots_qs.filter(subject__semester=int(sem_filter))
    if day_filter:
        slots_qs = slots_qs.filter(day_of_week=day_filter)

    slots = sorted(
        slots_qs,
        key=lambda slot: (
            slot.subject.semester,
            Timetable.DAY_ORDER.get(slot.day_of_week, 99),
            slot.start_time,
        ),
    )

    return render(
        request,
        "university_admin/timetable_list.html",
        {
            "active_section": "timetable",
            "slots": slots,
            "courses": Course.objects.all(),
            "day_choices": Timetable.DAYS,
            "course_filter": course_filter,
            "sem_filter": sem_filter,
            "day_filter": day_filter,
            "semester_choices": [1, 2, 3, 4, 5, 6],
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def timetable_add_view(request):
    form = AdminTimetableForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        slot = form.save()
        messages.success(
            request,
            f"Timetable slot added for {slot.subject.code} ({slot.get_day_of_week_display()}).",
        )
        return redirect("university_admin:timetable_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "timetable",
            "page_title": "Add Timetable Slot",
            "page_subtitle": "Schedule a weekly lecture or lab session",
            "form": form,
            "submit_label": "Add Slot",
            "cancel_url": reverse("university_admin:timetable_list"),
        },
    )


@superuser_required
@require_http_methods(["GET", "POST"])
def timetable_edit_view(request, slot_id):
    slot = get_object_or_404(Timetable, pk=slot_id)
    form = AdminTimetableForm(request.POST or None, instance=slot)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Timetable slot updated.")
        return redirect("university_admin:timetable_list")
    return render(
        request,
        "university_admin/form_page.html",
        {
            "active_section": "timetable",
            "page_title": f"Edit Timetable Slot – {slot.subject.code}",
            "page_subtitle": "Modify day, timing, subject, or classroom",
            "form": form,
            "submit_label": "Save Changes",
            "cancel_url": reverse("university_admin:timetable_list"),
        },
    )


@superuser_required
@require_POST
def timetable_delete_view(request, slot_id):
    slot = get_object_or_404(Timetable, pk=slot_id)
    label = str(slot)
    slot.delete()
    messages.success(request, f"Removed timetable slot: {label}.")
    return redirect("university_admin:timetable_list")


# ---------------------------------------------------------------------------
# Attendance & QR Sessions (Read-Only)
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def attendance_list_view(request):
    query = request.GET.get("q", "").strip()
    batch_filter = request.GET.get("batch", "").strip()
    sem_filter = request.GET.get("semester", "").strip()
    date_filter = request.GET.get("date", "").strip()
    status_filter = request.GET.get("status", "").strip()

    records = Attendance.objects.select_related(
        "student", "subject", "session"
    ).order_by("-date", "-marked_at")

    if query:
        records = records.filter(
            Q(student__full_name__icontains=query)
            | Q(student__enrolment_number__icontains=query)
        )
    if batch_filter in BATCH_RULES:
        records = records.filter(student__enrolment_number__startswith=batch_filter)
    if sem_filter.isdigit():
        sem_val = int(sem_filter)
        records = records.filter(
            Q(subject__semester=sem_val) | Q(student__semester=sem_val)
        )
    if date_filter:
        try:
            records = records.filter(date=date.fromisoformat(date_filter))
        except ValueError:
            messages.warning(request, "Invalid date filter ignored.")
            date_filter = ""
    if status_filter in (Attendance.STATUS_PRESENT, Attendance.STATUS_ABSENT):
        records = records.filter(status=status_filter)

    present_count = records.filter(status=Attendance.STATUS_PRESENT).count()
    absent_count = records.filter(status=Attendance.STATUS_ABSENT).count()

    return render(
        request,
        "university_admin/attendance_list.html",
        {
            "active_section": "attendance",
            "records": records[:200],
            "total_filtered": records.count(),
            "present_count": present_count,
            "absent_count": absent_count,
            "query": query,
            "batch_filter": batch_filter,
            "sem_filter": sem_filter,
            "date_filter": date_filter,
            "status_filter": status_filter,
            "batch_rules": sorted(BATCH_RULES.items()),
            "semester_choices": [1, 2, 3, 4, 5, 6],
        },
    )


@superuser_required
@require_safe
def qr_session_list_view(request):
    sem_filter = request.GET.get("semester", "").strip()
    state_filter = request.GET.get("state", "").strip()
    now = timezone.now()

    sessions = (
        QRSession.objects.select_related(
            "course", "subject", "subject__course", "created_by"
        )
        .annotate(attendance_count=Count("attendance_records"))
        .order_by("-created_at")
    )
    if sem_filter.isdigit():
        sem_val = int(sem_filter)
        sessions = sessions.filter(
            Q(semester=sem_val) | Q(subject__semester=sem_val)
        )
    if state_filter == "active":
        sessions = sessions.filter(is_active=True, expires_at__gt=now)
    elif state_filter == "closed":
        sessions = sessions.filter(is_active=False)
    elif state_filter == "expired":
        sessions = sessions.filter(is_active=True, expires_at__lte=now)

    return render(
        request,
        "university_admin/qr_sessions_list.html",
        {
            "active_section": "qr_sessions",
            "sessions": sessions,
            "sem_filter": sem_filter,
            "state_filter": state_filter,
            "semester_choices": [1, 2, 3, 4, 5, 6],
        },
    )


@superuser_required
@require_safe
def qr_session_detail_view(request, session_id):
    session_obj = get_object_or_404(
        QRSession.objects.select_related(
            "course", "subject", "subject__course", "created_by"
        ),
        pk=session_id,
    )
    attendees = (
        Attendance.objects.filter(session=session_obj)
        .select_related("student")
        .order_by("status", "marked_at")
    )
    return render(
        request,
        "university_admin/qr_session_detail.html",
        {
            "active_section": "qr_sessions",
            "session_obj": session_obj,
            "attendees": attendees,
        },
    )


# ---------------------------------------------------------------------------
# Fee Management & Receipts (Read-Only)
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def fee_list_view(request):
    query = request.GET.get("q", "").strip()
    batch_filter = request.GET.get("batch", "").strip()
    discount_filter = request.GET.get("discount", "").strip()

    fees = Fee.objects.select_related("student", "course").prefetch_related(
        "semester_fees", "receipts"
    )
    if query:
        fees = fees.filter(
            Q(student__full_name__icontains=query)
            | Q(student__enrolment_number__icontains=query)
        )
    if batch_filter in BATCH_RULES:
        fees = fees.filter(student__enrolment_number__startswith=batch_filter)
    if discount_filter == "eligible":
        fees = fees.filter(discount_eligible=True)
    elif discount_filter == "claimed":
        fees = fees.filter(discount_claimed=True)
    elif discount_filter == "none":
        fees = fees.filter(discount_eligible=False)

    fee_list = list(fees)
    total_payable_sum = sum((f.total_payable for f in fee_list), Decimal("0.00"))
    total_paid_sum = sum((f.amount_received for f in fee_list), Decimal("0.00"))
    total_pending_sum = sum((f.remaining_balance for f in fee_list), Decimal("0.00"))

    return render(
        request,
        "university_admin/fees_list.html",
        {
            "active_section": "fees",
            "fees": fee_list,
            "total_payable_sum": total_payable_sum,
            "total_paid_sum": total_paid_sum,
            "total_pending_sum": total_pending_sum,
            "query": query,
            "batch_filter": batch_filter,
            "discount_filter": discount_filter,
            "batch_rules": sorted(BATCH_RULES.items()),
        },
    )


@superuser_required
@require_safe
def fee_detail_view(request, fee_id):
    fee_account = get_object_or_404(
        Fee.objects.select_related("student", "course"), pk=fee_id
    )
    semester_fees = fee_account.semester_fees.all()
    receipts = fee_account.receipts.select_related("created_by").order_by(
        "-payment_date", "-created_at"
    )

    return render(
        request,
        "university_admin/fee_detail.html",
        {
            "active_section": "fees",
            "fee_account": fee_account,
            "semester_fees": semester_fees,
            "receipts": receipts,
        },
    )


@superuser_required
@require_safe
def receipt_list_view(request):
    query = request.GET.get("q", "").strip()
    component_filter = request.GET.get("component", "").strip()
    type_filter = request.GET.get("type", "").strip()

    receipts = FeeReceipt.objects.select_related(
        "student", "fee__course", "created_by"
    ).order_by("-payment_date", "-created_at")

    if query:
        receipts = receipts.filter(
            Q(receipt_number__icontains=query)
            | Q(student__full_name__icontains=query)
            | Q(student__enrolment_number__icontains=query)
            | Q(transaction_reference__icontains=query)
        )
    if component_filter:
        receipts = receipts.filter(component=component_filter)
    if type_filter == "genuine":
        receipts = receipts.filter(is_demo=False, is_reversed=False)
    elif type_filter == "demo":
        receipts = receipts.filter(is_demo=True, is_reversed=False)
    elif type_filter == "reversed":
        receipts = receipts.filter(is_reversed=True)

    return render(
        request,
        "university_admin/receipts_list.html",
        {
            "active_section": "receipts",
            "receipts": receipts,
            "query": query,
            "component_filter": component_filter,
            "type_filter": type_filter,
            "component_choices": FeeReceipt.COMPONENT_CHOICES,
        },
    )


@superuser_required
@require_safe
def receipt_detail_view(request, receipt_id):
    receipt = get_object_or_404(
        FeeReceipt.objects.select_related(
            "student", "fee__course", "semester_fee", "created_by"
        ),
        pk=receipt_id,
    )
    academic_status = receipt.student.academic_status
    return render(
        request,
        "university_admin/receipt_detail.html",
        {
            "active_section": "receipts",
            "receipt": receipt,
            "student_obj": receipt.student,
            "admission_batch": academic_status["batch_year"],
            "academic_status": academic_status,
        },
    )


@superuser_required
@require_safe
def receipt_download_view(request, receipt_id):
    receipt = get_object_or_404(
        FeeReceipt.objects.select_related(
            "student", "fee__course", "semester_fee", "created_by"
        ),
        pk=receipt_id,
    )
    academic_status = receipt.student.academic_status
    html_content = render_to_string(
        "fee_receipt_download.html",
        {
            "student": receipt.student,
            "receipt": receipt,
            "admission_batch": academic_status["batch_year"],
            "academic_status": academic_status,
        },
    )
    safe_number = "".join(
        ch for ch in receipt.receipt_number if ch.isalnum() or ch in ("-", "_")
    )
    response = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="Noble_University_Receipt_{safe_number}.html"'
    )
    return response


# ---------------------------------------------------------------------------
# Account Management
# ---------------------------------------------------------------------------


@superuser_required
@require_safe
def account_list_view(request):
    query = request.GET.get("q", "").strip()
    role_filter = request.GET.get("role", "").strip()
    status_filter = request.GET.get("status", "").strip()

    users = User.objects.select_related("student_profile").order_by(
        "-is_superuser", "-is_staff", "username"
    )
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if role_filter == "superuser":
        users = users.filter(is_superuser=True)
    elif role_filter == "faculty":
        users = users.filter(is_staff=True, is_superuser=False)
    elif role_filter == "student":
        users = users.filter(is_staff=False, is_superuser=False)

    if status_filter == "active":
        users = users.filter(is_active=True)
    elif status_filter == "inactive":
        users = users.filter(is_active=False)

    active_superuser_count = User.objects.filter(
        is_superuser=True, is_active=True
    ).count()

    return render(
        request,
        "university_admin/accounts_list.html",
        {
            "active_section": "accounts",
            "users_list": users,
            "query": query,
            "role_filter": role_filter,
            "status_filter": status_filter,
            "active_superuser_count": active_superuser_count,
        },
    )


@superuser_required
@require_POST
def account_toggle_active_view(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    if target.is_active:
        allowed, err = _can_deactivate_user(request.user, target)
        if not allowed:
            messages.error(request, err)
            return redirect("university_admin:account_list")

    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])
    state_label = "activated" if target.is_active else "deactivated"
    messages.success(
        request, f"User account {target.username} has been {state_label}."
    )
    return redirect("university_admin:account_list")
