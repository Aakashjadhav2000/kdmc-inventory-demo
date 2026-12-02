from apps.organization.models import Location
from apps.organization.policy import Location as PolicyLocation, within_scope

from .models import Position

APPROVERS = (
    Position.CHIEF, Position.MO, Position.MOH,
    Position.DEPUTY, Position.JOINT, Position.COMMISSIONER,
)

WORKSPACES = {
    Position.CDS: ("inventory", "catalog", "receiving", "demand", "distribution", "quality", "counts", "procurement", "reports", "command_report"),
    Position.DS: ("inventory", "demand", "distribution", "quality", "counts", "reports"),
    Position.PHARMACIST: ("pharmacy", "inventory", "demand", "distribution", "quality", "counts", "reports"),
    **{position: ("inventory", "procurement", "quality", "reports", "command_report") for position in APPROVERS},
    Position.ADMIN: ("administration",),
    Position.AUDITOR: ("reports", "audit"),
    Position.VENDOR: ("vendor",),
    Position.CHIEF: ("inventory", "procurement", "quality", "counts", "reports", "command_report"),
}


def tree():
    return {
        str(location.id): PolicyLocation(
            str(location.id), location.kind,
            str(location.parent_id) if location.parent_id else None, location.active,
        )
        for location in Location.objects.only("id", "kind", "parent_id", "active")
    }


def active_postings(employee, nodes=None):
    if not employee.is_authenticated or not employee.is_active:
        return []
    if nodes is None:
        nodes = tree()
    return [
        posting for posting in employee.postings.filter(active=True).select_related("location").order_by("id")
        if posting.position in WORKSPACES
        and within_scope(nodes, str(posting.location_id), str(posting.location_id))
    ]


def workspace_locations(employee, workspace):
    nodes = tree()
    roots = [
        str(posting.location_id) for posting in active_postings(employee, nodes)
        if workspace in WORKSPACES[posting.position]
    ]
    return [target for target in nodes if any(within_scope(nodes, root, target) for root in roots)]
