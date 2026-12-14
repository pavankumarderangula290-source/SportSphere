"""Flask-Login user model backed by Amazon DynamoDB records."""

from flask_login import UserMixin


VALID_ROLES = ("attendee", "organizer", "admin")


class User(UserMixin):
    """Stateless UserMixin wrapper hydrated from SportSphere_Users in DynamoDB."""

    def __init__(self, data: dict):
        self.data = data
        self.id = data["user_id"]
        self.user_id = data["user_id"]
        self.email = data["email"]
        self.name = data["name"]
        self.role = data.get("role", "attendee")
        self.status = data.get("status", "active")
        self.password_hash = data.get("password_hash", "")
        self.created_at = data.get("created_at", "")

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def has_role(self, *roles: str) -> bool:
        return self.role in roles
