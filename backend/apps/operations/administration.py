import re


from apps.identity.access import active_postings, tree
from apps.identity.models import Employee, Position, Posting
from apps.organization.models import Location
from apps.organization.policy import ALLOWED, within_scope

from .http import body, endpoint, label, own_location, uuid
from .stock import WorkflowError, post


def admin_locations(actor):
    return [posting.location for posting in active_postings(actor) if posting.position == Position.ADMIN]


@endpoint("GET")
def directory(request):
    roots = admin_locations(request.user)
    if not roots:
        raise WorkflowError("not_found", 404)
    nodes = tree()
    visible = {
        key for key in nodes if any(within_scope(nodes, str(root.pk), key) for root in roots)
    }
    return {
        "locations": list(Location.objects.filter(pk__in=visible).order_by("code").values("id", "name", "code", "kind", "parent_id")),
        "people": list(Posting.objects.filter(
            location_id__in=visible, employee__employee_code__startswith="DEMO-",
        ).order_by("employee__employee_code", "location__code").values(
            "id", "employee__employee_code", "employee__is_active", "position", "location__name", "active",
        )),
    }


@endpoint("POST")
def create_location(request):
    data = body(request)
    root = own_location(request.user, data["location"], (Position.ADMIN,))
    code = label(data, "code", 40).upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9-]{1,39}", code):
        raise WorkflowError("invalid_facility_code")
    name = label(data, "name", 200)
    kind = label(data, "kind", 4)
    parent_id = uuid(data["parent"])

    def apply(event):
        nodes = tree()
        if not within_scope(nodes, str(root.pk), str(parent_id)):
            raise WorkflowError("not_found", 404)
        parent = Location.objects.select_for_update().get(pk=parent_id)
        if kind not in ALLOWED[parent.kind]:
            raise WorkflowError("invalid_parent_kind")
        row, created = Location.objects.get_or_create(
            code=code, defaults={"name": name, "kind": kind, "parent": parent},
        )
        if not created:
            raise WorkflowError("facility_code_in_use", 409)
        event.reference = str(row.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, root, "location_create", uuid(data["key"]), data, apply)
    return {"id": event.reference}


@endpoint("POST")
def deactivate_employee(request):
    data = body(request)
    root = own_location(request.user, data["location"], (Position.ADMIN,))
    employee_code = label(data, "employee_code", 64)

    def apply(event):
        employee = Employee.objects.select_for_update().filter(
            employee_code=employee_code, employee_code__startswith="DEMO-",
        ).first()
        if employee is None or employee.pk == request.user.pk:
            raise WorkflowError("not_found", 404)
        targets = list(employee.postings.values_list("location_id", flat=True))
        nodes = tree()
        if not targets or any(not within_scope(nodes, str(root.pk), str(target)) for target in targets):
            raise WorkflowError("not_found", 404)
        employee.is_active = False
        employee.save(update_fields=["is_active"])
        event.reference = str(employee.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, root, "employee_disable", uuid(data["key"]), data, apply)
    return {"id": event.reference}
