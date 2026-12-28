import json
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.contrib.staticfiles import finders
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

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
        self.assertNotContains(home_response, "Create Student Account")
        self.assertNotContains(home_response, "/accounts/signup/")
        self.assertIn("no-store", home_response.get("Cache-Control", ""))
        self.assertContains(home_response, 'id="welcome-intro" class="welcome-screen"')
        self.assertContains(home_response, 'id="welcome-timer-fill"')
        self.assertContains(home_response, 'id="portal-selection" class="welcome-screen welcome-hidden d-none"')

    def test_auth_pages_share_campus_background_and_signup_is_disabled(self):
        login_response = self.client.get(reverse("accounts:login"), HTTP_HOST="localhost")
        faculty_response = self.client.get(
            reverse("attendance:faculty_login"), HTTP_HOST="localhost"
        )
        reset_response = self.client.get(
            reverse("accounts:password_reset"), HTTP_HOST="localhost"
        )

        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(faculty_response.status_code, 200)
        self.assertEqual(reset_response.status_code, 200)

        for res in (login_response, faculty_response):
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
        self.assertContains(faculty_response, "Username or Email")
        self.assertContains(faculty_response, "Faculty Sign In")
        self.assertContains(faculty_response, "Faculty Portal")
        self.assertContains(faculty_response, "Faculty Attendance Console")
        self.assertNotContains(faculty_response, "&amp; Admin")
        self.assertNotContains(faculty_response, "Administration Portal")
        self.assertContains(login_response, "password_toggle.js")
        self.assertContains(login_response, 'data-target="id_password"')
        self.assertContains(login_response, "icon-eye")
        self.assertContains(login_response, "icon-eye-off")
        self.assertContains(faculty_response, "password_toggle.js")
        self.assertContains(faculty_response, 'data-target="id_faculty_password"')

    def test_student_self_registration_disabled_and_existing_login_preserved(self):
        get_signup = self.client.get("/accounts/signup/", HTTP_HOST="localhost")
        self.assertEqual(get_signup.status_code, 404)

        post_signup = self.client.post(
            "/accounts/signup/",
            data={
                "full_name": "Aarav Patel",
                "enrolment_number": "240430999",
                "email": "aarav@example.com",
                "password": "StrongPassword#2026",
                "confirm_password": "StrongPassword#2026",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(post_signup.status_code, 404)
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Student.objects.count(), 0)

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
        self.assertEqual(staff_res.status_code, 403)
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

        # Manual faculty logout logs out faculty immediately without logging out student.
        # Because the student session (sessionid) remains active, accessing Faculty Portal is denied (403).
        faculty_logout = self.client.post(
            reverse("attendance:faculty_logout"), HTTP_HOST="localhost"
        )
        self.assertRedirects(
            faculty_logout, reverse("attendance:faculty_login"), fetch_redirect_response=False
        )
        self.assertEqual(
            self.client.get(reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost").status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost").status_code,
            200,
        )


class PWASupportTests(TestCase):
    def test_manifest_icons_service_worker_and_offline_fallback(self):
        # 1. Valid manifest.webmanifest with Noble University metadata and icons
        manifest_res = self.client.get(reverse("pwa_manifest"), HTTP_HOST="localhost")
        self.assertEqual(manifest_res.status_code, 200)
        self.assertIn("application/manifest+json", manifest_res["Content-Type"])
        data = json.loads(manifest_res.content.decode("utf-8"))
        self.assertEqual(data["name"], "Noble University")
        self.assertEqual(data["short_name"], "Noble University")
        self.assertEqual(data["theme_color"], "#174A3B")
        self.assertEqual(data["background_color"], "#F6F7F3")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["start_url"], "/")
        self.assertEqual(data["scope"], "/")

        icon_sizes = {item["sizes"] for item in data["icons"]}
        self.assertIn("192x192", icon_sizes)
        self.assertIn("512x512", icon_sizes)

        expected_icons = {
            "images/pwa-icon-192.png": (192, 192),
            "images/pwa-icon-512.png": (512, 512),
            "images/apple-touch-icon.png": (180, 180),
        }
        for rel_path, expected_dims in expected_icons.items():
            resolved = finders.find(rel_path)
            self.assertIsNotNone(resolved, f"Missing static icon {rel_path}")
            with Image.open(resolved) as img:
                self.assertEqual(img.size, expected_dims)

        # 2. Root-scoped service worker & strict security/no-PII-caching rules
        sw_res = self.client.get(reverse("pwa_service_worker"), HTTP_HOST="localhost")
        self.assertEqual(sw_res.status_code, 200)
        self.assertIn("javascript", sw_res["Content-Type"])
        self.assertEqual(sw_res.headers.get("Service-Worker-Allowed"), "/")
        self.assertIn("no-cache", sw_res.headers.get("Cache-Control", ""))
        sw_body = sw_res.content.decode("utf-8")
        self.assertIn('request.method !== "GET"', sw_body)
        self.assertIn('request.mode === "navigate"', sw_body)
        self.assertIn('cache: "no-store"', sw_body)
        self.assertIn('url.pathname.startsWith("/static/")', sw_body)
        self.assertIn('caches.match(OFFLINE_URL)', sw_body)
        # Never precache login, attendance, fees, or admin pages
        for forbidden in ("/accounts/login/", "/attendance/", "/fees/", "/university-admin/", "/admin/"):
            self.assertNotIn(f'"{forbidden}"', sw_body)

        # 3. Public self-contained offline fallback page (no session cookies created)
        offline_res = self.client.get(reverse("pwa_offline"), HTTP_HOST="localhost")
        self.assertEqual(offline_res.status_code, 200)
        self.assertContains(offline_res, "You Are Offline")
        self.assertContains(offline_res, "Noble-University-Only-Logo.png")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, offline_res.cookies)
        self.assertNotIn(settings.STAFF_SESSION_COOKIE_NAME, offline_res.cookies)

        # 4. Safe HTTP method restrictions enforced on PWA endpoints
        csrf_client = Client(enforce_csrf_checks=True)
        for pwa_name in ("pwa_manifest", "pwa_service_worker", "pwa_offline"):
            url = reverse(pwa_name)
            page = csrf_client.get(reverse("accounts:login"), HTTP_HOST="localhost")
            token = page.cookies[settings.CSRF_COOKIE_NAME].value
            post_res = csrf_client.post(
                url,
                data={"csrfmiddlewaretoken": token},
                HTTP_HOST="localhost",
            )
            self.assertEqual(post_res.status_code, 405, url)

    def test_pwa_head_and_registration_present_across_portals(self):
        student_user = User.objects.create_user(
            username="240430955",
            email="pwa_student@example.com",
            password="StrongPassword#2026",
        )
        Student.objects.create(
            user=student_user,
            enrolment_number="240430955",
            full_name="PWA Student",
        )
        User.objects.create_user(
            username="pwa_faculty",
            email="pwa_faculty@nobleuniversity.edu.in",
            password="StrongPassword#2026",
            is_staff=True,
        )
        User.objects.create_superuser(
            username="pwa_super",
            email="pwa_super@nobleuniversity.edu.in",
            password="SuperPassword#2026",
        )

        # Public pages
        for route_name in ("home", "accounts:login", "attendance:faculty_login"):
            res = self.client.get(reverse(route_name), HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, 'rel="manifest" href="/manifest.webmanifest"')
            self.assertContains(res, 'name="apple-mobile-web-app-capable" content="yes"')
            self.assertContains(res, "apple-touch-icon.png")
            self.assertContains(res, "pwa_register.js")

        # Student dashboard
        stu_client = Client()
        stu_client.post(
            reverse("accounts:login"),
            data={"enrolment_number": "240430955", "password": "StrongPassword#2026"},
            HTTP_HOST="localhost",
        )
        stu_dash = stu_client.get(reverse("attendance:attendance_home"), HTTP_HOST="localhost")
        self.assertEqual(stu_dash.status_code, 200)
        self.assertContains(stu_dash, 'rel="manifest" href="/manifest.webmanifest"')
        self.assertContains(stu_dash, "pwa_register.js")

        # Faculty dashboard
        fac_client = Client()
        fac_client.post(
            reverse("attendance:faculty_login"),
            data={"username": "pwa_faculty", "password": "StrongPassword#2026"},
            HTTP_HOST="localhost",
        )
        fac_dash = fac_client.get(reverse("attendance:faculty_dashboard"), HTTP_HOST="localhost")
        self.assertEqual(fac_dash.status_code, 200)
        self.assertContains(fac_dash, 'rel="manifest" href="/manifest.webmanifest"')
        self.assertContains(fac_dash, "pwa_register.js")

        # University Admin dashboard
        sup_client = Client()
        sup_client.post(
            reverse("attendance:faculty_login"),
            data={"username": "pwa_super", "password": "SuperPassword#2026"},
            HTTP_HOST="localhost",
        )
        adm_dash = sup_client.get(reverse("university_admin:dashboard"), HTTP_HOST="localhost")
        self.assertEqual(adm_dash.status_code, 200)
        self.assertContains(adm_dash, 'rel="manifest" href="/manifest.webmanifest"')
        self.assertContains(adm_dash, "pwa_register.js")
