"""Ticket booking, atomic seat reservation, cancellation, check-in, and SNS notification services."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from flask import current_app

from app.services.auth_service import get_backend, log_audit
from app.services.aws_client import ConditionalCheckFailedError


class BookingError(Exception):
    """Domain error for invalid booking or check-in operations."""


def book_tickets(user: dict, event_id: str, tier: str, quantity: int) -> dict:
    """Atomically reserve seats on DynamoDB/emulator, persist booking, and publish SNS notification."""
    if quantity < 1 or quantity > 10:
        raise BookingError("Quantity must be between 1 and 10 tickets per transaction.")
    if tier not in ("VIP", "Premium", "Standard"):
        raise BookingError("Please select a valid ticket tier (VIP, Premium, Standard).")

    backend = get_backend()
    try:
        updated_event = backend.reserve_tickets_atomically(event_id, quantity, tier)
    except ConditionalCheckFailedError as exc:
        raise BookingError(str(exc)) from exc

    unit_price = float(updated_event["tiers"][tier]["price"])
    total_amount = round(unit_price * quantity, 2)
    now = datetime.now(timezone.utc).isoformat()
    booking = {
        "booking_id": f"BKG-{uuid.uuid4().hex[:8].upper()}",
        "booking_code": f"SSP-{uuid.uuid4().hex[:6].upper()}",
        "user_id": user["user_id"],
        "user_name": user["name"],
        "user_email": user["email"],
        "event_id": updated_event["event_id"],
        "event_title": updated_event["title"],
        "venue": updated_event["venue"],
        "city": updated_event["city"],
        "event_date": updated_event["event_date"],
        "sport": updated_event["sport"],
        "tier": tier,
        "quantity": quantity,
        "unit_price": unit_price,
        "total_amount": total_amount,
        "status": "confirmed",
        "checked_in": False,
        "checked_in_at": None,
        "created_at": now,
        "updated_at": now,
    }
    backend.create_booking(booking)
    log_audit(user["user_id"], user["email"], user["role"], "booking:create", booking["booking_id"])

    topic_arn = current_app.config.get("SNS_BOOKING_TOPIC_ARN", "")
    backend.publish_sns(
        topic_arn,
        subject=f"Ticket Confirmed: {booking['booking_code']} ({updated_event['title']})",
        message=(
            f"Hi {user['name']}, your booking {booking['booking_id']} (Pass Code: {booking['booking_code']}) "
            f"for {quantity}x {tier} ticket(s) to {updated_event['title']} at {updated_event['venue']} "
            f"on {updated_event['event_date']} is CONFIRMED. Total paid: ${total_amount:.2f}."
        ),
        attributes={
            "booking_id": booking["booking_id"],
            "event_id": updated_event["event_id"],
            "category": "booking_confirmed",
        },
    )

    # Trigger an operational alert if remaining tickets drop below 15%
    cap = max(int(updated_event.get("total_capacity", 1)), 1)
    avail = int(updated_event.get("available_tickets", 0))
    if avail == 0 or (avail / cap) <= 0.15:
        backend.publish_sns(
            topic_arn,
            subject=f"Low Inventory Alert: {updated_event['title']}",
            message=(
                f"Event {updated_event['event_id']} ({updated_event['title']}) has only "
                f"{avail}/{cap} tickets remaining."
            ),
            attributes={"event_id": updated_event["event_id"], "category": "capacity_alert"},
        )

    return booking


def cancel_booking(booking_id: str, actor: dict) -> dict:
    """Cancel a confirmed booking, restore seat inventory atomically, and notify via SNS."""
    backend = get_backend()
    booking = backend.get_booking(booking_id)
    if not booking:
        raise BookingError("Booking not found.")
    if actor["role"] != "admin" and booking["user_id"] != actor["user_id"]:
        raise BookingError("You are not authorized to cancel this booking.")
    if booking["status"] != "confirmed":
        raise BookingError(f"Booking cannot be cancelled (current status: {booking['status']}).")
    if booking.get("checked_in"):
        raise BookingError("Checked-in tickets cannot be cancelled.")

    backend.release_tickets_atomically(
        booking["event_id"],
        int(booking["quantity"]),
        booking["tier"],
        float(booking["total_amount"]),
    )
    updated = backend.update_booking(booking_id, {"status": "cancelled"})
    log_audit(actor["user_id"], actor["email"], actor["role"], "booking:cancel", booking_id)

    topic_arn = current_app.config.get("SNS_BOOKING_TOPIC_ARN", "")
    backend.publish_sns(
        topic_arn,
        subject=f"Booking Cancelled: {booking['booking_code']}",
        message=(
            f"Booking {booking['booking_id']} ({booking['quantity']}x {booking['tier']}) "
            f"for {booking['event_title']} was cancelled. Refund of ${booking['total_amount']:.2f} initiated."
        ),
        attributes={"booking_id": booking["booking_id"], "category": "booking_cancelled"},
    )
    return updated


def checkin_booking(booking_code: str, actor: dict) -> dict:
    """Validate and check in a digital ticket pass at the venue gate."""
    backend = get_backend()
    booking = backend.get_booking_by_code(booking_code.strip().upper())
    if not booking:
        raise BookingError("No ticket found matching that pass code.")

    event = backend.get_event(booking["event_id"])
    if not event:
        raise BookingError("Associated event no longer exists.")

    if actor["role"] != "admin" and event["organizer_id"] != actor["user_id"]:
        raise BookingError("You can only check in attendees for your own events.")
    if booking["status"] != "confirmed":
        raise BookingError(f"Ticket is not valid for entry (status: {booking['status']}).")
    if booking.get("checked_in"):
        raise BookingError(f"Ticket {booking['booking_code']} was already checked in at {booking['checked_in_at']}.")

    updated = backend.update_booking(
        booking["booking_id"],
        {"checked_in": True, "checked_in_at": datetime.now(timezone.utc).isoformat()},
    )
    log_audit(actor["user_id"], actor["email"], actor["role"], "booking:checkin", booking["booking_id"])
    return updated
