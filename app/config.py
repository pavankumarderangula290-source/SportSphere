"""Configuration classes for SportSphere (AWS Production & Local Moto Mock)."""

import os
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()


def _as_bool(val: str | bool | None, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None or val == "":
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")


class BaseConfig:
    """Base stateless configuration (cookie sessions, no local disk persistence)."""

    APP_NAME = "SportSphere"
    APP_VERSION = "2.0.0"
    SECRET_KEY = os.environ.get("SECRET_KEY", "sportsphere-dev-secret-key-change-in-production")

    # Stateless signed-cookie session hardening for AWS ALB / reverse proxy
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _as_bool(os.environ.get("SESSION_COOKIE_SECURE"), False)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)

    # Dual-mode AWS flag: True -> Moto mock; False -> Real AWS DynamoDB + SNS
    USE_LOCAL_MOCK = _as_bool(os.environ.get("USE_LOCAL_MOCK"), True)

    # AWS Settings
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
    AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID", "")
    AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
    DYNAMODB_USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "SportSphere_Users")
    DYNAMODB_EVENTS_TABLE = os.environ.get("DYNAMODB_EVENTS_TABLE", "SportSphere_Events")
    DYNAMODB_BOOKINGS_TABLE = os.environ.get("DYNAMODB_BOOKINGS_TABLE", "SportSphere_Bookings")
    SNS_TOPIC_NAME = os.environ.get("SNS_TOPIC_NAME", "SportSphere-Alerts")
    SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

    # Auto-seed demo accounts and matches when empty
    SEED_DEMO_DATA = _as_bool(os.environ.get("SEED_DEMO_DATA"), True)


class DevelopmentConfig(BaseConfig):
    """Local development with Moto AWS mock."""

    DEBUG = True


class ProductionConfig(BaseConfig):
    """Production configuration for AWS behind Gunicorn + reverse proxy."""

    DEBUG = False
    USE_LOCAL_MOCK = _as_bool(os.environ.get("USE_LOCAL_MOCK"), False)
    SESSION_COOKIE_SECURE = _as_bool(os.environ.get("SESSION_COOKIE_SECURE"), False)


class TestingConfig(BaseConfig):
    """Isolated testing configuration using Moto AWS mock."""

    TESTING = True
    USE_LOCAL_MOCK = True
    SEED_DEMO_DATA = True
    AWS_REGION = "us-east-1"
    SNS_TOPIC_ARN = ""


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
