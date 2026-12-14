"""Organizer Studio routes for event creation, ticket check-in, and SNS broadcasts."""

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.services.auth_service import get_backend, log_audit, roles_required
from app.services.booking_service import BookingError, checkin_booking
from app.services.event_service import SPORT_CATEGORIES, broadcast_event_update, create_event


organizer_bp = Blueprint("organizer", __name__, url_prefix="/organizer")


@organizer_bp.route("/")
@roles_required("organizer", "admin")
def dashboard():
    backend = get_backend()
    if g.current_user["role"] == "admin":
        events = backend.list_events()
    else:
        events = backend.list_events(organizer_id=g.current_user["user_id"])

    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in events)
    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in events), 2)

    event_ids = {e["event_id"] for e in events}
    all_bookings = backend.list_bookings()
    relevant_bookings = [b for b in all_bookings if b["event_id"] in event_ids][:25]

    return render_template(
        "organizer/dashboard.html",
        events=events,
        bookings=relevant_bookings,
        categories=SPORT_CATEGORIES,
        total_tickets_sold=total_tickets_sold,
        total_revenue=total_revenue,
    )


@organizer_bp.route("/events/create", methods=["POST"])
@roles_required("organizer", "admin")
def create():
    try:
        ev = create_event(
            organizer=g.current_user,
            title=request.form.get("title", ""),
            sport=request.form.get("sport", "Football"),
            venue=request.form.get("venue", ""),
            city=request.form.get("city", ""),
            event_date=request.form.get("event_date", ""),
            description=request.form.get("description", ""),
            vip_capacity=int(request.form.get("vip_capacity", 50)),
            vip_price=float(request.form.get("vip_price", 200)),
            premium_capacity=int(request.form.get("premium_capacity", 150)),
            premium_price=float(request.form.get("premium_price", 100)),
            standard_capacity=int(request.form.get("standard_capacity", 500)),
            standard_price=float(request.form.get("standard_price", 45)),
        )
        flash(f"Event '{ev['title']}' published and announced via Amazon SNS.", "success")
    except (ValueError, TypeError):
        flash("Please enter valid numeric capacities and prices.", "danger")
    return redirect(url_for("organizer.dashboard"))


@organizer_bp.route("/events/<event_id>/status", methods=["POST"])
@roles_required("organizer", "admin")
def update_status(event_id: str):
    backend = get_backend()
    event = backend.get_event(event_id)
    if not event:
        abort(404)
    if g.current_user["role"] != "admin" and event["organizer_id"] != g.current_user["user_id"]:
        abort(403)

    new_status = request.form.get("status", "published")
    if new_status not in ("published", "draft", "cancelled"):
        flash("Invalid status value.", "danger")
        return redirect(url_for("organizer.dashboard"))

    backend.update_event(event_id, {"status": new_status})
    log_audit(g.current_user["user_id"], g.current_user["email"], g.current_user["role"], f"event:status:{new_status}", event_id)
    flash(f"Event {event_id} status updated to {new_status}.", "info")
    return redirect(url_for("organizer.dashboard"))


@organizer_bp.route("/events/<event_id>/broadcast", methods=["POST"])
@roles_required("organizer", "admin")
def broadcast(event_id: str):
    backend = get_backend()
    event = backend.get_event(event_id)
    if not event:
        abort(404)
    if g.current_user["role"] != "admin" and event["organizer_id"] != g.current_user["user_id"]:
        abort(403)

    subject = request.form.get("subject", "Event Update")
    message = request.form.get("message", "")
    if not message.strip():
        flash("Broadcast message cannot be empty.", "danger")
        return redirect(url_for("organizer.dashboard"))

    broadcast_event_update(event, g.current_user, subject, message)
    flash("SNS announcement sent to subscribed attendees!", "success")
    return redirect(url_for("organizer.dashboard"))


@organizer_bp.route("/checkin", methods=["POST"])
@roles_required("organizer", "admin")
def checkin():
    code = request.form.get("booking_code", "")
    try:
        updated = checkin_booking(code, g.current_user)
        flash(
            f"Checked in {updated['user_name']} ({updated['quantity']}x {updated['tier']}) — Pass {updated['booking_code']}!",
            "success",
        )
    except BookingError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("organizer.dashboard"))
