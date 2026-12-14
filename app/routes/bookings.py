"""Ticket booking, digital pass, and cancellation routes."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.services.auth_service import get_backend, login_required
from app.services.booking_service import BookingError, book_tickets, cancel_booking


bookings_bp = Blueprint("bookings", __name__)


@bookings_bp.route("/my-tickets")
@login_required
def my_tickets():
    bookings = get_backend().list_bookings(user_id=g.current_user["user_id"])
    return render_template("bookings/my_tickets.html", bookings=bookings)


@bookings_bp.route("/events/<event_id>/book", methods=["POST"])
@login_required
def create_booking(event_id: str):
    tier = request.form.get("tier", "Standard")
    try:
        quantity = int(request.form.get("quantity", 1))
    except ValueError:
        flash("Invalid ticket quantity.", "danger")
        return redirect(url_for("events.detail", event_id=event_id))

    try:
        booking = book_tickets(g.current_user, event_id=event_id, tier=tier, quantity=quantity)
        flash(
            f"Booking confirmed! Pass Code: {booking['booking_code']} (SNS confirmation dispatched).",
            "success",
        )
        return redirect(url_for("bookings.my_tickets"))
    except BookingError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("events.detail", event_id=event_id))


@bookings_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
@login_required
def cancel(booking_id: str):
    try:
        cancel_booking(booking_id, g.current_user)
        flash("Booking cancelled and seat inventory restored. SNS notice sent.", "info")
    except BookingError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("bookings.my_tickets"))
