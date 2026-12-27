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

    def _login_via_unified_portal(self, client, username, password):
        login_url = reverse("attendance:faculty_login")
        get_res = client.get(login_url, HTTP_HOST="localhost")
        self.assertEqual(get_res.status_code, 200)
        csrf_token = client.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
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
        login_res = self._login_via_unified_portal(
            client, "admin_super", "SuperPassword#2026"
        )
        self.assertRedirects(
            login_res,
            reverse("university_admin:dashboard"),
            fetch_redirect_response=False,
        )
        self.assertIn(settings.STAFF_SESSION_COOKIE_NAME, client.cookies)
        self.assertNotIn(settings.SESSION_COOKIE_NAME, client.cookies)
        self.assertIn(settings.STAFF_CSRF_COOKIE_NAME, client.cookies)

        section_urls = [
            reverse("university_admin:dashboard"),
            reverse("university_admin:student_list"),
            reverse("university_admin:student_detail", args=[self.student.pk]),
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

        # Django default /admin/ still works alongside /university-admin/,
        # but student creation is disabled in both admin interfaces.
        tech_admin = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(tech_admin.status_code, 200)
        student_list_res = client.get(
            reverse("university_admin:student_list"), HTTP_HOST="localhost"
        )
        self.assertNotContains(student_list_res, "+ Add Student")
        self.assertEqual(
            client.get("/university-admin/students/add/", HTTP_HOST="localhost").status_code,
            404,
        )
        self.assertEqual(
            client.get("/admin/accounts/student/add/", HTTP_HOST="localhost").status_code,
            403,
        )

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

        # Anonymous user redirects to unified Faculty & Admin Login
        anon_client = Client()
        for url in protected_urls:
            res = anon_client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse("attendance:faculty_login"), res["Location"])

        # Logged-in student session (sessionid) receives 403 Forbidden on /university-admin/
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
            self.assertEqual(res.status_code, 403)

        # Logged-in non-superuser faculty (staff_sessionid) must receive 403 Forbidden
        faculty_client = Client(enforce_csrf_checks=True)
        fac_login_res = self._login_via_unified_portal(
            faculty_client, "faculty_only", "FacultyPassword#2026"
        )
        self.assertRedirects(
            fac_login_res,
            reverse("attendance:faculty_dashboard"),
            fetch_redirect_response=False,
        )
        for url in protected_urls:
            res = faculty_client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 403, f"Faculty was not denied on {url}")

    def test_csrf_enforced_and_superuser_lockout_protected(self):
        client = Client(enforce_csrf_checks=True)
        self._login_via_unified_portal(client, "admin_super", "SuperPassword#2026")
        client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost")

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
        self._login_via_unified_portal(client, "admin_super", "SuperPassword#2026")
        client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost")
        csrf_token = client.cookies[settings.CSRF_COOKIE_NAME].value

        # Custom Admin and Django Admin cannot create students
        blocked_custom_add = client.post(
            "/university-admin/students/add/",
            data={
                "enrolment_number": "250430011",
                "full_name": "Blocked Custom Add",
                "email": "blocked_custom@example.com",
                "csrfmiddlewaretoken": csrf_token,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(blocked_custom_add.status_code, 404)

        blocked_django_add = client.post(
            "/admin/accounts/student/add/",
            data={"csrfmiddlewaretoken": csrf_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(blocked_django_add.status_code, 403)

        # Create a batch-25 fixture student to verify Student List filtering
        meera_user = User.objects.create_user(
            username="250430011",
            email="meera25@example.com",
            password="StrongStudent#2026",
        )
        Student.objects.create(
            user=meera_user,
            enrolment_number="250430011",
            full_name="Meera Nair",
            course=self.course,
            semester=4,
        )

        # Filter students by batch & search
        filter_res = client.get(
            f"{reverse('university_admin:student_list')}?q=Meera&batch=25",
            HTTP_HOST="localhost",
        )
        self.assertContains(filter_res, "250430011")
        self.assertNotContains(filter_res, "240430001")

        # Faculty add with explicit student registration permission works
        fac_add_res = client.post(
            reverse("university_admin:faculty_add"),
            data={
                "username": "faculty_reg_ok",
                "first_name": "Neha",
                "last_name": "Patel",
                "email": "neha@nobleuniversity.edu.in",
                "password": "FacultyPassword#2026",
                "is_active": "on",
                "can_register_students": "on",
                "csrfmiddlewaretoken": csrf_token,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(fac_add_res.status_code, 302)
        new_fac = User.objects.get(username="faculty_reg_ok")
        self.assertTrue(new_fac.is_staff)
        self.assertFalse(new_fac.is_superuser)
        self.assertTrue(
            new_fac.user_permissions.filter(
                content_type__app_label="accounts", codename="add_student"
            ).exists()
        )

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


class DjangoAdminThemeTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser(
            username="dj_admin_super",
            email="dj_super@nobleuniversity.edu.in",
            password="SuperPassword#2026",
        )
        self.faculty_user = User.objects.create_user(
            username="dj_faculty",
            email="dj_fac@nobleuniversity.edu.in",
            password="FacultyPassword#2026",
            is_staff=True,
            is_superuser=False,
        )
        self.course = Course.objects.create(
            code="BCA", name="Bachelor of Computer Applications", duration_years=3
        )
        self.subject = Subject.objects.create(
            course=self.course, code="BCA601", name="Cloud Computing", semester=6
        )

    def test_redesigned_django_admin_renders_all_sections_crud_filters_and_logout(self):
        client = Client(enforce_csrf_checks=True)

        # Unauthenticated /admin/ and /admin/login/ redirect to unified Faculty & Admin Login
        anon_admin = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(anon_admin.status_code, 302)
        self.assertIn(reverse("attendance:faculty_login"), anon_admin["Location"])
        anon_admin_login = client.get(reverse("admin:login"), HTTP_HOST="localhost")
        self.assertEqual(anon_admin_login.status_code, 302)
        self.assertIn(reverse("attendance:faculty_login"), anon_admin_login["Location"])

        # Superuser logs in on unified Faculty & Admin Login and redirects to /university-admin/
        login_get = client.get(reverse("attendance:faculty_login"), HTTP_HOST="localhost")
        self.assertEqual(login_get.status_code, 200)
        self.assertContains(login_get, "Faculty Sign In")
        self.assertNotContains(login_get, "&amp; Admin")
        self.assertNotContains(login_get, "Administration Portal")
        csrf = login_get.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        login_post = client.post(
            reverse("attendance:faculty_login"),
            data={
                "username": "dj_admin_super",
                "password": "SuperPassword#2026",
                "csrfmiddlewaretoken": csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            login_post,
            reverse("university_admin:dashboard"),
            fetch_redirect_response=False,
        )

        # Homepage renders Noble University header, app cards, and recent actions without second login
        home_res = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, "Technical Administration Panel")
        self.assertContains(home_res, "Site Administration")
        self.assertContains(home_res, "Recent actions")
        for app_label in ("academics", "accounts", "attendance", "fees", "auth"):
            self.assertContains(home_res, f"/admin/{app_label}/")

        # Every registered app index and model changelist loads cleanly
        changelist_urls = [
            "/admin/academics/",
            "/admin/accounts/",
            "/admin/attendance/",
            "/admin/fees/",
            "/admin/auth/",
            "/admin/academics/course/",
            "/admin/academics/subject/",
            "/admin/academics/timetable/",
            "/admin/accounts/student/",
            "/admin/attendance/attendance/",
            "/admin/attendance/qrsession/",
            "/admin/fees/fee/",
            "/admin/fees/feereceipt/",
            "/admin/fees/feereversal/",
            "/admin/auth/user/",
            "/admin/auth/group/",
        ]
        for url in changelist_urls:
            res = client.get(url, HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200, f"Failed on {url}")
            self.assertContains(res, "admin_theme.css")

        # Search and filter on Subject changelist
        filtered = client.get(
            "/admin/academics/subject/?q=BCA601&semester=6", HTTP_HOST="localhost"
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, "Cloud Computing")

        # Add, Change, View/History, and Delete flow with CSRF
        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        add_get = client.get("/admin/academics/subject/add/", HTTP_HOST="localhost")
        self.assertEqual(add_get.status_code, 200)
        add_post = client.post(
            "/admin/academics/subject/add/",
            data={
                "course": self.course.pk,
                "code": "BCA602",
                "name": "Cyber Security",
                "semester": "6",
                "csrfmiddlewaretoken": csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(add_post.status_code, 302)
        created = Subject.objects.get(code="BCA602")

        change_get = client.get(
            f"/admin/academics/subject/{created.pk}/change/", HTTP_HOST="localhost"
        )
        self.assertEqual(change_get.status_code, 200)
        change_post = client.post(
            f"/admin/academics/subject/{created.pk}/change/",
            data={
                "course": self.course.pk,
                "code": "BCA602",
                "name": "Information Security",
                "semester": "6",
                "csrfmiddlewaretoken": csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(change_post.status_code, 302)
        created.refresh_from_db()
        self.assertEqual(created.name, "Information Security")

        history_res = client.get(
            f"/admin/academics/subject/{created.pk}/history/", HTTP_HOST="localhost"
        )
        self.assertEqual(history_res.status_code, 200)

        del_get = client.get(
            f"/admin/academics/subject/{created.pk}/delete/", HTTP_HOST="localhost"
        )
        self.assertEqual(del_get.status_code, 200)
        del_post = client.post(
            f"/admin/academics/subject/{created.pk}/delete/",
            data={"post": "yes", "csrfmiddlewaretoken": csrf},
            HTTP_HOST="localhost",
        )
        self.assertEqual(del_post.status_code, 302)
        self.assertFalse(Subject.objects.filter(pk=created.pk).exists())

        # Non-superuser faculty logs into unified login -> denied (403) on /admin/
        fac_client = Client(enforce_csrf_checks=True)
        fac_get = fac_client.get(reverse("attendance:faculty_login"), HTTP_HOST="localhost")
        fac_csrf = fac_get.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        fac_post = fac_client.post(
            reverse("attendance:faculty_login"),
            data={
                "username": "dj_faculty",
                "password": "FacultyPassword#2026",
                "csrfmiddlewaretoken": fac_csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            fac_post,
            reverse("attendance:faculty_dashboard"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            fac_client.get("/admin/academics/subject/", HTTP_HOST="localhost").status_code,
            403,
        )
        self.assertEqual(
            fac_client.get("/admin/", HTTP_HOST="localhost").status_code,
            403,
        )

        # Logout via CSRF POST from Django Admin redirects to unified login and revokes access
        self.assertEqual(
            client.get(reverse("admin:logout"), HTTP_HOST="localhost").status_code,
            405,
        )
        no_csrf_logout = client.post(reverse("admin:logout"), HTTP_HOST="localhost")
        self.assertEqual(no_csrf_logout.status_code, 403)

        logout_res = client.post(
            reverse("admin:logout"),
            data={"csrfmiddlewaretoken": csrf},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            logout_res,
            reverse("attendance:faculty_login"),
            fetch_redirect_response=False,
        )
        after_logout = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(after_logout.status_code, 302)
        self.assertIn(reverse("attendance:faculty_login"), after_logout["Location"])

    def test_admin_logout_from_both_dashboards_redirects_and_isolates_student_session(self):
        import re

        client = Client(enforce_csrf_checks=True)

        # 1. Log in a student in the same browser (sessionid)
        stu_login_get = client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        stu_csrf = stu_login_get.cookies[settings.CSRF_COOKIE_NAME].value
        stu_user = User.objects.create_user(
            username="240430888",
            email="logout_iso@example.com",
            password="StudentPassword#2026",
        )
        Student.objects.create(
            user=stu_user,
            enrolment_number="240430888",
            full_name="Logout Isolation Student",
            course=self.course,
            semester=6,
        )
        stu_login_post = client.post(
            reverse("accounts:login"),
            data={
                "enrolment_number": "240430888",
                "password": "StudentPassword#2026",
                "csrfmiddlewaretoken": stu_csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(stu_login_post.status_code, 302)
        self.assertEqual(
            client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost").status_code,
            200,
        )

        # 2. Log in superuser via unified login and logout from Custom University Admin (/university-admin/)
        fac_get = client.get(reverse("attendance:faculty_login"), HTTP_HOST="localhost")
        fac_csrf = fac_get.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        sup_post = client.post(
            reverse("attendance:faculty_login"),
            data={
                "username": "dj_admin_super",
                "password": "SuperPassword#2026",
                "csrfmiddlewaretoken": fac_csrf,
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            sup_post,
            reverse("university_admin:dashboard"),
            fetch_redirect_response=False,
        )

        ua_dash = client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost")
        self.assertEqual(ua_dash.status_code, 200)
        self.assertContains(ua_dash, f'action="{reverse("admin:logout")}"')
        ua_csrf = re.search(
            r'action="/admin/logout/"[^>]*>\s*<input[^>]*name="csrfmiddlewaretoken"[^>]*value="([^"]+)"',
            ua_dash.content.decode("utf-8"),
        ).group(1)

        ua_logout = client.post(
            reverse("admin:logout"),
            data={"csrfmiddlewaretoken": ua_csrf},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            ua_logout,
            reverse("attendance:faculty_login"),
            fetch_redirect_response=False,
        )
        self.assertEqual(client.cookies[settings.STAFF_SESSION_COOKIE_NAME].value, "")
        # Because student sessionid remains active in this browser, admin URLs deny with 403
        self.assertEqual(
            client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost").status_code,
            403,
        )
        self.assertEqual(
            client.get(reverse("admin:index"), HTTP_HOST="localhost").status_code,
            403,
        )
        # Student session remains active and unaffected
        self.assertEqual(
            client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost").status_code,
            200,
        )

        # 3. Log in superuser again and logout from Django Technical Admin (/admin/)
        fac_get_2 = client.get(reverse("attendance:faculty_login"), HTTP_HOST="localhost")
        fac_csrf_2 = fac_get_2.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        client.post(
            reverse("attendance:faculty_login"),
            data={
                "username": "dj_admin_super",
                "password": "SuperPassword#2026",
                "csrfmiddlewaretoken": fac_csrf_2,
            },
            HTTP_HOST="localhost",
        )
        dj_dash = client.get(reverse("admin:index"), HTTP_HOST="localhost")
        self.assertEqual(dj_dash.status_code, 200)
        self.assertContains(dj_dash, f'action="{reverse("admin:logout")}"')
        dj_csrf = re.search(
            r'id="logout-form"[^>]*action="/admin/logout/"[^>]*>\s*<input[^>]*name="csrfmiddlewaretoken"[^>]*value="([^"]+)"',
            dj_dash.content.decode("utf-8"),
        ).group(1)

        dj_logout = client.post(
            reverse("admin:logout"),
            data={"csrfmiddlewaretoken": dj_csrf},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            dj_logout,
            reverse("attendance:faculty_login"),
            fetch_redirect_response=False,
        )
        self.assertEqual(client.cookies[settings.STAFF_SESSION_COOKIE_NAME].value, "")
        self.assertEqual(
            client.get(reverse("admin:index"), HTTP_HOST="localhost").status_code,
            403,
        )
        self.assertEqual(
            client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost").status_code,
            403,
        )
        # Student session still remains active and unaffected
        self.assertEqual(
            client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost").status_code,
            200,
        )
