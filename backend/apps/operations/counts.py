from django.db.models import Q

from apps.identity.access import active_postings, tree
from apps.identity.models import Position
from apps.organization.models import Location
from apps.organization.policy import within_scope

from .http import body, endpoint, label, own_location, quantity, uuid
from .models import Balance, Bucket, Movement, StockCount
from .stock import WorkflowError, deltas, locked_batches, post, usable
from .views import STOCK_STAFF


def snapshot(location, batch):
    balance = Balance.objects.filter(location=location, batch=batch, bucket=Bucket.AVAILABLE).first()
    if balance is None:
        raise WorkflowError("not_found", 404)
    movement_id = Movement.objects.filter(balance=balance).order_by("-pk").values_list("pk", flat=True).first()
    return balance.quantity, movement_id or 0


@endpoint("GET")
def counts(request):
    postings = active_postings(request.user)
    own = [posting.location_id for posting in postings if posting.position in STOCK_STAFF]
    review_cds = any(posting.position == Position.CHIEF and posting.location.kind == Location.Kind.CDS for posting in postings)
    scope = Q(location_id__in=own) | Q(location__parent_id__in=own)
    if review_cds:
        scope |= Q(location__kind=Location.Kind.CDS)
    rows = StockCount.objects.filter(scope).select_related(
        "location", "batch__medicine", "submitted", "decision",
    ).order_by("-submitted__recorded_at")
    return {"rows": [
        {
            "id": row.pk, "location_id": row.location_id, "location": row.location.name,
            "item": row.batch.medicine.name, "batch": row.batch.lot,
            "expected": row.expected, "physical": row.physical, "reason": row.reason,
            "status": row.status, "decision_reason": row.decision.reference if row.decision else None,
            "can_review": (
                row.submitted.actor_id != request.user.pk
                and (row.location.parent_id in own or (review_cds and row.location.kind == Location.Kind.CDS))
                and row.status == StockCount.Status.PENDING
            ),
        }
        for row in rows[:150]
    ]}


@endpoint("POST")
def submit_count(request):
    data = body(request)
    location = own_location(request.user, data["location"], STOCK_STAFF)
    batch_id = uuid(data["batch"])
    reason = label(data, "reason", 120)
    physical = quantity(data["physical"], 0)

    def apply(event):
        batch = locked_batches([batch_id]).get(batch_id)
        if batch is None:
            raise WorkflowError("not_found", 404)
        expected, movement_id = snapshot(location, batch)
        count = StockCount.objects.create(
            location=location, batch=batch, expected=expected, physical=physical, reason=reason,
            submitted=event, snapshot_movement_id=movement_id,
        )
        event.reference = str(count.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, location, "count_submit", uuid(data["key"]), data, apply)
    return {"id": event.reference}


@endpoint("POST")
def decide_count(request, count_id):
    data = body(request)
    location = own_location(request.user, data["location"], (*STOCK_STAFF, Position.CHIEF))
    remarks = label(data, "remarks", 120)
    action = data["action"]
    if action not in ("approve", "reject"):
        raise WorkflowError("invalid_action")
    roles = {posting.position for posting in active_postings(request.user) if posting.location_id == location.pk}

    def apply(event):
        row = StockCount.objects.select_for_update(of=("self",)).filter(pk=count_id).select_related("location", "submitted").first()
        allowed = row and (
            (row.location.parent_id == location.pk and bool(roles.intersection(STOCK_STAFF)))
            or (row.location_id == location.pk and location.kind == Location.Kind.CDS and Position.CHIEF in roles)
        )
        if not allowed or not within_scope(tree(), str(location.pk), str(row.location_id)):
            raise WorkflowError("not_found", 404)
        if row.submitted.actor_id == request.user.pk or row.status != StockCount.Status.PENDING:
            raise WorkflowError("invalid_count_decision", 409)
        if action == "approve":
            batch = locked_batches([row.batch_id])[row.batch_id]
            if snapshot(row.location, batch) != (row.expected, row.snapshot_movement_id):
                raise WorkflowError("stock_changed_recount_required", 409)
            difference = row.physical - row.expected
            if difference > 0 and not usable(batch):
                raise WorkflowError("batch_unusable", 409)
            if difference:
                deltas(event, [(row.location, batch, Bucket.AVAILABLE, difference)])
        row.status = StockCount.Status.POSTED if action == "approve" else StockCount.Status.REJECTED
        row.decision = event
        row.save(update_fields=["status", "decision"])

    event = post(
        request.user, location, f"count_{action}", uuid(data["key"]), {**data, "count": str(count_id)},
        apply, reference=remarks,
    )
    return {"id": count_id, "event": event.pk}
