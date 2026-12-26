from datetime import time

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Student, sync_batch_semesters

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


class BatchSemesterMappingTests(TestCase):
    def test_batch_based_semester_mapping_and_academics_across_all_batches(self):
        call_command("seed_academics")
        bca = Course.objects.get(code="BCA")

        for sem in (2, 4, 5, 6):
            self.assertEqual(Subject.objects.filter(course=bca, semester=sem).count(), 5)
            self.assertEqual(
                Timetable.objects.filter(subject__course=bca, subject__semester=sem).count(),
                11,
            )
        self.assertEqual(Subject.objects.filter(course=bca, semester=1).count(), 0)

        unassigned_user = User.objects.create_user(
            username="240431012",
            email="unassigned@example.com",
            password="StrongPassword#2026",
        )
        unassigned_student = Student.objects.create(
            user=unassigned_user,
            enrolment_number="240431012",
            full_name="Unassigned Student",
        )

        batch_cases = [
            ("240430951", 6, "Semester 6", "BCA601", 5, 11),
            ("250430951", 4, "Semester 4", "BCA401", 5, 11),
            ("260430951", 2, "Semester 2", "BCA201", 5, 11),
            ("270430951", None, "Starting Soon – Your Batch", None, 0, 0),
        ]

        students_by_enrol = {}
        for enrol, wrong_or_init, _, _, _, _ in [
            ("240430951", 5, None, None, None, None),
            ("250430951", 5, None, None, None, None),
            ("260430951", 3, None, None, None, None),
            ("270430951", 1, None, None, None, None),
        ]:
            u = User.objects.create_user(
                username=enrol,
                email=f"{enrol}@example.com",
                password="StrongPassword#2026",
            )
            students_by_enrol[enrol] = Student.objects.create(
                user=u,
                enrolment_number=enrol,
                full_name=f"Student {enrol}",
                course=bca,
                semester=wrong_or_init,
            )

        sync_batch_semesters()

        # Unassigned student must stay unassigned
        unassigned_student.refresh_from_db()
        self.assertIsNone(unassigned_student.course)
        self.assertIsNone(unassigned_student.semester)

        for enrol, expected_sem, expected_label, expected_code, subj_cnt, slot_cnt in batch_cases:
            st = students_by_enrol[enrol]
            st.refresh_from_db()
            self.assertEqual(st.semester, expected_sem)
            self.assertEqual(st.academic_status["label"], expected_label)

            self.client.force_login(st.user)

            att_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
            self.assertEqual(att_res.status_code, 200)
            self.assertContains(att_res, expected_label)

            course_res = self.client.get(reverse("academics:course"), HTTP_HOST="localhost")
            self.assertEqual(course_res.status_code, 200)
            self.assertContains(course_res, expected_label)
            self.assertEqual(course_res.context["subjects"].count(), subj_cnt)

            tt_res = self.client.get(reverse("academics:timetable"), HTTP_HOST="localhost")
            self.assertEqual(tt_res.status_code, 200)
            self.assertContains(tt_res, expected_label)
            self.assertEqual(len(tt_res.context["timetable_slots"]), slot_cnt)

            if expected_code:
                self.assertContains(course_res, expected_code)
                self.assertContains(tt_res, expected_code)
            else:
                self.assertNotContains(att_res, "Semester 1")
                self.assertNotContains(course_res, "Semester 1")
                self.assertNotContains(tt_res, "Semester 1")
                self.assertContains(course_res, "starting soon")
                self.assertContains(tt_res, "starting soon")
