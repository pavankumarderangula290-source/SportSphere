"""Unit & integration test suite for SportSphere (2D Seats, Payment, Admin Shows/Bookings, Logo & Images, Moto)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.services.aws_client import reset_moto_state


class SportSphereTestCase(unittest.TestCase):
    def setUp(self):
        reset_moto_state()
        self.app = create_app(
            "testing",
            config_overrides={
                "USE_LOCAL_MOCK": True,
                "SEED_DEMO_DATA": True,
            },
        )
        self.client = self.app.test_client()

    def tearDown(self):
        reset_moto_state()

    def _login(self, email: str, password: str):
        return self.client.post(
            "/login",
            data={"email": email, "password": password},
            follow_redirects=False,
        )

    def test_logo_images_city_and_categories(self):
        # Verify official SVG logo, all 5 real stadium images, and highlights MP4 video
        for asset in (
            "/static/images/logo.svg",
            "/static/images/cricket.png",
            "/static/images/football.png",
            "/static/images/kabaddi.png",
            "/static/images/tennis.png",
            "/static/images/motorsport.png",
            "/static/videos/match_highlights.mp4",
        ):
            r = self.client.get(asset)
            self.assertEqual(r.status_code, 200, msg=f"Missing asset: {asset}")
            r.close()

        # Verify home dashboard moving banner, official YouTube highlights, INR currency & mobile drawer
        home = self.client.get("/?city=Mumbai&sport=Cricket")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"logo.svg", home.data)
        self.assertIn(b"cricket.png", home.data)
        self.assertIn(b"showsCarousel", home.data)
        self.assertIn(b"ytHighlightsFrame", home.data)
        self.assertIn(b"youtube.com/embed/U5R6tpHSyLk", home.data)
        self.assertIn(b"Book Ticket", home.data)
        self.assertNotIn(b"Select 2D", home.data)
        self.assertIn(b"mobileNavDrawer", home.data)
        self.assertIn(b"mobileBottomNav", home.data)
        self.assertIn(b"bg-white text-black", home.data)
        self.assertIn(b"sportSphereSplash", home.data)
        self.assertIn(b"splashSkipBtn", home.data)
        self.assertIn(b"ssArchDraw", home.data)
        self.assertIn(b"Plus Jakarta Sans", home.data)
        self.assertIn("₹".encode("utf-8"), home.data)
        self.assertIn(b"Mumbai Titans", home.data)

        # Verify real login page renders
        login_page = self.client.get("/login")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b"Official Stadium Pass", login_page.data)

    def test_health_and_rbac_portals(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.get_json()["aws"]["healthy"])

        self._login("attendee@sportsphere.cloud", "Attendee@123")
        self.assertEqual(self.client.get("/my-tickets").status_code, 200)
        self.assertEqual(self.client.get("/organizer").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 403)
        self.assertEqual(self.client.get("/admin/shows").status_code, 403)
        self.assertEqual(self.client.get("/admin/bookings").status_code, 403)

        self.client.post("/logout")
        self._login("organizer@sportsphere.cloud", "Organizer@123")
        self.assertEqual(self.client.get("/organizer").status_code, 200)
        self.assertEqual(self.client.get("/admin/shows").status_code, 403)

        self.client.post("/logout")
        self._login("admin@sportsphere.cloud", "Admin@123")
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(self.client.get("/admin/shows").status_code, 200)
        self.assertEqual(self.client.get("/admin/bookings").status_code, 200)

    def test_2d_seat_checkout_payment_qr_and_conflict(self):
        self._login("attendee@sportsphere.cloud", "Attendee@123")

        # Real stadium sector map renders on event detail with mobile sticky bar
        detail = self.client.get("/events/EVT-UCL2026")
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"seatMapGrid", detail.data)
        self.assertIn(b"sector-block", detail.data)
        self.assertIn(b"mobileStickyBtn", detail.data)
        self.assertIn(b"VIP HOSPITALITY SOUTH", detail.data)

        # Checkout payment page renders INR subtotal, convenience fee, and GST
        checkout = self.client.post(
            "/events/EVT-UCL2026/checkout",
            data={"tier": "Premium", "seat_numbers": "PREM-B1,PREM-B2", "quantity": "2"},
        )
        self.assertEqual(checkout.status_code, 200)
        self.assertIn(b"Complete Your Payment", checkout.data)
        self.assertIn(b"PREM-B1", checkout.data)
        self.assertIn("₹".encode("utf-8"), checkout.data)
        self.assertIn(b"Convenience Fee", checkout.data)

        # Confirm payment via UPI
        pay = self.client.post(
            "/events/EVT-UCL2026/book",
            json={
                "tier": "Premium",
                "quantity": 2,
                "seat_numbers": ["PREM-B1", "PREM-B2"],
                "payment_method": "UPI",
            },
        )
        self.assertEqual(pay.status_code, 201)
        booking = pay.get_json()["booking"]
        self.assertEqual(booking["seat_numbers"], ["PREM-B1", "PREM-B2"])
        self.assertEqual(booking["payment_status"], "PAID")

        # Attempting to double-book the exact same 2D seat returns 409 conflict
        dup = self.client.post(
            "/events/EVT-UCL2026/book",
            json={
                "tier": "Premium",
                "quantity": 1,
                "seat_numbers": ["PREM-B1"],
                "payment_method": "Card",
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Verify Base64 PNG QR pass and 2D seat labels on /my-tickets
        tickets = self.client.get("/my-tickets")
        self.assertEqual(tickets.status_code, 200)
        self.assertIn(b"data:image/png;base64,", tickets.data)
        self.assertIn(b"PREM-B1, PREM-B2", tickets.data)

    def test_separate_admin_shows_and_bookings_control(self):
        self._login("admin@sportsphere.cloud", "Admin@123")

        # Create a new official show from /admin/shows
        create_show = self.client.post(
            "/admin/shows",
            data={
                "title": "Winter Motorsport Classic",
                "team_a": "Velocity GP",
                "team_b": "Grid Masters",
                "sport": "Motorsport",
                "venue": "Silverstone Circuit",
                "city": "London",
                "event_date": "2027-02-10 17:00",
                "description": "Official evening sprint",
                "gen_capacity": "200",
                "gen_price": "50",
                "prem_capacity": "100",
                "prem_price": "120",
                "vip_capacity": "20",
                "vip_price": "300",
                "featured": "on",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_show.status_code, 200)
        self.assertIn(b"Winter Motorsport Classic", create_show.data)

        # Admin check-in and refund on seeded booking BKG-DEMO2026
        checkin = self.client.post("/admin/bookings/BKG-DEMO2026/checkin", follow_redirects=True)
        self.assertEqual(checkin.status_code, 200)
        self.assertIn(b"Checked In", checkin.data)

        refund = self.client.post("/admin/bookings/BKG-DEMO2026/refund", follow_redirects=True)
        self.assertEqual(refund.status_code, 200)
        self.assertIn(b"refunded and seats restored", refund.data)

        # Export all bookings CSV from Admin Bookings Control
        csv_resp = self.client.get("/admin/bookings/export-csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(b"SSP-DEMO99", csv_resp.data)


if __name__ == "__main__":
    unittest.main()
