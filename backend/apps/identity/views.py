import json
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .access import WORKSPACES, active_postings
from .models import LoginWindow, SessionEvent


def profile(request):
    if not request.user.is_authenticated:
        return None
    return {
        "employee_code": request.user.employee_code,
        "postings": [
            {
                "id": posting.pk,
                "position": posting.get_position_display(),
                "position_code": posting.position,
                "location": {
                    "id": posting.location_id, "name": posting.location.name,
                    "kind": posting.location.kind,
                },
                "workspaces": WORKSPACES[posting.position],
            }
            for posting in active_postings(request.user)
        ],
    }


@never_cache
@require_GET
def session(request):
    return JsonResponse({
        "employee": profile(request), "csrf_token": get_token(request),
        "demo": settings.KDMC_DEMO,
    })


def admit_attempt(key_suffix, limit):
    key = salted_hmac("kdmc.login", key_suffix, algorithm="sha256").hexdigest()
    now = timezone.now()
    with transaction.atomic():
        window, _ = LoginWindow.objects.select_for_update().get_or_create(
            key=key, defaults={"expires_at": now + timedelta(minutes=5)},
        )
        if window.expires_at <= now:
            window.attempts = 0
            window.expires_at = now + timedelta(minutes=5)
        if window.attempts >= limit:
            return False
        window.attempts += 1
        window.save(update_fields=("attempts", "expires_at"))
    return True


@never_cache
@require_POST
def sign_in(request):
    if not settings.KDMC_DEMO:
        return JsonResponse({"error": "demo_disabled"}, status=403)
    if request.user.is_authenticated:
        return JsonResponse({"error": "already_signed_in"}, status=409)
    try:
        body = json.loads(request.body)
        code = body["employee_code"].strip()
        password = body["password"]
        if not code or len(code) > 64 or not isinstance(password, str) or len(password) > 128:
            raise ValueError
    except (AttributeError, ValueError, KeyError, TypeError):
        return JsonResponse({"error": "invalid_credentials"}, status=400)

    if not admit_attempt("origin:" + request.META.get("REMOTE_ADDR", "unknown"), 100):
        return JsonResponse({"error": "try_again_later"}, status=429)
    if not admit_attempt("code:" + code.casefold(), 8):
        return JsonResponse({"error": "try_again_later"}, status=429)
    employee = authenticate(request, employee_code=code, password=password)
    if employee is None or not code.startswith("DEMO-") or not active_postings(employee):
        return JsonResponse({"error": "invalid_credentials"}, status=401)
    login(request, employee)
    request.session.set_expiry(1800)
    SessionEvent.objects.create(employee=employee, action="sign_in")
    return JsonResponse({
        "employee": profile(request), "csrf_token": get_token(request), "demo": True,
    })


@never_cache
@require_POST
def sign_out(request):
    if request.user.is_authenticated:
        SessionEvent.objects.create(employee=request.user, action="sign_out")
    logout(request)
    return JsonResponse({"employee": None, "csrf_token": get_token(request), "demo": settings.KDMC_DEMO})
