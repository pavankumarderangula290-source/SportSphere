"""Authentication routes (register, login, logout, profile)."""

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from app.services.auth_service import authenticate_user, login_required, register_user
from app.services.aws_client import DuplicateRecordError


auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(url_for("events.index"))

    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        user = authenticate_user(email, password)
        if not user:
            flash("Invalid email or password, or account suspended.", "danger")
            return render_template("auth/login.html"), 401

        session.clear()
        session["user_id"] = user["user_id"]
        session.permanent = True
        flash(f"Welcome back, {user['name']}!", "success")

        next_url = request.args.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        if user["role"] == "admin":
            return redirect(url_for("admin.dashboard"))
        if user["role"] == "organizer":
            return redirect(url_for("organizer.dashboard"))
        return redirect(url_for("events.index"))

    return render_template("auth/login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if g.current_user:
        return redirect(url_for("events.index"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "attendee")

        if not name or not email or len(password) < 6:
            flash("Please provide a valid name, email, and password (at least 6 characters).", "danger")
            return render_template("auth/register.html"), 400

        try:
            user = register_user(name=name, email=email, password=password, role=role)
        except DuplicateRecordError as exc:
            flash(str(exc), "danger")
            return render_template("auth/register.html"), 409

        session.clear()
        session["user_id"] = user["user_id"]
        session.permanent = True
        flash("Account created successfully! Welcome to SportSphere.", "success")
        if user["role"] == "organizer":
            return redirect(url_for("organizer.dashboard"))
        return redirect(url_for("events.index"))

    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("events.index"))
