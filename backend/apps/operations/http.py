import json
from functools import wraps
from uuid import UUID

from django.conf import settings
from django.http import HttpResponseBase, JsonResponse
from django.views.decorators.cache import never_cache

from apps.identity.access import active_postings
from apps.organization.models import Location

from .stock import WorkflowError


def endpoint(method):
    def decorate(view):
        @never_cache
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method != method:
                return JsonResponse({"error": "method_not_allowed"}, status=405, headers={"Allow": method})
            if not request.user.is_authenticated or not request.user.is_active:
                return JsonResponse({"error": "authentication_required"}, status=403)
            if method == "POST" and not settings.KDMC_DEMO:
                return JsonResponse({"error": "demo_disabled"}, status=403)
            try:
                result = view(request, *args, **kwargs)
                return result if isinstance(result, HttpResponseBase) else JsonResponse(result)
            except WorkflowError as error:
                return JsonResponse({"error": error.code}, status=error.status)
            except (KeyError, TypeError, ValueError):
                return JsonResponse({"error": "invalid_fields"}, status=400)
        return wrapped
    return decorate


def body(request):
    result = json.loads(request.body)
    if not isinstance(result, dict):
        raise ValueError
    return result


def label(data, field, maximum, required=True):
    value = data.get(field, "")
    if not isinstance(value, str):
        raise ValueError
    value = value.strip()
    if len(value) > maximum or (not value and required) or any(ord(char) < 32 for char in value):
        raise WorkflowError(f"invalid_{field}")
    return value


def quantity(value, minimum=1):
    if type(value) is not int or not minimum <= value <= 10_000_000:
        raise WorkflowError("invalid_quantity")
    return value


def uuid(value):
    if not isinstance(value, str):
        raise ValueError
    return UUID(value)


def own_location(employee, value, positions, *, kinds=None):
    location_id = uuid(value) if isinstance(value, str) else value
    for posting in active_postings(employee):
        if posting.location_id == location_id and posting.position in positions:
            if kinds is None or posting.location.kind in kinds:
                return posting.location
    raise WorkflowError("not_found", 404)


STORE_KINDS = (Location.Kind.CDS, Location.Kind.DS)
FACILITY_KINDS = (Location.Kind.UPHC, Location.Kind.RPHC, Location.Kind.HWC)
