from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import include, path, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.views import home_view
from config.middleware import get_portal_cookie_user
from config.pwa import manifest_view, offline_view, service_worker_view


def _is_active_superuser(user):
    return (
        bool(user)
        and user.is_authenticated
        and user.is_active
        and user.is_staff
        and user.is_superuser
        and not hasattr(user, "student_profile")
    )


if not getattr(admin.site, "_nu_superuser_guarded", False):
    _orig_admin_view = admin.site.admin_view

    def _nu_admin_view(view, cacheable=False):
        wrapped = _orig_admin_view(view, cacheable=cacheable)

        @wraps(wrapped)
        def inner(request, *args, **kwargs):
            if request.user.is_authenticated:
                if not _is_active_superuser(request.user):
                    if not request.user.is_active:
                        logout(request)
                    raise PermissionDenied(
                        "Django Admin access is restricted to active superusers."
                    )
                return wrapped(request, *args, **kwargs)

            if get_portal_cookie_user(request, settings.SESSION_COOKIE_NAME) is not None:
                raise PermissionDenied(
                    "Django Admin access is restricted to active superusers."
                )
            login_url = reverse("attendance:faculty_login")
            query = urlencode({"next": request.get_full_path()})
            return redirect(f"{login_url}?{query}")

        return inner

    @never_cache
    def _nu_admin_login_view(request, extra_context=None):
        if get_portal_cookie_user(request, settings.SESSION_COOKIE_NAME) is not None:
            raise PermissionDenied(
                "Django Admin access is restricted to active superusers."
            )
        if request.user.is_authenticated:
            if not _is_active_superuser(request.user):
                if not request.user.is_active:
                    logout(request)
                raise PermissionDenied(
                    "Django Admin access is restricted to active superusers."
                )
            next_url = (request.GET.get("next") or request.POST.get("next") or "").strip()
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ) and (
                next_url.startswith("/admin/")
                or next_url.startswith("/university-admin/")
            ):
                return redirect(next_url)
            return redirect("admin:index")

        login_url = reverse("attendance:faculty_login")
        next_url = (request.GET.get("next") or "").strip()
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(f"{login_url}?{urlencode({'next': next_url})}")
        return redirect(login_url)

    @never_cache
    @require_POST
    def _nu_admin_logout_view(request, extra_context=None):
        logout(request)
        return redirect("attendance:faculty_login")

    admin.site.admin_view = _nu_admin_view
    admin.site.login = _nu_admin_login_view
    admin.site.logout = _nu_admin_logout_view
    admin.site._nu_superuser_guarded = True

urlpatterns = [
    path("admin/", admin.site.urls),
    path("university-admin/", include("university_admin.urls")),
    path("", home_view, name="home"),
    path("manifest.webmanifest", manifest_view, name="pwa_manifest"),
    path("sw.js", service_worker_view, name="pwa_service_worker"),
    path("offline/", offline_view, name="pwa_offline"),
    path("accounts/", include("accounts.urls")),
    path("attendance/", include("attendance.urls")),
    path("academics/", include("academics.urls")),
    path("fees/", include("fees.urls")),
]
