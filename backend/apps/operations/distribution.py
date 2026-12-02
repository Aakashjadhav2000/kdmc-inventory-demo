from django.db.models import Q, Sum
from django.utils import timezone

from apps.organization.models import Location

from apps.identity.access import active_postings, tree
from apps.organization.policy import within_scope

from .http import body, endpoint, label, own_location, quantity, uuid
from .models import Balance, Bucket, Medicine, RequestAction, StockRequest
from .stock import WorkflowError, deltas, locked_batches, post, usable
from .views import STOCK_STAFF, medicines


def participants(user):
    return {posting.location_id for posting in active_postings(user) if posting.position in STOCK_STAFF}


def direct_route(nodes, source, destination):
    source_id, destination_id = str(source), str(destination)
    return (
        nodes[source_id].parent == destination_id and within_scope(nodes, destination_id, source_id)
    ) or (
        nodes[destination_id].parent == source_id and within_scope(nodes, source_id, destination_id)
    )


def available_stock(locations, medicine_id):
    return Balance.objects.filter(
        location_id__in=locations, batch__medicine_id=medicine_id, bucket=Bucket.AVAILABLE,
        quantity__gt=0, batch__recalled=False, batch__medicine__active=True,
        batch__expires_on__gt=timezone.localdate(),
    )


@endpoint("GET")
def sourcing(request, request_id):
    location = own_location(request.user, request.GET["location"], STOCK_STAFF)
    row = StockRequest.objects.filter(pk=request_id, source=location).first()
    if row is None:
        raise WorkflowError("not_found", 404)
    nodes = tree()
    nearby = Location.objects.filter(Q(pk=location.parent_id) | Q(parent=location))
    options = [site for site in nearby if site.pk != row.destination_id and direct_route(nodes, site.pk, location.pk)]
    stock = available_stock([location.pk, *(site.pk for site in options if site.parent_id == location.pk)], row.medicine_id)
    quantities = {item["location_id"]: item["total"] for item in stock.values("location_id").annotate(total=Sum("quantity"))}
    return {
        "own": quantities.get(location.pk, 0),
        "largest_batch": max(stock.filter(location=location).values_list("quantity", flat=True), default=0),
        "options": [
            {"id": site.pk, "name": site.name, "relationship": "Parent" if site.pk == location.parent_id else "Child",
             "quantity": None if site.pk == location.parent_id else quantities.get(site.pk, 0)}
            for site in options
        ],
    }


@endpoint("GET")
def requests(request):
    locations = participants(request.user)
    if not locations:
        raise WorkflowError("not_found", 404)
    rows = StockRequest.objects.filter(
        Q(source_id__in=locations) | Q(destination_id__in=locations),
    ).select_related("source", "destination", "medicine").prefetch_related("actions", "followups__source").order_by("-created_at")
    return {"rows": [
        {
            "id": row.pk, "source_id": row.source_id, "destination_id": row.destination_id,
            "source": row.source.name, "destination": row.destination.name, "item": row.medicine.name,
            "medicine": row.medicine_id, "unit": row.medicine.unit, "requested": row.requested,
            "approved": row.approved, "received": row.received, "status": row.status, "reason": row.reason,
            "related_request": row.related_request_id,
            "replenishments": [
                {"id": followup.pk, "source": followup.source.name, "status": followup.status,
                 "requested": followup.requested, "received": followup.received}
                for followup in row.followups.all() if followup.destination_id in locations
            ],
            "challan": row.challan, "history": [
                {"action": action.action, "remarks": action.remarks, "time": action.recorded_at}
                for action in sorted(row.actions.all(), key=lambda entry: entry.pk)
            ],
        }
        for row in rows[:150]
    ], "medicines": medicines()}


@endpoint("POST")
def new_request(request):
    data = body(request)
    location = own_location(request.user, data["location"], STOCK_STAFF)
    source_id = uuid(data["source"]) if data.get("source") else location.parent_id
    if not source_id:
        raise WorkflowError("no_parent_route", 409)
    medicine_id = uuid(data["medicine"])
    units = quantity(data["quantity"])
    reason = label(data, "reason", 200)

    def apply(event):
        medicine = Medicine.objects.filter(pk=medicine_id, active=True).first()
        if medicine is None:
            raise WorkflowError("not_found", 404)
        nodes = tree()
        if str(source_id) not in nodes or not direct_route(nodes, source_id, location.pk):
            raise WorkflowError("invalid_source_route", 409)
        linked = None
        if data.get("related_request"):
            linked = StockRequest.objects.select_for_update().filter(pk=uuid(data["related_request"]), medicine=medicine).first()
            if linked is None:
                raise WorkflowError("not_found", 404)
            blocked = (StockRequest.Status.REJECTED, StockRequest.Status.CANCELLED, StockRequest.Status.RETURNED)
            if linked.source_id == location.pk and source_id != linked.destination_id and linked.status not in (*blocked, StockRequest.Status.COMPLETE):
                remaining = linked.requested - linked.approved
            elif linked.destination_id == location.pk and linked.source_id == source_id and linked.status == StockRequest.Status.COMPLETE:
                remaining = linked.requested - linked.received
            else:
                raise WorkflowError("invalid_linked_request", 409)
            already_requested = linked.followups.filter(destination=location).exclude(status__in=blocked).aggregate(total=Sum("requested", default=0))["total"]
            if units > remaining - already_requested:
                raise WorkflowError("replenishment_exceeds_shortfall", 409)
        row = StockRequest.objects.create(
            destination=location, source_id=source_id, requester=request.user, related_request=linked,
            medicine=medicine, requested=units, reason=reason,
        )
        RequestAction.objects.create(request=row, actor=request.user, action="submit", event=event)

    event = post(request.user, location, "request_submit", uuid(data["key"]), data, apply)
    return {"id": RequestAction.objects.get(event=event).request_id}


@endpoint("POST")
def transition(request, request_id):
    data = body(request)
    location = own_location(request.user, data["location"], STOCK_STAFF)
    action = data["action"]
    remarks = label(data, "remarks", 200, required=False)
    S = StockRequest.Status
    transitions = {
        "approve": ({S.SUBMITTED}, S.APPROVED, "source"),
        "reject": ({S.SUBMITTED}, S.REJECTED, "source"),
        "return": ({S.SUBMITTED}, S.RETURNED, "source"),
        "reserve": ({S.APPROVED}, S.RESERVED, "source"),
        "release": ({S.RESERVED}, S.APPROVED, "source"),
        "dispatch": ({S.RESERVED}, S.TRANSIT, "source"),
        "receive": ({S.TRANSIT, S.PARTIAL}, S.COMPLETE, "destination"),
        "cancel": ({S.SUBMITTED, S.RETURNED, S.APPROVED}, S.CANCELLED, "destination"),
    }
    if not isinstance(action, str) or action not in transitions:
        raise WorkflowError("invalid_action")
    phases, final_status, side = transitions[action]

    def apply(event):
        row = StockRequest.objects.select_for_update().filter(
            pk=request_id, **{f"{side}_id": location.pk},
        ).first()
        if row is None:
            raise WorkflowError("not_found", 404)
        if row.status not in phases:
            raise WorkflowError("invalid_transition", 409)
        nodes = tree()
        if not direct_route(nodes, row.source_id, row.destination_id):
            raise WorkflowError("route_changed", 409)
        changes = []
        next_status = final_status
        if action == "approve":
            row.approved = quantity(data["quantity"])
            if row.approved > row.requested or request.user.pk == row.requester_id:
                raise WorkflowError("invalid_approval", 409)
            if row.approved < row.requested and not remarks:
                raise WorkflowError("remarks_required")
            stock = available_stock([location.pk], row.medicine_id)
            locked_batches(stock.values_list("batch_id", flat=True))
            committed = StockRequest.objects.filter(
                source=location, medicine_id=row.medicine_id, status=S.APPROVED,
            ).aggregate(total=Sum("approved", default=0))["total"]
            balances = list(stock.select_related("batch").order_by("batch__expires_on", "batch_id"))
            batch = next((balance.batch for balance in balances if balance.quantity >= row.approved), None)
            if batch is None or sum(balance.quantity for balance in balances) - committed < row.approved:
                raise WorkflowError("insufficient_transfer_stock", 409)
            if data.get("reserve_now") is True:
                row.batch = batch
                changes = [(location, batch, Bucket.AVAILABLE, -row.approved),
                           (location, batch, Bucket.RESERVED, row.approved)]
                next_status = S.RESERVED

        elif action in ("reject", "return", "cancel") and not remarks:
            raise WorkflowError("remarks_required")
        elif action in ("reserve", "release", "dispatch", "receive"):
            batch_id = uuid(data["batch"]) if action == "reserve" else row.batch_id
            batch = locked_batches([batch_id]).get(batch_id)
            if batch is None or batch.medicine_id != row.medicine_id:
                raise WorkflowError("invalid_batch")
            if action in ("reserve", "dispatch") and not usable(batch):
                raise WorkflowError("batch_unusable", 409)
            if action == "reserve":
                row.batch = batch
                changes = [(location, batch, Bucket.AVAILABLE, -row.approved), (location, batch, Bucket.RESERVED, row.approved)]
            elif action == "release":
                bucket = Bucket.AVAILABLE if usable(batch) else Bucket.QUARANTINE
                changes = [(location, batch, Bucket.RESERVED, -row.approved), (location, batch, bucket, row.approved)]
                row.batch = None
            elif action == "dispatch":
                row.challan = label(data, "challan", 120)
                row.dispatch_actor = request.user
                changes = [(location, batch, Bucket.RESERVED, -row.approved), (location, batch, Bucket.TRANSIT, row.approved)]
            else:
                if row.dispatch_actor_id == request.user.pk:
                    raise WorkflowError("independent_receipt_required", 409)
                accepted = quantity(data["quantity"], 0)
                held = quantity(data.get("held", 0), 0)
                delivered = accepted + held
                outstanding = row.approved - row.received
                if not delivered or delivered > outstanding:
                    raise WorkflowError("invalid_receipt_quantity", 409)
                if (held or delivered < outstanding) and not remarks:
                    raise WorkflowError("remarks_required")
                if accepted and not usable(batch):
                    raise WorkflowError("batch_unusable", 409)
                changes = [(row.source, batch, Bucket.TRANSIT, -delivered)]
                changes.extend(
                    (row.destination, batch, bucket, amount)
                    for bucket, amount in ((Bucket.AVAILABLE, accepted), (Bucket.QUARANTINE, held))
                    if amount
                )
                row.received += delivered
        if changes:
            deltas(event, changes)
        row.status = S.PARTIAL if action == "receive" and row.received < row.approved else next_status
        row.save()
        RequestAction.objects.create(
            request=row, actor=request.user, action=action, remarks=remarks, event=event,
        )

    event = post(request.user, location, f"request_{action}", uuid(data["key"]), {**data, "request": str(request_id)}, apply)
    return {"id": request_id, "event": event.pk}
