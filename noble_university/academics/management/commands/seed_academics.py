from datetime import time

from django.core.management.base import BaseCommand

from academics.models import Course, Subject, Timetable


class Command(BaseCommand):
    help = "Seeds sample Noble University BCA course, subjects, and weekly timetable idempotently."

    def handle(self, *args, **options):
        course, _ = Course.objects.get_or_create(
            code="BCA",
            defaults={
                "name": "Bachelor of Computer Applications (BCA)",
                "duration_years": 3,
                "description": (
                    "Undergraduate program focusing on software development, "
                    "database management systems, web technologies, and computer networks."
                ),
            },
        )

        subject_specs = [
            ("BCA501", "Python & Django Development", 5),
            ("BCA502", "Database Management Systems (PostgreSQL)", 5),
            ("BCA503", "Web Application Design", 5),
            ("BCA504", "Software Engineering", 5),
            ("BCA505", "Computer Networks", 5),
            ("BCA601", "Artificial Intelligence & Machine Learning", 6),
            ("BCA602", "Cloud Computing & DevOps", 6),
            ("BCA603", "Mobile Application Development", 6),
            ("BCA604", "Information & Cyber Security", 6),
            ("BCA605", "Major Project & Seminar", 6),
        ]

        subjects = {}
        for code, name, semester in subject_specs:
            subject, _ = Subject.objects.get_or_create(
                code=code,
                defaults={
                    "course": course,
                    "name": name,
                    "semester": semester,
                },
            )
            subjects[code] = subject

        schedule_specs = [
            ("MON", "BCA501", time(9, 0), time(10, 0), "Lab 101"),
            ("MON", "BCA502", time(10, 15), time(11, 15), "Room 204"),
            ("TUE", "BCA503", time(9, 0), time(10, 0), "Lab 102"),
            ("TUE", "BCA504", time(10, 15), time(11, 15), "Room 202"),
            ("WED", "BCA502", time(9, 0), time(10, 0), "Lab 101"),
            ("WED", "BCA505", time(10, 15), time(11, 15), "Room 205"),
            ("THU", "BCA501", time(9, 0), time(10, 0), "Room 201"),
            ("THU", "BCA503", time(10, 15), time(11, 15), "Lab 102"),
            ("FRI", "BCA504", time(9, 0), time(10, 0), "Room 202"),
            ("FRI", "BCA505", time(10, 15), time(11, 15), "Room 205"),
            ("SAT", "BCA501", time(9, 30), time(11, 0), "Project Lab"),
            ("MON", "BCA601", time(9, 0), time(10, 0), "Lab 101"),
            ("MON", "BCA602", time(10, 15), time(11, 15), "Room 204"),
            ("TUE", "BCA603", time(9, 0), time(10, 0), "Lab 102"),
            ("TUE", "BCA604", time(10, 15), time(11, 15), "Room 202"),
            ("WED", "BCA602", time(9, 0), time(10, 0), "Lab 101"),
            ("WED", "BCA605", time(10, 15), time(11, 15), "Project Lab"),
            ("THU", "BCA601", time(9, 0), time(10, 0), "Room 201"),
            ("THU", "BCA603", time(10, 15), time(11, 15), "Lab 102"),
            ("FRI", "BCA604", time(9, 0), time(10, 0), "Room 202"),
            ("FRI", "BCA605", time(10, 15), time(11, 15), "Project Lab"),
            ("SAT", "BCA605", time(9, 30), time(11, 0), "Project Lab"),
        ]

        for day_code, subject_code, start_t, end_t, room in schedule_specs:
            Timetable.objects.get_or_create(
                subject=subjects[subject_code],
                day_of_week=day_code,
                start_time=start_t,
                end_time=end_t,
                defaults={"classroom": room},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Sample academics ready: {Course.objects.count()} course(s), "
                f"{Subject.objects.count()} subject(s), "
                f"{Timetable.objects.count()} timetable slot(s)."
            )
        )
