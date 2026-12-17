"""SportSphere stateless Flask application factory with ProxyFix and Flask-Login."""

import os
import time

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_login import LoginManager
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import CONFIG_MAP
from app.models import User
from app.services.aws_client import SportSphereAWSClient
from app.services.metrics_service import metrics_collector
from app.services.seed_service import seed_sample_data


login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message_category = "warning"


def create_app(config_name: str | None = None, config_overrides: dict | None = None) -> Flask:
    """Create and configure the stateless SportSphere Flask application."""
    load_dotenv()

    env_name = config_name or os.environ.get("FLASK_ENV", "development")
    cfg_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])

    app = Flask(__name__)
    app.config.from_object(cfg_cls)
    if config_overrides:
        app.config.update(config_overrides)

    # Support reverse proxy X-Forwarded-* headers (AWS ALB / Nginx)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Initialize Boto3 / Moto dual-mode AWS client
    aws_client = SportSphereAWSClient(app.config)
    app.extensions["aws_client"] = aws_client

    if app.config.get("SEED_DEMO_DATA", True):
        seed_sample_data(aws_client)

    # Configure Flask-Login stateless loader
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        user_data = aws_client.get_user_by_id(user_id)
        if not user_data or user_data.get("status") != "active":
            return None
        return User(user_data)

    @app.before_request
    def _start_timer():
        request._start_time = time.perf_counter()

    @app.after_request
    def _record_metrics(response):
        start = getattr(request, "_start_time", None)
        if start is not None and request.endpoint != "static":
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            metrics_collector.record_http_request(
                endpoint=request.endpoint or request.path,
                status_code=response.status_code,
                duration_ms=elapsed_ms,
            )
            response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.2f}"
        return response

    @app.context_processor
    def _inject_globals():
        return {
            "use_local_mock": app.config.get("USE_LOCAL_MOCK", True),
            "aws_region": app.config.get("AWS_REGION", "us-east-1"),
        }

    # Register the 4 modular blueprints: auth, events, bookings, admin
    from app.routes.admin import admin_bp
    from app.routes.auth import auth_bp
    from app.routes.bookings import bookings_bp
    from app.routes.events import events_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(bookings_bp)
    app.register_blueprint(admin_bp)

    @app.route("/health")
    def health():
        aws_health = aws_client.check_aws_health()
        snap = metrics_collector.snapshot()
        status_code = 200 if aws_health["healthy"] else 503
        return (
            jsonify(
                {
                    "status": "healthy" if aws_health["healthy"] else "degraded",
                    "service": "SportSphere",
                    "version": app.config.get("APP_VERSION", "2.0.0"),
                    "uptime_seconds": snap["uptime_seconds"],
                    "aws": aws_health,
                }
            ),
            status_code,
        )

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
