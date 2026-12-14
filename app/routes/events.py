"""Events discovery, categorized dashboard, 2D stadium seat map, and Organizer portal routes."""

import csv
from datetime import datetime, timezone
import io
import uuid

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.services.aws_client import SPORT_CATEGORIES
from app.services.rbac import get_aws_client, roles_required
from app.services.seed_service import SPORT_IMAGE_MAP, YOUTUBE_HIGHLIGHTS_MAP


events_bp = Blueprint("events", __name__)


def compute_availability_badge(event: dict) -> dict:
    """Compute live BookMyShow/Ticketmaster-style seat urgency badge."""
    total = max(int(event.get("total_seats", 0)), 1)
    avail = int(event.get("available_seats", 0))
    ratio = avail / total
    if avail <= 0:
        return {"label": "Sold Out", "tone": "danger"}
    if avail <= 25 or ratio <= 0.10:
        return {"label": "Few Seats Left", "tone": "amber"}
    if ratio <= 0.45:
        return {"label": "Selling Fast", "tone": "emerald"}
    return {"label": "Available", "tone": "slate"}


def enrich_event(ev: dict) -> dict:
    tiers = ev.get("tiers", {})
    prices = [float(t.get("price", 0)) for t in tiers.values() if float(t.get("price", 0)) > 0]
    starting_price = min(prices) if prices else 0.0
    sport = ev.get("sport", "Football")
    return {
        **ev,
        "image_url": ev.get("image_url") or SPORT_IMAGE_MAP.get(sport, "/static/images/football.png"),
        "starting_price": starting_price,
        "badge": compute_availability_badge(ev),
    }


def _filter_approved_events(sport: str, query: str, city: str, date_filter: str) -> list[dict]:
    events = get_aws_client().list_events()
    q = query.strip().lower()
    city_q = city.strip().lower()
    date_q = date_filter.strip()

    filtered = []
    for ev in events:
        if ev.get("status") != "approved":
            continue
        if sport and sport != "All" and ev.get("sport", "").lower() != sport.lower():
            continue
        if city_q and city_q not in ev.get("city", "").lower():
            continue
        if date_q and not ev.get("event_date", "").startswith(date_q):
            continue
        if q:
            haystack = (
                f"{ev.get('title', '')} {ev.get('team_a', '')} {ev.get('team_b', '')} "
                f"{ev.get('venue', '')} {ev.get('city', '')} {ev.get('sport', '')}"
            ).lower()
            if q not in haystack:
                continue
        filtered.append(enrich_event(ev))
    return filtered


@events_bp.route("/")
def index():
    sport = request.args.get("sport", "All")
    query = request.args.get("q", "")
    city = request.args.get("city", "")
    date_filter = request.args.get("date", "")

    events = _filter_approved_events(sport, query, city, date_filter)
    all_approved = _filter_approved_events("All", "", "", "")
    featured = next((e for e in all_approved if e.get("featured") and e.get("available_seats", 0) > 0), None)
    if not featured and all_approved:
        featured = all_approved[0]

    carousel_shows = sorted(
        all_approved,
        key=lambda e: (not bool(e.get("featured")), int(e.get("available_seats", 0)) <= 0),
    )

    cities = sorted({e.get("city", "") for e in all_approved if e.get("city")})

    # Group matches by sport category for categorized dashboard display
    category_counts = {cat: 0 for cat in SPORT_CATEGORIES}
    grouped_events = {}
    for ev in all_approved:
        sp = ev.get("sport", "Football")
        if sp in category_counts:
            category_counts[sp] += 1
    for ev in events:
        grouped_events.setdefault(ev.get("sport", "Football"), []).append(ev)

    default_hl_sport = sport if sport in YOUTUBE_HIGHLIGHTS_MAP else "Cricket"
    default_yt_highlight = YOUTUBE_HIGHLIGHTS_MAP[default_hl_sport]

    return render_template(
        "events/index.html",
        events=events,
        grouped_events=grouped_events,
        featured=featured,
        carousel_shows=carousel_shows,
        categories=["All", *SPORT_CATEGORIES],
        sport_categories=SPORT_CATEGORIES,
        category_counts=category_counts,
        sport_images=SPORT_IMAGE_MAP,
        youtube_highlights=YOUTUBE_HIGHLIGHTS_MAP,
        default_hl_sport=default_hl_sport,
        default_yt_highlight=default_yt_highlight,
        cities=cities,
        selected_sport=sport,
        search_query=query,
        selected_city=city,
        selected_date=date_filter,
    )


@events_bp.route("/events/live")
def live_status():
    sport = request.args.get("sport", "All")
    query = request.args.get("q", "")
    city = request.args.get("city", "")
    date_filter = request.args.get("date", "")
    events = _filter_approved_events(sport, query, city, date_filter)
    return jsonify(
        {
            "count": len(events),
            "events": [
                {
                    "event_id": e["event_id"],
                    "available_seats": e["available_seats"],
                    "total_seats": e["total_seats"],
                    "badge": e["badge"],
                    "tiers": e["tiers"],
                }
                for e in events
            ],
        }
    )


def _get_occupied_seats(aws, event_id: str) -> list[str]:
    bookings = aws.list_bookings(event_id=event_id)
    occupied = []
    for b in bookings:
        if b.get("status") == "confirmed":
            occupied.extend(b.get("seat_numbers", []))
    return occupied


@events_bp.route("/events/<event_id>")
def detail(event_id: str):
    aws = get_aws_client()
    ev = aws.get_event(event_id)
    if not ev:
        abort(404)
    if ev.get("status") != "approved":
        is_owner = current_user.is_authenticated and (
            current_user.has_role("admin") or ev.get("organizer_id") == current_user.user_id
        )
        if not is_owner:
            abort(404)
    occupied_seats = _get_occupied_seats(aws, event_id)
    return render_template("events/detail.html", event=enrich_event(ev), occupied_seats=occupied_seats)


@events_bp.route("/events/<event_id>/live")
def detail_live(event_id: str):
    aws = get_aws_client()
    ev = aws.get_event(event_id)
    if not ev:
        return jsonify({"error": "Event not found"}), 404
    return jsonify({"event": enrich_event(ev), "occupied_seats": _get_occupied_seats(aws, event_id)})


# --- Organizer Portal Routes ---
@events_bp.route("/organizer")
@roles_required("organizer", "admin")
def organizer_portal():
    aws = get_aws_client()
    if current_user.has_role("admin"):
        events = aws.list_events()
    else:
        events = aws.list_events(organizer_id=current_user.user_id)

    enriched = [enrich_event(e) for e in events]
    total_sold = sum(int(e.get("tickets_sold", 0)) for e in enriched)
    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in enriched), 2)

    return render_template(
        "events/organizer.html",
        events=enriched,
        categories=SPORT_CATEGORIES,
        total_sold=total_sold,
        total_revenue=total_revenue,
    )


@events_bp.route("/organizer/events/create", methods=["POST"])
@roles_required("organizer", "admin")
def organizer_create_event():
    try:
        gen_cap = int(request.form.get("gen_capacity", 300))
        gen_price = float(request.form.get("gen_price", 799))
        prem_cap = int(request.form.get("prem_capacity", 100))
        prem_price = float(request.form.get("prem_price", 2499))
        vip_cap = int(request.form.get("vip_capacity", 30))
        vip_price = float(request.form.get("vip_price", 6999))
    except (TypeError, ValueError):
        flash("Capacities and prices must be valid numbers.", "danger")
        return redirect(url_for("events.organizer_portal"))

    total_seats = gen_cap + prem_cap + vip_cap
    if total_seats <= 0:
        flash("Total seat capacity must be greater than zero.", "danger")
        return redirect(url_for("events.organizer_portal"))

    now_iso = datetime.now(timezone.utc).isoformat()
    sport = request.form.get("sport", "Cricket")
    clean_sport = sport if sport in SPORT_CATEGORIES else "Cricket"
    initial_status = "approved" if current_user.has_role("admin") else "pending"

    event_doc = {
        "event_id": f"EVT-{uuid.uuid4().hex[:6].upper()}",
        "organizer_id": current_user.user_id,
        "organizer_name": current_user.name,
        "title": request.form.get("title", "").strip(),
        "team_a": request.form.get("team_a", "").strip(),
        "team_b": request.form.get("team_b", "").strip(),
        "sport": clean_sport,
        "image_url": SPORT_IMAGE_MAP.get(clean_sport, "/static/images/football.png"),
        "venue": request.form.get("venue", "").strip(),
        "city": request.form.get("city", "").strip(),
        "event_date": request.form.get("event_date", "").strip(),
        "description": request.form.get("description", "").strip(),
        "status": initial_status,
        "featured": False,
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
    get_aws_client().create_event(event_doc)
    msg = (
        f"Match '{event_doc['title']}' published immediately!"
        if initial_status == "approved"
        else f"Match '{event_doc['title']}' submitted for Admin approval."
    )
    flash(msg, "success")
    return redirect(url_for("events.organizer_portal"))


@events_bp.route("/organizer/events/<event_id>/edit", methods=["GET", "POST"])
@roles_required("organizer", "admin")
def organizer_edit_event(event_id: str):
    aws = get_aws_client()
    event = aws.get_event(event_id)
    if not event:
        abort(404)
    if not current_user.has_role("admin") and event.get("organizer_id") != current_user.user_id:
        abort(403)

    if request.method == "POST":
        tiers = event.get("tiers", {})
        try:
            tiers["General Stand"]["price"] = round(float(request.form.get("gen_price", tiers["General Stand"]["price"])), 2)
            tiers["Premium"]["price"] = round(float(request.form.get("prem_price", tiers["Premium"]["price"])), 2)
            tiers["VIP Hospitality Box"]["price"] = round(
                float(request.form.get("vip_price", tiers["VIP Hospitality Box"]["price"])), 2
            )
        except (TypeError, ValueError):
            flash("Invalid tier price value.", "danger")
            return redirect(url_for("events.organizer_edit_event", event_id=event_id))

        updates = {
            "title": request.form.get("title", event["title"]).strip(),
            "team_a": request.form.get("team_a", event.get("team_a", "")).strip(),
            "team_b": request.form.get("team_b", event.get("team_b", "")).strip(),
            "venue": request.form.get("venue", event["venue"]).strip(),
            "city": request.form.get("city", event["city"]).strip(),
            "event_date": request.form.get("event_date", event["event_date"]).strip(),
            "description": request.form.get("description", event["description"]).strip(),
            "tiers": tiers,
        }
        aws.update_event(event_id, updates)
        flash(f"Match {event_id} updated successfully.", "success")
        return redirect(url_for("events.organizer_portal"))

    return render_template("events/edit_event.html", event=enrich_event(event), categories=SPORT_CATEGORIES)


@events_bp.route("/organizer/events/<event_id>/export-csv")
@roles_required("organizer", "admin")
def export_attendee_csv(event_id: str):
    """Stream attendee manifest as an in-memory CSV download (zero disk writes)."""
    aws = get_aws_client()
    event = aws.get_event(event_id)
    if not event:
        abort(404)
    if not current_user.has_role("admin") and event.get("organizer_id") != current_user.user_id:
        abort(403)

    bookings = aws.list_bookings(event_id=event_id)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Booking ID",
            "Pass Code",
            "Attendee Name",
            "Attendee Email",
            "Tier",
            "Seat Numbers",
            "Quantity",
            "Total Paid (INR)",
            "Payment Ref",
            "Status",
            "Booked At (UTC)",
        ]
    )
    for b in bookings:
        writer.writerow(
            [
                b.get("booking_id", ""),
                b.get("booking_code", ""),
                b.get("user_name", ""),
                b.get("user_email", ""),
                b.get("tier", ""),
                "; ".join(b.get("seat_numbers", [])),
                b.get("quantity", 0),
                f"{float(b.get('total_amount', 0)):.2f}",
                b.get("payment_ref", ""),
                b.get("status", ""),
                b.get("created_at", ""),
            ]
        )

    csv_bytes = output.getvalue()
    return Response(
        csv_bytes,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=attendee_manifest_{event_id}.csv"},
    )
