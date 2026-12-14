"""Admin blueprint with separate Shows Control and Ticket Bookings Control pages."""

import csv
from datetime import datetime, timezone
import io
import uuid

from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.models import VALID_ROLES
from app.routes.events import enrich_event
from app.services.aws_client import SPORT_CATEGORIES
from app.services.metrics_service import metrics_collector
from app.services.rbac import get_aws_client, roles_required
from app.services.seed_service import SPORT_IMAGE_MAP


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/")
@roles_required("admin")
def dashboard():
    aws = get_aws_client()
    events = aws.list_events()
    users = aws.list_users()
    bookings = aws.list_bookings()
    aws_health = aws.check_aws_health()
    sns_logs = aws.list_sns_messages(limit=20)
    metrics = metrics_collector.snapshot()

    pending_events = [e for e in events if e.get("status") == "pending"]
    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in events), 2)
    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in events)

    return render_template(
        "admin/dashboard.html",
        events=events,
        pending_events=pending_events,
        users=users,
        bookings=bookings[:20],
        aws_health=aws_health,
        sns_logs=sns_logs,
        metrics=metrics,
        total_revenue=total_revenue,
        total_tickets_sold=total_tickets_sold,
    )


@admin_bp.route("/shows", methods=["GET", "POST"])
@roles_required("admin")
def shows_control():
    """Dedicated Admin Shows & Events Management Page (create new shows, approve/reject, feature)."""
    aws = get_aws_client()

    if request.method == "POST":
        try:
            gen_cap = int(request.form.get("gen_capacity", 400))
            gen_price = float(request.form.get("gen_price", 999))
            prem_cap = int(request.form.get("prem_capacity", 150))
            prem_price = float(request.form.get("prem_price", 2999))
            vip_cap = int(request.form.get("vip_capacity", 40))
            vip_price = float(request.form.get("vip_price", 8999))
        except (TypeError, ValueError):
            flash("Invalid numeric capacity or price.", "danger")
            return redirect(url_for("admin.shows_control"))

        total_seats = gen_cap + prem_cap + vip_cap
        sport = request.form.get("sport", "Cricket")
        clean_sport = sport if sport in SPORT_CATEGORIES else "Cricket"
        now_iso = datetime.now(timezone.utc).isoformat()
        event_doc = {
            "event_id": f"EVT-{uuid.uuid4().hex[:6].upper()}",
            "organizer_id": current_user.user_id,
            "organizer_name": f"{current_user.name} (Official)",
            "title": request.form.get("title", "").strip(),
            "team_a": request.form.get("team_a", "").strip(),
            "team_b": request.form.get("team_b", "").strip(),
            "sport": clean_sport,
            "image_url": SPORT_IMAGE_MAP.get(clean_sport, "/static/images/football.png"),
            "venue": request.form.get("venue", "").strip(),
            "city": request.form.get("city", "").strip(),
            "event_date": request.form.get("event_date", "").strip(),
            "description": request.form.get("description", "").strip(),
            "status": "approved",
            "featured": request.form.get("featured") == "on",
            "total_seats": total_seats,
            "available_seats": total_seats,
            "tickets_sold": 0,
            "revenue": 0.0,
            "tiers": {
                "General Stand": {"price": round(gen_price, 2), "capacity": gen_cap, "available": gen_cap},
                "Premium": {"price": round(prem_price, 2), "capacity": prem_cap, "available": prem_cap},
                "VIP Hospitality Box": {"price": round(vip_price, 2), "capacity": vip_cap, "available": vip_cap},
            },
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        aws.create_event(event_doc)
        aws.publish_sns(
            subject=f"New Official Show Published: {event_doc['title']}",
            message=f"Admin launched {event_doc['title']} in {event_doc['city']} ({total_seats} seats).",
            attributes={"event_id": event_doc["event_id"], "type": "show_published"},
        )
        flash(f"New official show '{event_doc['title']}' published!", "success")
        return redirect(url_for("admin.shows_control"))

    status_filter = request.args.get("status", "all")
    all_events = [enrich_event(e) for e in aws.list_events()]
    if status_filter != "all":
        filtered_events = [e for e in all_events if e.get("status") == status_filter]
    else:
        filtered_events = all_events

    return render_template(
        "admin/shows.html",
        events=filtered_events,
        all_count=len(all_events),
        pending_count=sum(1 for e in all_events if e.get("status") == "pending"),
        approved_count=sum(1 for e in all_events if e.get("status") == "approved"),
        rejected_count=sum(1 for e in all_events if e.get("status") == "rejected"),
        status_filter=status_filter,
        categories=SPORT_CATEGORIES,
    )


@admin_bp.route("/events/<event_id>/decision", methods=["POST"])
@roles_required("admin")
def decide_event(event_id: str):
    decision = request.form.get("decision", "")
    if decision not in ("approved", "rejected", "pending"):
        flash("Invalid event approval decision.", "danger")
        return redirect(request.referrer or url_for("admin.shows_control"))

    aws = get_aws_client()
    updated = aws.update_event(event_id, {"status": decision})
    if not updated:
        flash("Event not found.", "danger")
        return redirect(request.referrer or url_for("admin.shows_control"))

    aws.publish_sns(
        subject=f"Event {decision.upper()}: {updated['title']}",
        message=f"Admin marked event {event_id} ({updated['title']}) as {decision}.",
        attributes={"event_id": event_id, "type": f"event_{decision}"},
    )
    flash(f"Show {event_id} set to {decision}.", "success" if decision == "approved" else "warning")
    return redirect(request.referrer or url_for("admin.shows_control"))


@admin_bp.route("/events/<event_id>/toggle-featured", methods=["POST"])
@roles_required("admin")
def toggle_featured(event_id: str):
    aws = get_aws_client()
    ev = aws.get_event(event_id)
    if not ev:
        flash("Show not found.", "danger")
        return redirect(url_for("admin.shows_control"))
    new_val = not bool(ev.get("featured"))
    aws.update_event(event_id, {"featured": new_val})
    flash(f"Show {event_id} featured status: {'Featured Hero' if new_val else 'Standard'}.", "info")
    return redirect(url_for("admin.shows_control"))


@admin_bp.route("/bookings")
@roles_required("admin")
def bookings_control():
    """Dedicated Admin Ticket Bookings Control Page (search, check-in, refund/cancel, CSV export)."""
    aws = get_aws_client()
    q = request.args.get("q", "").strip().lower()
    status_filter = request.args.get("status", "all")

    all_bookings = aws.list_bookings()
    filtered = []
    for b in all_bookings:
        if status_filter != "all" and b.get("status") != status_filter:
            continue
        if q:
            hay = (
                f"{b.get('booking_id','')} {b.get('booking_code','')} {b.get('user_name','')} "
                f"{b.get('user_email','')} {b.get('event_id','')} {b.get('event_title','')}"
            ).lower()
            if q not in hay:
                continue
        filtered.append(b)

    confirmed_rev = round(sum(float(b.get("total_amount", 0)) for b in all_bookings if b.get("status") == "confirmed"), 2)
    confirmed_cnt = sum(1 for b in all_bookings if b.get("status") == "confirmed")
    cancelled_cnt = sum(1 for b in all_bookings if b.get("status") == "cancelled")
    checked_in_cnt = sum(1 for b in all_bookings if b.get("checked_in"))

    return render_template(
        "admin/bookings.html",
        bookings=filtered,
        total_bookings=len(all_bookings),
        confirmed_cnt=confirmed_cnt,
        cancelled_cnt=cancelled_cnt,
        checked_in_cnt=checked_in_cnt,
        confirmed_rev=confirmed_rev,
        search_query=request.args.get("q", ""),
        status_filter=status_filter,
    )


@admin_bp.route("/bookings/<booking_id>/checkin", methods=["POST"])
@roles_required("admin")
def admin_checkin_booking(booking_id: str):
    aws = get_aws_client()
    booking = aws.get_booking(booking_id)
    if not booking or booking.get("status") != "confirmed":
        flash("Only confirmed bookings can be checked in.", "danger")
        return redirect(url_for("admin.bookings_control"))
    aws.update_booking(booking_id, {"checked_in": True, "checked_in_at": datetime.now(timezone.utc).isoformat()})
    flash(f"Gate Pass {booking['booking_code']} marked as Checked In.", "success")
    return redirect(url_for("admin.bookings_control"))


@admin_bp.route("/bookings/<booking_id>/refund", methods=["POST"])
@roles_required("admin")
def admin_refund_booking(booking_id: str):
    aws = get_aws_client()
    booking = aws.get_booking(booking_id)
    if not booking:
        flash("Booking not found.", "danger")
        return redirect(url_for("admin.bookings_control"))
    if booking.get("status") != "confirmed":
        flash(f"Booking is already {booking.get('status')}.", "warning")
        return redirect(url_for("admin.bookings_control"))

    refund_base = round(float(booking.get("unit_price", 0)) * int(booking["quantity"]), 2)
    aws.release_seats_atomically(booking["event_id"], int(booking["quantity"]), booking["tier"], refund_base)
    aws.update_booking(booking_id, {"status": "cancelled", "payment_status": "REFUNDED_BY_ADMIN"})
    aws.publish_sns(
        subject=f"Admin Refund Issued: {booking['booking_code']}",
        message=f"Admin refunded booking {booking_id} ({booking['user_email']}) and restored {booking['quantity']} seat(s).",
        attributes={"booking_id": booking_id, "type": "admin_refund"},
    )
    flash(f"Booking {booking['booking_code']} refunded and seats restored.", "info")
    return redirect(url_for("admin.bookings_control"))


@admin_bp.route("/bookings/export-csv")
@roles_required("admin")
def export_all_bookings_csv():
    bookings = get_aws_client().list_bookings()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["Booking ID", "Pass Code", "Event ID", "Event", "Attendee", "Email", "Tier", "Seats", "Qty", "Total (INR)", "Payment Ref", "Checked In", "Status", "Created At"]
    )
    for b in bookings:
        writer.writerow(
            [
                b.get("booking_id", ""),
                b.get("booking_code", ""),
                b.get("event_id", ""),
                b.get("event_title", ""),
                b.get("user_name", ""),
                b.get("user_email", ""),
                b.get("tier", ""),
                "; ".join(b.get("seat_numbers", [])),
                b.get("quantity", 0),
                f"{float(b.get('total_amount', 0)):.2f}",
                b.get("payment_ref", ""),
                "Yes" if b.get("checked_in") else "No",
                b.get("status", ""),
                b.get("created_at", ""),
            ]
        )
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=sportsphere_all_bookings.csv"},
    )


@admin_bp.route("/users/<user_id>/role", methods=["POST"])
@roles_required("admin")
def update_user_role(user_id: str):
    role = request.form.get("role", "")
    status = request.form.get("status", "active")
    updates = {}
    if role in VALID_ROLES:
        updates["role"] = role
    if status in ("active", "suspended"):
        updates["status"] = status

    if not updates:
        flash("No valid role or status changes provided.", "warning")
        return redirect(url_for("admin.dashboard"))

    updated = get_aws_client().update_user(user_id, updates)
    if updated:
        flash(f"Updated {updated['email']} -> {updated['role']} ({updated['status']}).", "success")
    else:
        flash("User not found.", "danger")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/telemetry")
@roles_required("admin")
def telemetry():
    aws = get_aws_client()
    return jsonify(
        {
            "metrics": metrics_collector.snapshot(),
            "aws_health": aws.check_aws_health(),
            "sns_logs": aws.list_sns_messages(limit=20),
        }
    )
