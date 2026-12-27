import hmac
import time
from functools import wraps

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.exceptions import SessionInterrupted
from django.contrib.sessions.middleware import SessionMiddleware
from django.utils.module_loading import import_string
from django.middleware.csrf import (
    CSRF_TOKEN_LENGTH,
    CsrfViewMiddleware,
    _check_token_format,
    _unmask_cipher_token,
    get_token,
)
from django.utils.cache import patch_vary_headers
from django.utils.http import http_date


def ensure_portal_csrf_cookie(view_func):
    """Ensure the active portal's CSRF cookie is set without bypassing PortalCsrfMiddleware."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        get_token(request)
        return view_func(request, *args, **kwargs)

    return wrapper


def get_portal_cookie_user(request, cookie_name):
    """Resolve an active authenticated user from another portal cookie without switching sessions."""
    session_key = request.COOKIES.get(cookie_name)
    if not session_key:
        return None
    try:
        engine = import_string(settings.SESSION_ENGINE)
        store = engine.SessionStore(session_key)
        data = store.load()
        user_id = data.get("_auth_user_id")
        session_hash = data.get("_auth_user_hash") or ""
        if not user_id:
            return None
        user_model = get_user_model()
        user = user_model.objects.filter(pk=user_id, is_active=True).first()
        if user is None:
            return None
        expected_hash = user.get_session_auth_hash()
        if not expected_hash or not hmac.compare_digest(session_hash, expected_hash):
            return None
        return user
    except Exception:
        return None


class PortalSessionMiddleware(SessionMiddleware):
    """Keep student and staff/faculty portal session cookies separate."""

    def _get_cookie_name(self, request):
        if (
            request.path.startswith("/attendance/faculty/")
            or request.path.startswith("/admin/")
            or request.path.startswith("/university-admin/")
        ):
            return getattr(settings, "STAFF_SESSION_COOKIE_NAME", "staff_sessionid")
        return settings.SESSION_COOKIE_NAME

    def process_request(self, request):
        cookie_name = self._get_cookie_name(request)
        session_key = request.COOKIES.get(cookie_name)
        request.session = self.SessionStore(session_key)

    def process_response(self, request, response):
        try:
            accessed = request.session.accessed
            modified = request.session.modified
            empty = request.session.is_empty()
        except AttributeError:
            return response

        cookie_name = self._get_cookie_name(request)

        if cookie_name in request.COOKIES and empty:
            response.delete_cookie(
                cookie_name,
                path=settings.SESSION_COOKIE_PATH,
                domain=settings.SESSION_COOKIE_DOMAIN,
                samesite=settings.SESSION_COOKIE_SAMESITE,
            )
            need_vary_cookie = True
        else:
            need_vary_cookie = accessed
            if (modified or settings.SESSION_SAVE_EVERY_REQUEST) and not empty:
                if request.session.get_expire_at_browser_close():
                    max_age = None
                    expires = None
                else:
                    max_age = request.session.get_expiry_age()
                    expires = http_date(time.time() + max_age)

                if response.status_code < 500:
                    try:
                        request.session.save()
                    except UpdateError:
                        raise SessionInterrupted(
                            "The request's session was deleted before the "
                            "request completed. The user may have logged "
                            "out in a concurrent request, for example."
                        )
                    response.set_cookie(
                        cookie_name,
                        request.session.session_key,
                        max_age=max_age,
                        expires=expires,
                        domain=settings.SESSION_COOKIE_DOMAIN,
                        path=settings.SESSION_COOKIE_PATH,
                        secure=settings.SESSION_COOKIE_SECURE or None,
                        httponly=settings.SESSION_COOKIE_HTTPONLY or None,
                        samesite=settings.SESSION_COOKIE_SAMESITE,
                    )
                    need_vary_cookie = True

        if need_vary_cookie:
            patch_vary_headers(response, ("Cookie",))
        return response


class PortalCsrfMiddleware(CsrfViewMiddleware):
    """Keep student and faculty/staff portal CSRF cookies separate."""

    def _get_cookie_name(self, request):
        if request.path.startswith("/attendance/faculty/"):
            return getattr(settings, "STAFF_CSRF_COOKIE_NAME", "staff_csrftoken")
        return settings.CSRF_COOKIE_NAME

    def _get_secret(self, request):
        if settings.CSRF_USE_SESSIONS:
            return super()._get_secret(request)
        cookie_name = self._get_cookie_name(request)
        try:
            csrf_secret = request.COOKIES[cookie_name]
        except KeyError:
            return None
        _check_token_format(csrf_secret)
        if len(csrf_secret) == CSRF_TOKEN_LENGTH:
            csrf_secret = _unmask_cipher_token(csrf_secret)
        return csrf_secret

    def _set_csrf_cookie(self, request, response):
        if settings.CSRF_USE_SESSIONS:
            return super()._set_csrf_cookie(request, response)
        cookie_name = self._get_cookie_name(request)
        response.set_cookie(
            cookie_name,
            request.META["CSRF_COOKIE"],
            max_age=settings.CSRF_COOKIE_AGE,
            domain=settings.CSRF_COOKIE_DOMAIN,
            path=settings.CSRF_COOKIE_PATH,
            secure=settings.CSRF_COOKIE_SECURE,
            httponly=settings.CSRF_COOKIE_HTTPONLY,
            samesite=settings.CSRF_COOKIE_SAMESITE,
        )
        patch_vary_headers(response, ("Cookie",))
