from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import Course, Subject
from accounts.models import Student

from .models import Attendance, QRSession
from .qr_utils import (
    generate_qr_base64,
    generate_session_code,
    generate_session_token,
    hash_qr_token,
)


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
        cache.clear()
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

        self.client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty1", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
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

    def test_faculty_generates_one_session_with_hashed_qr_and_session_code(self):
        raw_token = "FixedSecretTokenForSession_987654"
        raw_code = "K7M9P2"

        self.client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty1", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
        with (
            patch("attendance.views.generate_session_token", return_value=raw_token),
            patch("attendance.views.generate_session_code", return_value=raw_code),
        ):
            res = self.client.post(
                reverse("attendance:faculty_dashboard"),
                data={"subject_id": self.subject.id, "duration_minutes": 5},
                follow=True,
                HTTP_HOST="localhost",
            )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(QRSession.objects.count(), 1)
        session = QRSession.objects.get(subject=self.subject)
        self.assertEqual(session.token_hash, hash_qr_token(raw_token))
        self.assertEqual(session.session_code_hash, hash_qr_token(raw_code))
        self.assertNotEqual(session.session_code_hash, raw_code)

    def test_manual_session_code_validation_expiry_inactive_duplicate_and_rate_limit(self):
        other_user = User.objects.create_user(
            username="NU2024BCA021",
            email="student21@example.com",
            password="StudentPassword#2026",
        )
        other_student = Student.objects.create(
            user=other_user,
            enrolment_number="NU2024BCA021",
            full_name="Other Student",
        )

        active_token = generate_session_token()
        active_code = generate_session_code()
        active_session = QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(active_token),
            session_code_hash=hash_qr_token(active_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        expired_code = generate_session_code()
        QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(generate_session_token()),
            session_code_hash=hash_qr_token(expired_code),
            expires_at=timezone.now() - timedelta(minutes=1),
            is_active=True,
        )

        inactive_code = generate_session_code()
        QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(generate_session_token()),
            session_code_hash=hash_qr_token(inactive_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=False,
        )

        self.client.force_login(self.student_user)

        # Submitting raw hash instead of code must fail
        hash_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": active_session.session_code_hash},
            HTTP_HOST="localhost",
        )
        self.assertEqual(hash_res.status_code, 404)

        # Invalid manual code fails
        invalid_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": "BAD999"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(invalid_res.status_code, 404)

        # Expired session fails
        expired_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": expired_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(expired_res.status_code, 400)

        # Inactive/closed session fails
        inactive_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": inactive_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(inactive_res.status_code, 400)

        # Valid manual code (lowercase with spaces) marks only logged-in student
        valid_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={
                "session_code": f" {active_code.lower()} ",
                "student_id": other_student.id,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(valid_res.status_code, 201)
        self.assertEqual(
            Attendance.objects.filter(student=self.student, session=active_session).count(),
            1,
        )
        self.assertEqual(
            Attendance.objects.filter(student=other_student, session=active_session).count(),
            0,
        )

        # Duplicate via manual code is prevented
        dup_code_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": active_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_code_res.status_code, 200)
        self.assertEqual(dup_code_res.json()["status"], "info")

        # Duplicate via QR scan for the same session is also prevented
        dup_qr_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": active_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_qr_res.status_code, 200)
        self.assertEqual(dup_qr_res.json()["status"], "info")
        self.assertEqual(
            Attendance.objects.filter(student=self.student, session=active_session).count(),
            1,
        )

        # Repeated invalid code attempts trigger rate limiting (429)
        for _ in range(5):
            self.client.post(
                reverse("attendance:scan_qr"),
                data={"session_code": "WRONG1"},
                HTTP_HOST="localhost",
            )
        locked_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": active_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(locked_res.status_code, 429)
