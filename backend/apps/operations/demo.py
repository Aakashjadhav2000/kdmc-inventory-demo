from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

from django.utils import timezone

from .models import Batch, Bucket, Medicine, Movement, Patient
from .stock import deltas, locked_batches, post


def opening_stock(actor, locations):
    today = timezone.localdate()
    medicines = (
        ("MED-001", "Paracetamol", "500 mg", "Tablet", "tablet", "DEMO-BAR-001", 45),
        ("MED-002", "Oral Rehydration Salts", "WHO formula", "Sachet", "sachet", "DEMO-BAR-002", 190),
        ("MED-003", "Cetirizine", "10 mg", "Tablet", "tablet", "DEMO-BAR-003", 14),
        ("MED-004", "Sterile Gauze", "10 × 10 cm", "Pad", "pad", "DEMO-BAR-004", 365),
    )
    original = (("CDS", 800), ("KDS", 160), ("DDS", 175), ("KUP", 30), ("DUP", 28), ("KHW", 12))
    stocked_sites = set(Movement.objects.filter(balance__location__in=locations.values())
                        .values_list("balance__location_id", flat=True).distinct())
    empty_sites = sorted(set(locations) - {code for code, _ in original})
    for code, name, strength, form, unit, barcode, days in medicines:
        item, _ = Medicine.objects.get_or_create(
            code=code, defaults={"name": name, "strength": strength, "form": form, "unit": unit, "barcode": barcode},
        )
        batch, _ = Batch.objects.get_or_create(
            medicine=item, manufacturer="Synthetic Manufacturer", lot="DEMO-" + code[-3:],
            defaults={"manufactured_on": today - timedelta(days=40), "expires_on": today + timedelta(days=days)},
        )
        extra = tuple(
            (loc_code, 5 + index % 8 + int(code[-1]))
            for index, loc_code in enumerate(empty_sites)
            if locations[loc_code].pk not in stocked_sites and code in ("MED-001", "MED-002")
        )
        for loc_code, count in original + extra:
            location = locations[loc_code]
            key = uuid5(NAMESPACE_URL, f"kdmc.demo.opening.{loc_code}.{code}")

            def apply(event, batch_id=batch.pk, target=location, amount=count):
                locked = locked_batches([batch_id])[batch_id]
                deltas(event, [(target, locked, Bucket.AVAILABLE, amount)])

            post(actor, location, "demo_opening_stock", key, {"item": code, "location": loc_code}, apply)
    Patient.objects.get_or_create(
        location=locations["KUP"], identity_reference="DEMO-PATIENT-001",
        defaults={"actor": actor, "name": "Demo Patient One", "contact": "DEMO-001"},
    )
