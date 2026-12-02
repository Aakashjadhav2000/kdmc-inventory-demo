import getpass
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.operations.demo import opening_stock
from apps.operations.models import Vendor
from apps.organization.models import Location, LocationGrant

from ...models import Employee, Position, Posting

LOCATIONS = (
    ("CDS", "Central Drug Store", Location.Kind.CDS, None),
    ("KDS", "Kalyan Drug Store", Location.Kind.DS, "CDS"),
    ("DDS", "Dombivali Drug Store", Location.Kind.DS, "CDS"),
    ("KUP", "Kalyan Demo UPHC", Location.Kind.UPHC, "KDS"),
    ("KRP", "Kalyan Demo RPHC", Location.Kind.RPHC, "KDS"),
    ("DUP", "Dombivali Demo UPHC", Location.Kind.UPHC, "DDS"),
    ("DRP", "Dombivali Demo RPHC", Location.Kind.RPHC, "DDS"),
    ("KHW", "Kalyan Demo HWC", Location.Kind.HWC, "KUP"),
    ("DHW", "Dombivali Demo HWC", Location.Kind.HWC, "DUP"),
)

# Existing demo codes are retained so prior stock and activity stay linked.
ADDITIONAL_CENTRES = (
    ("K", "Kalyan", "KDS", "UP", Location.Kind.UPHC, 4),
    ("K", "Kalyan", "KDS", "RP", Location.Kind.RPHC, 3),
    ("D", "Dombivali", "DDS", "UP", Location.Kind.UPHC, 5),
    ("D", "Dombivali", "DDS", "RP", Location.Kind.RPHC, 7),
)
CENTRES = tuple(
    (f"{prefix}{short}{number:02}", f"{city} Demo {kind} {number}", kind, parent)
    for prefix, city, parent, short, kind, total in ADDITIONAL_CENTRES
    for number in range(2, total + 1)
)
HWC_GROUPS = (
    ("KUP", "Kalyan", 2), ("KRP02", "Kalyan", 1), ("KUP03", "Kalyan", 3),
    ("DUP", "Dombivali", 2), ("DRP02", "Dombivali", 2), ("DUP04", "Dombivali", 3),
    ("DRP06", "Dombivali", 1),
)
ADDITIONAL_HWCS = tuple(
    (f"{parent}-H{number}", f"{city} Demo HWC {parent}-{number}", Location.Kind.HWC, parent)
    for parent, city, total in HWC_GROUPS
    for number in range(2 if parent in ("KUP", "DUP") else 1, total + 1)
)
LOCATIONS += CENTRES + ADDITIONAL_HWCS

ACCOUNTS = (
    ("CDS", Position.CDS, "CDS"),
    ("KALYAN-DS", Position.DS, "KDS"),
    ("DOMBIVALI-DS", Position.DS, "DDS"),
    *((code, Position.PHARMACIST, code) for code in ("KUP", "KRP", "DUP", "DRP", "KHW", "DHW")),
    ("CHIEF", Position.CHIEF, "CDS"),
    ("MO", Position.MO, "CDS"),
    ("MOH", Position.MOH, "CDS"),
    ("DEPUTY", Position.DEPUTY, "CDS"),
    ("JOINT", Position.JOINT, "CDS"),
    ("COMMISSIONER", Position.COMMISSIONER, "CDS"),
    ("ADMIN", Position.ADMIN, "CDS"),
    ("AUDITOR", Position.AUDITOR, "CDS"),
    *((f"VENDOR-{number}", Position.VENDOR, "CDS") for number in range(1, 4)),
)


ACCOUNTS += tuple((code, Position.PHARMACIST, code) for code, *_ in CENTRES + ADDITIONAL_HWCS)


def facility_code(code):
    prefix = {"UP": "UPHC", "RP": "RPHC", "HW": "HWC"}.get(code[1:3])
    if prefix is None:
        return code
    suffix = code[3:].replace("-H", "-HWC")
    return code[0] + prefix + suffix


class Command(BaseCommand):
    help = "Create synthetic KDMC facility and employee accounts in a local demo database."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.KDMC_DEMO:
            raise CommandError("Enable KDMC_DEMO only in a dedicated synthetic database.")
        password = os.environ.get("KDMC_DEMO_PASSWORD") or getpass.getpass("Demo password: ")
        if not password or len(password) > 128:
            raise CommandError("Supply a demo password of 1–128 characters.")

        locations = {}
        for code, name, kind, parent in LOCATIONS:
            new_code = facility_code(code)
            previous = Location.objects.filter(code=code).first() if new_code != code else None
            location, _ = (previous, False) if previous else Location.objects.get_or_create(
                code=new_code, defaults={"name": name, "kind": kind, "parent": locations.get(parent)},
            )
            parent_id = locations[parent].id if parent else None
            if (location.name, location.kind, location.parent_id) != (name, kind, parent_id):
                raise CommandError(f"Existing location {code} does not match the demo directory.")
            if previous:
                if Location.objects.filter(code=new_code).exists():
                    raise CommandError(f"Facility code {new_code} already exists.")
                location.code = new_code
                location.save(update_fields=("code",))
            locations[code] = location

        for suffix, position, location_code in ACCOUNTS:
            employee_code = f"DEMO-{facility_code(suffix)}" if position == Position.PHARMACIST else f"DEMO-{suffix}"
            old_code = f"DEMO-{suffix}"
            previous = Employee.objects.filter(employee_code=old_code).first() if old_code != employee_code else None
            employee, created = (previous, False) if previous else Employee.objects.get_or_create(employee_code=employee_code)
            if created:
                employee.set_password(password)
                employee.save(update_fields=("password",))
            else:
                # Never attach demo permissions to an unrelated existing employee.
                if not employee.postings.filter(position=position, location=locations[location_code]).exists():
                    raise CommandError(f"Existing employee {employee_code} is not the expected demo account.")
            if previous:
                if Employee.objects.filter(employee_code=employee_code).exists():
                    raise CommandError(f"Employee code {employee_code} already exists.")
                employee.employee_code = employee_code
                employee.save(update_fields=("employee_code",))
            Posting.objects.get_or_create(employee=employee, location=locations[location_code], position=position)
            if position == Position.VENDOR:
                Vendor.objects.get_or_create(employee=employee, defaults={"name": f"Synthetic Supplier {suffix[-1]}"})
            else:
                LocationGrant.objects.get_or_create(employee=employee, location=locations[location_code])
        opening_stock(Employee.objects.get(employee_code="DEMO-CDS"), locations)
        self.stdout.write(f"Demo directory ready with {len(ACCOUNTS)} employee IDs.")
