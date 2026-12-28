from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe


@require_safe
@cache_control(no_cache=True)
def manifest_view(request):
    manifest_path = Path(settings.BASE_DIR) / "static" / "manifest.webmanifest"
    content = manifest_path.read_text(encoding="utf-8")
    return HttpResponse(content, content_type="application/manifest+json; charset=utf-8")


@require_safe
@cache_control(no_cache=True)
def service_worker_view(request):
    sw_path = Path(settings.BASE_DIR) / "static" / "sw.js"
    content = sw_path.read_text(encoding="utf-8")
    response = HttpResponse(
        content, content_type="application/javascript; charset=utf-8"
    )
    response["Service-Worker-Allowed"] = "/"
    return response


@require_safe
def offline_view(request):
    return render(request, "offline.html")
