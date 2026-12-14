"""Administrator Command Center routes (RBAC, Performance, IAM Policy Audit, SNS Logs)."""

import os

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from app.services.auth_service import ROLE_PERMISSIONS, get_backend, log_audit, roles_required
from app.services.metrics_service import metrics_collector
from app.services.security_service import evaluate_iam_policy_file


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/")
@roles_required("admin")
def dashboard():
    backend = get_backend()
    users = backend.list_users()
    events = backend.list_events()
    bookings = backend.list_bookings()
    sns_messages = backend.list_sns_messages(limit=25)
    audit_logs = backend.list_audit_logs(limit=30)
    metrics = metrics_collector.snapshot()

    policy_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "infra",
        "iam",
        "ec2_instance_profile_policy.json",
    )
    iam_audit = evaluate_iam_policy_file(policy_path)

    total_revenue = round(sum(float(e.get("revenue", 0.0)) for e in events), 2)
    total_tickets_sold = sum(int(e.get("tickets_sold", 0)) for e in events)

    return render_template(
        "admin/dashboard.html",
        users=users,
        events=events,
        bookings=bookings[:25],
        sns_messages=sns_messages,
        audit_logs=audit_logs,
        metrics=metrics,
        iam_audit=iam_audit,
        role_permissions=ROLE_PERMISSIONS,
        total_revenue=total_revenue,
        total_tickets_sold=total_tickets_sold,
        storage_backend=current_app.config.get("STORAGE_BACKEND", "local"),
        aws_region=current_app.config.get("AWS_REGION", "us-east-1"),
    )


@admin_bp.route("/users/<user_id>/update", methods=["POST"])
@roles_required("admin")
def update_user(user_id: str):
    role = request.form.get("role")
    status = request.form.get("status")
    updates = {}
    if role in ("attendee", "organizer", "admin"):
        updates["role"] = role
    if status in ("active", "suspended"):
        updates["status"] = status

    if not updates:
        flash("No valid user updates provided.", "warning")
        return redirect(url_for("admin.dashboard"))

    updated = get_backend().update_user(user_id, updates)
    if updated:
        log_audit(g.current_user["user_id"], g.current_user["email"], "admin", "admin:user_update", user_id)
        flash(f"Updated {updated['email']} ({updated['role']} / {updated['status']}).", "success")
    else:
        flash("User not found.", "danger")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/events/<event_id>/moderate", methods=["POST"])
@roles_required("admin")
def moderate_event(event_id: str):
    status = request.form.get("status")
    if status not in ("published", "suspended", "cancelled"):
        flash("Invalid moderation status.", "danger")
        return redirect(url_for("admin.dashboard"))

    updated = get_backend().update_event(event_id, {"status": status})
    if updated:
        log_audit(g.current_user["user_id"], g.current_user["email"], "admin", f"admin:event_{status}", event_id)
        flash(f"Event {event_id} set to {status}.", "info")
    else:
        flash("Event not found.", "danger")
    return redirect(url_for("admin.dashboard"))
