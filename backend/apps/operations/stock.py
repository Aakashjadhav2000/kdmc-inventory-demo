import hashlib
import json

from django.db import transaction
from django.utils import timezone

from .models import Balance, Batch, Bucket, ExpiryAlert, Movement, PostingEvent


class WorkflowError(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def usable(batch):
    return (
        not batch.recalled and batch.medicine.active
        and batch.expires_on > timezone.localdate()
    )


def locked_batches(ids):
    return {
        batch.pk: batch for batch in Batch.objects.filter(pk__in=ids).order_by("pk")
        .select_related("medicine").select_for_update(of=("self",))
    }


def expiry_alerts(location, batch):
    """Called in the same transaction as a movement and by the scheduled scanner."""
    quantity_present = Balance.objects.filter(
        location=location, batch=batch, quantity__gt=0,
    ).exclude(bucket=Bucket.TRANSIT).exists()
    existing = ExpiryAlert.objects.filter(location=location, batch=batch, resolved_at__isnull=True)
    if not quantity_present:
        existing.update(resolved_at=timezone.now())
        return
    days = (batch.expires_on - timezone.localdate()).days
    threshold = next((days_left for days_left in (0, 7, 30, 60, 90) if days <= days_left), None)
    if threshold is None:
        return
    recipients = [location.pk]
    if location.parent_id:
        recipients.append(location.parent_id)
    existing.exclude(recipient_id__in=recipients).update(resolved_at=timezone.now())
    for recipient in recipients:
        alert, created = ExpiryAlert.objects.get_or_create(
            location=location, batch=batch, recipient_id=recipient, threshold=threshold,
        )
        if not created and alert.resolved_at:
            alert.resolved_at = None
            alert.save(update_fields=["resolved_at"])


def deltas(event, changes):
    """Apply one delta per location, batch and bucket under the caller's batch locks."""
    for location, batch, bucket, delta in sorted(
        changes, key=lambda change: (change[0].pk, change[1].pk, change[2]),
    ):
        balance, _ = Balance.objects.select_for_update().get_or_create(
            location=location, batch=batch, bucket=bucket,
        )
        resulting_quantity = balance.quantity + delta
        if resulting_quantity < 0:
            raise WorkflowError("insufficient_stock", 409)
        balance.quantity = resulting_quantity
        balance.save(update_fields=["quantity"])
        Movement.objects.create(
            event=event, balance=balance, delta=delta, resulting_quantity=resulting_quantity,
        )

    for location, batch in {(location, batch) for location, batch, _, _ in changes}:
        expiry_alerts(location, batch)


@transaction.atomic
def post(actor, location, kind, key, payload, apply, *, reference="", entry_method="manual"):
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(),
    ).hexdigest()
    event, created = PostingEvent.objects.get_or_create(
        actor=actor, key=key, defaults={
            "location": location, "kind": kind, "reference": reference,
            "payload_hash": digest, "entry_method": entry_method,
        },
    )
    if not created:
        if (event.location_id, event.kind, event.payload_hash) != (location.pk, kind, digest):
            raise WorkflowError("idempotency_conflict", 409)
    else:
        apply(event)
    return event
