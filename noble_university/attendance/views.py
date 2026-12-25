import calendar
from datetime import date

from django.shortcuts import render
from django.utils import timezone

from accounts.views import student_login_required

from .models import Attendance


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


@student_login_required
def attendance_home(request):
    student = request.user.student_profile
    today = timezone.localdate()
    month, year = _parse_month_year(request, today)

    records = Attendance.objects.filter(student=student)
    total_present = records.filter(status=Attendance.STATUS_PRESENT).count()
    total_absent = records.filter(status=Attendance.STATUS_ABSENT).count()
    total_classes = total_present + total_absent
    attendance_percentage = (
        round((total_present / total_classes) * 100, 1) if total_classes > 0 else 0.0
    )

    month_records = records.filter(date__year=year, date__month=month)
    day_status_map = {}
    for record in month_records:
        # Mark a day present if any session on that date was attended; otherwise absent.
        if record.status == Attendance.STATUS_PRESENT:
            day_status_map[record.date] = "present"
        elif record.date not in day_status_map:
            day_status_map[record.date] = "absent"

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

    context = {
        "student": student,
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
    }
    return render(request, "attendance.html", context)
