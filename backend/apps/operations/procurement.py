import re
from datetime import date
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from apps.identity.access import APPROVERS, active_postings
from apps.identity.models import Position
from apps.organization.models import Location

from .http import body, endpoint, label, own_location, quantity, uuid
from .models import Batch, Bid, Bucket, Delivery, Medicine, PurchaseOrder, StockRequest, Tender, TenderDecision, Vendor
from .stock import WorkflowError, deltas, locked_batches, post, usable
from .views import medicines

S = Tender.Status


def selection(request, data, roles):
    return own_location(request.user, data["location"], roles, kinds=(Location.Kind.CDS,))


def display_bid(row):
    return {
        "id": row.pk, "vendor": row.vendor.name, "price": row.price_inr, "evidence": row.evidence,
        "eligible": row.eligible, "qualification_reason": row.qualification_reason,
    }


def display_order(order):
    return {
        "id": order.pk, "vendor": order.vendor.name, "price": order.price_inr, "item": order.tender.medicine.name,
        "quantity": order.tender.quantity, "issued_at": order.issued_at,
        "deliveries": [
            {
                "id": entry.pk, "challan": entry.challan, "quantity": entry.quantity,
                "status": entry.status, "accepted": entry.accepted, "held": entry.held,
                "lot": entry.lot, "remarks": entry.inspection_remarks,
            }
            for entry in order.deliveries.all()
        ],
    }


@endpoint("GET")
def overview(request):
    roles = {Position.CDS, *APPROVERS}
    permitted = [posting for posting in active_postings(request.user) if posting.position in roles]
    if not permitted:
        raise WorkflowError("not_found", 404)
    locations = [posting.location_id for posting in permitted]
    tenders = Tender.objects.filter(location_id__in=locations).select_related(
        "medicine", "recommendation__vendor",
    ).prefetch_related("bids__vendor", "decisions")
    if not any(posting.position == Position.CDS for posting in permitted):
        tenders = tenders.exclude(status=S.OPEN)
    orders = PurchaseOrder.objects.filter(tender__location_id__in=locations).select_related(
        "tender__medicine", "vendor",
    ).prefetch_related("deliveries")
    is_cds = any(posting.position == Position.CDS for posting in permitted)
    return {
        "medicines": medicines(),
        "demand": list(StockRequest.objects.filter(source_id__in=locations).exclude(
            status__in=(StockRequest.Status.REJECTED, StockRequest.Status.CANCELLED, StockRequest.Status.COMPLETE),
        ).values("id", "destination__name", "medicine__name", "requested", "approved")[:100]) if is_cds else [],
        "vendors": list(Vendor.objects.order_by("name").values("id", "name")) if is_cds else [],
        "orders": [display_order(order) for order in orders.order_by("-issued_at")[:100]],
        "tenders": [
            {
                "id": row.pk, "notice": row.notice, "item": row.medicine.name, "quantity": row.quantity,
                "opened_on": row.opened_on, "closes_on": row.closes_on, "status": row.status,
                "revision": row.revision, "step": row.step,
                "assignee": APPROVERS[row.step].label if row.status == S.REVIEW else None,
                "position": APPROVERS[row.step].value if row.status == S.REVIEW else None,
                "author": row.author_id == request.user.pk,
                "recommendation": row.recommendation.vendor.name if row.recommendation else None,
                "bids": [display_bid(bid) for bid in row.bids.all() if bid.revision == row.revision],
                "decisions": [
                    {"position": decision.position, "action": decision.action, "remarks": decision.remarks,
                     "revision": decision.revision, "time": decision.recorded_at}
                    for decision in sorted(row.decisions.all(), key=lambda decision: decision.pk)
                ],
            }
            for row in tenders.order_by("-created_at")[:100]
        ],
    }


@endpoint("POST")
def create_tender(request):
    data = body(request)
    location = selection(request, data, (Position.CDS,))
    notice = label(data, "notice", 120)
    opens = date.fromisoformat(data["opened_on"])
    closes = date.fromisoformat(data["closes_on"])
    units = quantity(data["quantity"])
    if (closes - opens).days < 7 or opens > timezone.localdate():
        raise WorkflowError("seven_day_notice_required")
    medicine_id = uuid(data["medicine"])

    def apply(event):
        if not Medicine.objects.filter(pk=medicine_id, active=True).exists():
            raise WorkflowError("not_found", 404)
        demand = None
        if data.get("demand"):
            demand = StockRequest.objects.filter(
                pk=uuid(data["demand"]), source=location, medicine_id=medicine_id,
            ).exclude(status__in=(StockRequest.Status.COMPLETE, StockRequest.Status.CANCELLED, StockRequest.Status.REJECTED)).first()
            if demand is None:
                raise WorkflowError("invalid_demand_link")
        row = Tender.objects.create(
            author=request.user, location=location, medicine_id=medicine_id, quantity=units,
            notice=notice, opened_on=opens, closes_on=closes, demand=demand,
        )
        event.reference = str(row.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, location, "tender_create", uuid(data["key"]), data, apply)
    return {"id": event.reference}


@endpoint("GET")
def vendor_portal(request):
    if not any(posting.position == Position.VENDOR for posting in active_postings(request.user)):
        raise WorkflowError("not_found", 404)
    vendor = Vendor.objects.filter(employee=request.user).first()
    if vendor is None:
        raise WorkflowError("not_found", 404)
    tenders = Tender.objects.filter(
        Q(status=S.OPEN) | Q(bids__vendor=vendor),
        location_id__in=[posting.location_id for posting in active_postings(request.user) if posting.position == Position.VENDOR],
    ).select_related("medicine").distinct()
    bids = {(bid.tender_id, bid.revision): bid for bid in Bid.objects.filter(vendor=vendor).select_related("vendor")}
    orders = PurchaseOrder.objects.filter(vendor=vendor).select_related(
        "tender__medicine", "vendor",
    ).prefetch_related("deliveries")
    return {
        "vendor": vendor.name,
        "tenders": [
            {
                "id": row.pk, "item": row.medicine.name, "quantity": row.quantity, "notice": row.notice,
                "closes_on": row.closes_on, "revision": row.revision,
                "accepting_bids": row.status == S.OPEN and timezone.localdate() < row.closes_on,
                "bid": display_bid(bids[row.pk, row.revision]) if (row.pk, row.revision) in bids else None,
            }
            for row in tenders.order_by("-created_at")[:100]
        ],
        "orders": [display_order(order) for order in orders.order_by("-issued_at")[:100]],
    }


@endpoint("POST")
def record_bid(request, tender_id):
    data = body(request)
    submitted_by_vendor = data.get("vendor") in (None, "")
    position = Position.VENDOR if submitted_by_vendor else Position.CDS
    location = selection(request, data, (position,))
    rate = label(data, "price", 13)
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", rate) or Decimal(rate) <= 0:
        raise WorkflowError("invalid_price")
    evidence = label(data, "evidence", 120)

    def apply(event):
        tender = Tender.objects.select_for_update().filter(pk=tender_id, location=location).first()
        if tender is None:
            raise WorkflowError("not_found", 404)
        if tender.revision != data["revision"] or tender.status != S.OPEN:
            raise WorkflowError("stale_revision", 409)
        vendors = Vendor.objects.filter(employee__is_active=True)
        if submitted_by_vendor:
            vendors = vendors.filter(employee=request.user)
            if timezone.localdate() >= tender.closes_on:
                raise WorkflowError("bidding_closed", 409)
        else:
            vendors = vendors.filter(pk=uuid(data["vendor"]))
        vendor = vendors.first()
        if vendor is None:
            raise WorkflowError("not_found", 404)
        bid, created = Bid.objects.get_or_create(
            vendor=vendor, tender=tender, revision=tender.revision,
            defaults={"price_inr": Decimal(rate), "evidence": evidence},
        )
        if not created:
            raise WorkflowError("bid_already_submitted", 409)
        event.reference = str(bid.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, location, "tender_bid", uuid(data["key"]), {**data, "tender": str(tender_id)}, apply)
    return {"id": event.reference}


@endpoint("POST")
def tender_transition(request, tender_id):
    data = body(request)
    location = selection(request, data, (Position.CDS, *APPROVERS))
    roles = {posting.position for posting in active_postings(request.user) if posting.location_id == location.pk}
    action = data["action"]
    remarks = label(data, "remarks", 200, required=False)
    if action not in ("qualify", "recommend", "approve", "return", "reject", "restart", "order"):
        raise WorkflowError("invalid_action")

    def apply(event):
        row = Tender.objects.select_for_update().filter(pk=tender_id, location=location).first()
        if row is None:
            raise WorkflowError("not_found", 404)
        if row.revision != data["revision"]:
            raise WorkflowError("stale_revision", 409)
        if action in ("qualify", "recommend", "restart", "order"):
            if Position.CDS not in roles:
                raise WorkflowError("not_found", 404)
            cds_transition(row, action, data, event, remarks)
        else:
            if row.status != S.REVIEW or row.step != data["step"]:
                raise WorkflowError("stale_approval_step", 409)
            position = APPROVERS[row.step]
            if position not in roles:
                raise WorkflowError("not_found", 404)
            if request.user.pk == row.author_id or row.decisions.filter(
                actor=request.user, revision=row.revision,
            ).exists():
                raise WorkflowError("independent_approval_required", 409)
            if action in ("return", "reject") and not remarks:
                raise WorkflowError("remarks_required")
            TenderDecision.objects.create(
                tender=row, revision=row.revision, step=row.step, position=position,
                actor=request.user, action=action, remarks=remarks, event=event,
            )
            if action == "approve":
                row.step += 1
                if row.step == len(APPROVERS):
                    row.status = S.APPROVED
            elif action == "return":
                row.status = S.RETURNED
            else:
                row.status = S.REJECTED
        row.save()

    event = post(
        request.user, location, f"tender_{action}", uuid(data["key"]),
        {**data, "tender": str(tender_id)}, apply, reference=str(tender_id),
    )
    return {"id": tender_id, "event": event.pk}


def cds_transition(row, action, data, event, remarks):
    if action in ("qualify", "recommend"):
        if row.status != S.OPEN or timezone.localdate() < row.closes_on:
            raise WorkflowError("tender_still_open_or_closed", 409)
        bids = row.bids.filter(revision=row.revision)
        if action == "qualify":
            bid = bids.filter(pk=uuid(data["bid"])).first()
            if bid is None:
                raise WorkflowError("not_found", 404)
            if type(data["eligible"]) is not bool or not remarks:
                raise WorkflowError("remarks_required")
            bid.eligible = data["eligible"]
            bid.qualification_reason = remarks
            bid.save(update_fields=["eligible", "qualification_reason"])
        else:
            if bids.count() < 3 or bids.filter(qualification_reason="").exists():
                raise WorkflowError("three_reviewed_bids_required", 409)
            eligible = list(bids.filter(eligible=True).order_by("price_inr", "id")[:2])
            if not eligible:
                raise WorkflowError("no_eligible_bid", 409)
            if len(eligible) == 2 and eligible[0].price_inr == eligible[1].price_inr:
                raise WorkflowError("lowest_bid_tie_requires_policy", 409)
            row.recommendation = eligible[0]
            row.status = S.REVIEW
    elif action == "restart":
        if row.status != S.RETURNED:
            raise WorkflowError("invalid_transition", 409)
        opens = timezone.localdate()
        closes = date.fromisoformat(data["closes_on"])
        if (closes - opens).days < 7:
            raise WorkflowError("seven_day_notice_required")
        row.notice = label(data, "notice", 120)
        row.quantity = quantity(data["quantity"])
        row.revision += 1
        row.step = 0
        row.status = S.OPEN
        row.recommendation = None
        row.opened_on = opens
        row.closes_on = closes
    elif action == "order":
        if row.status != S.APPROVED:
            raise WorkflowError("invalid_transition", 409)
        PurchaseOrder.objects.create(
            tender=row, vendor=row.recommendation.vendor,
            price_inr=row.recommendation.price_inr, event=event,
        )
        row.status = S.ORDERED


@endpoint("POST")
def submit_delivery(request, order_id):
    data = body(request)
    location = selection(request, data, (Position.VENDOR,))
    units = quantity(data["quantity"])
    challan = label(data, "challan", 120)
    lot = label(data, "lot", 80)
    manufacturer = label(data, "manufacturer", 120)
    manufactured = date.fromisoformat(data["manufactured_on"])
    expires = date.fromisoformat(data["expires_on"])
    if manufactured > timezone.localdate() or manufactured >= expires:
        raise WorkflowError("invalid_batch_dates")

    def apply(event):
        order = PurchaseOrder.objects.select_for_update(of=("self",)).filter(
            pk=order_id, vendor__employee=request.user, tender__location=location,
        ).select_related("tender").first()
        if order is None:
            raise WorkflowError("not_found", 404)
        used = order.deliveries.aggregate(used=Sum("quantity", filter=Q(status=Delivery.Status.SUBMITTED)),
                                          accepted=Sum("accepted"))
        if (used["used"] or 0) + (used["accepted"] or 0) + units > order.tender.quantity:
            raise WorkflowError("delivery_exceeds_open_quantity", 409)
        delivery, created = Delivery.objects.get_or_create(
            order=order, challan=challan,
            defaults={"submitted": event, "lot": lot, "manufacturer": manufacturer, "manufactured_on": manufactured,
                      "expires_on": expires, "quantity": units},
        )
        if not created:
            raise WorkflowError("duplicate_challan", 409)
        event.reference = str(delivery.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, location, "delivery_submit", uuid(data["key"]), {**data, "order": str(order_id)}, apply)
    return {"id": event.reference}


@endpoint("POST")
def verify_delivery(request, delivery_id):
    data = body(request)
    location = selection(request, data, (Position.CDS,))
    accepted = quantity(data["accepted"], 0)
    held = quantity(data.get("held", 0), 0)
    remarks = label(data, "remarks", 200, required=False)

    def apply(event):
        row = Delivery.objects.filter(pk=delivery_id, order__tender__location=location).first()
        if row is None:
            raise WorkflowError("not_found", 404)
        order = PurchaseOrder.objects.select_for_update().get(pk=row.order_id)
        row = Delivery.objects.select_for_update().select_related("submitted").get(pk=delivery_id)
        if row.status != Delivery.Status.SUBMITTED or request.user.pk == row.submitted.actor_id:
            raise WorkflowError("independent_inspection_required", 409)
        if accepted + held > row.quantity or (accepted != row.quantity and not remarks):
            raise WorkflowError("inspection_quantity_or_remarks_required")
        if accepted or held:
            batch, _ = Batch.objects.get_or_create(
                medicine_id=order.tender.medicine_id, lot=row.lot, manufacturer=row.manufacturer,
                defaults={"manufactured_on": row.manufactured_on, "expires_on": row.expires_on},
            )
            batch = locked_batches([batch.pk])[batch.pk]
            if (batch.manufactured_on, batch.expires_on) != (row.manufactured_on, row.expires_on):
                raise WorkflowError("batch_metadata_conflict", 409)
            if accepted and not usable(batch):
                raise WorkflowError("batch_unusable", 409)
            deltas(event, [
                (location, batch, bucket, units)
                for bucket, units in ((Bucket.AVAILABLE, accepted), (Bucket.QUARANTINE, held)) if units
            ])
            row.batch = batch
        row.accepted = accepted
        row.held = held
        row.status = Delivery.Status.VERIFIED
        row.inspection_remarks = remarks
        row.inspected = event
        row.save()

    event = post(
        request.user, location, "delivery_verify", uuid(data["key"]), {**data, "delivery": str(delivery_id)},
        apply, reference=str(delivery_id),
    )
    return {"id": delivery_id, "event": event.pk}


@endpoint("GET")
def bid_register(request, vendor_view=False):
    roles = (Position.VENDOR,) if vendor_view else (Position.CDS, *APPROVERS)
    postings = [posting for posting in active_postings(request.user) if posting.position in roles]
    if not postings:
        raise WorkflowError("not_found", 404)
    bids = Bid.objects.filter(tender__location_id__in={posting.location_id for posting in postings})
    if vendor_view:
        bids = bids.filter(vendor__employee=request.user)
    else:
        cds_locations = {posting.location_id for posting in postings if posting.position == Position.CDS}
        bids = bids.filter(
            Q(tender__location_id__in=cds_locations) | ~Q(tender__status=S.OPEN)
            | Q(revision__lt=F("tender__revision")) | Q(tender__closes_on__lte=timezone.localdate())
        )
    term = request.GET.get("q", "").strip()[:100]
    if term:
        bids = bids.filter(
            Q(tender__notice__icontains=term) | Q(tender__medicine__name__icontains=term)
            | Q(vendor__name__icontains=term)
        )
    same_revision = Q(revision=F("tender__revision"))
    open_tender = Q(tender__status=S.OPEN)
    before_close = Q(tender__closes_on__gt=timezone.localdate())
    categories = {
        "current": same_revision & open_tender & before_close,
        "review": same_revision & (Q(tender__status=S.REVIEW) | (open_tender & ~before_close)),
        "past": ~same_revision | Q(tender__status=S.RETURNED),
        "completed": same_revision & Q(tender__status__in=(S.REJECTED, S.APPROVED, S.ORDERED)),
    }
    category = request.GET.get("category", "current")
    if category not in categories:
        raise WorkflowError("invalid_category")
    page = max(1, int(request.GET.get("page", "1")))
    if page > 100000:
        raise WorkflowError("invalid_page")
    offset = (page - 1) * 25
    counts = bids.aggregate(**{key: Count("pk", filter=value) for key, value in categories.items()})
    page_rows = list(bids.filter(categories[category]).select_related(
        "tender__medicine", "vendor",
    ).order_by("-submitted_at", "-pk")[offset:offset + 25])
    return {
        "counts": counts,
        "rows": [bid_register_row(bid, category, vendor_view) for bid in page_rows],
    }


def bid_register_row(bid, category, vendor_view):
    tender = bid.tender
    stages = {
        "current": "Submitted · bidding open",
        "review": "Under review",
        "past": "Superseded by a new revision" if bid.revision != tender.revision else "Returned for revision",
        "completed": "Tender rejected",
    }
    stage = stages[category]
    if category == "completed" and tender.status in (S.APPROVED, S.ORDERED):
        if tender.recommendation_id != bid.pk:
            stage = "Not selected"
        elif tender.status == S.APPROVED:
            stage = "Award authorized"
        else:
            stage = "Purchase order issued"
    if category == "review" and not vendor_view and tender.status == S.REVIEW:
        stage = f"Under review · {APPROVERS[tender.step].label}"
    return {
        "id": bid.pk, "tender_id": tender.pk, "notice": tender.notice, "item": tender.medicine.name,
        "vendor": bid.vendor.name, "revision": bid.revision, "submitted_at": bid.submitted_at,
        "price": bid.price_inr, "stage": stage,
    }
