import csv
import re
from datetime import date

from django.conf import settings
from django.db.models import Q, Sum
from django.http import StreamingHttpResponse
from django.utils import timezone

from apps.identity.access import active_postings, workspace_locations
from apps.identity.models import Position
from apps.organization.models import Location

from .http import FACILITY_KINDS, body, endpoint, label, own_location, quantity, uuid
from .models import (
    AlertAcknowledgement, Balance, Batch, Bucket, Dispense, DispenseReturn, ExpiryAlert, Medicine, Movement,
    Patient, PostingEvent,
)
from .stock import WorkflowError, deltas, locked_batches, post, usable

STOCK_STAFF = (Position.CDS, Position.DS, Position.PHARMACIST)


def medicines():
    return list(Medicine.objects.filter(active=True).order_by("name", "code").values(
        "id", "code", "name", "strength", "form", "unit", "barcode",
    )[:500])


@endpoint("GET")
def inventory(request):
    scope = workspace_locations(request.user, "inventory")
    if not scope:
        raise WorkflowError("not_found", 404)
    stock = Balance.objects.filter(location_id__in=scope, quantity__gt=0).select_related(
        "batch__medicine", "location",
    )
    if request.GET.get("location"):
        stock = stock.filter(location_id=uuid(request.GET["location"]))
    term = request.GET.get("q", "").strip()[:100]
    if request.GET.get("suggest") == "1":
        if len(term) < 2:
            return {"suggestions": []}
        items = Medicine.objects.filter(
            Q(name__icontains=term) | Q(code__icontains=term) | Q(barcode=term),
            pk__in=stock.values("batch__medicine_id"),
        ).order_by("name", "code")
        return {"suggestions": list(items.values("code", "name", "strength")[:8])}
    if term:
        stock = stock.filter(
            Q(batch__medicine__name__icontains=term) | Q(batch__medicine__code__icontains=term)
            | Q(batch__lot__icontains=term) | Q(batch__manufacturer__icontains=term)
            | Q(batch__medicine__barcode=term)
        )
    if request.GET.get("item_code"):
        stock = stock.filter(batch__medicine__code__iexact=request.GET["item_code"].strip()[:40])
    if request.GET.get("bucket"):
        stock = stock.filter(bucket=request.GET["bucket"])
    if request.GET.get("expires_from"):
        stock = stock.filter(batch__expires_on__gte=date.fromisoformat(request.GET["expires_from"]))
    if request.GET.get("expires_to"):
        stock = stock.filter(batch__expires_on__lte=date.fromisoformat(request.GET["expires_to"]))
    paginated = "page" in request.GET
    page = max(1, int(request.GET.get("page", "1")))
    if page > 100000:
        raise WorkflowError("invalid_page")
    limit = 50 if paginated else 250
    offset = (page - 1) * limit
    rows = [
        {
            "id": row.pk, "location": row.location.name, "location_id": row.location_id,
            "item": row.batch.medicine.name, "code": row.batch.medicine.code,
            "strength": row.batch.medicine.strength, "unit": row.batch.medicine.unit,
            "batch": row.batch.lot, "batch_id": row.batch_id, "manufacturer": row.batch.manufacturer,
            "manufactured_on": row.batch.manufactured_on, "expires_on": row.batch.expires_on,
            "bucket": row.bucket, "quantity": row.quantity, "usable": row.bucket == Bucket.AVAILABLE and usable(row.batch),
        }
        for row in stock.order_by("batch__expires_on", "batch_id", "location_id", "bucket")[offset:offset + limit + int(paginated)]
    ]
    if paginated:
        return {"rows": rows[:limit], "has_next": len(rows) > limit}
    return {"rows": rows, "medicines": medicines()}


@endpoint("GET")
def ledger(request):
    scope = workspace_locations(request.user, "inventory")
    if not scope:
        raise WorkflowError("not_found", 404)
    rows = list(Movement.objects.filter(balance__location_id__in=scope).order_by("-id").values(
        "id", "event_id", "event__kind", "event__recorded_at", "event__actor__employee_code",
        "balance__location__name", "balance__batch__medicine__name",
        "balance__batch__lot", "balance__bucket", "delta", "resulting_quantity",
    )[:250])
    return {"rows": rows}


@endpoint("POST")
def receipt(request):
    data = body(request)
    location = own_location(request.user, data["location"], (Position.CDS,), kinds=(Location.Kind.CDS,))
    item_id = uuid(data["medicine"])
    lot = label(data, "lot", 80)
    manufacturer = label(data, "manufacturer", 120)
    reference = label(data, "reference", 120)
    manufacturer_date = date.fromisoformat(data["manufactured_on"])
    expiry_date = date.fromisoformat(data["expires_on"])
    accepted = quantity(data["accepted"], 0)
    held = quantity(data.get("held", 0), 0)
    method = data.get("entry_method", "manual")
    if not accepted + held or manufacturer_date >= expiry_date or method not in ("manual", "scan"):
        raise WorkflowError("invalid_receipt")

    def apply(event):
        medicine = Medicine.objects.filter(pk=item_id, active=True).first()
        if medicine is None:
            raise WorkflowError("not_found", 404)
        batch, _ = Batch.objects.get_or_create(
            medicine=medicine, lot=lot, manufacturer=manufacturer,
            defaults={"manufactured_on": manufacturer_date, "expires_on": expiry_date},
        )
        batch = locked_batches([batch.pk])[batch.pk]
        if (batch.manufactured_on, batch.expires_on) != (manufacturer_date, expiry_date):
            raise WorkflowError("batch_metadata_conflict", 409)
        if manufacturer_date > timezone.localdate() or (accepted and not usable(batch)):
            raise WorkflowError("batch_unusable", 409)
        deltas(event, [
            (location, batch, bucket, count)
            for bucket, count in ((Bucket.AVAILABLE, accepted), (Bucket.QUARANTINE, held))
            if count
        ])

    event = post(
        request.user, location, "cds_receipt", uuid(data["key"]), data, apply,
        reference=reference, entry_method=method,
    )
    return {"id": event.id}


def clinical_location(request, data):
    if not settings.KDMC_DEMO:
        raise WorkflowError("demo_disabled", 403)
    return own_location(request.user, data["location"], (Position.PHARMACIST,), kinds=FACILITY_KINDS)


@endpoint("GET")
def patients(request):
    location = clinical_location(request, request.GET)
    term = request.GET.get("q", "").strip()[:120]
    records = Patient.objects.filter(location=location)
    if term:
        criterion = Q(name__icontains=term) | Q(identity_reference__iexact=term) | Q(contact__iexact=term)
        try:
            criterion |= Q(pk=uuid(term))
        except ValueError:
            pass
        records = records.filter(criterion)
    return {"rows": list(records.order_by("-registered_at").values(
        "id", "name", "identity_reference", "registered_at",
    )[:40])}


@endpoint("POST")
def register_patient(request):
    data = body(request)
    location = clinical_location(request, data)
    name = label(data, "name", 120)
    contact = label(data, "contact", 24, required=False)
    identity = label(data, "identity_reference", 32, required=False).upper()
    exception = label(data, "exception_reason", 160, required=False)
    if name.casefold() != "demo" and not name.casefold().startswith("demo "):
        raise WorkflowError("demo_name_required")
    if contact and not re.fullmatch(r"DEMO-[0-9]{3,8}", contact):
        raise WorkflowError("dummy_contact_required")
    if identity and not re.fullmatch(r"DEMO-[A-Z0-9-]{1,26}", identity):
        raise WorkflowError("dummy_identity_required")
    if (not contact or not identity) and not exception:
        raise WorkflowError("exception_reason_required")
    fields = {"location": location, "actor": request.user, "name": name, "contact": contact, "exception_reason": exception}
    if identity:
        patient, created = Patient.objects.get_or_create(location=location, identity_reference=identity, defaults=fields)
        if not created:
            raise WorkflowError("duplicate_demo_identity", 409)
    else:
        patient = Patient.objects.create(**fields)
    return {"id": patient.pk, "name": patient.name}


@endpoint("POST")
def dispense(request):
    data = body(request)
    location = clinical_location(request, data)
    patient_id = uuid(data["patient"])
    lines = data["lines"]
    reference = label(data, "reference", 80, required=False)
    method = data.get("entry_method", "manual")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 30 or method not in ("manual", "scan"):
        raise WorkflowError("invalid_lines")
    demand = {uuid(line["medicine"]): quantity(line["quantity"]) for line in lines if isinstance(line, dict)}
    if len(demand) != len(lines):
        raise WorkflowError("duplicate_or_invalid_medicine")

    def apply(event):
        patient = Patient.objects.filter(location=location, pk=patient_id).first()
        if patient is None:
            raise WorkflowError("not_found", 404)
        candidate_ids = Balance.objects.filter(
            location=location, bucket=Bucket.AVAILABLE, batch__medicine_id__in=demand,
        ).values_list("batch_id", flat=True)
        batches = locked_batches(candidate_ids)
        balances = Balance.objects.filter(location=location, bucket=Bucket.AVAILABLE, batch_id__in=batches)
        quantities = dict(balances.values_list("batch_id", "quantity"))
        changes = []
        remaining = demand.copy()
        for batch in sorted(batches.values(), key=lambda item: (item.expires_on, item.pk)):
            needed = remaining[batch.medicine_id]
            allocated = min(needed, quantities.get(batch.pk, 0)) if usable(batch) else 0
            if allocated:
                changes.append((location, batch, Bucket.AVAILABLE, -allocated))
                remaining[batch.medicine_id] -= allocated
        if any(remaining.values()):
            raise WorkflowError("insufficient_eligible_stock", 409)
        deltas(event, changes)
        Dispense.objects.create(event=event, patient=patient, prescription_reference=reference)

    event = post(request.user, location, "dispense", uuid(data["key"]), data, apply, entry_method=method)
    return {"id": event.pk, "amount_inr": "0.00"}


@endpoint("POST")
def return_dispense(request, dispense_id):
    data = body(request)
    location = clinical_location(request, data)
    reason = label(data, "reason", 240)

    def apply(event):
        record = Dispense.objects.select_for_update().filter(pk=dispense_id, event__location=location).first()
        if record is None:
            raise WorkflowError("not_found", 404)
        if DispenseReturn.objects.filter(dispense=record).exists():
            raise WorkflowError("dispense_already_returned", 409)
        issued = list(Movement.objects.filter(event_id=record.event_id, delta__lt=0)
                      .values_list("balance__batch_id", "delta"))
        batches = locked_batches([batch_id for batch_id, _ in issued])
        deltas(event, [(location, batches[batch_id], Bucket.QUARANTINE, -delta)
                       for batch_id, delta in issued])
        DispenseReturn.objects.create(dispense=record, reason=reason, event=event)

    event = post(request.user, location, "dispense_return", uuid(data["key"]),
                 {**data, "dispense": str(dispense_id)}, apply, reference=str(dispense_id))
    return {"id": event.pk}


@endpoint("GET")
def dispenses(request):
    location = clinical_location(request, request.GET)
    records = Dispense.objects.filter(event__location=location).select_related("event", "stock_return").order_by("-event__recorded_at")
    if request.GET.get("patient"):
        records = records.filter(patient_id=uuid(request.GET["patient"]))
    if request.GET.get("from_date"):
        records = records.filter(event__recorded_at__date__gte=date.fromisoformat(request.GET["from_date"]))
    if request.GET.get("to_date"):
        records = records.filter(event__recorded_at__date__lte=date.fromisoformat(request.GET["to_date"]))
    term = request.GET.get("q", "").strip()[:120]
    if term:
        records = records.filter(
            Q(patient__name__icontains=term) | Q(patient__identity_reference__iexact=term)
        )
    return {"rows": [
        {
            "id": record.pk, "patient_id": record.patient_id, "amount_inr": "0.00",
            "date": record.event.recorded_at, "returned": hasattr(record, "stock_return"),
            "items": list(record.event.movements.values(
                "balance__batch__medicine__name", "balance__batch__medicine__unit", "balance__batch__lot", "delta",
            )),
        }
        for record in records[:60]
    ]}


def alert_rows(actor):
    ids = [
        posting.location_id for posting in active_postings(actor)
        if posting.position in STOCK_STAFF
    ]
    return ExpiryAlert.objects.filter(recipient_id__in=ids)


@endpoint("GET")
def alerts(request):
    records = alert_rows(request.user).filter(resolved_at__isnull=True).select_related(
        "batch__medicine", "location", "recipient",
    ).order_by("threshold", "-created_at")[:100]
    acknowledged = set(AlertAcknowledgement.objects.filter(
        actor=request.user, alert__in=list(records),
    ).values_list("alert_id", flat=True))
    return {"rows": [
        {
            "id": alert.pk, "item": alert.batch.medicine.name, "batch": alert.batch.lot,
            "location": alert.location.name, "recipient": alert.recipient.name,
            "days": (alert.batch.expires_on - timezone.localdate()).days,
            "expires_on": alert.batch.expires_on, "acknowledged": alert.pk in acknowledged,
        }
        for alert in records
    ]}


@endpoint("POST")
def acknowledge(request, alert_id):
    alert = alert_rows(request.user).filter(pk=alert_id).first()
    if alert is None:
        raise WorkflowError("not_found", 404)
    AlertAcknowledgement.objects.get_or_create(actor=request.user, alert=alert)
    return {"id": alert.pk}


@endpoint("GET")
def reports(request, export=False):
    scope = workspace_locations(request.user, "reports")
    if not scope:
        raise WorkflowError("not_found", 404)
    balances = Balance.objects.filter(location_id__in=scope, quantity__gt=0)
    fields = (
        "location__name", "batch__medicine__code", "batch__medicine__name",
        "batch__medicine__unit", "bucket",
    )
    rows = balances.values(*fields).annotate(quantity=Sum("quantity")).order_by(
        "location__name", "batch__medicine__code", "bucket",
    )
    if not export:
        return {"rows": list(rows[:250]), "limited": rows.count() > 250}

    class CsvBuffer:
        def write(self, value):
            return value

    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    def stream():
        writer = csv.writer(CsvBuffer())
        yield writer.writerow(("Location", "Medicine code", "Medicine", "Unit", "Stock bucket", "Quantity"))
        for row in rows.iterator():
            yield writer.writerow([safe(row[field]) for field in (*fields, "quantity")])

    return StreamingHttpResponse(
        stream(), content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kdmc-stock.csv"'},
    )


@endpoint("GET")
def audit(request):
    location_ids = [
        posting.location_id for posting in active_postings(request.user)
        if posting.position == Position.AUDITOR
    ]
    if not location_ids:
        raise WorkflowError("not_found", 404)
    from apps.identity.access import tree
    from apps.organization.policy import within_scope

    nodes = tree()
    scope = [target for target in nodes if any(within_scope(nodes, str(root), target) for root in location_ids)]
    return {"rows": list(PostingEvent.objects.filter(location_id__in=scope).values(
        "id", "location__name", "actor__employee_code", "kind", "recorded_at", "entry_method",
    ).order_by("-recorded_at")[:250])}


@endpoint("POST")
def quality_action(request):
    data = body(request)
    location = own_location(request.user, data["location"], STOCK_STAFF)
    units = quantity(data["quantity"])
    reason = label(data, "reason", 120)
    batch_id = uuid(data["batch"])
    disposition = data["disposition"]
    if disposition not in (Bucket.QUARANTINE, Bucket.DAMAGED, Bucket.EXPIRED):
        raise WorkflowError("invalid_disposition")

    def apply(event):
        batch = locked_batches([batch_id]).get(batch_id)
        if batch is None or not Balance.objects.filter(location=location, batch=batch, bucket=Bucket.AVAILABLE).exists():
            raise WorkflowError("not_found", 404)
        if disposition == Bucket.EXPIRED and batch.expires_on > timezone.localdate():
            raise WorkflowError("batch_not_expired")
        deltas(event, [
            (location, batch, Bucket.AVAILABLE, -units),
            (location, batch, disposition, units),
        ])

    event = post(request.user, location, "stock_segregate", uuid(data["key"]), data, apply, reference=reason)
    return {"id": event.pk}


@endpoint("POST")
def recall_batch(request):
    data = body(request)
    location = own_location(request.user, data["location"], (Position.CDS,), kinds=(Location.Kind.CDS,))
    reason = label(data, "reason", 120)
    batch_id = uuid(data["batch"])

    def apply(event):
        batch = locked_batches([batch_id]).get(batch_id)
        if batch is None:
            raise WorkflowError("not_found", 404)
        if batch.recalled:
            raise WorkflowError("batch_already_recalled", 409)
        batch.recalled = True
        batch.save(update_fields=["recalled"])
        changes = []
        for row in Balance.objects.filter(batch=batch, bucket=Bucket.AVAILABLE, quantity__gt=0).select_related("location"):
            changes.extend([
                (row.location, batch, Bucket.AVAILABLE, -row.quantity),
                (row.location, batch, Bucket.RECALLED, row.quantity),
            ])
        if changes:
            deltas(event, changes)

    event = post(request.user, location, "batch_recall", uuid(data["key"]), data, apply, reference=reason)
    return {"id": event.pk}


@endpoint("POST")
def create_medicine(request):
    data = body(request)
    location = own_location(request.user, data["location"], (Position.CDS,), kinds=(Location.Kind.CDS,))
    code = label(data, "code", 40).upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{1,39}", code):
        raise WorkflowError("invalid_medicine_code")
    values = {
        "name": label(data, "name", 120), "strength": label(data, "strength", 60, required=False),
        "form": label(data, "form", 60), "unit": label(data, "unit", 40),
        "barcode": label(data, "barcode", 80, required=False) or None,
    }

    def apply(event):
        from django.db import IntegrityError, transaction

        try:
            with transaction.atomic():
                item = Medicine.objects.create(code=code, **values)
        except IntegrityError as error:
            raise WorkflowError("duplicate_catalog_code_or_barcode", 409) from error
        event.reference = str(item.pk)
        event.save(update_fields=["reference"])

    event = post(request.user, location, "catalog_create", uuid(data["key"]), data, apply)
    return {"id": event.reference}
