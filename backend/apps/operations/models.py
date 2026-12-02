import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.organization.models import Location


class Medicine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    strength = models.CharField(max_length=60, blank=True)
    form = models.CharField(max_length=60)
    unit = models.CharField(max_length=40)
    barcode = models.CharField(max_length=80, unique=True, null=True, blank=True)
    active = models.BooleanField(default=True)


class Batch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT)
    lot = models.CharField(max_length=80)
    manufacturer = models.CharField(max_length=120)
    manufactured_on = models.DateField()
    expires_on = models.DateField()
    recalled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("medicine", "manufacturer", "lot"), name="unique_manufactured_batch"),
            models.CheckConstraint(condition=Q(manufactured_on__lt=F("expires_on")), name="batch_date_order"),
        ]


class Bucket(models.TextChoices):
    AVAILABLE = "available", "Available"
    RESERVED = "reserved", "Reserved"
    QUARANTINE = "quarantine", "Quarantine"
    TRANSIT = "transit", "In transit"
    DAMAGED = "damaged", "Damaged"
    EXPIRED = "expired", "Expired"
    RECALLED = "recalled", "Recalled"


class Balance(models.Model):
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    bucket = models.CharField(max_length=12, choices=Bucket)
    quantity = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("location", "batch", "bucket"), name="unique_stock_balance"),
        ]


class PostingEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    kind = models.CharField(max_length=32)
    reference = models.CharField(max_length=120)
    key = models.UUIDField()
    payload_hash = models.CharField(max_length=64)
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)
    entry_method = models.CharField(max_length=8, default="manual")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("actor", "key"), name="unique_actor_posting_key"),
        ]


class Movement(models.Model):
    event = models.ForeignKey(PostingEvent, related_name="movements", on_delete=models.PROTECT)
    balance = models.ForeignKey(Balance, on_delete=models.PROTECT)
    delta = models.BigIntegerField()
    resulting_quantity = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(delta=0), name="movement_nonzero")]


class Patient(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    contact = models.CharField(max_length=24, blank=True)
    identity_reference = models.CharField(max_length=32, blank=True)
    exception_reason = models.CharField(max_length=160, blank=True)
    registered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("location", "identity_reference"),
                condition=~Q(identity_reference=""), name="unique_synthetic_identity_per_site",
            ),
        ]


class Dispense(models.Model):
    event = models.OneToOneField(PostingEvent, primary_key=True, on_delete=models.PROTECT)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT)
    prescription_reference = models.CharField(max_length=80, blank=True)


class StockRequest(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        RETURNED = "returned", "Returned"
        RESERVED = "reserved", "Reserved"
        TRANSIT = "transit", "In transit"
        PARTIAL = "partial", "Partially received"
        COMPLETE = "complete", "Complete"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    destination = models.ForeignKey(Location, related_name="+", on_delete=models.PROTECT)
    source = models.ForeignKey(Location, related_name="+", on_delete=models.PROTECT)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    related_request = models.ForeignKey("self", null=True, related_name="followups", on_delete=models.PROTECT)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT)
    requested = models.PositiveIntegerField()
    approved = models.PositiveIntegerField(default=0)
    received = models.PositiveIntegerField(default=0)
    reason = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=Status, default=Status.SUBMITTED)
    batch = models.ForeignKey(Batch, null=True, on_delete=models.PROTECT)
    dispatch_actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.PROTECT)
    challan = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(source=F("destination")), name="request_distinct_endpoints"),
            models.CheckConstraint(condition=Q(requested__gt=0, approved__lte=F("requested"), received__lte=F("approved")), name="request_quantity_order"),
        ]


class RequestAction(models.Model):
    request = models.ForeignKey(StockRequest, on_delete=models.PROTECT, related_name="actions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=24)
    remarks = models.CharField(max_length=200, blank=True)
    event = models.ForeignKey(PostingEvent, null=True, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)


class ExpiryAlert(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.ForeignKey(Location, related_name="+", on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    recipient = models.ForeignKey(Location, related_name="+", on_delete=models.PROTECT)
    threshold = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("location", "batch", "recipient", "threshold"), name="unique_expiry_recipient_rule"),
        ]


class AlertAcknowledgement(models.Model):
    alert = models.ForeignKey(ExpiryAlert, related_name="acknowledgements", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    acknowledged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("alert", "actor"), name="unique_alert_acknowledgement")]


class Vendor(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=120, unique=True)


class Tender(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open for bids"
        REVIEW = "review", "In approval"
        RETURNED = "returned", "Returned"
        REJECTED = "rejected", "Rejected"
        APPROVED = "approved", "Authorized"
        ORDERED = "ordered", "Purchase order issued"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT)
    demand = models.ForeignKey(StockRequest, null=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    notice = models.CharField(max_length=120)
    closes_on = models.DateField()
    opened_on = models.DateField()
    status = models.CharField(max_length=12, choices=Status, default=Status.OPEN)
    revision = models.PositiveIntegerField(default=1)
    step = models.PositiveSmallIntegerField(default=0)
    recommendation = models.ForeignKey("Bid", null=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)


class Bid(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tender = models.ForeignKey(Tender, on_delete=models.PROTECT, related_name="bids")
    revision = models.PositiveIntegerField()
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT)
    price_inr = models.DecimalField(max_digits=12, decimal_places=2)
    evidence = models.CharField(max_length=120)
    eligible = models.BooleanField(default=False)
    qualification_reason = models.CharField(max_length=200, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("tender", "revision", "vendor"), name="one_bid_per_vendor_revision"),
            models.CheckConstraint(condition=Q(price_inr__gt=0), name="positive_bid_price"),
        ]


class TenderDecision(models.Model):
    tender = models.ForeignKey(Tender, on_delete=models.PROTECT, related_name="decisions")
    revision = models.PositiveIntegerField()
    step = models.PositiveSmallIntegerField()
    position = models.CharField(max_length=16)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=16)
    remarks = models.CharField(max_length=200, blank=True)
    event = models.OneToOneField(PostingEvent, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("tender", "revision", "step"), name="single_decision_per_approval_step"),
        ]


class PurchaseOrder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tender = models.OneToOneField(Tender, on_delete=models.PROTECT)
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT)
    price_inr = models.DecimalField(max_digits=12, decimal_places=2)
    event = models.OneToOneField(PostingEvent, on_delete=models.PROTECT)
    issued_at = models.DateTimeField(auto_now_add=True)


class Delivery(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Awaiting verification"
        VERIFIED = "verified", "Verified"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(PurchaseOrder, related_name="deliveries", on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, null=True, on_delete=models.PROTECT)
    lot = models.CharField(max_length=80)
    manufacturer = models.CharField(max_length=120)
    manufactured_on = models.DateField()
    expires_on = models.DateField()
    quantity = models.PositiveIntegerField()
    accepted = models.PositiveIntegerField(default=0)
    held = models.PositiveIntegerField(default=0)
    challan = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=Status, default=Status.SUBMITTED)
    submitted = models.OneToOneField(PostingEvent, on_delete=models.PROTECT, related_name="+")
    inspected = models.OneToOneField(PostingEvent, on_delete=models.PROTECT, related_name="+", null=True)
    inspection_remarks = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("order", "challan"), name="unique_order_challan"),
            models.CheckConstraint(condition=Q(quantity__gt=0, accepted__lte=F("quantity") - F("held")), name="valid_delivery_quantities"),
        ]


class StockCount(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        POSTED = "posted", "Posted"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    submitted = models.OneToOneField(PostingEvent, related_name="+", on_delete=models.PROTECT)
    decision = models.OneToOneField(PostingEvent, related_name="+", null=True, on_delete=models.PROTECT)
    expected = models.PositiveBigIntegerField()
    physical = models.PositiveBigIntegerField()
    snapshot_movement_id = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)


class DispenseReturn(models.Model):
    dispense = models.OneToOneField(Dispense, related_name="stock_return", on_delete=models.PROTECT)
    event = models.OneToOneField(PostingEvent, on_delete=models.PROTECT)
    reason = models.CharField(max_length=240)
