"""Render-only API proxy validation and low-cost readiness checks."""

from ipaddress import ip_address
from secrets import compare_digest

from django.conf import settings
from django.db import DatabaseError, connections
from django.http import HttpResponse, JsonResponse


class PagesProxyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Never trust caller-supplied forwarding headers for DRF's IP scopes.
        request.META.pop("HTTP_X_FORWARDED_FOR", None)
        proxy_secret = request.META.pop("HTTP_X_MADAAR_PROXY_SECRET", "")
        client_ip = request.META.pop("HTTP_X_MADAAR_CLIENT_IP", "")
        if not request.path_info.startswith("/api/"):
            return self.get_response(request)
        if not compare_digest(proxy_secret.encode(), settings.MADAAR_PROXY_SECRET.encode()):
            response = JsonResponse({"detail": "Madaar API is available through the website."}, status=403)
        else:
            try:
                request.META["REMOTE_ADDR"] = str(ip_address(client_ip))
            except ValueError:
                # Fail closed rather than collapsing an untrusted caller into an arbitrary IP bucket.
                response = JsonResponse({"detail": "Madaar could not verify the API request."}, status=403)
            else:
                response = self.get_response(request)
        response["Cache-Control"] = "private, no-store"
        return response


def readiness(request):
    if request.method not in {"GET", "HEAD"}:
        return HttpResponse(status=405, headers={"Allow": "GET, HEAD", "Cache-Control": "no-store"})
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return HttpResponse("unavailable", status=503, content_type="text/plain", headers={"Cache-Control": "no-store"})
    return HttpResponse("ready", content_type="text/plain", headers={"Cache-Control": "no-store"})
