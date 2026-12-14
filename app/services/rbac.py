"""Role-based access control helpers for Flask-Login routes."""

from functools import wraps

from flask import abort, current_app, flash, jsonify, redirect, request, url_for
from flask_login import current_user


def get_aws_client():
    return current_app.extensions["aws_client"]


def roles_required(*allowed_roles: str):
    """Require an authenticated user whose role matches allowed_roles."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
                    return jsonify({"error": "Authentication required."}), 401
                flash("Please sign in to access this portal.", "warning")
                return redirect(url_for("auth.login", next=request.path))

            if not current_user.has_role(*allowed_roles):
                if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
                    return jsonify({"error": "Forbidden: insufficient role permissions."}), 403
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
