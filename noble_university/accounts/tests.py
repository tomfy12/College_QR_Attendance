import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Student


class StudentAuthTests(TestCase):
    def test_welcome_intro_page_renders_official_assets_and_portal_choices(self):
        home_response = self.client.get(reverse("home"), HTTP_HOST="localhost")
        self.assertEqual(home_response.status_code, 200)
        self.assertContains(home_response, "NOBLE UNIVERSITY")
        self.assertContains(home_response, "Welcome to Noble University")
        self.assertContains(home_response, "Empowering Minds. Building Futures.")
        self.assertContains(home_response, "Get Started")
        self.assertContains(home_response, "Skip Intro")
        self.assertContains(home_response, "Replay Welcome Intro")
        self.assertContains(home_response, "welcome_intro.js")
        self.assertContains(home_response, "Noble-University-Only-Logo.png")
        self.assertContains(home_response, "NU-website-Banner-V2.webp")
        self.assertContains(home_response, reverse("accounts:login"))
        self.assertContains(home_response, reverse("attendance:faculty_login"))
        self.assertContains(home_response, reverse("accounts:signup"))
        self.assertIn("no-store", home_response.get("Cache-Control", ""))
        self.assertContains(home_response, 'id="welcome-intro" class="welcome-screen"')
        self.assertContains(home_response, 'id="welcome-timer-fill"')
        self.assertContains(home_response, 'id="portal-selection" class="welcome-screen welcome-hidden d-none"')

    def test_login_and_signup_pages_share_campus_background(self):
        login_response = self.client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        signup_response = self.client.get(reverse("accounts:signup"), HTTP_HOST="localhost")
        faculty_response = self.client.get(
            reverse("attendance:faculty_login"), HTTP_HOST="localhost"
        )
        reset_response = self.client.get(
            reverse("accounts:password_reset"), HTTP_HOST="localhost"
        )

        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(signup_response.status_code, 200)
        self.assertEqual(faculty_response.status_code, 200)
        self.assertEqual(reset_response.status_code, 200)

        for res in (login_response, signup_response, faculty_response):
            self.assertContains(res, 'class="auth-page"')
            self.assertContains(res, "css/style.css")
            self.assertContains(res, "Noble-University-Only-Logo.png")
            self.assertContains(res, "NU-website-Banner-V2.webp")

        logo_img = (
            Path(settings.BASE_DIR) / "static" / "images" / "Noble-University-Only-Logo.png"
        )
        campus_img = (
            Path(settings.BASE_DIR) / "static" / "images" / "NU-website-Banner-V2.webp"
        )
        welcome_js = Path(settings.BASE_DIR) / "static" / "js" / "welcome_intro.js"
        self.assertTrue(logo_img.exists())
        self.assertGreater(logo_img.stat().st_size, 0)
        self.assertTrue(campus_img.exists())
        self.assertGreater(campus_img.stat().st_size, 0)
        self.assertTrue(welcome_js.exists())

        self.assertContains(login_response, "Enrolment Number")
        self.assertContains(signup_response, "Confirm Password")
        self.assertContains(faculty_response, "Faculty Username")
        self.assertContains(login_response, "password_toggle.js")
        self.assertContains(login_response, 'data-target="id_password"')
        self.assertContains(login_response, "icon-eye")
        self.assertContains(login_response, "icon-eye-off")
        self.assertContains(signup_response, "password_toggle.js")
        self.assertContains(signup_response, 'data-target="id_password"')
        self.assertContains(signup_response, 'data-target="id_confirm_password"')
        self.assertContains(faculty_response, "password_toggle.js")
        self.assertContains(faculty_response, 'data-target="id_faculty_password"')

    def test_signup_validations_unique_enrolment_unique_email_and_password_hash(self):
        payload = {
            "full_name": "Aarav Patel",
            "enrolment_number": "nu2024bca001",
            "email": "aarav@example.com",
            "password": "StrongPassword#2026",
            "confirm_password": "StrongPassword#2026",
        }
        response = self.client.post(
            reverse("accounts:signup"), data=payload, HTTP_HOST="localhost"
        )
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)

        student = Student.objects.get(enrolment_number="NU2024BCA001")
        self.assertEqual(student.full_name, "Aarav Patel")
        self.assertNotEqual(student.user.password, "StrongPassword#2026")
        self.assertTrue(student.user.check_password("StrongPassword#2026"))

        # Duplicate enrolment number must be rejected
        dup_enrol = self.client.post(
            reverse("accounts:signup"),
            data={
                "full_name": "Other Student",
                "enrolment_number": "NU2024BCA001",
                "email": "other@example.com",
                "password": "StrongPassword#2026",
                "confirm_password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_enrol.status_code, 200)
        self.assertContains(dup_enrol, "This enrolment number is already registered.")

        # Duplicate email address must be rejected (case-insensitive)
        dup_email = self.client.post(
            reverse("accounts:signup"),
            data={
                "full_name": "Another Student",
                "enrolment_number": "NU2024BCA099",
                "email": "AARAV@EXAMPLE.COM",
                "password": "StrongPassword#2026",
                "confirm_password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(dup_email.status_code, 200)
        self.assertContains(dup_email, "This email address is already registered.")

        # Mismatched passwords must be rejected
        mismatch = self.client.post(
            reverse("accounts:signup"),
            data={
                "full_name": "Mismatch Student",
                "enrolment_number": "NU2024BCA098",
                "email": "mismatch@example.com",
                "password": "StrongPassword#2026",
                "confirm_password": "DifferentPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(mismatch.status_code, 200)
        self.assertContains(mismatch, "Passwords do not match.")
        self.assertEqual(User.objects.count(), 1)

    def test_login_redirects_to_attendance_and_blocks_unauthorized_users(self):
        user = User.objects.create_user(
            username="NU2024BCA002",
            email="priya@example.com",
            password="StrongPassword#2026",
        )
        Student.objects.create(
            user=user,
            enrolment_number="NU2024BCA002",
            full_name="Priya Shah",
        )

        # Unauthenticated access to /attendance/ redirects to login
        anon_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(anon_res.status_code, 302)
        self.assertIn(reverse("accounts:login"), anon_res.url)

        # Authenticated non-student user cannot access student /attendance/
        staff_user = User.objects.create_user(
            username="faculty01",
            email="faculty@example.com",
            password="StrongPassword#2026",
            is_staff=True,
        )
        self.client.force_login(staff_user)
        staff_res = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertRedirects(staff_res, reverse("accounts:login"), fetch_redirect_response=False)
        self.client.logout()

        # Wrong password stays on login page
        bad_login = self.client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "NU2024BCA002", "password": "wrong"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad_login.status_code, 200)
        self.assertContains(bad_login, "Invalid enrolment number or password.")

        # Valid login redirects to /attendance/
        good_login = self.client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "nu2024bca002", "password": "StrongPassword#2026"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            good_login, reverse("attendance:attendance_home"), fetch_redirect_response=False
        )

        attendance_res = self.client.get(
            reverse("attendance:attendance_home"), HTTP_HOST="localhost"
        )
        self.assertEqual(attendance_res.status_code, 200)
        self.assertContains(attendance_res, "Priya Shah")
        self.assertContains(attendance_res, "NU2024BCA002")

        # Logout redirects back to login and revokes access to /attendance/
        logout_res = self.client.post(reverse("accounts:logout"), HTTP_HOST="localhost")
        self.assertRedirects(logout_res, reverse("accounts:login"), fetch_redirect_response=False)
        after_logout = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(after_logout.status_code, 302)

    def test_forgot_password_generates_and_uses_reset_link(self):
        user = User.objects.create_user(
            username="NU2024BCA003",
            email="rohan@example.com",
            password="OldPassword#2026",
        )
        Student.objects.create(
            user=user,
            enrolment_number="NU2024BCA003",
            full_name="Rohan Mehta",
        )

        reset_post = self.client.post(
            reverse("accounts:password_reset"),
            data={"email": "rohan@example.com"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            reset_post, reverse("accounts:password_reset_done"), fetch_redirect_response=False
        )
        self.assertEqual(len(mail.outbox), 1)

        match = re.search(r"(/accounts/reset/[^\s]+)", mail.outbox[0].body)
        self.assertIsNotNone(match)
        reset_path = match.group(1)

        # Follow initial token redirect to Django's set-password session step
        confirm_page = self.client.get(reset_path, follow=True, HTTP_HOST="localhost")
        self.assertEqual(confirm_page.status_code, 200)
        self.assertContains(confirm_page, "password_toggle.js")
        self.assertContains(confirm_page, 'data-target="id_new_password1"')
        self.assertContains(confirm_page, 'data-target="id_new_password2"')
        confirm_url = confirm_page.request["PATH_INFO"]

        set_pw_res = self.client.post(
            confirm_url,
            data={
                "new_password1": "NewPassword#2026",
                "new_password2": "NewPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            set_pw_res,
            reverse("accounts:password_reset_complete"),
            fetch_redirect_response=False,
        )

        # Confirm new password works on login and old password no longer works
        old_login = self.client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "NU2024BCA003", "password": "OldPassword#2026"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(old_login.status_code, 200)

        new_login = self.client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "NU2024BCA003", "password": "NewPassword#2026"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            new_login, reverse("attendance:attendance_home"), fetch_redirect_response=False
        )

    def test_enforced_csrf_student_and_faculty_login_and_no_cache_headers(self):
        student_user = User.objects.create_user(
            username="NU2024BCA004",
            email="csrf_student@example.com",
            password="StrongPassword#2026",
        )
        Student.objects.create(
            user=student_user,
            enrolment_number="NU2024BCA004",
            full_name="CSRF Student",
        )
        User.objects.create_user(
            username="csrf_faculty",
            email="csrf_faculty@nobleuniversity.edu.in",
            password="StrongPassword#2026",
            is_staff=True,
        )

        csrf_client = Client(enforce_csrf_checks=True)

        # Missing CSRF token is rejected with 403
        missing_res = csrf_client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "NU2024BCA004", "password": "StrongPassword#2026"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(missing_res.status_code, 403)

        # Student login page sends no-store cache control, sets csrftoken, and logs in cleanly
        get_student_login = csrf_client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        self.assertEqual(get_student_login.status_code, 200)
        self.assertIn("no-store", get_student_login.headers.get("Cache-Control", ""))
        self.assertIn("csrftoken", get_student_login.cookies)
        student_token = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            get_student_login.content.decode("utf-8"),
        ).group(1)

        post_student_login = csrf_client.post(
            reverse("accounts:login"),
            data={
                "csrfmiddlewaretoken": student_token,
                "enrolment_number": "NU2024BCA004",
                "password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            post_student_login,
            reverse("attendance:attendance_home"),
            fetch_redirect_response=False,
        )

        # Authenticated dashboard also sends no-store so back-navigation does not cache stale tokens
        dash_res = csrf_client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(dash_res.status_code, 200)
        self.assertIn("no-store", dash_res.headers.get("Cache-Control", ""))

        # Logout with fresh token from dashboard works cleanly
        logout_token = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            dash_res.content.decode("utf-8"),
        ).group(1)
        logout_res = csrf_client.post(
            reverse("accounts:logout"),
            data={"csrfmiddlewaretoken": logout_token},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            logout_res, reverse("accounts:login"), fetch_redirect_response=False
        )

        # Faculty login page sends no-store cache control, sets staff_csrftoken, and logs in cleanly
        get_faculty_login = csrf_client.get(
            reverse("attendance:faculty_login"), HTTP_HOST="localhost"
        )
        self.assertEqual(get_faculty_login.status_code, 200)
        self.assertIn("no-store", get_faculty_login.headers.get("Cache-Control", ""))
        self.assertIn(settings.STAFF_CSRF_COOKIE_NAME, get_faculty_login.cookies)
        initial_staff_cookie = get_faculty_login.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        faculty_token = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            get_faculty_login.content.decode("utf-8"),
        ).group(1)

        # Invalid CSRF token on staff login must be rejected with 403
        bad_faculty_post = csrf_client.post(
            reverse("attendance:faculty_login"),
            data={
                "csrfmiddlewaretoken": "invalid-csrf-token-value",
                "username": "csrf_faculty",
                "password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad_faculty_post.status_code, 403)

        # Student login in another tab rotates student csrftoken without breaking open staff login tab
        get_student_again = csrf_client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        student_token_2 = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            get_student_again.content.decode("utf-8"),
        ).group(1)
        student_login_2 = csrf_client.post(
            reverse("accounts:login"),
            data={
                "csrfmiddlewaretoken": student_token_2,
                "enrolment_number": "NU2024BCA004",
                "password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(student_login_2.status_code, 302)
        student_dash_2 = csrf_client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        student_logout_token = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            student_dash_2.content.decode("utf-8"),
        ).group(1)

        # Now submit the previously opened staff login form -> succeeds and rotates staff_csrftoken
        post_faculty_login = csrf_client.post(
            reverse("attendance:faculty_login"),
            data={
                "csrfmiddlewaretoken": faculty_token,
                "username": "csrf_faculty",
                "password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            post_faculty_login,
            reverse("attendance:faculty_dashboard"),
            fetch_redirect_response=False,
        )
        rotated_staff_cookie = post_faculty_login.cookies[settings.STAFF_CSRF_COOKIE_NAME].value
        self.assertNotEqual(rotated_staff_cookie, initial_staff_cookie)

        # Old pre-login staff token cannot be replayed after login rotation
        replay_res = csrf_client.post(
            reverse("attendance:faculty_logout"),
            data={"csrfmiddlewaretoken": faculty_token},
            HTTP_HOST="localhost",
        )
        self.assertEqual(replay_res.status_code, 403)

        # Student logout with student's pre-staff-login token still succeeds (isolated CSRF & sessions)
        student_logout_2 = csrf_client.post(
            reverse("accounts:logout"),
            data={"csrfmiddlewaretoken": student_logout_token},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            student_logout_2, reverse("accounts:login"), fetch_redirect_response=False
        )
        # Faculty remains logged in on isolated staff_sessionid
        self.assertEqual(
            csrf_client.get(reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost").status_code,
            200,
        )


class SessionTimeoutAndIsolationTests(TestCase):
    def setUp(self):
        self.student_user = User.objects.create_user(
            username="NU2024BCA099",
            email="session_student@example.com",
            password="StrongPassword#2026",
        )
        Student.objects.create(
            user=self.student_user,
            enrolment_number="NU2024BCA099",
            full_name="Session Student",
        )
        self.faculty_user = User.objects.create_user(
            username="session_faculty",
            email="session_faculty@nobleuniversity.edu.in",
            password="StrongPassword#2026",
            is_staff=True,
        )

    def test_student_session_survives_2_and_5_minutes_away_and_refreshes(self):
        base_time = timezone.now()

        with patch("django.utils.timezone.now", return_value=base_time):
            login_res = self.client.post(
                reverse("accounts:login"),
                data={"enrolment_number": "NU2024BCA099", "password": "StrongPassword#2026"},
                HTTP_HOST="localhost",
            )
            self.assertEqual(login_res.status_code, 302)
            self.assertGreaterEqual(settings.SESSION_COOKIE_AGE, 300)
            student_session_key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
            initial_expiry = Session.objects.get(session_key=student_session_key).expire_date

        # After 2 minutes away (e.g. visiting another site), student stays logged in and session refreshes
        after_two_min = base_time + timedelta(minutes=2)
        with patch("django.utils.timezone.now", return_value=after_two_min):
            res_2m = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
            self.assertEqual(res_2m.status_code, 200)
            refreshed_expiry = Session.objects.get(session_key=student_session_key).expire_date
            self.assertGreater(refreshed_expiry, initial_expiry)

        # After 5 minutes away with no activity, student still stays logged in
        after_five_min = after_two_min + timedelta(minutes=5)
        with patch("django.utils.timezone.now", return_value=after_five_min):
            res_5m = self.client.get(reverse("academics:timetable"), HTTP_HOST="localhost")
            self.assertEqual(res_5m.status_code, 200)

        # Manual logout terminates session immediately
        logout_res = self.client.post(reverse("accounts:logout"), HTTP_HOST="localhost")
        self.assertRedirects(logout_res, reverse("accounts:login"), fetch_redirect_response=False)
        after_logout = self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(after_logout.status_code, 302)

    def test_faculty_session_survives_5_minutes_away_and_isolates_from_student(self):
        base_time = timezone.now()

        with patch("django.utils.timezone.now", return_value=base_time):
            # Log in student first on the same client
            self.client.post(
                reverse("accounts:login"),
                data={"enrolment_number": "NU2024BCA099", "password": "StrongPassword#2026"},
                HTTP_HOST="localhost",
            )
            # Log in faculty in another tab of the same browser
            faculty_login_res = self.client.post(
                reverse("attendance:faculty_login"),
                data={"username": "session_faculty", "password": "StrongPassword#2026"},
                HTTP_HOST="localhost",
            )
            self.assertEqual(faculty_login_res.status_code, 302)
            self.assertIn(settings.SESSION_COOKIE_NAME, self.client.cookies)
            self.assertIn(settings.STAFF_SESSION_COOKIE_NAME, self.client.cookies)

        # 5 minutes later, BOTH student and faculty remain authenticated independently
        after_five_min = base_time + timedelta(minutes=5)
        with patch("django.utils.timezone.now", return_value=after_five_min):
            faculty_res = self.client.get(
                reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost"
            )
            student_res = self.client.get(
                reverse("attendance:attendance_home"), HTTP_HOST="localhost"
            )
            self.assertEqual(faculty_res.status_code, 200)
            self.assertEqual(student_res.status_code, 200)

        # Manual faculty logout logs out faculty immediately without logging out student
        faculty_logout = self.client.post(
            reverse("attendance:faculty_logout"), HTTP_HOST="localhost"
        )
        self.assertRedirects(
            faculty_logout, reverse("attendance:faculty_login"), fetch_redirect_response=False
        )
        self.assertEqual(
            self.client.get(reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost").status_code,
            302,
        )
        self.assertEqual(
            self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost").status_code,
            200,
        )
