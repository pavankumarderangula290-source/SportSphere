"""Sports event creation, management, filtering, and SNS broadcast services."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from flask import current_app

from app.services.auth_service import get_backend, log_audit


SPORT_CATEGORIES = [
    "Football",
    "Basketball",
    "Cricket",
    "Tennis",
    "Athletics",
    "Esports",
]


def create_event(
    organizer: dict,
    title: str,
    sport: str,
    venue: str,
    city: str,
    event_date: str,
    description: str,
    vip_capacity: int,
    vip_price: float,
    premium_capacity: int,
    premium_price: float,
    standard_capacity: int,
    standard_price: float,
    status: str = "published",
) -> dict:
    """Create a multi-tier sports event and publish an SNS announcement."""
    total_capacity = int(vip_capacity) + int(premium_capacity) + int(standard_capacity)
    now = datetime.now(timezone.utc).isoformat()
    event = {
        "event_id": f"EVT-{uuid.uuid4().hex[:8].upper()}",
        "organizer_id": organizer["user_id"],
        "organizer_name": organizer["name"],
        "title": title.strip(),
        "sport": sport if sport in SPORT_CATEGORIES else "Football",
        "venue": venue.strip(),
        "city": city.strip(),
        "event_date": event_date.strip(),
        "description": description.strip(),
        "status": status if status in ("published", "draft", "suspended", "cancelled") else "published",
        "total_capacity": total_capacity,
        "available_tickets": total_capacity,
        "tickets_sold": 0,
        "revenue": 0.0,
        "tiers": {
            "VIP": {
                "price": round(float(vip_price), 2),
                "capacity": int(vip_capacity),
                "available": int(vip_capacity),
            },
            "Premium": {
                "price": round(float(premium_price), 2),
                "capacity": int(premium_capacity),
                "available": int(premium_capacity),
            },
            "Standard": {
                "price": round(float(standard_price), 2),
                "capacity": int(standard_capacity),
                "available": int(standard_capacity),
            },
        },
        "created_at": now,
        "updated_at": now,
    }
    backend = get_backend()
    backend.create_event(event)
    log_audit(organizer["user_id"], organizer["email"], organizer["role"], "event:create", event["event_id"])

    topic_arn = current_app.config.get("SNS_BOOKING_TOPIC_ARN", "")
    backend.publish_sns(
        topic_arn,
        subject=f"New Event Listed: {event['title']}",
        message=(
            f"Organizer {organizer['name']} published {event['title']} ({event['sport']}) "
            f"at {event['venue']}, {event['city']} on {event['event_date']} with {total_capacity} seats."
        ),
        attributes={"event_id": event["event_id"], "category": "event_published"},
    )
    return event


def list_filtered_events(
    sport: str | None = None,
    query: str | None = None,
    status: str | None = "published",
    organizer_id: str | None = None,
) -> list[dict]:
    """Retrieve and filter events by sport category, text query, status, or organizer."""
    events = get_backend().list_events(organizer_id=organizer_id)
    results = []
    q = (query or "").strip().lower()
    for ev in events:
        if status and ev.get("status") != status:
            continue
        if sport and sport != "All" and ev.get("sport", "").lower() != sport.lower():
            continue
        if q:
            haystack = f"{ev.get('title', '')} {ev.get('venue', '')} {ev.get('city', '')} {ev.get('sport', '')}".lower()
            if q not in haystack:
                continue
        results.append(ev)
    return results


def broadcast_event_update(event: dict, actor: dict, subject: str, message: str) -> dict:
    """Broadcast a real-time organizer/admin announcement via Amazon SNS."""
    backend = get_backend()
    topic_arn = current_app.config.get("SNS_BOOKING_TOPIC_ARN", "")
    msg = backend.publish_sns(
        topic_arn,
        subject=f"[{event['event_id']}] {subject.strip()}",
        message=message.strip(),
        attributes={"event_id": event["event_id"], "category": "organizer_broadcast"},
    )
    log_audit(actor["user_id"], actor["email"], actor["role"], "sns:broadcast", event["event_id"])
    return msg
