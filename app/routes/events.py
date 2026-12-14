"""Public & attendee sports event discovery routes."""

from flask import Blueprint, abort, render_template, request

from app.services.auth_service import get_backend
from app.services.event_service import SPORT_CATEGORIES, list_filtered_events


events_bp = Blueprint("events", __name__)


@events_bp.route("/")
def index():
    sport = request.args.get("sport", "All")
    query = request.args.get("q", "")
    events = list_filtered_events(sport=sport, query=query, status="published")
    all_events = get_backend().list_events()
    total_seats_avail = sum(int(e.get("available_tickets", 0)) for e in all_events if e.get("status") == "published")

    return render_template(
        "events/index.html",
        events=events,
        categories=["All", *SPORT_CATEGORIES],
        selected_sport=sport,
        search_query=query,
        total_seats_avail=total_seats_avail,
    )


@events_bp.route("/events/<event_id>")
def detail(event_id: str):
    event = get_backend().get_event(event_id)
    if not event:
        abort(404)
    return render_template("events/detail.html", event=event)
