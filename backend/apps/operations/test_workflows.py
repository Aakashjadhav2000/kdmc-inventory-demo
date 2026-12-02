import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.identity.models import Employee, SessionEvent
from apps.organization.models import Location

from .models import Balance, Batch, Bucket, Medicine, Movement, PostingEvent, PurchaseOrder, Tender


@override_settings(
    KDMC_DEMO=True,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class WorkflowTests(TestCase):
    password = "fixture-only-password"

    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"KDMC_DEMO_PASSWORD": cls.password}):
            call_command("seed_demo", verbosity=0)
        cls.locations = {row.code: str(row.pk) for row in Location.objects.all()}
        cls.medicine = str(Medicine.objects.get(code="MED-001").pk)
        cls.batch = Batch.objects.get(medicine_id=cls.medicine)

    def client_for(self, code):
        client = Client(enforce_csrf_checks=True)
        csrf = client.get("/api/v1/session/").json()["csrf_token"]
        response = client.post(
            "/api/v1/session/sign-in/",
            {"employee_code": "DEMO-" + code, "password": self.password},
            content_type="application/json", HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(response.status_code, 200, response.content)
        client.defaults["HTTP_X_CSRFTOKEN"] = response.json()["csrf_token"]
        return client

    def send(self, client, route, expected=200, **values):
        values.setdefault("key", str(uuid4()))
        response = client.post("/api/v1/" + route, json.dumps(values), content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content[:500])
        return response.json()

    def stock(self, loc, bucket=Bucket.AVAILABLE):
        value = Balance.objects.filter(location_id=self.locations[loc], bucket=bucket, batch=self.batch).first()
        return value.quantity if value else 0

    def test_session_csrf_and_scope(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post("/api/v1/session/sign-in/").status_code, 403)
        client = self.client_for("KALYAN-DS")
        directory = client.get("/api/v1/locations/").json()["locations"]
        self.assertEqual(len(directory), 14)
        self.assertTrue(all(row["code"].startswith("K") for row in directory))
        for store, counts in (("KDS", (4, 3)), ("DDS", (5, 7))):
            centres = Location.objects.filter(parent__code=store)
            self.assertEqual(tuple(centres.filter(kind=kind).count() for kind in ("UPHC", "RPHC")), counts)
            self.assertEqual({row.children.count() for row in centres}, {0, 1, 2, 3})
        rows = client.get("/api/v1/inventory/").json()["rows"]
        self.assertEqual({row["location_id"] for row in rows}, {row["id"] for row in directory})
        self.assertEqual(client.get(f"/api/v1/patients/?location={self.locations['KUPHC']}").status_code, 404)
        self.send(client, "session/sign-out/")
        self.assertEqual(client.get("/api/v1/inventory/").status_code, 403)
        self.assertEqual(SessionEvent.objects.filter(employee__employee_code="DEMO-KALYAN-DS").count(), 2)

    def test_inventory_filters_before_pagination_and_preserves_scope(self):
        cds = self.client_for("CDS")
        regional = self.client_for("KALYAN-DS")
        base = "/api/v1/inventory/?page=1&item_code=med-001&bucket=available"
        result = cds.get(base).json()
        self.assertEqual({row["code"] for row in result["rows"]}, {"MED-001"})
        self.assertGreater(len({row["location_id"] for row in result["rows"]}), 1)
        self.assertNotIn("medicines", result)
        location = self.locations["DDS"]
        self.assertEqual(regional.get(base + "&location=" + location).json()["rows"], [])
        matching = cds.get(base + "&location=" + location).json()["rows"]
        self.assertEqual({row["location_id"] for row in matching}, {location})
        self.assertEqual(cds.get(base + "&expires_to=2000-01-01").json()["rows"], [])

    def test_medicine_suggestions_are_unique_and_scoped(self):
        cds = self.client_for("CDS")
        regional = self.client_for("KALYAN-DS")
        base = "/api/v1/inventory/?suggest=1&q=para"
        suggestions = cds.get(base).json()["suggestions"]
        self.assertEqual([row["code"] for row in suggestions], ["MED-001"])
        self.assertEqual(regional.get(base + "&location=" + self.locations["DDS"]).json()["suggestions"], [])
        self.assertEqual(cds.get("/api/v1/inventory/?suggest=1&q=p").json()["suggestions"], [])

    def test_command_report_counts_dispensing_and_limits_access(self):
        cds = self.client_for("CDS")
        commissioner = self.client_for("COMMISSIONER")
        clinic = self.client_for("KUPHC")
        location = self.locations["KUPHC"]
        patient = clinic.get(f"/api/v1/patients/?location={location}").json()["rows"][0]["id"]
        self.send(clinic, "dispense/", location=location, patient=patient,
                  lines=[{"medicine": self.medicine, "quantity": 3}])
        Batch.objects.filter(pk=self.batch.pk).update(expires_on=timezone.localdate())
        path = "/api/v1/reports/command/?medicine=MED-001"
        report = cds.get(path).json()
        row = next(row for row in report["rows"] if row["facility_id"] == location)
        self.assertEqual((row["dispensed"], row["expired"], row["available"]), (3, 27, 0))
        self.assertEqual(commissioner.get(path).status_code, 200)
        self.assertEqual(clinic.get(path).status_code, 404)
        self.assertTrue(report["chart_rows"])
        export = cds.get("/api/v1/reports/command.csv?medicine=MED-001")
        self.assertIn(b"MED-001", b"".join(export.streaming_content))

    def test_dispense_return_is_linked_idempotent_and_quarantined(self):
        clinic = self.client_for("KUPHC")
        location = self.locations["KUPHC"]
        patient = clinic.get(f"/api/v1/patients/?location={location}").json()["rows"][0]["id"]
        issue = self.send(clinic, "dispense/", location=location, patient=patient,
                          lines=[{"medicine": self.medicine, "quantity": 3}])
        path = f'dispenses/{issue["id"]}/return/'
        same_request = {"location": location, "reason": "All stock physically returned", "key": str(uuid4())}
        self.send(self.client_for("DUPHC"), path, 404, **same_request)
        returned = self.send(clinic, path, **same_request)
        self.assertEqual(self.send(clinic, path, **same_request), returned)
        self.send(clinic, path, 409, location=location, reason="Duplicate")
        self.assertEqual(self.stock("KUPHC"), 27)
        self.assertEqual(self.stock("KUPHC", Bucket.QUARANTINE), 3)
        self.assertTrue(clinic.get(f"/api/v1/dispenses/?location={location}").json()["rows"][0]["returned"])

    def test_linked_replenishment_from_child_and_partial_fulfillment(self):
        recipient = self.client_for("KHWC")
        facility = self.client_for("KUPHC")
        donor_code = "KUPHC-HWC2"
        donor = self.client_for(donor_code)
        site, child, target = (self.locations[code] for code in ("KUPHC", donor_code, "KHWC"))
        original = self.send(recipient, "requests/submit/", location=target, medicine=self.medicine,
                             quantity=35, reason="Replenish")
        request_id = original["id"]
        route = f"requests/{request_id}/transition/"
        lookup = facility.get(f"/api/v1/requests/{request_id}/sourcing/?location={site}").json()
        self.assertEqual(lookup["own"], 30)
        self.assertTrue(any(row["id"] == child and row["quantity"] >= 5 for row in lookup["options"]))
        self.send(facility, route, 409, location=site, action="approve", reserve_now=True, quantity=35)
        linked = self.send(facility, "requests/submit/", location=site, source=child,
                           medicine=self.medicine, quantity=5, reason="Cover shortage", related_request=request_id)
        donor_rows = donor.get("/api/v1/requests/").json()["rows"]
        self.assertEqual(donor_rows[0]["related_request"], request_id)
        donor_route = f'requests/{linked["id"]}/transition/'
        self.send(donor, donor_route, location=child, action="approve", reserve_now=True, quantity=5)
        self.send(donor, donor_route, location=child, action="dispatch", challan="DEMO-HWC-TRANSFER")
        self.assertEqual(self.stock("KUPHC"), 30)
        self.assertEqual(self.stock(donor_code, Bucket.TRANSIT), 5)
        self.send(facility, donor_route, location=site, action="receive", quantity=5)
        self.assertEqual(self.stock("KUPHC"), 35)
        self.assertEqual(self.stock(donor_code, Bucket.TRANSIT), 0)
        self.send(facility, route, location=site, action="approve", reserve_now=True, quantity=25,
                  remarks="Send available tranche first")
        self.send(facility, route, location=site, action="dispatch", challan="DEMO-TRANCHE")
        self.send(recipient, route, location=target, action="receive", quantity=25)
        balance = self.send(recipient, "requests/submit/", location=target, source=site,
                            medicine=self.medicine, quantity=10, reason="Remaining quantity", related_request=request_id)
        self.assertNotEqual(balance["id"], request_id)

    def test_transfer_scope_partial_and_idempotent_receipt(self):
        sender = self.client_for("KALYAN-DS")
        wrong_branch = self.client_for("DOMBIVALI-DS")
        receiver = self.client_for("KUPHC")
        row = self.send(receiver, "requests/submit/", location=self.locations["KUPHC"], medicine=self.medicine, quantity=15, reason="Monthly")
        route = f"requests/{row['id']}/transition/"
        self.send(wrong_branch, route, 404, location=self.locations["DDS"], action="approve", quantity=15)
        self.send(sender, route, location=self.locations["KDS"], action="approve", quantity=15)
        self.send(sender, route, location=self.locations["KDS"], action="reserve", batch=str(self.batch.pk))
        self.send(sender, route, location=self.locations["KDS"], action="dispatch", challan="TEST-001")
        self.assertEqual(self.stock("KDS"), 145)
        self.assertEqual(self.stock("KDS", Bucket.TRANSIT), 15)
        self.assertEqual(self.stock("KUPHC"), 30)
        details = {
            "location": self.locations["KUPHC"], "action": "receive", "quantity": 9, "held": 1,
            "remarks": "Five still in transit; one held", "key": str(uuid4()),
        }
        recorded = self.send(receiver, route, **details)
        self.assertEqual(self.send(receiver, route, **details), recorded)
        self.assertEqual(self.stock("KUPHC"), 39)
        self.assertEqual(self.stock("KUPHC", Bucket.QUARANTINE), 1)
        self.assertEqual(self.stock("KDS", Bucket.TRANSIT), 5)
        self.send(receiver, route, location=self.locations["KUPHC"], action="receive", quantity=5)
        self.assertEqual(self.stock("KDS", Bucket.TRANSIT), 0)
        self.assertEqual(self.stock("KUPHC"), 44)

    def test_dispense_requires_exact_facility_and_available_stock(self):
        client = self.client_for("KUPHC")
        location = self.locations["KUPHC"]
        patient = client.get(f"/api/v1/patients/?location={location}").json()["rows"][0]["id"]
        payload = {"location": location, "patient": patient, "lines": [{"medicine": self.medicine, "quantity": 5}], "key": str(uuid4())}
        result = self.send(client, "dispense/", **payload)
        self.assertEqual(result["amount_inr"], "0.00")
        self.assertEqual(self.send(client, "dispense/", **payload), result)
        self.assertEqual(self.stock("KUPHC"), 25)
        self.send(client, "dispense/", 409, **{**payload, "lines": [{"medicine": self.medicine, "quantity": 50}]})
        self.send(client, "dispense/", 404, **{**payload, "location": self.locations["KHWC"]})
        Batch.objects.filter(pk=self.batch.pk).update(recalled=True)
        self.send(client, "dispense/", 409, **{**payload, "key": str(uuid4())})
        self.assertEqual(self.stock("KUPHC"), 25)

    def test_expiry_alert_routes_and_isolated_acknowledgement(self):
        child = self.client_for("KUPHC")
        parent = self.client_for("KALYAN-DS")
        other = self.client_for("DOMBIVALI-DS")
        cds = self.client_for("CDS")
        chief = self.client_for("CHIEF")

        def matching(client, location):
            return [row for row in client.get("/api/v1/alerts/").json()["rows"] if row["batch"] == self.batch.lot and row["location"] == location]

        location = "Kalyan Demo UPHC"
        holder_alert = matching(child, location)[0]
        parent_alert = matching(parent, location)[0]
        self.assertNotEqual(holder_alert["id"], parent_alert["id"])
        self.assertEqual(matching(other, location), [])
        self.assertEqual(matching(cds, location), [])
        self.assertEqual(matching(chief, "Central Drug Store"), [])
        self.assertTrue(matching(cds, "Central Drug Store"))
        self.send(child, f"alerts/{parent_alert['id']}/acknowledge/", 404)
        self.send(child, f"alerts/{holder_alert['id']}/acknowledge/")
        self.assertTrue(matching(child, location)[0]["acknowledged"])
        self.assertFalse(matching(parent, location)[0]["acknowledged"])

    def test_procurement_sequence_and_delivery_stock_posting(self):
        cds = self.client_for("CDS")
        location = self.locations["CDS"]
        today = timezone.localdate()
        tender = self.send(
            cds, "procurement/tenders/", location=location, medicine=self.medicine, notice="TEST-NOTICE",
            quantity=12, opened_on=str(today - timedelta(days=7)), closes_on=str(today),
        )
        prefix = f"procurement/tenders/{tender['id']}/"
        self.send(cds, prefix + "transition/", 409, location=location, action="recommend", revision=1)
        vendors = cds.get("/api/v1/procurement/").json()["vendors"]
        for index, vendor in enumerate(vendors, start=1):
            bid = self.send(cds, prefix + "bids/", location=location, vendor=vendor["id"], price=str(index), revision=1, evidence="TEST-BID")
            self.send(cds, prefix + "transition/", location=location, action="qualify", revision=1, bid=bid["id"], eligible=True, remarks="Reviewed")
        self.send(cds, prefix + "transition/", location=location, action="recommend", revision=1)
        self.send(cds, prefix + "transition/", 409, location=location, action="order", revision=1)
        commissioner = self.client_for("COMMISSIONER")
        self.send(commissioner, prefix + "transition/", 404, location=location, action="approve", revision=1, step=0)
        for step, role in enumerate(("CHIEF", "MO", "MOH", "DEPUTY", "JOINT", "COMMISSIONER")):
            person = commissioner if role == "COMMISSIONER" else self.client_for(role)
            self.send(person, prefix + "transition/", location=location, action="approve", revision=1, step=step)
        self.send(cds, prefix + "transition/", location=location, action="order", revision=1)
        order = PurchaseOrder.objects.get(tender_id=tender["id"])
        self.assertEqual(order.price_inr, 1)
        self.assertEqual(order.tender.status, Tender.Status.ORDERED)
        wrong = self.client_for("VENDOR-2")
        winner = self.client_for("VENDOR-1")
        self.assertEqual(wrong.get("/api/v1/vendor/").json()["orders"], [])
        vendor_path = "/api/v1/vendor/bids/?category=completed"
        own_bids = winner.get(vendor_path).json()["rows"]
        self.assertEqual(len(own_bids), 1)
        self.assertEqual(own_bids[0]["stage"], "Purchase order issued")
        self.assertEqual(wrong.get(vendor_path).json()["rows"][0]["stage"], "Not selected")
        authority_path = "/api/v1/procurement/bids/?category=completed"
        self.assertEqual(len(commissioner.get(authority_path).json()["rows"]), 3)
        self.assertEqual(winner.get(authority_path).status_code, 404)
        payload = {
            "location": location, "quantity": 12, "lot": self.batch.lot, "manufacturer": self.batch.manufacturer,
            "manufactured_on": str(self.batch.manufactured_on), "expires_on": str(self.batch.expires_on), "challan": "TEST-PO",
        }
        route = f"vendor/orders/{order.pk}/deliveries/"
        self.send(wrong, route, 404, **payload)
        delivery = self.send(winner, route, **payload)
        self.assertEqual(self.stock("CDS"), 800)
        self.send(cds, f"procurement/deliveries/{delivery['id']}/verify/", location=location, accepted=10, held=2, remarks="Two held")
        self.assertEqual(self.stock("CDS"), 810)
        self.assertEqual(self.stock("CDS", Bucket.QUARANTINE), 2)


    def test_only_admin_creates_valid_child_and_cannot_dispense(self):
        admin = self.client_for("ADMIN")
        pharmacy = self.client_for("KUPHC")
        values = {
            "location": self.locations["CDS"], "code": "QA-HWC", "name": "Demo QA HWC",
            "kind": "HWC", "parent": self.locations["KUPHC"],
        }
        self.send(pharmacy, "administration/locations/", 404, **values)
        self.send(admin, "administration/locations/", 400, **{**values, "parent": self.locations["CDS"]})
        self.send(admin, "administration/locations/", **values)
        self.assertTrue(Location.objects.filter(code="QA-HWC", parent__code="KUPHC").exists())
        self.assertEqual(admin.get("/api/v1/inventory/").status_code, 404)


    def test_count_needs_parent_review_and_an_unchanged_ledger(self):
        pharmacy = self.client_for("KUPHC")
        parent = self.client_for("KALYAN-DS")
        sibling = self.client_for("DOMBIVALI-DS")
        data = {"location": self.locations["KUPHC"], "physical": 27, "batch": str(self.batch.pk), "reason": "Cycle count"}
        first = self.send(pharmacy, "counts/submit/", **data)
        route = f"counts/{first['id']}/decide/"
        self.send(sibling, route, 404, location=self.locations["DDS"], action="approve", remarks="Wrong branch")
        self.send(pharmacy, route, 404, location=self.locations["KUPHC"], action="approve", remarks="Own count")
        patient = pharmacy.get(f"/api/v1/patients/?location={data['location']}").json()["rows"][0]["id"]
        self.send(pharmacy, "dispense/", location=data["location"], patient=patient, lines=[
            {"medicine": self.medicine, "quantity": 1},
        ])
        self.send(parent, route, 409, location=self.locations["KDS"], action="approve", remarks="Stale count")
        latest = self.send(pharmacy, "counts/submit/", **data)
        self.send(parent, f"counts/{latest['id']}/decide/", location=self.locations["KDS"], action="approve", remarks="New count")
        self.assertEqual(self.stock("KUPHC"), 27)

    def test_stock_movement_is_immutable(self):
        movement = Movement.objects.first()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Movement.objects.filter(pk=movement.pk).update(delta=1000)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                Movement.objects.filter(pk=movement.pk).delete()
        self.assertEqual(Movement.objects.get(pk=movement.pk).delta, movement.delta)


@override_settings(KDMC_DEMO=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConcurrentStockTests(TransactionTestCase):
    def test_parallel_dispensing_does_not_oversell(self):
        with patch.dict(os.environ, {"KDMC_DEMO_PASSWORD": WorkflowTests.password}):
            call_command("seed_demo", verbosity=0)
        location = Location.objects.get(code="KUPHC")
        medicine = Medicine.objects.get(code="MED-001")
        actor = Employee.objects.get(employee_code="DEMO-KUPHC")
        client = Client()
        client.force_login(actor)
        patient = client.get(f"/api/v1/patients/?location={location.pk}").json()["rows"][0]["id"]
        barrier = Barrier(2, timeout=10)

        def attempt():
            close_old_connections()
            try:
                worker = Client()
                worker.force_login(actor)
                barrier.wait()
                response = worker.post("/api/v1/dispense/", {
                    "key": str(uuid4()), "location": str(location.pk), "patient": patient,
                    "lines": [{"medicine": str(medicine.pk), "quantity": 20}],
                }, content_type="application/json")
                return response.status_code
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            threads = [workers.submit(attempt) for _ in range(2)]
            self.assertEqual(sorted(thread.result(timeout=15) for thread in threads), [200, 409])

        balance = Balance.objects.get(location=location, batch__medicine=medicine, bucket=Bucket.AVAILABLE)
        self.assertEqual(balance.quantity, 10)
        self.assertEqual(PostingEvent.objects.filter(kind="dispense").count(), 1)
