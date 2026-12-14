"""Attendee ticket checkout, payment page, QR pass rendering, and cancellation blueprint."""

from datetime import datetime, timezone
import uuid

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.routes.events import enrich_event
from app.services.aws_client import ConditionalCheckFailedError, TICKET_TIERS
from app.services.qr_service import generate_ticket_qr_base64
from app.services.rbac import get_aws_client


bookings_bp = Blueprint("bookings", __name__)


def _wants_json() -> bool:
    return request.is_json or request.accept_mimetypes.best == "application/json"


def _parse_seat_numbers(raw_seats, tier: str, quantity: int) -> list[str]:
    if isinstance(raw_seats, list):
        seats = [str(s).strip().upper() for s in raw_seats if str(s).strip()]
    elif isinstance(raw_seats, str) and raw_seats.strip():
        seats = [s.strip().upper() for s in raw_seats.split(",") if s.strip()]
    else:
        seats = []
    if seats:
        return seats[:quantity]
    prefix = "VIP" if "VIP" in tier else ("PREM" if "Premium" in tier else "GEN")
    return [f"{prefix}-AUTO{i}" for i in range(1, quantity + 1)]


@bookings_bp.route("/my-tickets")
@login_required
def my_tickets():
    bookings = get_aws_client().list_bookings(user_id=current_user.user_id)
    enriched = []
    for b in bookings:
        seats_str = ",".join(b.get("seat_numbers", []))
        qr_payload = (
            f"SPORTSPHERE|{b['booking_id']}|{b['booking_code']}|"
            f"{b['event_id']}|{b['tier']}x{b['quantity']}|{seats_str}|{b['status']}"
        )
        enriched.append(
            {
                **b,
                "qr_data_uri": generate_ticket_qr_base64(qr_payload),
            }
        )
    return render_template("bookings/my_tickets.html", bookings=enriched)


@bookings_bp.route("/events/<event_id>/checkout", methods=["GET", "POST"])
@login_required
def checkout(event_id: str):
    """Official Payment Gateway & Order Summary page after 2D seat selection."""
    aws = get_aws_client()
    ev = aws.get_event(event_id)
    if not ev or ev.get("status") != "approved":
        abort(404)

    src = request.form if request.method == "POST" else request.args
    tier = (src.get("tier") or "General Stand").strip()
    if tier not in TICKET_TIERS:
        flash("Please select a valid stadium tier.", "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    raw_seats = src.get("seat_numbers", "")
    try:
        quantity = int(src.get("quantity", 1))
    except (TypeError, ValueError):
        quantity = 1

    seat_list = _parse_seat_numbers(raw_seats, tier, quantity)
    if raw_seats.strip():
        quantity = len(seat_list)

    if quantity < 1 or quantity > 6:
        flash("Please select between 1 and 6 seats to proceed to payment.", "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    tier_info = ev["tiers"][tier]
    if int(tier_info["available"]) < quantity:
        flash(f"Only {tier_info['available']} seats remain in {tier}.", "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    unit_price = float(tier_info["price"])
    subtotal = round(unit_price * quantity, 2)
    convenience_fee = round(subtotal * 0.05, 2)
    tax_amount = round(subtotal * 0.08, 2)
    grand_total = round(subtotal + convenience_fee + tax_amount, 2)

    return render_template(
        "bookings/payment.html",
        event=enrich_event(ev),
        tier=tier,
        quantity=quantity,
        seat_numbers=seat_list,
        seat_numbers_csv=",".join(seat_list),
        unit_price=unit_price,
        subtotal=subtotal,
        convenience_fee=convenience_fee,
        tax_amount=tax_amount,
        grand_total=grand_total,
    )


@bookings_bp.route("/events/<event_id>/book", methods=["POST"])
@login_required
def book(event_id: str):
    payload = request.get_json(silent=True) if request.is_json else request.form
    tier = (payload.get("tier") or "General Stand").strip()
    raw_seats = payload.get("seat_numbers", "")
    payment_method = (payload.get("payment_method") or "Card").strip()

    try:
        quantity = int(payload.get("quantity", 1))
    except (TypeError, ValueError):
        if _wants_json():
            return jsonify({"error": "Invalid ticket quantity."}), 400
        flash("Invalid ticket quantity.", "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    if quantity < 1 or quantity > 6:
        msg = "You can book between 1 and 6 tickets per transaction."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    if tier not in TICKET_TIERS:
        msg = "Please select a valid stadium tier."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    seat_list = _parse_seat_numbers(raw_seats, tier, quantity)
    aws = get_aws_client()

    # Guard against double-booking exact 2D seat labels when user picked manual seats
    if raw_seats:
        existing_bookings = aws.list_bookings(event_id=event_id)
        taken = {
            s
            for b in existing_bookings
            if b.get("status") == "confirmed"
            for s in b.get("seat_numbers", [])
        }
        conflict = [s for s in seat_list if s in taken]
        if conflict:
            msg = f"Seat(s) {', '.join(conflict)} were just reserved by another fan. Please pick another seat."
            if _wants_json():
                return jsonify({"error": msg}), 409
            flash(msg, "danger")
            return redirect(url_for("events.detail", event_id=event_id))

    try:
        updated_event = aws.reserve_seats_atomically(event_id, quantity, tier)
    except ConditionalCheckFailedError as exc:
        if _wants_json():
            return jsonify({"error": str(exc)}), 409
        flash(str(exc), "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    unit_price = float(updated_event["tiers"][tier]["price"])
    subtotal = round(unit_price * quantity, 2)
    convenience_fee = round(subtotal * 0.05, 2)
    tax_amount = round(subtotal * 0.08, 2)
    total_amount = round(subtotal + convenience_fee + tax_amount, 2)
    payment_ref = f"PAY-{uuid.uuid4().hex[:8].upper()}"

    now_iso = datetime.now(timezone.utc).isoformat()
    booking = {
        "booking_id": f"BKG-{uuid.uuid4().hex[:8].upper()}",
        "booking_code": f"SSP-{uuid.uuid4().hex[:6].upper()}",
        "user_id": current_user.user_id,
        "user_name": current_user.name,
        "user_email": current_user.email,
        "event_id": updated_event["event_id"],
        "event_title": updated_event["title"],
        "sport": updated_event["sport"],
        "venue": updated_event["venue"],
        "city": updated_event["city"],
        "event_date": updated_event["event_date"],
        "tier": tier,
        "seat_numbers": seat_list,
        "quantity": quantity,
        "unit_price": unit_price,
        "convenience_fee": convenience_fee,
        "tax_amount": tax_amount,
        "total_amount": total_amount,
        "payment_method": payment_method,
        "payment_ref": payment_ref,
        "payment_status": "PAID",
        "checked_in": False,
        "status": "confirmed",
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    aws.create_booking(booking)

    aws.publish_sns(
        subject=f"Booking & Payment Confirmed: {booking['booking_code']} ({updated_event['title']})",
        message=(
            f"{current_user.name} paid INR {total_amount:,.2f} via {payment_method} (Ref: {payment_ref}) "
            f"for {quantity}x {tier} seat(s) [{', '.join(seat_list)}] at {updated_event['venue']}. "
            f"Pass Code: {booking['booking_code']}."
        ),
        attributes={
            "booking_id": booking["booking_id"],
            "event_id": updated_event["event_id"],
            "type": "booking_confirmed",
        },
    )

    if _wants_json():
        return jsonify({"booking": booking}), 201
    flash(
        f"Payment {payment_ref} succeeded! Pass {booking['booking_code']} ({', '.join(seat_list)}) is ready.",
        "success",
    )
    return redirect(url_for("bookings.my_tickets"))


@bookings_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
@login_required
def cancel(booking_id: str):
    aws = get_aws_client()
    booking = aws.get_booking(booking_id)
    if not booking:
        if _wants_json():
            return jsonify({"error": "Booking not found."}), 404
        flash("Booking not found.", "danger")
        return redirect(url_for("bookings.my_tickets"))

    if not current_user.has_role("admin") and booking["user_id"] != current_user.user_id:
        if _wants_json():
            return jsonify({"error": "Unauthorized."}), 403
        flash("You are not authorized to cancel this booking.", "danger")
        return redirect(url_for("bookings.my_tickets"))

    if booking.get("status") != "confirmed":
        msg = f"Booking is already {booking.get('status')}."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "warning")
        return redirect(url_for("bookings.my_tickets"))

    refund_base = round(float(booking.get("unit_price", 0)) * int(booking["quantity"]), 2)
    aws.release_seats_atomically(
        booking["event_id"],
        int(booking["quantity"]),
        booking["tier"],
        refund_base,
    )
    updated = aws.update_booking(booking_id, {"status": "cancelled", "payment_status": "REFUNDED"})

    aws.publish_sns(
        subject=f"Booking Cancelled & Refunded: {booking['booking_code']}",
        message=(
            f"Booking {booking['booking_id']} ({booking['quantity']}x {booking['tier']}) for "
            f"{booking['event_title']} was cancelled and seats were restored."
        ),
        attributes={"booking_id": booking["booking_id"], "type": "booking_cancelled"},
    )

    if _wants_json():
        return jsonify({"booking": updated}), 200
    flash("Booking cancelled, seats restored, and refund initiated.", "info")
    return redirect(url_for("bookings.my_tickets"))
