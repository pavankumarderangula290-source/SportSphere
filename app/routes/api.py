"""REST JSON API endpoints for health monitoring, bookings, telemetry, and load testing."""

import os

from flask import Blueprint, current_app, g, jsonify, request

from app.services.auth_service import get_backend, login_required, roles_required
from app.services.booking_service import BookingError, book_tickets, cancel_booking
from app.services.event_service import list_filtered_events
from app.services.metrics_service import metrics_collector
from app.services.security_service import evaluate_iam_policy_file


api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/health")
def health():
    """EC2 / ALB health check endpoint reporting storage backend and uptime."""
    snap = metrics_collector.snapshot()
    return jsonify(
        {
            "status": "healthy",
            "service": "SportSphere",
            "version": current_app.config.get("APP_VERSION", "1.0.0"),
            "storage_backend": current_app.config.get("STORAGE_BACKEND", "local"),
            "aws_region": current_app.config.get("AWS_REGION", "us-east-1"),
            "uptime_seconds": snap["uptime_seconds"],
        }
    )


@api_bp.route("/events")
def get_events():
    sport = request.args.get("sport", "All")
    query = request.args.get("q", "")
    events = list_filtered_events(sport=sport, query=query, status="published")
    return jsonify({"count": len(events), "events": events})


@api_bp.route("/events/<event_id>")
def get_event_detail(event_id: str):
    event = get_backend().get_event(event_id)
    if not event:
        return jsonify({"error": "Event not found."}), 404
    return jsonify({"event": event})


@api_bp.route("/bookings", methods=["GET", "POST"])
@login_required
def bookings_endpoint():
    if request.method == "GET":
        items = get_backend().list_bookings(user_id=g.current_user["user_id"])
        return jsonify({"count": len(items), "bookings": items})

    data = request.get_json(silent=True) or {}
    event_id = data.get("event_id", "")
    tier = data.get("tier", "Standard")
    try:
        quantity = int(data.get("quantity", 1))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid quantity."}), 400

    try:
        booking = book_tickets(g.current_user, event_id=event_id, tier=tier, quantity=quantity)
        return jsonify({"booking": booking}), 201
    except BookingError as exc:
        return jsonify({"error": str(exc)}), 409


@api_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking_endpoint(booking_id: str):
    try:
        updated = cancel_booking(booking_id, g.current_user)
        return jsonify({"booking": updated})
    except BookingError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/metrics")
@roles_required("admin")
def get_metrics():
    return jsonify(metrics_collector.snapshot())


@api_bp.route("/iam-audit")
@roles_required("admin")
def get_iam_audit():
    policy_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "infra",
        "iam",
        "ec2_instance_profile_policy.json",
    )
    return jsonify(evaluate_iam_policy_file(policy_path))


@api_bp.route("/sns/logs")
@roles_required("admin")
def get_sns_logs():
    return jsonify({"messages": get_backend().list_sns_messages(limit=50)})
