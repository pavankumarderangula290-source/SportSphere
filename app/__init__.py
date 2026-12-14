"""SportSphere Flask application factory."""

import os
import time

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request
from flask_cors import CORS

from app.config import CONFIG_MAP
from app.services.auth_service import load_current_user
from app.services.aws_client import create_cloud_backend
from app.services.metrics_service import metrics_collector
from app.services.seed_service import seed_initial_data


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    """Create and configure the SportSphere Flask application."""
    load_dotenv()

    env_name = config_name or os.environ.get("FLASK_ENV", "development")
    cfg_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(cfg_cls)
    if config_overrides:
        app.config.update(config_overrides)

    os.makedirs(app.instance_path, exist_ok=True)
    CORS(app, resources={r"/api/*": {"origins": "*"}})

    # Initialize AWS DynamoDB/SNS or Local Emulator backend
    backend = create_cloud_backend(app.config)
    app.extensions["cloud_backend"] = backend

    if app.config.get("SEED_DEMO_DATA", True):
        seed_initial_data(backend)

    # Register request lifecycle hooks
    @app.before_request
    def _before_request():
        g._req_start = time.perf_counter()
        load_current_user()

    @app.after_request
    def _after_request(response):
        start = getattr(g, "_req_start", None)
        if start is not None and request.endpoint != "static":
            duration_ms = (time.perf_counter() - start) * 1000.0
            metrics_collector.record_http_request(
                endpoint=request.endpoint or request.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
            )
            response.headers["X-Response-Time-Ms"] = f"{duration_ms:.2f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    @app.context_processor
    def _inject_globals():
        return {
            "current_user": getattr(g, "current_user", None),
            "storage_backend": app.config.get("STORAGE_BACKEND", "local"),
            "aws_region": app.config.get("AWS_REGION", "us-east-1"),
        }

    # Register blueprints
    from app.routes.admin import admin_bp
    from app.routes.api import api_bp
    from app.routes.auth import auth_bp
    from app.routes.bookings import bookings_bp
    from app.routes.events import events_bp
    from app.routes.organizer import organizer_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(bookings_bp)
    app.register_blueprint(organizer_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)

    @app.route("/health")
    def root_health():
        return jsonify({"status": "healthy", "service": "SportSphere"}), 200

    @app.errorhandler(403)
    def forbidden(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Forbidden"}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found"}), 404
        return render_template("errors/404.html"), 404

    return app
