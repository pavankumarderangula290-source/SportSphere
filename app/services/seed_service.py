"""Initial demo data seeder for SportSphere."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from werkzeug.security import generate_password_hash


def seed_initial_data(backend) -> None:
    """Populate demo users, sports events, and sample bookings if the store is empty."""
    if backend.list_users():
        return

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    admin_user = {
        "user_id": "usr-admin-001",
        "name": "Aarav Mehta (Platform Admin)",
        "email": "admin@sportsphere.cloud",
        "password_hash": generate_password_hash("Admin@123", method="pbkdf2:sha256"),
        "role": "admin",
        "status": "active",
        "created_at": now_iso,
    }
    organizer_user = {
        "user_id": "usr-org-001",
        "name": "Maya Lin (Apex Sports Events)",
        "email": "organizer@sportsphere.cloud",
        "password_hash": generate_password_hash("Organizer@123", method="pbkdf2:sha256"),
        "role": "organizer",
        "status": "active",
        "created_at": now_iso,
    }
    attendee_user = {
        "user_id": "usr-att-001",
        "name": "Jordan Rivera",
        "email": "attendee@sportsphere.cloud",
        "password_hash": generate_password_hash("Attendee@123", method="pbkdf2:sha256"),
        "role": "attendee",
        "status": "active",
        "created_at": now_iso,
    }

    for u in (admin_user, organizer_user, attendee_user):
        backend.create_user(u)

    sample_events = [
        {
            "event_id": "EVT-UCL2026",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "Champions Cup Final: Metro FC vs Real Atlas",
            "sport": "Football",
            "venue": "Apex National Stadium",
            "city": "Seattle, WA",
            "event_date": (now + timedelta(days=14)).strftime("%Y-%m-%d 19:30"),
            "description": "High-stakes continental club championship under floodlights with live telemetry and hospitality suites.",
            "status": "published",
            "vip_cap": 120,
            "vip_price": 240.0,
            "prem_cap": 450,
            "prem_price": 120.0,
            "std_cap": 1200,
            "std_price": 55.0,
        },
        {
            "event_id": "EVT-NBAX99",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "Pacific Rim Pro Basketball All-Star Clash",
            "sport": "Basketball",
            "venue": "Emerald Dome Arena",
            "city": "Portland, OR",
            "event_date": (now + timedelta(days=9)).strftime("%Y-%m-%d 20:00"),
            "description": "All-star showcase featuring 3-point shootout, dunk contest, and full-court exhibition match.",
            "status": "published",
            "vip_cap": 80,
            "vip_price": 290.0,
            "prem_cap": 300,
            "prem_price": 140.0,
            "std_cap": 900,
            "std_price": 65.0,
        },
        {
            "event_id": "EVT-T20PRO",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "Global T20 Premier League Qualifier",
            "sport": "Cricket",
            "venue": "Harborview Cricket Oval",
            "city": "San Jose, CA",
            "event_date": (now + timedelta(days=21)).strftime("%Y-%m-%d 18:00"),
            "description": "Electric floodlit T20 qualifier match with instant digital gate passes and fan zone access.",
            "status": "published",
            "vip_cap": 100,
            "vip_price": 195.0,
            "prem_cap": 400,
            "prem_price": 95.0,
            "std_cap": 1500,
            "std_price": 40.0,
        },
        {
            "event_id": "EVT-OPEN26",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "West Coast Grand Tennis Masters",
            "sport": "Tennis",
            "venue": "Cascade Center Court",
            "city": "San Francisco, CA",
            "event_date": (now + timedelta(days=27)).strftime("%Y-%m-%d 14:00"),
            "description": "Men's and Women's singles semifinals on center court with shaded club-level seating.",
            "status": "published",
            "vip_cap": 60,
            "vip_price": 210.0,
            "prem_cap": 220,
            "prem_price": 115.0,
            "std_cap": 600,
            "std_price": 50.0,
        },
        {
            "event_id": "EVT-TRACK8",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "Diamond Track & Field Invitational",
            "sport": "Athletics",
            "venue": "Olympic Heritage Bowl",
            "city": "Eugene, OR",
            "event_date": (now + timedelta(days=34)).strftime("%Y-%m-%d 16:30"),
            "description": "100m sprint finals, pole vault, and 4x400m relay championships featuring world-ranked athletes.",
            "status": "published",
            "vip_cap": 50,
            "vip_price": 160.0,
            "prem_cap": 200,
            "prem_price": 85.0,
            "std_cap": 800,
            "std_price": 35.0,
        },
        {
            "event_id": "EVT-ESP500",
            "organizer_id": organizer_user["user_id"],
            "organizer_name": organizer_user["name"],
            "title": "World Esports Arena Championship Finals",
            "sport": "Esports",
            "venue": "CyberPlex Convention Hall",
            "city": "Los Angeles, CA",
            "event_date": (now + timedelta(days=5)).strftime("%Y-%m-%d 17:00"),
            "description": "Best-of-five grand finals on a 360-degree stage with pro team meet-and-greet VIP passes.",
            "status": "published",
            "vip_cap": 40,
            "vip_price": 180.0,
            "prem_cap": 180,
            "prem_price": 90.0,
            "std_cap": 500,
            "std_price": 45.0,
        },
    ]

    for ev in sample_events:
        total = ev["vip_cap"] + ev["prem_cap"] + ev["std_cap"]
        record = {
            "event_id": ev["event_id"],
            "organizer_id": ev["organizer_id"],
            "organizer_name": ev["organizer_name"],
            "title": ev["title"],
            "sport": ev["sport"],
            "venue": ev["venue"],
            "city": ev["city"],
            "event_date": ev["event_date"],
            "description": ev["description"],
            "status": ev["status"],
            "total_capacity": total,
            "available_tickets": total,
            "tickets_sold": 0,
            "revenue": 0.0,
            "tiers": {
                "VIP": {"price": ev["vip_price"], "capacity": ev["vip_cap"], "available": ev["vip_cap"]},
                "Premium": {"price": ev["prem_price"], "capacity": ev["prem_cap"], "available": ev["prem_cap"]},
                "Standard": {"price": ev["std_price"], "capacity": ev["std_cap"], "available": ev["std_cap"]},
            },
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        backend.create_event(record)

    # Seed one sample booking for the demo attendee
    reserved = backend.reserve_tickets_atomically("EVT-UCL2026", 2, "Premium")
    sample_booking = {
        "booking_id": "BKG-DEMO2026",
        "booking_code": "SSP-8492A1",
        "user_id": attendee_user["user_id"],
        "user_name": attendee_user["name"],
        "user_email": attendee_user["email"],
        "event_id": reserved["event_id"],
        "event_title": reserved["title"],
        "venue": reserved["venue"],
        "city": reserved["city"],
        "event_date": reserved["event_date"],
        "sport": reserved["sport"],
        "tier": "Premium",
        "quantity": 2,
        "unit_price": 120.0,
        "total_amount": 240.0,
        "status": "confirmed",
        "checked_in": False,
        "checked_in_at": None,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    backend.create_booking(sample_booking)
    backend.publish_sns(
        "",
        subject="Ticket Confirmed: SSP-8492A1 (Champions Cup Final)",
        message="Seeded demo booking confirmed for Jordan Rivera (2x Premium).",
        attributes={"booking_id": "BKG-DEMO2026", "category": "booking_confirmed"},
    )
    backend.write_audit_log(
        {
            "log_id": str(uuid.uuid4()),
            "actor_id": "system",
            "actor_email": "system@sportsphere.cloud",
            "actor_role": "system",
            "action": "platform:seed",
            "target": "SportSphere_Demo_Data",
            "outcome": "ALLOW",
            "ip_address": "127.0.0.1",
            "created_at": now_iso,
        }
    )
