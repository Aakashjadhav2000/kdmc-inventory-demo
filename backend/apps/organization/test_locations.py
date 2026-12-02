from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Location, LocationGrant


class LocationDirectoryTests(TestCase):
    """Scoped directory checks for AUTH-002, AUTH-003 and SEC-004."""

    url = "/api/v1/locations/"

    @classmethod
    def setUpTestData(cls):
        cls.employee = get_user_model().objects.create_user("SYNTH-001")
        cls.root = Location.objects.create(code="DEMO-CDS", name="Demo CDS", kind="CDS")
        cls.branch = Location.objects.create(
            code="DEMO-KAL", name="Demo Kalyan", kind="DS", parent=cls.root
        )
        cls.other = Location.objects.create(
            code="DEMO-DOM", name="Demo Dombivali", kind="DS", parent=cls.root
        )
        cls.clinic = Location.objects.create(
            code="DEMO-UPHC", name="Demo clinic", kind="UPHC", parent=cls.branch
        )
        cls.hwc = Location.objects.create(
            code="DEMO-HWC", name="Demo HWC", kind="HWC", parent=cls.clinic
        )
        cls.grant = LocationGrant.objects.create(employee=cls.employee, location=cls.branch)

    def setUp(self):
        self.client.force_login(self.employee)

    def test_anonymous_request_is_denied(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_list_only_contains_granted_branch_and_descendants(self):
        response = self.client.get(self.url, {"scope": str(self.root.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        locations = {item["code"]: item for item in response.json()["locations"]}
        self.assertEqual(set(locations), {"DEMO-KAL", "DEMO-UPHC", "DEMO-HWC"})
        self.assertIsNone(locations["DEMO-KAL"]["parent_id"])

    def test_detail_hides_sibling_ancestor_and_unknown_id(self):
        self.assertEqual(self.client.get(f"{self.url}{self.hwc.pk}/").status_code, 200)
        for location_id in (self.other.pk, self.root.pk, uuid4()):
            with self.subTest(location_id=location_id):
                response = self.client.get(f"{self.url}{location_id}/")
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {"error": "not_found"})

    def test_inactive_ancestor_hides_descendants(self):
        Location.objects.filter(pk=self.clinic.pk).update(active=False)
        self.assertEqual(self.client.get(f"{self.url}{self.hwc.pk}/").status_code, 404)

    def test_invalid_hierarchy_edge_is_denied(self):
        Location.objects.filter(pk=self.clinic.pk).update(parent=self.root)
        self.assertEqual(self.client.get(f"{self.url}{self.hwc.pk}/").status_code, 404)

    def test_revoking_grant_takes_effect_on_existing_session(self):
        LocationGrant.objects.filter(pk=self.grant.pk).update(active=False)
        self.assertEqual(self.client.get(self.url).json(), {"locations": []})

    def test_deactivating_employee_denies_existing_session(self):
        get_user_model().objects.filter(pk=self.employee.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_directory_does_not_accept_writes(self):
        self.assertEqual(self.client.post(self.url, {"name": "Changed"}).status_code, 405)
