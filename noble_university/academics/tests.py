from datetime import time

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Student

from .models import Course, Subject, Timetable


class AcademicsPhase5Tests(TestCase):
    def setUp(self):
        self.bca = Course.objects.create(
            code="BCA",
            name="Bachelor of Computer Applications",
            duration_years=3,
            description="BCA undergraduate degree.",
        )
        self.mca = Course.objects.create(
            code="MCA",
            name="Master of Computer Applications",
            duration_years=2,
            description="MCA postgraduate degree.",
        )
        self.bca_sem5_py = Subject.objects.create(
            course=self.bca,
            code="BCA501",
            name="Python & Django",
            semester=5,
        )
        self.bca_sem5_db = Subject.objects.create(
            course=self.bca,
            code="BCA502",
            name="PostgreSQL Systems",
            semester=5,
        )
        self.bca_sem3_ds = Subject.objects.create(
            course=self.bca,
            code="BCA301",
            name="Data Structures",
            semester=3,
        )
        self.mca_sem1_ai = Subject.objects.create(
            course=self.mca,
            code="MCA101",
            name="Artificial Intelligence",
            semester=1,
        )

        # Insert out of chronological and weekday order to verify sorting
        Timetable.objects.create(
            subject=self.bca_sem5_db,
            day_of_week="FRI",
            start_time=time(10, 0),
            end_time=time(11, 0),
            classroom="Room 204",
        )
        Timetable.objects.create(
            subject=self.bca_sem5_db,
            day_of_week="MON",
            start_time=time(11, 0),
            end_time=time(12, 0),
            classroom="Room 201",
        )
        Timetable.objects.create(
            subject=self.bca_sem5_py,
            day_of_week="MON",
            start_time=time(9, 0),
            end_time=time(10, 0),
            classroom="Lab 101",
        )
        Timetable.objects.create(
            subject=self.bca_sem3_ds,
            day_of_week="MON",
            start_time=time(9, 0),
            end_time=time(10, 0),
            classroom="Room 105",
        )
        Timetable.objects.create(
            subject=self.mca_sem1_ai,
            day_of_week="MON",
            start_time=time(9, 0),
            end_time=time(10, 0),
            classroom="PG Lab 1",
        )

        self.assigned_user = User.objects.create_user(
            username="NU2024BCA050",
            email="assigned@example.com",
            password="StrongPassword#2026",
        )
        self.assigned_student = Student.objects.create(
            user=self.assigned_user,
            enrolment_number="NU2024BCA050",
            full_name="Devika Mehta",
            course=self.bca,
            semester=5,
        )

        self.unassigned_user = User.objects.create_user(
            username="NU2024NEW001",
            email="unassigned@example.com",
            password="StrongPassword#2026",
        )
        self.unassigned_student = Student.objects.create(
            user=self.unassigned_user,
            enrolment_number="NU2024NEW001",
            full_name="New Student",
        )

    def test_timetable_end_time_must_be_later_than_start_time(self):
        invalid_slot = Timetable(
            subject=self.bca_sem5_py,
            day_of_week="TUE",
            start_time=time(11, 0),
            end_time=time(10, 0),
            classroom="Lab 101",
        )
        with self.assertRaises(ValidationError):
            invalid_slot.full_clean()

        with self.assertRaises(IntegrityError):
            Timetable.objects.create(
                subject=self.bca_sem5_py,
                day_of_week="TUE",
                start_time=time(11, 0),
                end_time=time(11, 0),
                classroom="Lab 101",
            )

    def test_assigned_student_sees_only_own_course_and_semester_sorted(self):
        self.client.force_login(self.assigned_user)

        tt_res = self.client.get(reverse("academics:timetable"), HTTP_HOST="localhost")
        self.assertEqual(tt_res.status_code, 200)
        slots = list(tt_res.context["timetable_slots"])
        self.assertEqual(len(slots), 3)
        self.assertEqual(
            [(s.day_of_week, s.start_time, s.subject.code) for s in slots],
            [
                ("MON", time(9, 0), "BCA501"),
                ("MON", time(11, 0), "BCA502"),
                ("FRI", time(10, 0), "BCA502"),
            ],
        )

        course_res = self.client.get(reverse("academics:course"), HTTP_HOST="localhost")
        self.assertEqual(course_res.status_code, 200)
        subject_codes = [s.code for s in course_res.context["subjects"]]
        self.assertEqual(subject_codes, ["BCA501", "BCA502"])

    def test_unassigned_student_sees_no_other_course_data(self):
        self.client.force_login(self.unassigned_user)

        tt_res = self.client.get(reverse("academics:timetable"), HTTP_HOST="localhost")
        self.assertEqual(tt_res.status_code, 200)
        self.assertEqual(tt_res.context["timetable_slots"], [])
        self.assertIsNone(tt_res.context["course"])

        course_res = self.client.get(reverse("academics:course"), HTTP_HOST="localhost")
        self.assertEqual(course_res.status_code, 200)
        self.assertEqual(list(course_res.context["subjects"]), [])
        self.assertIsNone(course_res.context["course"])

    def test_seed_academics_command_is_idempotent(self):
        call_command("seed_academics")
        counts_first = (
            Course.objects.count(),
            Subject.objects.count(),
            Timetable.objects.count(),
        )
        call_command("seed_academics")
        counts_second = (
            Course.objects.count(),
            Subject.objects.count(),
            Timetable.objects.count(),
        )
        self.assertEqual(counts_first, counts_second)
