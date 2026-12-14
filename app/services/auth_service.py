"""Authentication, RBAC enforcement, and audit logging services."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import wraps
import uuid

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


VALID_ROLES = ("attendee", "organizer", "admin")

ROLE_PERMISSIONS = {
    "attendee": [
        "events:read",
        "bookings:create",
        "bookings:read_own",
        "bookings:cancel_own",
    ],
    "organizer": [
        "events:read",
        "events:create",
        "events:update_own",
        "events:broadcast_sns",
        "bookings:checkin_own_event",
    ],
    "admin": [
        "events:read",
        "events:moderate_all",
        "users:manage_all",
        "metrics:read_all",
        "iam:audit_policies",
        "sns:inspect_all",
    ],
}


def get_backend():
    return current_app.extensions["cloud_backend"]


def log_audit(actor_id: str, actor_email: str, actor_role: str, action: str, target: str, outcome: str = "ALLOW") -> None:
    """Persist a security/activity audit event to DynamoDB (or local emulator)."""
    entry = {
        "log_id": str(uuid.uuid4()),
        "actor_id": actor_id,
        "actor_email": actor_email,
        "actor_role": actor_role,
        "action": action,
        "target": target,
        "outcome": outcome,
        "ip_address": request.remote_addr if request else "system",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    get_backend().write_audit_log(entry)


def register_user(name: str, email: str, password: str, role: str = "attendee") -> dict:
    """Create a new user account with securely hashed credentials."""
    clean_role = role if role in ("attendee", "organizer") else "attendee"
    user = {
        "user_id": str(uuid.uuid4()),
        "name": name.strip(),
        "email": email.strip().lower(),
        "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
        "role": clean_role,
        "status": "active",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    created = get_backend().create_user(user)
    log_audit(created["user_id"], created["email"], created["role"], "user:register", created["user_id"])
    return created


def authenticate_user(email: str, password: str) -> dict | None:
    """Verify email/password and ensure account is active."""
    user = get_backend().get_user_by_email(email.strip().lower())
    if not user or user.get("status") != "active":
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    log_audit(user["user_id"], user["email"], user["role"], "user:login", user["user_id"])
    return user


def load_current_user() -> None:
    """Load authenticated user into flask.g for the active request."""
    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return
    user = get_backend().get_user_by_id(user_id)
    if not user or user.get("status") != "active":
        session.clear()
        g.current_user = None
        return
    g.current_user = user


def _wants_json() -> bool:
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def login_required(fn):
    """Require an authenticated session."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not getattr(g, "current_user", None):
            if _wants_json():
                return jsonify({"error": "Authentication required."}), 401
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def roles_required(*allowed_roles: str):
    """Enforce role-based access control (RBAC) with audit logging on denial."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user:
                if _wants_json():
                    return jsonify({"error": "Authentication required."}), 401
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login", next=request.path))

            if user.get("role") not in allowed_roles:
                log_audit(
                    user["user_id"],
                    user["email"],
                    user.get("role", "unknown"),
                    f"rbac:denied:{request.endpoint}",
                    request.path,
                    outcome="DENY",
                )
                if _wants_json():
                    return jsonify({"error": "Forbidden: insufficient role permissions."}), 403
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
