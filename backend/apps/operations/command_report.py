import csv
from collections import defaultdict
from datetime import date, timedelta

from django.db.models import Q, Sum
from django.http import StreamingHttpResponse
from django.utils import timezone

from apps.identity.access import workspace_locations
from apps.organization.models import Location

from .http import endpoint, uuid
from .models import Balance, Bucket, Movement
from .stock import WorkflowError


class CsvBuffer:
    def write(self, value):
        return value


def csv_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@endpoint("GET")
def command_report(request, export=False):
    scope = workspace_locations(request.user, "command_report")
    if not scope:
        raise WorkflowError("not_found", 404)
    today = timezone.localdate()
    args = request.GET
    start = date.fromisoformat(args["start"]) if args.get("start") else today - timedelta(days=29)
    end = date.fromisoformat(args["end"]) if args.get("end") else today
    if end < start or end > today or (end - start).days > 365 or start < date(2000, 1, 1):
        raise WorkflowError("invalid_date_range")
    days = (end - start).days + 1
    prior = start - timedelta(days=days)

    directory = {row.pk: row for row in Location.objects.filter(pk__in=scope)}
    regions = {}
    for site in directory.values():
        node = site
        while node.kind not in (Location.Kind.CDS, Location.Kind.DS) and node.parent_id in directory:
            node = directory[node.parent_id]
        regions[site.pk] = node
    selected = set(directory)
    if args.get("region"):
        region = uuid(args["region"])
        selected = {site for site in selected if regions[site].pk == region}
    if args.get("facility"):
        selected &= {uuid(args["facility"])}

    term = args.get("medicine", "").strip()[:100]
    stock = Balance.objects.filter(location_id__in=selected)
    if term:
        stock = stock.filter(Q(batch__medicine__code__iexact=term) | Q(batch__medicine__name__icontains=term))
    dimensions = ("location_id", "batch__medicine__code", "batch__medicine__name", "batch__medicine__unit")
    physical = ~Q(bucket=Bucket.TRANSIT)
    stock_totals = stock.filter(quantity__gt=0).order_by().values(*dimensions).annotate(
        on_hand=Sum("quantity", filter=physical, default=0),
        available=Sum("quantity", filter=Q(bucket=Bucket.AVAILABLE, batch__expires_on__gt=today,
                                            batch__recalled=False, batch__medicine__active=True), default=0),
        expired=Sum("quantity", filter=physical & Q(batch__expires_on__lte=today), default=0),
        expiring=Sum("quantity", filter=physical & Q(batch__expires_on__gt=today,
                                                    batch__expires_on__lte=today + timedelta(days=30)), default=0),
    )
    date_field = "event__recorded_at__date"
    issued = Movement.objects.filter(
        balance__in=stock, event__kind="dispense", delta__lt=0,
        **{date_field + "__range": (prior, end)},
    ).order_by().values(*("balance__" + key for key in dimensions)).annotate(
        current=Sum("delta", filter=Q(**{date_field + "__gte": start}), default=0),
        previous=Sum("delta", filter=Q(**{date_field + "__lt": start}), default=0),
    )
    totals = defaultdict(lambda: {"on_hand": 0, "available": 0, "expired": 0, "expiring": 0,
                                  "dispensed": 0, "previous": 0})
    for row in stock_totals.iterator():
        key = tuple(row[field] for field in dimensions)
        totals[key].update({field: row[field] for field in ("on_hand", "available", "expired", "expiring")})
    for row in issued.iterator():
        key = tuple(row["balance__" + field] for field in dimensions)
        totals[key].update(dispensed=-row["current"], previous=-row["previous"])

    flags = args.get("flag", "")
    rows = []
    for (site_id, code, name, unit), counts in totals.items():
        if not any(counts.values()):
            continue
        site = directory[site_id]
        tags = []
        if counts["expired"]:
            tags.append("Expired stock")
        if counts["expiring"]:
            tags.append("Expires within 30 days")
        if site.kind in (Location.Kind.UPHC, Location.Kind.RPHC, Location.Kind.HWC):
            if counts["available"] and not counts["dispensed"]:
                tags.append("No dispensing recorded")
            if counts["previous"] and counts["dispensed"] >= 2 * counts["previous"] and counts["dispensed"] - counts["previous"] >= 10:
                tags.append("Higher dispensing")
            if counts["dispensed"] and not counts["available"]:
                tags.append("No usable stock")
        if flags and flags not in tags:
            continue
        rows.append({"facility_id": site_id, "facility": site.name, "region_id": regions[site_id].pk,
                     "region": regions[site_id].name, "code": code, "medicine": name, "unit": unit,
                     **counts, "flags": tags})

    sort_key = args.get("sort", "dispensed")
    if sort_key not in ("dispensed", "expired", "expiring", "available"):
        raise WorkflowError("invalid_sort")
    rows.sort(key=lambda row: (-row[sort_key], row["code"], row["facility"], str(row["facility_id"])))
    if export:
        keys = ("region", "facility", "code", "medicine", "unit", "dispensed", "previous", "on_hand",
                "available", "expired", "expiring", "flags")
        writer = csv.writer(CsvBuffer())

        def stream():
            yield writer.writerow(("Region", "Facility", "Medicine code", "Medicine", "Unit",
                                   "Dispensed", "Prior period", "On hand", "Usable", "Expired on hand",
                                   "Expires within 30 days", "Review flags", "Dispensing from",
                                   "Dispensing through", "Stock as of"))
            for row in rows:
                yield writer.writerow([*(csv_value(", ".join(row[k]) if k == "flags" else row[k])
                                         for k in keys), start, end, today])

        return StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8",
                                     headers={"Content-Disposition": 'attachment; filename="kdmc-command-report.csv"'})

    page = max(1, int(args.get("page", "1")))
    offset = (page - 1) * 50
    single_medicine = len({row["code"] for row in rows}) == 1
    by_facility = {}
    for row in rows:
        site = by_facility.setdefault(row["facility_id"], {
            key: row[key] for key in ("facility_id", "facility", "region_id", "region")
        })
        for metric, increment in (
            ("stocked", int(row["on_hand"] > 0)),
            ("used", int(row["dispensed"] > 0)),
            ("expired_lines", int(row["expired"] > 0)),
            ("expiring_lines", int(row["expiring"] > 0)),
            ("dispensed", row["dispensed"] if single_medicine else 0),
            ("expired", row["expired"] if single_medicine else 0),
        ):
            site[metric] = site.get(metric, 0) + increment

    return {
        "rows": rows[offset:offset + 50], "total": len(rows),
        "chart_rows": list(by_facility.values()),
        "chart_unit": rows[0]["unit"] if single_medicine else "",
        "as_of": today, "start": start, "end": end,
        "facilities": [{"id": site.pk, "name": site.name, "region": regions[site.pk].pk}
                       for site in sorted(directory.values(), key=lambda location: location.name)],
        "regions": [{"id": region.pk, "name": region.name}
                    for region in sorted(set(regions.values()), key=lambda location: location.name)],
    }
