from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import Course, Subject
from accounts.models import Student

from .models import Attendance, QRSession
from .qr_utils import generate_qr_base64, generate_session_token, hash_qr_token


class StudentDashboardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="NU2024BCA010",
            email="kiran@example.com",
            password="StrongPassword#2026",
        )
        self.student = Student.objects.create(
            user=self.user,
            enrolment_number="NU2024BCA010",
            full_name="Kiran Joshi",
        )

    def test_all_sidebar_sections_require_student_login_and_render(self):
        urls = [
            reverse("attendance:attendance_home"),
            reverse("academics:timetable"),
            reverse("academics:course"),
            reverse("fees:fee_receipt"),
            reverse("fees:payable_fee"),
            reverse("academics:contact"),
            reverse("academics:about"),
        ]

        for url in urls:
            anon_res = self.client.get(url, HTTP_HOST="localhost")
            self.assertEqual(anon_res.status_code, 302)

        self.client.force_login(self.user)
        for url in urls:
            res = self.client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, "Kiran Joshi")
            self.assertContains(res, "NU2024BCA010")
            self.assertContains(res, "7. Logout")

    def test_attendance_stats_calendar_dots_and_history(self):
        today = timezone.localdate()
        present_day = date(today.year, today.month, 1)
        absent_day = date(today.year, today.month, 2)

        Attendance.objects.create(
            student=self.student,
            date=present_day,
            status=Attendance.STATUS_PRESENT,
            remarks="Python Programming",
        )
        Attendance.objects.create(
            student=self.student,
            date=present_day,
            status=Attendance.STATUS_PRESENT,
            remarks="DBMS",
        )
        Attendance.objects.create(
            student=self.student,
            date=absent_day,
            status=Attendance.STATUS_ABSENT,
            remarks="Operating Systems",
        )

        self.client.force_login(self.user)
        res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "66.7%")
        self.assertContains(res, "dot-present")
        self.assertContains(res, "dot-absent")
        self.assertContains(res, "Python Programming")
        self.assertContains(res, "Operating Systems")


class QRAttendanceBackendTests(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            code="BCA",
            name="Bachelor of Computer Applications",
            duration_years=3,
        )
        self.subject = Subject.objects.create(
            course=self.course,
            code="BCA501",
            name="Python & Django",
            semester=5,
        )
        self.faculty_user = User.objects.create_user(
            username="faculty1",
            email="faculty1@nobleuniversity.edu.in",
            password="FacultyPassword#2026",
            is_staff=True,
        )
        self.student_user = User.objects.create_user(
            username="NU2024BCA020",
            email="student20@example.com",
            password="StudentPassword#2026",
        )
        self.student = Student.objects.create(
            user=self.student_user,
            enrolment_number="NU2024BCA020",
            full_name="Meera Desai",
        )

    def test_qr_utils_generate_token_hash_and_base64_png(self):
        token = generate_session_token()
        token_hash = hash_qr_token(token)
        self.assertTrue(len(token) >= 32)
        self.assertEqual(len(token_hash), 64)
        self.assertNotEqual(token, token_hash)
        data_uri = generate_qr_base64(token)
        self.assertTrue(data_uri.startswith("data:image/png;base64,"))

    def test_student_cannot_access_faculty_dashboard_or_create_session(self):
        self.client.force_login(self.student_user)
        res = self.client.get(reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost")
        self.assertRedirects(
            res, reverse("attendance:faculty_login"), fetch_redirect_response=False
        )

    def test_faculty_stores_only_hashed_token_and_displays_qr_only(self):
        raw_token = "FixedSecretTokenForTest_1234567890"
        expected_hash = hash_qr_token(raw_token)

        self.client.force_login(self.faculty_user)
        with patch("attendance.views.generate_session_token", return_value=raw_token):
            create_res = self.client.post(
                reverse("attendance:faculty_dashboard"),
                data={"subject_id": self.subject.id, "duration_minutes": 5},
                follow=True,
                HTTP_HOST="localhost",
            )

        self.assertEqual(create_res.status_code, 200)
        session = QRSession.objects.get(subject=self.subject)
        self.assertTrue(session.is_valid())
        self.assertEqual(session.token_hash, expected_hash)
        self.assertNotEqual(session.token_hash, raw_token)
        self.assertContains(create_res, "data:image/png;base64,")
        self.assertNotContains(create_res, raw_token)
        self.assertNotContains(create_res, expected_hash)

        close_res = self.client.post(
            reverse("attendance:faculty_dashboard"),
            data={"action": "close", "session_id": session.id},
            HTTP_HOST="localhost",
        )
        self.assertEqual(close_res.status_code, 302)
        session.refresh_from_db()
        self.assertFalse(session.is_valid())

    def test_scan_qr_backend_validation_and_duplicate_prevention(self):
        active_raw_token = generate_session_token()
        expired_raw_token = generate_session_token()

        active_session = QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(active_raw_token),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )
        expired_session = QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(expired_raw_token),
            expires_at=timezone.now() - timedelta(minutes=1),
            is_active=True,
        )

        # Unauthenticated student is redirected
        anon_scan = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": active_raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(anon_scan.status_code, 302)

        self.client.force_login(self.student_user)

        # Empty token
        empty_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": ""},
            HTTP_HOST="localhost",
        )
        self.assertEqual(empty_res.status_code, 400)

        # Submitting stored hash directly must fail (backend hashes submitted input)
        hash_as_token_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": active_session.token_hash},
            HTTP_HOST="localhost",
        )
        self.assertEqual(hash_as_token_res.status_code, 404)

        # Unknown token
        unknown_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": "nonexistent-token"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(unknown_res.status_code, 404)

        # Expired session
        expired_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": expired_raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(expired_res.status_code, 400)

        # Valid scan with original raw token marks attendance
        valid_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": active_raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(valid_res.status_code, 201)
        self.assertEqual(
            Attendance.objects.filter(student=self.student, session=active_session).count(),
            1,
        )

        # Duplicate scan is rejected safely without creating another row
        dup_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": active_raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_res.status_code, 200)
        self.assertEqual(dup_res.json()["status"], "info")
        self.assertEqual(
            Attendance.objects.filter(student=self.student, session=active_session).count(),
            1,
        )

        # Simultaneous race bypassing .exists() is still protected by DB unique constraint
        with self.assertRaises(IntegrityError):
            Attendance.objects.create(
                student=self.student,
                subject=self.subject,
                session=active_session,
                date=timezone.localdate(),
                status=Attendance.STATUS_PRESENT,
            )
