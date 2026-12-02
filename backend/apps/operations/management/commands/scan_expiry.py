import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.db.models import Q

from apps.identity.access import tree
from apps.organization.models import Location
from apps.organization.policy import within_scope

from ...models import Balance, Batch
from ...stock import expiry_alerts


class Command(BaseCommand):
    help = "Refresh durable expiry alerts for stock-holding locations and their immediate parents."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Repeat the scan every five minutes.")

    def handle(self, *args, **options):
        while True:
            self.scan()
            if not options["watch"]:
                return
            close_old_connections()
            time.sleep(300)

    def scan(self):
        nodes = tree()
        batches = Batch.objects.filter(
            Q(balance__quantity__gt=0) | Q(expiryalert__resolved_at__isnull=True, expiryalert__isnull=False),
        ).values_list("pk", flat=True).distinct()
        count = 0
        for batch_id in batches.iterator():
            with transaction.atomic():
                batch = Batch.objects.select_for_update().get(pk=batch_id)
                locations = Balance.objects.filter(batch=batch).values_list("location_id", flat=True).distinct()
                for location in Location.objects.filter(pk__in=locations):
                    if within_scope(nodes, str(location.pk), str(location.pk)):
                        expiry_alerts(location, batch)
                        count += 1
        self.stdout.write(f"Refreshed {count} location and batch combinations.")
