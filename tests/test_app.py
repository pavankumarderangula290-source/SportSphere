"""Comprehensive unit & integration test suite for SportSphere."""

import os
import tempfile
import unittest

from app import create_app


class SportSphereTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_sportsphere.db")
        self.app = create_app(
            "testing",
            config_overrides={
                "LOCAL_DB_PATH": self.db_path,
                "STORAGE_BACKEND": "local",
                "SEED_DEMO_DATA": True,
            },
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, email: str, password: str):
        return self.client.post(
            "/login",
            data={"email": email, "password": password},
            follow_redirects=False,
        )

    def test_health_and_event_listing(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["storage_backend"], "local")

        ev_resp = self.client.get("/api/events?sport=Football")
        self.assertEqual(ev_resp.status_code, 200)
        events = ev_resp.get_json()["events"]
        self.assertGreaterEqual(len(events), 1)
        self.assertEqual(events[0]["sport"], "Football")

    def test_rbac_enforcement_across_roles(self):
        # Unauthenticated access to admin API -> 401
        self.assertEqual(self.client.get("/api/metrics").status_code, 401)

        # Attendee cannot access organizer or admin endpoints -> 403
        self._login("attendee@sportsphere.cloud", "Attendee@123")
        self.assertEqual(self.client.get("/organizer/").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 403)
        self.assertEqual(self.client.get("/api/metrics").status_code, 403)

        # Organizer can access organizer studio, not admin command center
        self.client.post("/logout")
        self._login("organizer@sportsphere.cloud", "Organizer@123")
        self.assertEqual(self.client.get("/organizer/").status_code, 200)
        self.assertEqual(self.client.get("/admin/").status_code, 403)

        # Admin can access admin dashboard and metrics API
        self.client.post("/logout")
        self._login("admin@sportsphere.cloud", "Admin@123")
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        metrics_resp = self.client.get("/api/metrics")
        self.assertEqual(metrics_resp.status_code, 200)
        self.assertIn("http", metrics_resp.get_json())

    def test_atomic_booking_cancellation_and_sns_dispatch(self):
        self._login("attendee@sportsphere.cloud", "Attendee@123")

        before_event = self.client.get("/api/events/EVT-NBAX99").get_json()["event"]
        before_vip = before_event["tiers"]["VIP"]["available"]

        # Book 2 VIP tickets
        book_resp = self.client.post(
            "/api/bookings",
            json={"event_id": "EVT-NBAX99", "tier": "VIP", "quantity": 2},
        )
        self.assertEqual(book_resp.status_code, 201)
        booking = book_resp.get_json()["booking"]
        self.assertEqual(booking["status"], "confirmed")
        self.assertEqual(booking["quantity"], 2)

        after_book_event = self.client.get("/api/events/EVT-NBAX99").get_json()["event"]
        self.assertEqual(after_book_event["tiers"]["VIP"]["available"], before_vip - 2)

        # Cancel booking and verify seats restored
        cancel_resp = self.client.post(f"/api/bookings/{booking['booking_id']}/cancel")
        self.assertEqual(cancel_resp.status_code, 200)
        self.assertEqual(cancel_resp.get_json()["booking"]["status"], "cancelled")

        after_cancel_event = self.client.get("/api/events/EVT-NBAX99").get_json()["event"]
        self.assertEqual(after_cancel_event["tiers"]["VIP"]["available"], before_vip)

        # Verify SNS message log recorded the confirmation and cancellation
        self.client.post("/logout")
        self._login("admin@sportsphere.cloud", "Admin@123")
        sns_resp = self.client.get("/api/sns/logs")
        self.assertEqual(sns_resp.status_code, 200)
        subjects = [m["subject"] for m in sns_resp.get_json()["messages"]]
        self.assertTrue(any(booking["booking_code"] in s for s in subjects))

    def test_organizer_create_event_and_checkin(self):
        self._login("organizer@sportsphere.cloud", "Organizer@123")
        create_resp = self.client.post(
            "/organizer/events/create",
            data={
                "title": "Spring Cup Athletics",
                "sport": "Athletics",
                "venue": "Metro Track",
                "city": "Austin, TX",
                "event_date": "2027-01-15 15:00",
                "description": "Track invitational",
                "vip_capacity": "10",
                "vip_price": "150",
                "premium_capacity": "20",
                "premium_price": "80",
                "standard_capacity": "30",
                "standard_price": "35",
            },
            follow_redirects=False,
        )
        self.assertEqual(create_resp.status_code, 302)

        # Check in seeded demo pass SSP-8492A1
        checkin_resp = self.client.post(
            "/organizer/checkin",
            data={"booking_code": "SSP-8492A1"},
            follow_redirects=True,
        )
        self.assertEqual(checkin_resp.status_code, 200)
        self.assertIn(b"Checked in", checkin_resp.data)

    def test_register_and_iam_audit_endpoint(self):
        reg_resp = self.client.post(
            "/register",
            data={
                "name": "Sam Taylor",
                "email": "sam.taylor@example.com",
                "password": "StrongPassword1",
                "role": "attendee",
            },
            follow_redirects=False,
        )
        self.assertEqual(reg_resp.status_code, 302)

        self.client.post("/logout")
        self._login("admin@sportsphere.cloud", "Admin@123")
        iam_resp = self.client.get("/api/iam-audit")
        self.assertEqual(iam_resp.status_code, 200)
        iam_data = iam_resp.get_json()
        self.assertGreaterEqual(iam_data["score"], 90)
        self.assertEqual(iam_data["status"], "compliant")


if __name__ == "__main__":
    unittest.main()
