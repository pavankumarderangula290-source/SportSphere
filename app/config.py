"""Configuration classes for the SportSphere Flask platform."""

import os
from datetime import timedelta


class BaseConfig:
    """Base configuration shared across all environments."""

    APP_NAME = "SportSphere"
    APP_VERSION = "1.0.0"
    SECRET_KEY = os.environ.get("SECRET_KEY", "sportsphere-dev-secret-key-change-me")

    # Session hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # Database URL (Render PostgreSQL connection string)
    _raw_db_url = os.environ.get("DATABASE_URL", "")
    if _raw_db_url.startswith("postgres://"):
        _raw_db_url = _raw_db_url.replace("postgres://", "postgresql://", 1)
    DATABASE_URL = _raw_db_url

    # Backend mode: "local" (SQLite), "postgres" (Render PostgreSQL), or "aws" (Boto3 DynamoDB + SNS)
    STORAGE_BACKEND = (
        os.environ.get("STORAGE_BACKEND")
        or ("postgres" if _raw_db_url else "local")
    ).lower()

    # AWS Settings
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
    DYNAMODB_ENDPOINT_URL = os.environ.get("DYNAMODB_ENDPOINT_URL") or None
    DYNAMODB_USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "SportSphere_Users")
    DYNAMODB_EVENTS_TABLE = os.environ.get("DYNAMODB_EVENTS_TABLE", "SportSphere_Events")
    DYNAMODB_BOOKINGS_TABLE = os.environ.get("DYNAMODB_BOOKINGS_TABLE", "SportSphere_Bookings")
    DYNAMODB_AUDIT_TABLE = os.environ.get("DYNAMODB_AUDIT_TABLE", "SportSphere_AuditLogs")
    SNS_BOOKING_TOPIC_ARN = os.environ.get("SNS_BOOKING_TOPIC_ARN", "")

    # Local emulator DB path
    LOCAL_DB_PATH = os.environ.get(
        "LOCAL_DB_PATH",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "instance", "sportsphere_local.db"),
    )

    # Seed sample data on startup when empty
    SEED_DEMO_DATA = os.environ.get("SEED_DEMO_DATA", "true").lower() == "true"


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True


class ProductionConfig(BaseConfig):
    """Production configuration for Render (PostgreSQL) or AWS EC2 (DynamoDB + SNS)."""

    DEBUG = False
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    STORAGE_BACKEND = (
        os.environ.get("STORAGE_BACKEND")
        or ("postgres" if BaseConfig.DATABASE_URL else "aws")
    ).lower()


class TestingConfig(BaseConfig):
    """Isolated testing configuration."""

    TESTING = True
    STORAGE_BACKEND = "local"
    SEED_DEMO_DATA = True


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
