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
            ("BCA201", "Object-Oriented Programming with C++", 2),
            ("BCA202", "Data Structures and Algorithms", 2),
            ("BCA203", "Relational Database Concepts", 2),
            ("BCA204", "Digital Logic and Microprocessors", 2),
            ("BCA205", "Discrete Mathematics", 2),
            ("BCA401", "Operating Systems", 4),
            ("BCA402", "Java Programming", 4),
            ("BCA403", "Computer Organization and Architecture", 4),
            ("BCA404", "System Analysis and Design", 4),
            ("BCA405", "Quantitative Techniques and Statistics", 4),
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
            # Semester 2 (11 slots)
            ("MON", "BCA201", time(9, 0), time(10, 0), "Lab 103"),
            ("MON", "BCA202", time(10, 15), time(11, 15), "Room 101"),
            ("TUE", "BCA203", time(9, 0), time(10, 0), "Lab 104"),
            ("TUE", "BCA204", time(10, 15), time(11, 15), "Room 102"),
            ("WED", "BCA202", time(9, 0), time(10, 0), "Lab 103"),
            ("WED", "BCA205", time(10, 15), time(11, 15), "Room 103"),
            ("THU", "BCA201", time(9, 0), time(10, 0), "Room 101"),
            ("THU", "BCA203", time(10, 15), time(11, 15), "Lab 104"),
            ("FRI", "BCA204", time(9, 0), time(10, 0), "Room 102"),
            ("FRI", "BCA205", time(10, 15), time(11, 15), "Room 103"),
            ("SAT", "BCA201", time(9, 30), time(11, 0), "Lab 103"),
            # Semester 4 (11 slots)
            ("MON", "BCA401", time(9, 0), time(10, 0), "Room 203"),
            ("MON", "BCA402", time(10, 15), time(11, 15), "Lab 105"),
            ("TUE", "BCA403", time(9, 0), time(10, 0), "Room 206"),
            ("TUE", "BCA404", time(10, 15), time(11, 15), "Room 207"),
            ("WED", "BCA402", time(9, 0), time(10, 0), "Lab 105"),
            ("WED", "BCA405", time(10, 15), time(11, 15), "Room 208"),
            ("THU", "BCA401", time(9, 0), time(10, 0), "Room 203"),
            ("THU", "BCA403", time(10, 15), time(11, 15), "Room 206"),
            ("FRI", "BCA404", time(9, 0), time(10, 0), "Room 207"),
            ("FRI", "BCA405", time(10, 15), time(11, 15), "Room 208"),
            ("SAT", "BCA402", time(9, 30), time(11, 0), "Lab 105"),
            # Semester 5 (11 slots)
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
            # Semester 6 (11 slots)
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
