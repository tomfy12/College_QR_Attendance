from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError, connection, connections
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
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
            is_legacy_lecture=True,
            remarks="Python Programming",
        )
        Attendance.objects.create(
            student=self.student,
            date=present_day,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="DBMS",
        )
        Attendance.objects.create(
            student=self.student,
            date=absent_day,
            status=Attendance.STATUS_ABSENT,
            is_legacy_lecture=True,
            remarks="Operating Systems",
        )

        self.client.force_login(self.user)
        res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        # 1 unique present day (2 PRESENT lectures on same date) and 1 unique absent day => 50.0%
        self.assertEqual(res.context["total_present"], 1)
        self.assertEqual(res.context["total_absent"], 1)
        self.assertEqual(res.context["attendance_percentage"], 50.0)
        self.assertContains(res, "50.0%")
        self.assertContains(res, 'dot-present" title="Present"', count=1)
        self.assertContains(res, 'dot-absent" title="Absent"', count=1)
        # Session history still shows all individual lecture records
        self.assertContains(res, "Python Programming")
        self.assertContains(res, "DBMS")
        self.assertContains(res, "Operating Systems")

    def test_unique_day_aggregation_rules_and_zero_division_safety(self):
        today = timezone.localdate()
        day1 = date(today.year, today.month, 3)  # Multiple PRESENT lectures
        day2 = date(today.year, today.month, 4)  # Mixed PRESENT + ABSENT => PRESENT
        day3 = date(today.year, today.month, 5)  # Multiple ABSENT lectures => 1 absent day
        day4 = date(today.year, today.month, 6)  # Single PRESENT => separate present day

        self.client.force_login(self.user)

        # Division by zero safe when no records exist
        empty_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(empty_res.status_code, 200)
        self.assertEqual(empty_res.context["total_present"], 0)
        self.assertEqual(empty_res.context["total_absent"], 0)
        self.assertEqual(empty_res.context["attendance_percentage"], 0.0)

        # Day 1: 3 PRESENT lectures
        for remark in ("Lecture 1", "Lecture 2", "Lecture 3"):
            Attendance.objects.create(
                student=self.student,
                date=day1,
                status=Attendance.STATUS_PRESENT,
                is_legacy_lecture=True,
                remarks=remark,
            )

        # Day 2: ABSENT then PRESENT => entire day counts as PRESENT
        Attendance.objects.create(
            student=self.student,
            date=day2,
            status=Attendance.STATUS_ABSENT,
            is_legacy_lecture=True,
            remarks="Missed Morning",
        )
        Attendance.objects.create(
            student=self.student,
            date=day2,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="Attended Afternoon",
        )

        # Day 3: 2 ABSENT lectures => 1 absent day
        Attendance.objects.create(
            student=self.student,
            date=day3,
            status=Attendance.STATUS_ABSENT,
            is_legacy_lecture=True,
            remarks="Missed Lab",
        )
        Attendance.objects.create(
            student=self.student,
            date=day3,
            status=Attendance.STATUS_ABSENT,
            is_legacy_lecture=True,
            remarks="Missed Theory",
        )

        # Day 4: 1 PRESENT lecture => separate present day
        Attendance.objects.create(
            student=self.student,
            date=day4,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="Day 4 Lecture",
        )

        res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        # 3 unique present days (day1, day2, day4) and 1 unique absent day (day3) => 75.0%
        self.assertEqual(res.context["total_present"], 3)
        self.assertEqual(res.context["total_absent"], 1)
        self.assertEqual(res.context["attendance_percentage"], 75.0)
        self.assertContains(res, "75.0%")
        # Exactly one indicator per date (never duplicated for multiple lectures on same day)
        self.assertContains(res, 'dot-present" title="Present"', count=3)
        self.assertContains(res, 'dot-absent" title="Absent"', count=1)
        # Individual lecture records remain visible in history
        self.assertEqual(len(res.context["history"]), 8)
        for text in ("Lecture 1", "Lecture 2", "Missed Morning", "Attended Afternoon", "Missed Lab", "Missed Theory"):
            self.assertContains(res, text)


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
            course=self.course,
            semester=5,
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
                data={"course_id": self.course.id, "semester": 5, "duration_minutes": 5},
                follow=True,
                HTTP_HOST="localhost",
            )

        self.assertEqual(create_res.status_code, 200)
        session = QRSession.objects.get(
            course=self.course, semester=5, subject__isnull=True
        )
        self.assertIsNone(session.subject)
        self.assertTrue(session.is_valid())
        self.assertEqual(session.token_hash, expected_hash)
        self.assertNotEqual(session.token_hash, raw_token)
        self.assertContains(create_res, "data:image/png;base64,")
        self.assertContains(create_res, "BCA – Semester 5")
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
                data={"course_id": self.course.id, "semester": 5, "duration_minutes": 5},
                follow=True,
                HTTP_HOST="localhost",
            )

        self.assertEqual(res.status_code, 200)
        self.assertEqual(QRSession.objects.count(), 1)
        session = QRSession.objects.get(
            course=self.course, semester=5, subject__isnull=True
        )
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
            course=self.course,
            semester=5,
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

    def test_close_session_marks_only_eligible_unmarked_students_absent(self):
        other_course = Course.objects.create(
            code="MCA",
            name="Master of Computer Applications",
            duration_years=2,
        )

        # Eligible student 1 (BCA Sem 5) -> will scan PRESENT
        self.student.course = self.course
        self.student.semester = 5
        self.student.save(update_fields=["course", "semester"])

        # Eligible student 2 (BCA Sem 5) -> will NOT scan -> becomes ABSENT
        absent_user = User.objects.create_user(
            username="NU2024BCA022",
            email="absent22@example.com",
            password="StudentPassword#2026",
        )
        absent_student = Student.objects.create(
            user=absent_user,
            enrolment_number="NU2024BCA022",
            full_name="Absent Student",
            course=self.course,
            semester=5,
        )

        # Different semester student (BCA Sem 3) -> must NOT be marked absent
        other_sem_user = User.objects.create_user(
            username="NU2024BCA023",
            email="sem3@example.com",
            password="StudentPassword#2026",
        )
        other_sem_student = Student.objects.create(
            user=other_sem_user,
            enrolment_number="NU2024BCA023",
            full_name="Other Sem Student",
            course=self.course,
            semester=3,
        )

        # Different course student (MCA Sem 5) -> must NOT be marked absent
        other_course_user = User.objects.create_user(
            username="NU2024MCA024",
            email="mca5@example.com",
            password="StudentPassword#2026",
        )
        other_course_student = Student.objects.create(
            user=other_course_user,
            enrolment_number="NU2024MCA024",
            full_name="Other Course Student",
            course=other_course,
            semester=5,
        )

        # Unassigned student (no course/semester) -> must NOT be marked absent
        unassigned_user = User.objects.create_user(
            username="NU2024NEW025",
            email="unassigned25@example.com",
            password="StudentPassword#2026",
        )
        unassigned_student = Student.objects.create(
            user=unassigned_user,
            enrolment_number="NU2024NEW025",
            full_name="Unassigned Student",
        )

        raw_token = generate_session_token()
        raw_code = generate_session_code()
        session = QRSession.objects.create(
            subject=self.subject,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=hash_qr_token(raw_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        # Student 1 marks attendance via Session Code (PRESENT)
        self.client.force_login(self.student_user)
        mark_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": raw_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(mark_res.status_code, 201)

        # Unauthorized student cannot close session
        unauth_close = self.client.post(
            reverse("attendance:faculty_dashboard"),
            data={"action": "close", "session_id": session.id},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            unauth_close, reverse("attendance:faculty_login"), fetch_redirect_response=False
        )
        session.refresh_from_db()
        self.assertTrue(session.is_active)
        self.assertEqual(
            Attendance.objects.filter(session=session, status=Attendance.STATUS_ABSENT).count(),
            0,
        )

        # Faculty closes session -> absent_student marked ABSENT, student stays PRESENT
        self.client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty1", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
        close_res = self.client.post(
            reverse("attendance:faculty_dashboard"),
            data={
                "action": "close",
                "session_id": session.id,
                "course_id": other_course.id,
                "semester": 3,
            },
            follow=True,
            HTTP_HOST="localhost",
        )
        self.assertEqual(close_res.status_code, 200)
        session.refresh_from_db()
        self.assertFalse(session.is_active)

        present_rec = Attendance.objects.get(student=self.student, session=session)
        self.assertEqual(present_rec.status, Attendance.STATUS_PRESENT)

        absent_rec = Attendance.objects.get(student=absent_student, session=session)
        self.assertEqual(absent_rec.status, Attendance.STATUS_ABSENT)

        self.assertFalse(
            Attendance.objects.filter(student=other_sem_student, session=session).exists()
        )
        self.assertFalse(
            Attendance.objects.filter(student=other_course_student, session=session).exists()
        )
        self.assertFalse(
            Attendance.objects.filter(student=unassigned_student, session=session).exists()
        )

        # Closing a second time creates no duplicates
        second_close = self.client.post(
            reverse("attendance:faculty_dashboard"),
            data={"action": "close", "session_id": session.id},
            follow=True,
            HTTP_HOST="localhost",
        )
        self.assertEqual(second_close.status_code, 200)
        self.assertEqual(Attendance.objects.filter(session=session).count(), 2)

        # After closure, neither QR scan nor manual Session Code works
        self.client.force_login(other_sem_user)
        late_qr = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(late_qr.status_code, 400)

        late_code = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": raw_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(late_code.status_code, 400)

        # Verify calendar dots: PRESENT -> dot-present, ABSENT -> dot-absent, no record -> neither
        self.client.force_login(self.student_user)
        present_page = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertContains(present_page, 'dot-present" title="Present"')
        self.assertNotContains(present_page, 'dot-absent" title="Absent"')

        self.client.force_login(absent_user)
        absent_page = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertContains(absent_page, 'dot-absent" title="Absent"')
        self.assertNotContains(absent_page, 'dot-present" title="Present"')

        self.client.force_login(unassigned_user)
        no_record_page = self.client.get(
            reverse("attendance:attendance_home"), HTTP_HOST="localhost"
        )
        self.assertNotContains(no_record_page, 'dot-present" title="Present"')
        self.assertNotContains(no_record_page, 'dot-absent" title="Absent"')

    def test_qr_and_manual_code_enforce_course_semester_and_status_ownership(self):
        other_course = Course.objects.create(
            code="MCA",
            name="Master of Computer Applications",
            duration_years=2,
        )
        raw_token = generate_session_token()
        raw_code = generate_session_code()
        active_session = QRSession.objects.create(
            subject=self.subject,  # BCA, Semester 5
            created_by=self.faculty_user,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=hash_qr_token(raw_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        # Build ineligible students covering all required cases
        cases = [
            ("NU2024MCA031", other_course, 5, "different_course"),
            ("NU2024BCA032", self.course, 3, "wrong_semester"),
            ("NU2024NEW033", None, None, "no_course"),
            ("NU2024NEW034", self.course, None, "no_semester"),
            ("270430999", self.course, None, "starting_soon"),
        ]
        ineligible_students = []
        for enrol, crs, sem, label in cases:
            u = User.objects.create_user(
                username=enrol,
                email=f"{label}@example.com",
                password="StudentPassword#2026",
            )
            st = Student.objects.create(
                user=u,
                enrolment_number=enrol,
                full_name=f"Student {label}",
                course=crs,
                semester=sem,
            )
            ineligible_students.append((u, st, label))

        for u, st, label in ineligible_students:
            self.client.force_login(u)

            # attendance_home must not expose another course/semester session
            home_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
            self.assertEqual(home_res.status_code, 200, label)
            self.assertIsNone(home_res.context["active_session"], label)
            self.assertNotContains(home_res, self.subject.code)

            # QR token submission rejected (403)
            qr_res = self.client.post(
                reverse("attendance:scan_qr"),
                data={"token": raw_token},
                HTTP_HOST="localhost",
            )
            self.assertEqual(qr_res.status_code, 403, f"QR allowed for {label}")

            # Manual session code submission rejected (403)
            code_res = self.client.post(
                reverse("attendance:scan_qr"),
                data={"session_code": raw_code},
                HTTP_HOST="localhost",
            )
            self.assertEqual(code_res.status_code, 403, f"Code allowed for {label}")
            self.assertEqual(
                Attendance.objects.filter(student=st, session=active_session).count(),
                0,
            )

        # Matching student sees active session on attendance_home and marks successfully
        self.client.force_login(self.student_user)
        home_ok = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(home_ok.context["active_session"], active_session)
        self.assertContains(home_ok, self.subject.code)

        ok_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": raw_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(ok_res.status_code, 201)
        self.assertEqual(
            Attendance.objects.filter(student=self.student, session=active_session).count(),
            1,
        )

    def test_semester_wise_daily_attendance_deduplicates_multiple_sessions_and_renders_null_subject(self):
        today = timezone.localdate()
        Subject.objects.create(
            course=self.course,
            code="BCA601",
            name="Cloud Computing",
            semester=6,
        )
        sem6_user = User.objects.create_user(
            username="240430777",
            email="sem6_777@example.com",
            password="StudentPassword#2026",
        )
        sem6_student = Student.objects.create(
            user=sem6_user,
            enrolment_number="240430777",
            full_name="Sem Six Student",
            course=self.course,
            semester=6,
        )
        second_faculty = User.objects.create_user(
            username="faculty2",
            email="faculty2@nobleuniversity.edu.in",
            password="FacultyPassword#2026",
            is_staff=True,
        )

        # Faculty 1 generates semester-wise QR session (subject=None) via dashboard
        self.client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty1", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
        raw_token_1 = "Sem6TokenFirst_1234567890abcdef"
        raw_code_1 = "S6AAA1"
        with (
            patch("attendance.views.generate_session_token", return_value=raw_token_1),
            patch("attendance.views.generate_session_code", return_value=raw_code_1),
        ):
            fac_res = self.client.post(
                reverse("attendance:faculty_dashboard"),
                data={"course_id": self.course.id, "semester": 6, "duration_minutes": 10},
                follow=True,
                HTTP_HOST="localhost",
            )
        self.assertEqual(fac_res.status_code, 200)
        self.assertContains(fac_res, "BCA – Semester 6")
        session_1 = QRSession.objects.get(
            course=self.course, semester=6, created_by=self.faculty_user
        )
        self.assertIsNone(session_1.subject)
        self.assertEqual(session_1.attendance_date, today)

        # Faculty 2 creates another active session for same semester & date
        raw_token_2 = "Sem6TokenSecond_1234567890abcde"
        raw_code_2 = "S6BBB2"
        session_2 = QRSession.objects.create(
            course=self.course,
            semester=6,
            subject=None,
            attendance_date=today,
            created_by=second_faculty,
            token_hash=hash_qr_token(raw_token_2),
            session_code_hash=hash_qr_token(raw_code_2),
            expires_at=timezone.now() + timedelta(minutes=10),
            is_active=True,
        )

        # Wrong-semester student (Sem 5) is rejected from Sem 6 session
        self.client.force_login(self.student_user)
        wrong_sem_res = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": raw_token_1},
            HTTP_HOST="localhost",
        )
        self.assertEqual(wrong_sem_res.status_code, 403)

        # Sem 6 student scans Session 1 -> marks 1 daily Present record
        self.client.force_login(sem6_user)
        scan_1 = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": raw_token_1},
            HTTP_HOST="localhost",
        )
        self.assertEqual(scan_1.status_code, 201)
        self.assertEqual(
            Attendance.objects.filter(student=sem6_student, date=today).count(), 1
        )
        daily_rec = Attendance.objects.get(student=sem6_student, date=today)
        self.assertIsNone(daily_rec.subject)
        self.assertFalse(daily_rec.is_legacy_lecture)
        self.assertEqual(daily_rec.status, Attendance.STATUS_PRESENT)

        # Scanning Session 2 (different session, same semester & date) does NOT duplicate
        scan_2 = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": raw_code_2},
            HTTP_HOST="localhost",
        )
        self.assertEqual(scan_2.status_code, 200)
        self.assertEqual(scan_2.json()["status"], "info")
        self.assertEqual(
            Attendance.objects.filter(student=sem6_student, date=today).count(), 1
        )

        # Student dashboard renders active semester-wise session cleanly with already_marked_active
        home_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(home_res.status_code, 200)
        self.assertTrue(home_res.context["already_marked_active"])
        self.assertContains(home_res, "BCA – Semester 6")
        self.assertEqual(home_res.context["total_present"], 1)

        # Closing Session 2 does NOT mark sem6_student ABSENT (already PRESENT on today)
        fac2_client = Client()
        fac2_client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty2", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
        close_res = fac2_client.post(
            reverse("attendance:faculty_dashboard"),
            data={"action": "close", "session_id": session_2.id},
            follow=True,
            HTTP_HOST="localhost",
        )
        self.assertEqual(close_res.status_code, 200)
        self.assertEqual(
            Attendance.objects.filter(student=sem6_student, date=today).count(), 1
        )
        self.assertEqual(
            Attendance.objects.get(student=sem6_student, date=today).status,
            Attendance.STATUS_PRESENT,
        )

        # University Admin QR session views render subject=None & legacy sessions safely
        User.objects.create_superuser(
            username="admin_qr_test",
            email="admin_qr@nobleuniversity.edu.in",
            password="AdminPassword#2026",
        )
        admin_client = Client()
        admin_client.post(
            reverse("attendance:faculty_login"),
            data={"username": "admin_qr_test", "password": "AdminPassword#2026"},
            HTTP_HOST="localhost",
        )
        list_res = admin_client.get(
            reverse("university_admin:qr_session_list"),
            data={"semester": "6"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, "BCA – Semester 6")

        detail_res = admin_client.get(
            reverse("university_admin:qr_session_detail", args=[session_1.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "Daily Attendance")
        self.assertContains(detail_res, "Semester 6")

    def test_legacy_attendance_on_same_date_blocks_duplicate_daily_record_and_preserves_history(self):
        today = timezone.localdate()
        sub2 = Subject.objects.create(
            course=self.course,
            code="BCA502",
            name="Java",
            semester=5,
        )
        # Other eligible student with NO attendance on today
        other_user = User.objects.create_user(
            username="240430778",
            email="sem5_778@example.com",
            password="StudentPassword#2026",
        )
        other_student = Student.objects.create(
            user=other_user,
            enrolment_number="240430778",
            full_name="Unmarked Sem 5",
            course=self.course,
            semester=5,
        )

        # Preserve two legacy multi-lecture records for self.student on today
        Attendance.objects.create(
            student=self.student,
            subject=self.subject,
            date=today,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="BCA501 - Legacy Lecture",
        )
        Attendance.objects.create(
            student=self.student,
            subject=sub2,
            date=today,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="BCA502 - Legacy Lecture",
        )

        raw_token = generate_session_token()
        raw_code = generate_session_code()
        sem5_daily = QRSession.objects.create(
            course=self.course,
            semester=5,
            subject=None,
            attendance_date=today,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=hash_qr_token(raw_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        self.client.force_login(self.student_user)
        home_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(home_res.status_code, 200)
        self.assertTrue(home_res.context["already_marked_active"])
        self.assertEqual(home_res.context["total_present"], 1)
        self.assertEqual(len(home_res.context["history"]), 2)

        # Scanning QR or entering Session Code does not insert a 3rd record on today
        dup_qr = self.client.post(
            reverse("attendance:scan_qr"),
            data={"token": raw_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_qr.status_code, 200)
        self.assertEqual(dup_qr.json()["status"], "info")

        dup_code = self.client.post(
            reverse("attendance:scan_qr"),
            data={"session_code": raw_code},
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_code.status_code, 200)
        self.assertEqual(
            Attendance.objects.filter(student=self.student, date=today).count(), 2
        )
        self.assertEqual(
            Attendance.objects.filter(
                student=self.student, is_legacy_lecture=False
            ).count(),
            0,
        )

        # Closing session marks unmarked Sem 5 student absent without adding a record to self.student
        self.client.post(
            reverse("attendance:faculty_login"),
            data={"username": "faculty1", "password": "FacultyPassword#2026"},
            HTTP_HOST="localhost",
        )
        close_res = self.client.post(
            reverse("attendance:faculty_dashboard"),
            data={"action": "close", "session_id": sem5_daily.id},
            follow=True,
            HTTP_HOST="localhost",
        )
        self.assertEqual(close_res.status_code, 200)
        self.assertEqual(
            Attendance.objects.filter(student=self.student, date=today).count(), 2
        )
        absent_rec = Attendance.objects.get(student=other_student, session=sem5_daily)
        self.assertEqual(absent_rec.status, Attendance.STATUS_ABSENT)
        self.assertFalse(absent_rec.is_legacy_lecture)


class ConcurrentAttendanceTests(TransactionTestCase):
    def test_concurrent_same_student_submissions_create_single_attendance(self):
        cache.clear()
        course = Course.objects.create(code="BCA", name="BCA", duration_years=3)
        subject = Subject.objects.create(
            course=course, code="BCA501", name="Python", semester=5
        )
        faculty = User.objects.create_user(
            username="fac_conc", password="FacultyPassword#2026", is_staff=True
        )
        student_user = User.objects.create_user(
            username="240430888", password="StudentPassword#2026"
        )
        student = Student.objects.create(
            user=student_user,
            enrolment_number="240430888",
            full_name="Concurrent Student",
            course=course,
            semester=5,
        )
        raw_token = generate_session_token()
        raw_code = generate_session_code()
        session = QRSession.objects.create(
            subject=subject,
            created_by=faculty,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=hash_qr_token(raw_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        # Acquire authenticated student session cookie once
        c = Client(enforce_csrf_checks=True)
        login_get = c.get(reverse("accounts:login"), HTTP_HOST="localhost")
        csrf = login_get.cookies["csrftoken"].value
        c.post(
            reverse("accounts:login"),
            data={
                "enrolment_number": "240430888",
                "password": "StudentPassword#2026",
                "csrfmiddlewaretoken": csrf,
            },
            HTTP_HOST="localhost",
        )
        session_cookie = c.cookies["sessionid"].value
        csrf_cookie = c.cookies["csrftoken"].value

        def submit_scan(payload):
            connections.close_all()
            try:
                worker = Client(enforce_csrf_checks=True)
                worker.cookies["sessionid"] = session_cookie
                worker.cookies["csrftoken"] = csrf_cookie
                data = dict(payload)
                data["csrfmiddlewaretoken"] = csrf_cookie
                return worker.post(
                    reverse("attendance:scan_qr"),
                    data=data,
                    HTTP_HOST="localhost",
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(
                pool.map(
                    submit_scan,
                    [
                        {"token": raw_token},
                        {"session_code": raw_code},
                        {"token": raw_token},
                        {"session_code": raw_code},
                    ],
                )
            )

        self.assertTrue(all(code in (200, 201) for code in statuses))
        self.assertEqual(
            Attendance.objects.filter(student=student, session=session).count(), 1
        )

    def test_concurrent_submissions_blocked_safely_when_legacy_attendance_exists_on_same_date(self):
        cache.clear()
        today = timezone.localdate()
        course = Course.objects.create(code="BCA", name="BCA", duration_years=3)
        Subject.objects.create(
            course=course, code="BCA601", name="Cloud Computing", semester=6
        )
        faculty = User.objects.create_user(
            username="fac_conc_leg", password="FacultyPassword#2026", is_staff=True
        )
        student_user = User.objects.create_user(
            username="240430889", password="StudentPassword#2026"
        )
        student = Student.objects.create(
            user=student_user,
            enrolment_number="240430889",
            full_name="Concurrent Legacy Student",
            course=course,
            semester=6,
        )
        legacy_att = Attendance.objects.create(
            student=student,
            date=today,
            status=Attendance.STATUS_PRESENT,
            is_legacy_lecture=True,
            remarks="Historical lecture record",
        )
        raw_token = generate_session_token()
        raw_code = generate_session_code()
        session = QRSession.objects.create(
            course=course,
            semester=6,
            subject=None,
            attendance_date=today,
            created_by=faculty,
            token_hash=hash_qr_token(raw_token),
            session_code_hash=hash_qr_token(raw_code),
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )

        c = Client(enforce_csrf_checks=True)
        login_get = c.get(reverse("accounts:login"), HTTP_HOST="localhost")
        csrf = login_get.cookies["csrftoken"].value
        c.post(
            reverse("accounts:login"),
            data={
                "enrolment_number": "240430889",
                "password": "StudentPassword#2026",
                "csrfmiddlewaretoken": csrf,
            },
            HTTP_HOST="localhost",
        )
        session_cookie = c.cookies["sessionid"].value
        csrf_cookie = c.cookies["csrftoken"].value

        def submit_scan(payload):
            connections.close_all()
            try:
                worker = Client(enforce_csrf_checks=True)
                worker.cookies["sessionid"] = session_cookie
                worker.cookies["csrftoken"] = csrf_cookie
                data = dict(payload)
                data["csrfmiddlewaretoken"] = csrf_cookie
                return worker.post(
                    reverse("attendance:scan_qr"),
                    data=data,
                    HTTP_HOST="localhost",
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(
                pool.map(
                    submit_scan,
                    [
                        {"token": raw_token},
                        {"session_code": raw_code},
                        {"token": raw_token},
                        {"session_code": raw_code},
                    ],
                )
            )

        self.assertEqual(statuses, [200, 200, 200, 200])
        self.assertEqual(Attendance.objects.filter(student=student).count(), 1)
        self.assertEqual(
            Attendance.objects.filter(student=student, is_legacy_lecture=False).count(),
            0,
        )
        legacy_att.refresh_from_db()
        self.assertTrue(legacy_att.is_legacy_lecture)
        self.assertIsNone(legacy_att.session_id)


class Migration0005RollbackSafetyTests(TransactionTestCase):
    def _migrate_to(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        executor.loader.build_graph()
        return executor

    def test_forward_and_clean_reverse_preserve_historical_attendance_and_sessions(self):
        base_targets = [
            ("accounts", "0002_student_course_student_semester"),
            ("academics", "0002_timetable"),
            ("attendance", "0004_qrsession_session_code_hash"),
        ]
        fwd_targets = [
            ("accounts", "0002_student_course_student_semester"),
            ("academics", "0002_timetable"),
            ("attendance", "0005_semester_daily_attendance"),
        ]
        try:
            executor = self._migrate_to([("attendance", "0004_qrsession_session_code_hash")])
            old_apps = executor.loader.project_state(base_targets).apps

            CourseModel = old_apps.get_model("academics", "Course")
            SubjectModel = old_apps.get_model("academics", "Subject")
            UserModel = old_apps.get_model("auth", "User")
            StudentModel = old_apps.get_model("accounts", "Student")
            QRSessionModel = old_apps.get_model("attendance", "QRSession")
            AttendanceModel = old_apps.get_model("attendance", "Attendance")

            course = CourseModel.objects.create(code="BCA", name="BCA", duration_years=3)
            sub_a = SubjectModel.objects.create(
                course=course, code="BCA502", name="Java", semester=5
            )
            sub_b = SubjectModel.objects.create(
                course=course, code="BCA503", name="Web Tech", semester=5
            )
            faculty = UserModel.objects.create(username="fac_mig_1", is_staff=True)
            student_user = UserModel.objects.create(username="240431016")
            student = StudentModel.objects.create(
                user=student_user,
                enrolment_number="240431016",
                full_name="Migration Test Student",
                course=course,
                semester=5,
            )

            expires = timezone.now() + timedelta(minutes=10)
            s1 = QRSessionModel.objects.create(
                subject=sub_a,
                created_by=faculty,
                token_hash="t" * 64,
                session_code_hash="c" * 64,
                expires_at=expires,
                is_active=False,
            )
            s2 = QRSessionModel.objects.create(
                subject=sub_b,
                created_by=faculty,
                token_hash="u" * 64,
                session_code_hash="d" * 64,
                expires_at=expires,
                is_active=False,
            )
            same_day = date(2026, 12, 26)
            a1 = AttendanceModel.objects.create(
                student=student,
                subject=sub_a,
                session=s1,
                date=same_day,
                status="PRESENT",
                remarks="BCA502 legacy",
            )
            a2 = AttendanceModel.objects.create(
                student=student,
                subject=sub_b,
                session=s2,
                date=same_day,
                status="PRESENT",
                remarks="BCA503 legacy",
            )
            expected_snapshot = [
                (a1.id, same_day, "PRESENT", sub_a.id, s1.id, "BCA502 legacy"),
                (a2.id, same_day, "PRESENT", sub_b.id, s2.id, "BCA503 legacy"),
            ]

            # Forward migrate 0004 -> 0005
            executor = self._migrate_to([("attendance", "0005_semester_daily_attendance")])
            new_apps = executor.loader.project_state(fwd_targets).apps
            NewQR = new_apps.get_model("attendance", "QRSession")
            NewAtt = new_apps.get_model("attendance", "Attendance")

            self.assertEqual(NewQR.objects.count(), 2)
            for qr_row, orig_sub_id in [(NewQR.objects.get(id=s1.id), sub_a.id), (NewQR.objects.get(id=s2.id), sub_b.id)]:
                self.assertEqual(qr_row.subject_id, orig_sub_id)
                self.assertEqual(qr_row.course_id, course.id)
                self.assertEqual(qr_row.semester, 5)
                self.assertEqual(qr_row.attendance_date, timezone.localdate(qr_row.created_at))

            migrated_rows = list(
                NewAtt.objects.order_by("id").values_list(
                    "id", "date", "status", "subject_id", "session_id", "remarks", "is_legacy_lecture"
                )
            )
            self.assertEqual(
                migrated_rows,
                [(*row, True) for row in expected_snapshot],
            )

            # Reverse migrate 0005 -> 0004 (safe because no subject=NULL sessions exist)
            executor = self._migrate_to([("attendance", "0004_qrsession_session_code_hash")])
            rev_apps = executor.loader.project_state(base_targets).apps
            RevQR = rev_apps.get_model("attendance", "QRSession")
            RevAtt = rev_apps.get_model("attendance", "Attendance")

            self.assertEqual(RevQR.objects.count(), 2)
            self.assertEqual(RevQR.objects.get(id=s1.id).subject_id, sub_a.id)
            self.assertEqual(RevQR.objects.get(id=s2.id).subject_id, sub_b.id)
            reverted_rows = list(
                RevAtt.objects.order_by("id").values_list(
                    "id", "date", "status", "subject_id", "session_id", "remarks"
                )
            )
            self.assertEqual(reverted_rows, expected_snapshot)
        finally:
            self._migrate_to([("attendance", "0005_semester_daily_attendance")])

    def test_reverse_halts_with_clear_error_when_null_subject_sessions_exist(self):
        course = Course.objects.create(code="BCA", name="BCA", duration_years=3)
        subject = Subject.objects.create(
            course=course, code="BCA501", name="Python", semester=5
        )
        faculty = User.objects.create_user(
            username="fac_mig_block", password="FacultyPassword#2026", is_staff=True
        )
        student_user = User.objects.create_user(
            username="240431999", password="StudentPassword#2026"
        )
        student = Student.objects.create(
            user=student_user,
            enrolment_number="240431999",
            full_name="Rollback Guard Student",
            course=course,
            semester=6,
        )

        legacy_session = QRSession.objects.create(
            subject=subject,
            course=course,
            semester=5,
            attendance_date=date(2026, 12, 26),
            created_by=faculty,
            token_hash="e" * 64,
            session_code_hash="f" * 64,
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=False,
        )
        daily_session = QRSession.objects.create(
            subject=None,
            course=course,
            semester=6,
            attendance_date=date(2026, 12, 27),
            created_by=faculty,
            token_hash="g" * 64,
            session_code_hash="h" * 64,
            expires_at=timezone.now() + timedelta(minutes=5),
            is_active=True,
        )
        Attendance.objects.create(
            student=student,
            subject=subject,
            session=legacy_session,
            date=date(2026, 12, 26),
            status=Attendance.STATUS_PRESENT,
            remarks="Legacy lecture",
            is_legacy_lecture=True,
        )
        Attendance.objects.create(
            student=student,
            subject=None,
            session=daily_session,
            date=date(2026, 12, 27),
            status=Attendance.STATUS_PRESENT,
            remarks="Semester 6 daily",
            is_legacy_lecture=False,
        )

        with self.assertRaises(IrreversibleError) as ctx:
            self._migrate_to([("attendance", "0004_qrsession_session_code_hash")])

        msg = str(ctx.exception)
        self.assertIn("1 semester-wise QRSession record(s) have subject=NULL", msg)
        self.assertIn(str(daily_session.id), msg)
        self.assertIn("attendance.0004", msg)
        self.assertIn("No QRSession or Attendance records were modified or deleted", msg)

        # Verify zero records deleted or arbitrarily mutated, and 0005 remains applied.
        self.assertEqual(QRSession.objects.count(), 2)
        self.assertEqual(QRSession.objects.filter(subject__isnull=True).count(), 1)
        self.assertIsNone(QRSession.objects.get(id=daily_session.id).subject_id)
        self.assertEqual(Attendance.objects.count(), 2)

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        self.assertIn(
            ("attendance", "0005_semester_daily_attendance"),
            executor.loader.applied_migrations,
        )
