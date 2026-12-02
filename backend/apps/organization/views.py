from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from . import policy
from .models import Location


@never_cache
@require_GET
def locations(request, location_id=None):
    """AUTH-003 / SEC-004: apply the same scope to list and detail requests."""
    if not request.user.is_authenticated or not request.user.is_active:
        return JsonResponse({"error": "authentication_required"}, status=403)

    scopes = list(
        request.user.location_grants.filter(active=True).values_list("location_id", flat=True)
    )
    visible = {}
    if scopes:
        rows = list(Location.objects.order_by("code").values(
            "id", "code", "name", "kind", "parent_id", "active"
        ))
        nodes = {
            str(row["id"]): policy.Location(
                str(row["id"]), row["kind"],
                str(row["parent_id"]) if row["parent_id"] else None, row["active"],
            )
            for row in rows
        }
        visible = {
            row["id"]: row for row in rows
            if any(policy.within_scope(nodes, str(scope), str(row["id"])) for scope in scopes)
        }

    for row in visible.values():
        if row["parent_id"] not in visible:
            row["parent_id"] = None
        del row["active"]

    if location_id is None:
        return JsonResponse({"locations": list(visible.values())})
    if location_id not in visible:
        return JsonResponse({"error": "not_found"}, status=404)
    return JsonResponse(visible[location_id])
