from datetime import date, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from academics.models import Course, Subject, Timetable
from accounts.models import Student
from attendance.models import Attendance, QRSession
from attendance.qr_utils import generate_session_token, hash_qr_token
from fees.models import Fee, FeeReceipt, create_fee_account_for_student, record_fee_payment

from .views import _can_deactivate_user


class UniversityAdminTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_user(
            username="admin_super",
            email="super@nobleuniversity.edu.in",
            password="SuperPassword#2026",
            is_staff=True,
            is_superuser=True,
        )
        self.faculty_user = User.objects.create_user(
            username="faculty_only",
            email="faculty@nobleuniversity.edu.in",
            password="FacultyPassword#2026",
            is_staff=True,
            is_superuser=False,
        )
        self.course = Course.objects.create(
            code="BCA",
            name="Bachelor of Computer Applications",
            duration_years=3,
        )
        self.subject_sem6 = Subject.objects.create(
            course=self.course,
            code="BCA601",
            name="AI & Machine Learning",
            semester=6,
        )
        self.slot = Timetable.objects.create(
            subject=self.subject_sem6,
            day_of_week="MON",
            start_time=time(9, 0),
            end_time=time(10, 0),
            classroom="Lab 101",
        )
        self.student_user = User.objects.create_user(
            username="240430001",
            email="s24@example.com",
            password="StudentPassword#2026",
        )
        self.student = Student.objects.create(
            user=self.student_user,
            enrolment_number="240430001",
            full_name="Aarav Patel",
            course=self.course,
            semester=6,
        )
        self.student_27_user = User.objects.create_user(
            username="270430001",
            email="s27@example.com",
            password="StudentPassword#2026",
        )
        self.student_27 = Student.objects.create(
            user=self.student_27_user,
            enrolment_number="270430001",
            full_name="Omkar Deshmukh",
            course=self.course,
            semester=None,
        )
        self.qr_session = QRSession.objects.create(
            subject=self.subject_sem6,
            created_by=self.faculty_user,
            token_hash=hash_qr_token(generate_session_token()),
            expires_at=timezone.now() + timedelta(minutes=10),
            is_active=True,
        )
        self.attendance = Attendance.objects.create(
            student=self.student,
            subject=self.subject_sem6,
            session=self.qr_session,
            date=timezone.localdate(),
            status=Attendance.STATUS_PRESENT,
            remarks="BCA601",
        )
        self.fee = create_fee_account_for_student(self.student)
        self.receipt = record_fee_payment(
            fee=self.fee,
            staff_user=self.superuser,
            component=FeeReceipt.COMPONENT_ADMISSION,
            amount_received=Decimal("5000.00"),
            payment_method=FeeReceipt.METHOD_UPI,
            transaction_reference="UPI-ADM-9001",
        )

    def _login_via_django_admin(self, client, username, password):
        login_url = reverse("admin:login")
        get_res = client.get(login_url, HTTP_HOST="localhost")
        self.assertEqual(get_res.status_code, 200)
        csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
        return client.post(
            login_url,
            data={
                "username": username,
                "password": password,
                "csrfmiddlewaretoken": csrf_token,
            },
            HTTP_HOST="localhost",
        )

    def test_existing_admin_session_works_and_all_sections_render(self):
        client = Client(enforce_csrf_checks=True)
        login_res = self._login_via_django_admin(
            client, "admin_super", "SuperPassword#2026"
        )
        self.assertEqual(login_res.status_code, 302)
        self.assertIn(settings.STAFF_SESSION_COOKIE_NAME, client.cookies)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, client.cookies)
        self.assertIn(settings.CSRF_COOKIE_NAME, client.cookies)

        section_urls = [
            reverse("university_admin:dashboard"),
            reverse("university_admin:student_list"),
            reverse("university_admin:student_detail", args=[self.student.pk]),
            reverse("university_admin:student_add"),
            reverse("university_admin:student_edit", args=[self.student.pk]),
            reverse("university_admin:faculty_list"),
            reverse("university_admin:faculty_add"),
            reverse("university_admin:faculty_edit", args=[self.faculty_user.pk]),
            reverse("university_admin:course_list"),
            reverse("university_admin:course_add"),
            reverse("university_admin:course_edit", args=[self.course.pk]),
            reverse("university_admin:batch_list"),
            reverse("university_admin:subject_list"),
            reverse("university_admin:subject_add"),
            reverse("university_admin:subject_edit", args=[self.subject_sem6.pk]),
            reverse("university_admin:timetable_list"),
            reverse("university_admin:timetable_add"),
            reverse("university_admin:timetable_edit", args=[self.slot.pk]),
            reverse("university_admin:attendance_list"),
            reverse("university_admin:qr_session_list"),
            reverse("university_admin:qr_session_detail", args=[self.qr_session.pk]),
            reverse("university_admin:fee_list"),
            reverse("university_admin:fee_detail", args=[self.fee.pk]),
            reverse("university_admin:receipt_list"),
            reverse("university_admin:receipt_detail", args=[self.receipt.pk]),
            reverse("university_admin:receipt_download", args=[self.receipt.pk]),
            reverse("university_admin:account_list"),
        ]

        for url in section_urls:
            res = client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200, f"Failed on {url}")

        dash_res = client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost")
        self.assertContains(dash_res, "mobileAdminSidebar")
        self.assertContains(dash_res, "admin-sidebar-toggle")
        self.assertContains(dash_res, "adminConfirmModal")
        self.assertContains(dash_res, "₹5,000")
        self.assertContains(dash_res, "Starting Soon – Your Batch")

        # Django default /admin/ still works alongside /university-admin/
        tech_admin = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(tech_admin.status_code, 200)

    def test_anonymous_student_and_non_superuser_faculty_denied(self):
        protected_urls = [
            reverse("university_admin:dashboard"),
            reverse("university_admin:student_list"),
            reverse("university_admin:faculty_list"),
            reverse("university_admin:course_list"),
            reverse("university_admin:batch_list"),
            reverse("university_admin:subject_list"),
            reverse("university_admin:timetable_list"),
            reverse("university_admin:attendance_list"),
            reverse("university_admin:qr_session_list"),
            reverse("university_admin:fee_list"),
            reverse("university_admin:receipt_list"),
            reverse("university_admin:account_list"),
        ]

        # Anonymous user redirects to /admin/login/
        anon_client = Client()
        for url in protected_urls:
            res = anon_client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse("admin:login"), res["Location"])

        # Logged-in student session (sessionid) remains isolated from /university-admin/
        student_client = Client(enforce_csrf_checks=True)
        login_page = student_client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        csrf_val = login_page.cookies[settings.CSRF_COOKIE_NAME].value
        student_client.post(
            reverse("accounts:login"),
            data={
                "enrolment_number": "240430001",
                "password": "StudentPassword#2026",
                "csrfmiddlewaretoken": csrf_val,
            },
            HTTP_HOST="localhost",
        )
        for url in protected_urls:
            res = student_client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse("admin:login"), res["Location"])

        # Logged-in non-superuser faculty (staff_sessionid) must receive 403 Forbidden
        faculty_client = Client(enforce_csrf_checks=True)
        self._login_via_django_admin(
            faculty_client, "faculty_only", "FacultyPassword#2026"
        )
        for url in protected_urls:
            res = faculty_client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 403, f"Faculty was not denied on {url}")

    def test_csrf_enforced_and_superuser_lockout_protected(self):
        client = Client(enforce_csrf_checks=True)
        self._login_via_django_admin(client, "admin_super", "SuperPassword#2026")

        # POST without CSRF token must fail with 403
        no_csrf = client.post(
            reverse("university_admin:account_toggle", args=[self.faculty_user.pk]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(no_csrf.status_code, 403)

        # Self-deactivation must be blocked
        csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value
        self_res = client.post(
            reverse("university_admin:account_toggle", args=[self.superuser.pk]),
            data={"csrfmiddlewaretoken": csrf_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(self_res.status_code, 302)
        self.superuser.refresh_from_db()
        self.assertTrue(self.superuser.is_active)

        # Last active superuser protection helper check
        other_super = User.objects.create_user(
            username="admin_super_2",
            email="super2@nobleuniversity.edu.in",
            password="SuperPassword#2026",
            is_staff=True,
            is_superuser=True,
            is_active=False,
        )
        allowed, _ = _can_deactivate_user(other_super, self.superuser)
        self.assertFalse(allowed)

    def test_management_crud_filters_and_readonly_preservation(self):
        client = Client(enforce_csrf_checks=True)
        self._login_via_django_admin(client, "admin_super", "SuperPassword#2026")
        csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value

        # Add Student
        add_res = client.post(
            reverse("university_admin:student_add"),
            data={
                "enrolment_number": "250430011",
                "full_name": "Meera Nair",
                "email": "meera25@example.com",
                "course": self.course.pk,
                "semester": 4,
                "password": "StrongStudent#2026",
                "is_active": "on",
                "csrfmiddlewaretoken": csrf_token,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(add_res.status_code, 302)
        new_student = Student.objects.get(enrolment_number="250430011")
        self.assertTrue(new_student.user.check_password("StrongStudent#2026"))

        # Filter students by batch & search
        filter_res = client.get(
            f"{reverse('university_admin:student_list')}?q=Meera&batch=25",
            HTTP_HOST="localhost",
        )
        self.assertContains(filter_res, "250430011")
        self.assertNotContains(filter_res, "240430001")

        # Toggle faculty status
        client.post(
            reverse("university_admin:faculty_toggle", args=[self.faculty_user.pk]),
            data={"csrfmiddlewaretoken": csrf_token},
            HTTP_HOST="localhost",
        )
        self.faculty_user.refresh_from_db()
        self.assertFalse(self.faculty_user.is_active)

        # Timetable validation rejects end_time <= start_time
        bad_tt = client.post(
            reverse("university_admin:timetable_add"),
            data={
                "subject": self.subject_sem6.pk,
                "day_of_week": "TUE",
                "start_time": "11:00",
                "end_time": "10:00",
                "classroom": "Lab 101",
                "csrfmiddlewaretoken": csrf_token,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad_tt.status_code, 200)
        self.assertContains(bad_tt, "End time must be later than start time.")

        # Attendance & Fee records remain untouched
        self.assertEqual(Attendance.objects.count(), 1)
        self.assertEqual(FeeReceipt.objects.count(), 1)
        att_res = client.get(
            f"{reverse('university_admin:attendance_list')}?batch=24&semester=6&date={date.today().isoformat()}",
            HTTP_HOST="localhost",
        )
        self.assertContains(att_res, "240430001")
