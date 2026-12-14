"""Demo accounts & realistic sample sports match seeder (shared by app startup and setup_aws.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash


SPORT_IMAGE_MAP = {
    "Cricket": "/static/images/cricket.png",
    "Football": "/static/images/football.png",
    "Kabaddi": "/static/images/kabaddi.png",
    "Tennis": "/static/images/tennis.png",
    "Motorsport": "/static/images/motorsport.png",
}

YOUTUBE_HIGHLIGHTS_MAP = {
    "Cricket": {
        "video_id": "U5R6tpHSyLk",
        "title": "Australia v England | Second T20I Official Highlights (cricket.com.au)",
    },
    "Football": {
        "video_id": "vzo4-8sPi9E",
        "title": "Arsenal vs Real Madrid | UEFA Champions League Highlights",
    },
    "Kabaddi": {
        "video_id": "uDA3kOwmD-g",
        "title": "Haryana Steelers vs Patna Pirates | Pro Kabaddi Final Highlights",
    },
    "Tennis": {
        "video_id": "t88oAZbdtX8",
        "title": "Wimbledon Championship Extended Official Highlights",
    },
    "Motorsport": {
        "video_id": "gYVEQWkpIMA",
        "title": "Formula 1 Abu Dhabi Grand Prix Official Race Highlights",
    },
}


def seed_sample_data(aws_client) -> None:
    """Seed Admin, Organizer, Attendee accounts and sample sports matches (INR pricing) if empty."""
    if aws_client.list_users():
        return

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    users = [
        {
            "user_id": "usr-admin-001",
            "name": "Aarav Mehta",
            "email": "admin@sportsphere.cloud",
            "password_hash": generate_password_hash("Admin@123", method="pbkdf2:sha256"),
            "role": "admin",
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "usr-org-001",
            "name": "Apex Sports Promotions",
            "email": "organizer@sportsphere.cloud",
            "password_hash": generate_password_hash("Organizer@123", method="pbkdf2:sha256"),
            "role": "organizer",
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "usr-att-001",
            "name": "Jordan Rivera",
            "email": "attendee@sportsphere.cloud",
            "password_hash": generate_password_hash("Attendee@123", method="pbkdf2:sha256"),
            "role": "attendee",
            "status": "active",
            "created_at": now_iso,
        },
    ]

    for u in users:
        aws_client.create_user(u)

    matches = [
        {
            "event_id": "EVT-IPL2026",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Premier T20 Derby: Mumbai Titans vs Bengaluru Royals",
            "team_a": "Mumbai Titans",
            "team_b": "Bengaluru Royals",
            "sport": "Cricket",
            "venue": "Wankhede National Stadium",
            "city": "Mumbai",
            "event_date": (now + timedelta(days=4)).strftime("%Y-%m-%d 19:30"),
            "description": "High-octane floodlit T20 derby with fan zone access and instant digital QR passes.",
            "status": "approved",
            "featured": True,
            "gen_cap": 1000,
            "gen_avail": 140,
            "gen_price": 999.0,
            "prem_cap": 400,
            "prem_avail": 30,
            "prem_price": 2999.0,
            "vip_cap": 80,
            "vip_avail": 12,
            "vip_price": 8999.0,
        },
        {
            "event_id": "EVT-UCL2026",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Continental Football Final: Metro United vs FC Atlas",
            "team_a": "Metro United",
            "team_b": "FC Atlas",
            "sport": "Football",
            "venue": "Emerald Arena",
            "city": "London",
            "event_date": (now + timedelta(days=8)).strftime("%Y-%m-%d 20:00"),
            "description": "Championship knockout showdown under stadium floodlights.",
            "status": "approved",
            "featured": False,
            "gen_cap": 1200,
            "gen_avail": 780,
            "gen_price": 799.0,
            "prem_cap": 450,
            "prem_avail": 220,
            "prem_price": 2499.0,
            "vip_cap": 100,
            "vip_avail": 40,
            "vip_price": 6999.0,
        },
        {
            "event_id": "EVT-PKL99",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Pro Kabaddi Night: Bengaluru Bulls vs Jaipur Panthers",
            "team_a": "Bengaluru Bulls",
            "team_b": "Jaipur Panthers",
            "sport": "Kabaddi",
            "venue": "Kanteerava Indoor Stadium",
            "city": "Bengaluru",
            "event_date": (now + timedelta(days=3)).strftime("%Y-%m-%d 20:30"),
            "description": "Fast-paced mat action featuring star raiders and elite defensive setups.",
            "status": "approved",
            "featured": False,
            "gen_cap": 400,
            "gen_avail": 10,
            "gen_price": 499.0,
            "prem_cap": 150,
            "prem_avail": 4,
            "prem_price": 1499.0,
            "vip_cap": 30,
            "vip_avail": 1,
            "vip_price": 3999.0,
        },
        {
            "event_id": "EVT-ATPM26",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Grand Slam Masters: Center Court Semifinals",
            "team_a": "Session 1 Singles",
            "team_b": "Session 2 Doubles",
            "sport": "Tennis",
            "venue": "Cascade Tennis Complex",
            "city": "Melbourne",
            "event_date": (now + timedelta(days=12)).strftime("%Y-%m-%d 14:00"),
            "description": "Championship court sessions with shaded club hospitality and baseline views.",
            "status": "approved",
            "featured": False,
            "gen_cap": 600,
            "gen_avail": 240,
            "gen_price": 1299.0,
            "prem_cap": 200,
            "prem_avail": 70,
            "prem_price": 3499.0,
            "vip_cap": 60,
            "vip_avail": 18,
            "vip_price": 9999.0,
        },
        {
            "event_id": "EVT-GP2026",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Night Circuit Grand Prix: Qualifying & Sprint",
            "team_a": "Apex Racing Team",
            "team_b": "Grid 2026",
            "sport": "Motorsport",
            "venue": "Marina Bay Street Circuit",
            "city": "Singapore",
            "event_date": (now + timedelta(days=16)).strftime("%Y-%m-%d 18:00"),
            "description": "Floodlit street circuit qualifying and sprint race with paddock club access.",
            "status": "approved",
            "featured": False,
            "gen_cap": 800,
            "gen_avail": 0,
            "gen_price": 2499.0,
            "prem_cap": 300,
            "prem_avail": 0,
            "prem_price": 5999.0,
            "vip_cap": 50,
            "vip_avail": 0,
            "vip_price": 14999.0,
        },
        {
            "event_id": "EVT-PEND01",
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Super Cup Qualifier: Delhi Dynamos vs Kerala Strikers",
            "team_a": "Delhi Dynamos",
            "team_b": "Kerala Strikers",
            "sport": "Football",
            "venue": "Jawaharlal Nehru Stadium",
            "city": "New Delhi",
            "event_date": (now + timedelta(days=20)).strftime("%Y-%m-%d 19:00"),
            "description": "Newly submitted organizer match awaiting Admin approval before ticket sales open.",
            "status": "pending",
            "featured": False,
            "gen_cap": 900,
            "gen_avail": 900,
            "gen_price": 699.0,
            "prem_cap": 300,
            "prem_avail": 300,
            "prem_price": 1999.0,
            "vip_cap": 60,
            "vip_avail": 60,
            "vip_price": 4999.0,
        },
    ]

    for m in matches:
        total_cap = m["gen_cap"] + m["prem_cap"] + m["vip_cap"]
        avail = m["gen_avail"] + m["prem_avail"] + m["vip_avail"]
        sold = total_cap - avail
        revenue = round(
            (m["gen_cap"] - m["gen_avail"]) * m["gen_price"]
            + (m["prem_cap"] - m["prem_avail"]) * m["prem_price"]
            + (m["vip_cap"] - m["vip_avail"]) * m["vip_price"],
            2,
        )
        aws_client.create_event(
            {
                "event_id": m["event_id"],
                "organizer_id": m["organizer_id"],
                "organizer_name": m["organizer_name"],
                "title": m["title"],
                "team_a": m["team_a"],
                "team_b": m["team_b"],
                "sport": m["sport"],
                "image_url": SPORT_IMAGE_MAP.get(m["sport"], "/static/images/football.png"),
                "venue": m["venue"],
                "city": m["city"],
                "event_date": m["event_date"],
                "description": m["description"],
                "status": m["status"],
                "featured": m["featured"],
                "total_seats": total_cap,
                "available_seats": avail,
                "tickets_sold": sold,
                "revenue": revenue,
                "tiers": {
                    "General Stand": {
                        "price": m["gen_price"],
                        "capacity": m["gen_cap"],
                        "available": m["gen_avail"],
                    },
                    "Premium": {
                        "price": m["prem_price"],
                        "capacity": m["prem_cap"],
                        "available": m["prem_avail"],
                    },
                    "VIP Hospitality Box": {
                        "price": m["vip_price"],
                        "capacity": m["vip_cap"],
                        "available": m["vip_avail"],
                    },
                },
                "created_at": now_iso,
                "updated_at": now_iso,
            }
        )

    # Seed one sample confirmed booking for the demo attendee in INR
    aws_client.create_booking(
        {
            "booking_id": "BKG-DEMO2026",
            "booking_code": "SSP-DEMO99",
            "user_id": "usr-att-001",
            "user_name": "Jordan Rivera",
            "user_email": "attendee@sportsphere.cloud",
            "event_id": "EVT-IPL2026",
            "event_title": "Premier T20 Derby: Mumbai Titans vs Bengaluru Royals",
            "sport": "Cricket",
            "venue": "Wankhede National Stadium",
            "city": "Mumbai",
            "event_date": (now + timedelta(days=4)).strftime("%Y-%m-%d 19:30"),
            "tier": "Premium",
            "seat_numbers": ["PREM-A3", "PREM-A4"],
            "quantity": 2,
            "unit_price": 2999.0,
            "convenience_fee": 299.90,
            "tax_amount": 479.84,
            "total_amount": 6777.74,
            "payment_method": "UPI (jordan@okaxis)",
            "payment_ref": "PAY-DEMO8842",
            "payment_status": "PAID",
            "checked_in": False,
            "status": "confirmed",
            "created_at": now_iso,
            "updated_at": now_iso,
        }
    )
    aws_client.publish_sns(
        subject="SportSphere Match Confirmed: SSP-DEMO99",
        message="Seeded demo booking for Jordan Rivera (2x Premium seats PREM-A3, PREM-A4 - Premier T20 Derby, Rs. 6,777.74).",
        attributes={"booking_id": "BKG-DEMO2026", "category": "booking_confirmed"},
    )
