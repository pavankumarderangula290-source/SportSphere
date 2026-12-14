"""Authentication blueprint (login, register, logout via Flask-Login)."""

from datetime import datetime, timezone
import uuid

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash

from app.models import User
from app.services.aws_client import DuplicateRecordError
from app.services.rbac import get_aws_client


auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("events.index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        aws = get_aws_client()
        user_data = aws.get_user_by_email(email)

        if not user_data or user_data.get("status") != "active" or not check_password_hash(user_data["password_hash"], password):
            flash("Invalid email or password, or account suspended.", "danger")
            return render_template("auth/login.html"), 401

        login_user(User(user_data), remember=True)
        flash(f"Welcome back, {user_data['name']}!", "success")

        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        if user_data["role"] == "admin":
            return redirect(url_for("admin.dashboard"))
        if user_data["role"] == "organizer":
            return redirect(url_for("events.organizer_portal"))
        return redirect(url_for("events.index"))

    return render_template("auth/login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("events.index"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "attendee")
        clean_role = role if role in ("attendee", "organizer") else "attendee"

        if not name or not email or len(password) < 6:
            flash("Please provide a valid name, email, and password (at least 6 characters).", "danger")
            return render_template("auth/register.html"), 400

        user_record = {
            "user_id": f"usr-{uuid.uuid4().hex[:8]}",
            "name": name,
            "email": email,
            "password_hash": generate_password_hash(password, method="pbkdf2:sha256"),
            "role": clean_role,
            "status": "active",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            get_aws_client().create_user(user_record)
        except DuplicateRecordError as exc:
            flash(str(exc), "danger")
            return render_template("auth/register.html"), 409

        login_user(User(user_record), remember=True)
        flash("Account created successfully! Welcome to SportSphere.", "success")
        if clean_role == "organizer":
            return redirect(url_for("events.organizer_portal"))
        return redirect(url_for("events.index"))

    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("events.index"))
