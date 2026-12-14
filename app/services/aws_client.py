"""AWS DynamoDB & Amazon SNS integration layer with a thread-safe local emulator.

Supports two modes controlled by ``STORAGE_BACKEND``:
- ``aws``: Uses Boto3 to talk directly to Amazon DynamoDB and Amazon SNS (recommended
  with an IAM Instance Profile on EC2).
- ``local``: Uses a thread-safe SQLite-backed DynamoDB + SNS emulator with atomic
  conditional updates for zero-oversell ticket booking and offline testing.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
import os
import sqlite3
import threading
import time
import uuid

from app.services.metrics_service import metrics_collector


class ConditionalCheckFailedError(Exception):
    """Raised when an atomic DynamoDB ConditionExpression fails (e.g., sold out)."""


class DuplicateRecordError(Exception):
    """Raised when inserting a record that violates uniqueness constraints."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_dynamo(obj):
    """Recursively convert floats to Decimal for DynamoDB serialization."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_dynamo(v) for v in obj]
    return obj


def _from_dynamo(obj):
    """Recursively convert DynamoDB Decimals back to int/float."""
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _from_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_dynamo(v) for v in obj]
    return obj


class LocalEmulatorBackend:
    """Thread-safe SQLite emulator mirroring DynamoDB atomic operations & SNS pub/sub."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        user_id TEXT PRIMARY KEY,
                        email TEXT UNIQUE NOT NULL,
                        data TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS events (
                        event_id TEXT PRIMARY KEY,
                        organizer_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        available_tickets INTEGER NOT NULL,
                        data TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS bookings (
                        booking_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        event_id TEXT NOT NULL,
                        booking_code TEXT UNIQUE NOT NULL,
                        data TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS audit_logs (
                        log_id TEXT PRIMARY KEY,
                        created_at TEXT NOT NULL,
                        data TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS sns_messages (
                        message_id TEXT PRIMARY KEY,
                        topic_arn TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        message TEXT NOT NULL,
                        attributes TEXT NOT NULL,
                        published_at TEXT NOT NULL
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # --- Users ---
    def get_user_by_email(self, email: str) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM users WHERE email = ?", (email.lower(),)).fetchone()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return json.loads(row["data"]) if row else None
            finally:
                conn.close()

    def get_user_by_id(self, user_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM users WHERE user_id = ?", (user_id,)).fetchone()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return json.loads(row["data"]) if row else None
            finally:
                conn.close()

    def create_user(self, user: dict) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO users (user_id, email, data) VALUES (?, ?, ?)",
                    (user["user_id"], user["email"].lower(), json.dumps(user)),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return user
            except sqlite3.IntegrityError as exc:
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise DuplicateRecordError("Email already registered.") from exc
            finally:
                conn.close()

    def list_users(self) -> list[dict]:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT data FROM users").fetchall()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                users = [json.loads(r["data"]) for r in rows]
                users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
                return users
            finally:
                conn.close()

    def update_user(self, user_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM users WHERE user_id = ?", (user_id,)).fetchone()
                if not row:
                    return None
                user = json.loads(row["data"])
                user.update(updates)
                conn.execute("UPDATE users SET data = ? WHERE user_id = ?", (json.dumps(user), user_id))
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return user
            finally:
                conn.close()

    # --- Events ---
    def create_event(self, event: dict) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO events (event_id, organizer_id, status, available_tickets, data) VALUES (?, ?, ?, ?, ?)",
                    (
                        event["event_id"],
                        event["organizer_id"],
                        event["status"],
                        int(event["available_tickets"]),
                        json.dumps(event),
                    ),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return event
            finally:
                conn.close()

    def get_event(self, event_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM events WHERE event_id = ?", (event_id,)).fetchone()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return json.loads(row["data"]) if row else None
            finally:
                conn.close()

    def list_events(self, organizer_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                if organizer_id:
                    rows = conn.execute("SELECT data FROM events WHERE organizer_id = ?", (organizer_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT data FROM events").fetchall()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                events = [json.loads(r["data"]) for r in rows]
                events.sort(key=lambda e: e.get("event_date", ""))
                return events
            finally:
                conn.close()

    def update_event(self, event_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM events WHERE event_id = ?", (event_id,)).fetchone()
                if not row:
                    return None
                event = json.loads(row["data"])
                event.update(updates)
                event["updated_at"] = _now_iso()
                conn.execute(
                    "UPDATE events SET status = ?, available_tickets = ?, data = ? WHERE event_id = ?",
                    (event["status"], int(event["available_tickets"]), json.dumps(event), event_id),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return event
            finally:
                conn.close()

    def reserve_tickets_atomically(self, event_id: str, quantity: int, tier: str) -> dict:
        """Atomically decrement available_tickets only if event is active and stock >= quantity."""
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                row = conn.execute("SELECT data FROM events WHERE event_id = ?", (event_id,)).fetchone()
                if not row:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Event not found.")

                event = json.loads(row["data"])
                if event.get("status") != "published":
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Event is not open for ticket booking.")

                tiers = event.get("tiers", {})
                if tier not in tiers:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError(f"Invalid ticket tier: {tier}")

                tier_info = tiers[tier]
                if int(event["available_tickets"]) < quantity or int(tier_info["available"]) < quantity:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Insufficient ticket inventory remaining.")

                event["available_tickets"] = int(event["available_tickets"]) - quantity
                tier_info["available"] = int(tier_info["available"]) - quantity
                event["tickets_sold"] = int(event.get("tickets_sold", 0)) + quantity
                event["revenue"] = round(float(event.get("revenue", 0.0)) + float(tier_info["price"]) * quantity, 2)
                event["updated_at"] = _now_iso()

                conn.execute(
                    "UPDATE events SET available_tickets = ?, data = ? WHERE event_id = ?",
                    (event["available_tickets"], json.dumps(event), event_id),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return event
            finally:
                conn.close()

    def release_tickets_atomically(self, event_id: str, quantity: int, tier: str, refund_amount: float) -> dict | None:
        """Atomically restore tickets when a booking is cancelled."""
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                row = conn.execute("SELECT data FROM events WHERE event_id = ?", (event_id,)).fetchone()
                if not row:
                    conn.rollback()
                    return None
                event = json.loads(row["data"])
                event["available_tickets"] = min(
                    int(event["total_capacity"]),
                    int(event["available_tickets"]) + quantity,
                )
                if tier in event.get("tiers", {}):
                    t_info = event["tiers"][tier]
                    t_info["available"] = min(int(t_info["capacity"]), int(t_info["available"]) + quantity)
                event["tickets_sold"] = max(0, int(event.get("tickets_sold", 0)) - quantity)
                event["revenue"] = round(max(0.0, float(event.get("revenue", 0.0)) - refund_amount), 2)
                event["updated_at"] = _now_iso()

                conn.execute(
                    "UPDATE events SET available_tickets = ?, data = ? WHERE event_id = ?",
                    (event["available_tickets"], json.dumps(event), event_id),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return event
            finally:
                conn.close()

    # --- Bookings ---
    def create_booking(self, booking: dict) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO bookings (booking_id, user_id, event_id, booking_code, data) VALUES (?, ?, ?, ?, ?)",
                    (
                        booking["booking_id"],
                        booking["user_id"],
                        booking["event_id"],
                        booking["booking_code"],
                        json.dumps(booking),
                    ),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return booking
            finally:
                conn.close()

    def get_booking(self, booking_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return json.loads(row["data"]) if row else None
            finally:
                conn.close()

    def get_booking_by_code(self, booking_code: str) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM bookings WHERE booking_code = ?", (booking_code.upper(),)).fetchone()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return json.loads(row["data"]) if row else None
            finally:
                conn.close()

    def list_bookings(self, user_id: str | None = None, event_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                if user_id:
                    rows = conn.execute("SELECT data FROM bookings WHERE user_id = ?", (user_id,)).fetchall()
                elif event_id:
                    rows = conn.execute("SELECT data FROM bookings WHERE event_id = ?", (event_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT data FROM bookings").fetchall()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                bookings = [json.loads(r["data"]) for r in rows]
                bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
                return bookings
            finally:
                conn.close()

    def update_booking(self, booking_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
                if not row:
                    return None
                booking = json.loads(row["data"])
                booking.update(updates)
                booking["updated_at"] = _now_iso()
                conn.execute("UPDATE bookings SET data = ? WHERE booking_id = ?", (json.dumps(booking), booking_id))
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return booking
            finally:
                conn.close()

    # --- Audit Logs & SNS ---
    def write_audit_log(self, entry: dict) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO audit_logs (log_id, created_at, data) VALUES (?, ?, ?)",
                    (entry["log_id"], entry["created_at"], json.dumps(entry)),
                )
                conn.commit()
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
                return entry
            finally:
                conn.close()

    def list_audit_logs(self, limit: int = 50) -> list[dict]:
        t0 = time.perf_counter()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT data FROM audit_logs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
                return [json.loads(r["data"]) for r in rows]
            finally:
                conn.close()

    def publish_sns(self, topic_arn: str, subject: str, message: str, attributes: dict | None = None) -> dict:
        msg_id = str(uuid.uuid4())
        payload = {
            "message_id": msg_id,
            "topic_arn": topic_arn or "arn:aws:sns:local:000000000000:SportSphere-Local-Topic",
            "subject": subject[:100],
            "message": message,
            "attributes": attributes or {},
            "published_at": _now_iso(),
            "delivery_mode": "local_simulator",
        }
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO sns_messages (message_id, topic_arn, subject, message, attributes, published_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        payload["message_id"],
                        payload["topic_arn"],
                        payload["subject"],
                        payload["message"],
                        json.dumps(payload["attributes"]),
                        payload["published_at"],
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        metrics_collector.record_sns_publish()
        return payload

    def list_sns_messages(self, limit: int = 50) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM sns_messages ORDER BY published_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [
                    {
                        "message_id": r["message_id"],
                        "topic_arn": r["topic_arn"],
                        "subject": r["subject"],
                        "message": r["message"],
                        "attributes": json.loads(r["attributes"]),
                        "published_at": r["published_at"],
                        "delivery_mode": "local_simulator",
                    }
                    for r in rows
                ]
            finally:
                conn.close()


class Boto3CloudBackend:
    """Production AWS backend powered by Boto3 Amazon DynamoDB and Amazon SNS."""

    def __init__(self, config: dict):
        import boto3
        from botocore.exceptions import ClientError

        self._ClientError = ClientError
        region = config.get("AWS_REGION", "us-east-1")
        endpoint_url = config.get("DYNAMODB_ENDPOINT_URL")

        self.dynamodb = boto3.resource("dynamodb", region_name=region, endpoint_url=endpoint_url)
        self.sns = boto3.client("sns", region_name=region)
        self.sns_topic_arn = config.get("SNS_BOOKING_TOPIC_ARN", "")

        self.users_table = self.dynamodb.Table(config["DYNAMODB_USERS_TABLE"])
        self.events_table = self.dynamodb.Table(config["DYNAMODB_EVENTS_TABLE"])
        self.bookings_table = self.dynamodb.Table(config["DYNAMODB_BOOKINGS_TABLE"])
        self.audit_table = self.dynamodb.Table(config["DYNAMODB_AUDIT_TABLE"])
        self._sns_history: list[dict] = []
        self._sns_lock = threading.Lock()

    # --- Users ---
    def get_user_by_email(self, email: str) -> dict | None:
        from boto3.dynamodb.conditions import Key

        t0 = time.perf_counter()
        resp = self.users_table.query(
            IndexName="email-index",
            KeyConditionExpression=Key("email").eq(email.lower()),
        )
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def get_user_by_id(self, user_id: str) -> dict | None:
        t0 = time.perf_counter()
        resp = self.users_table.get_item(Key={"user_id": user_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def create_user(self, user: dict) -> dict:
        t0 = time.perf_counter()
        existing = self.get_user_by_email(user["email"])
        if existing:
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
            raise DuplicateRecordError("Email already registered.")
        item = _to_dynamo({**user, "email": user["email"].lower()})
        try:
            self.users_table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(user_id)",
            )
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
            return user
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise DuplicateRecordError("User already exists.") from exc
            raise

    def list_users(self) -> list[dict]:
        t0 = time.perf_counter()
        resp = self.users_table.scan()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        users = [_from_dynamo(i) for i in resp.get("Items", [])]
        users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
        return users

    def update_user(self, user_id: str, updates: dict) -> dict | None:
        user = self.get_user_by_id(user_id)
        if not user:
            return None
        user.update(updates)
        t0 = time.perf_counter()
        self.users_table.put_item(Item=_to_dynamo(user))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return user

    # --- Events ---
    def create_event(self, event: dict) -> dict:
        t0 = time.perf_counter()
        self.events_table.put_item(Item=_to_dynamo(event))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def get_event(self, event_id: str) -> dict | None:
        t0 = time.perf_counter()
        resp = self.events_table.get_item(Key={"event_id": event_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def list_events(self, organizer_id: str | None = None) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        t0 = time.perf_counter()
        if organizer_id:
            resp = self.events_table.query(
                IndexName="organizer-index",
                KeyConditionExpression=Key("organizer_id").eq(organizer_id),
            )
        else:
            resp = self.events_table.scan()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        events = [_from_dynamo(i) for i in resp.get("Items", [])]
        events.sort(key=lambda e: e.get("event_date", ""))
        return events

    def update_event(self, event_id: str, updates: dict) -> dict | None:
        event = self.get_event(event_id)
        if not event:
            return None
        event.update(updates)
        event["updated_at"] = _now_iso()
        t0 = time.perf_counter()
        self.events_table.put_item(Item=_to_dynamo(event))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def reserve_tickets_atomically(self, event_id: str, quantity: int, tier: str) -> dict:
        """Use DynamoDB ConditionExpression to atomically decrement tier & total inventory."""
        t0 = time.perf_counter()
        event = self.get_event(event_id)
        if not event:
            raise ConditionalCheckFailedError("Event not found.")
        if tier not in event.get("tiers", {}):
            raise ConditionalCheckFailedError(f"Invalid ticket tier: {tier}")

        unit_price = Decimal(str(event["tiers"][tier]["price"]))
        total_delta = unit_price * Decimal(str(quantity))

        try:
            resp = self.events_table.update_item(
                Key={"event_id": event_id},
                UpdateExpression=(
                    "SET available_tickets = available_tickets - :qty, "
                    "tiers.#tier.#avail = tiers.#tier.#avail - :qty, "
                    "tickets_sold = tickets_sold + :qty, "
                    "revenue = revenue + :rev, "
                    "updated_at = :now"
                ),
                ConditionExpression=(
                    "#st = :published AND available_tickets >= :qty AND tiers.#tier.#avail >= :qty"
                ),
                ExpressionAttributeNames={
                    "#st": "status",
                    "#tier": tier,
                    "#avail": "available",
                },
                ExpressionAttributeValues={
                    ":qty": quantity,
                    ":rev": total_delta,
                    ":published": "published",
                    ":now": _now_iso(),
                },
                ReturnValues="ALL_NEW",
            )
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
            return _from_dynamo(resp["Attributes"])
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise ConditionalCheckFailedError("Event is unavailable or insufficient tickets left.") from exc
            raise

    def release_tickets_atomically(self, event_id: str, quantity: int, tier: str, refund_amount: float) -> dict | None:
        t0 = time.perf_counter()
        try:
            resp = self.events_table.update_item(
                Key={"event_id": event_id},
                UpdateExpression=(
                    "SET available_tickets = available_tickets + :qty, "
                    "tiers.#tier.#avail = tiers.#tier.#avail + :qty, "
                    "tickets_sold = tickets_sold - :qty, "
                    "revenue = revenue - :rev, "
                    "updated_at = :now"
                ),
                ExpressionAttributeNames={"#tier": tier, "#avail": "available"},
                ExpressionAttributeValues={
                    ":qty": quantity,
                    ":rev": Decimal(str(refund_amount)),
                    ":now": _now_iso(),
                },
                ReturnValues="ALL_NEW",
            )
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
            return _from_dynamo(resp["Attributes"])
        except self._ClientError:
            return None

    # --- Bookings ---
    def create_booking(self, booking: dict) -> dict:
        t0 = time.perf_counter()
        self.bookings_table.put_item(Item=_to_dynamo(booking))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    def get_booking(self, booking_id: str) -> dict | None:
        t0 = time.perf_counter()
        resp = self.bookings_table.get_item(Key={"booking_id": booking_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def get_booking_by_code(self, booking_code: str) -> dict | None:
        from boto3.dynamodb.conditions import Attr

        t0 = time.perf_counter()
        resp = self.bookings_table.scan(FilterExpression=Attr("booking_code").eq(booking_code.upper()))
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def list_bookings(self, user_id: str | None = None, event_id: str | None = None) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        t0 = time.perf_counter()
        if user_id:
            resp = self.bookings_table.query(
                IndexName="user-index",
                KeyConditionExpression=Key("user_id").eq(user_id),
            )
        elif event_id:
            resp = self.bookings_table.query(
                IndexName="event-index",
                KeyConditionExpression=Key("event_id").eq(event_id),
            )
        else:
            resp = self.bookings_table.scan()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        bookings = [_from_dynamo(i) for i in resp.get("Items", [])]
        bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
        return bookings

    def update_booking(self, booking_id: str, updates: dict) -> dict | None:
        booking = self.get_booking(booking_id)
        if not booking:
            return None
        booking.update(updates)
        booking["updated_at"] = _now_iso()
        t0 = time.perf_counter()
        self.bookings_table.put_item(Item=_to_dynamo(booking))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    # --- Audit Logs & SNS ---
    def write_audit_log(self, entry: dict) -> dict:
        t0 = time.perf_counter()
        self.audit_table.put_item(Item=_to_dynamo(entry))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return entry

    def list_audit_logs(self, limit: int = 50) -> list[dict]:
        t0 = time.perf_counter()
        resp = self.audit_table.scan(Limit=limit)
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        items = [_from_dynamo(i) for i in resp.get("Items", [])]
        items.sort(key=lambda i: i.get("created_at", ""), reverse=True)
        return items[:limit]

    def publish_sns(self, topic_arn: str, subject: str, message: str, attributes: dict | None = None) -> dict:
        arn = topic_arn or self.sns_topic_arn
        sns_attrs = {
            k: {"DataType": "String", "StringValue": str(v)}
            for k, v in (attributes or {}).items()
        }
        msg_id = "aws-sns-skipped"
        if arn:
            resp = self.sns.publish(
                TopicArn=arn,
                Subject=subject[:100],
                Message=message,
                MessageAttributes=sns_attrs,
            )
            msg_id = resp.get("MessageId", "unknown")

        record = {
            "message_id": msg_id,
            "topic_arn": arn or "unconfigured",
            "subject": subject[:100],
            "message": message,
            "attributes": attributes or {},
            "published_at": _now_iso(),
            "delivery_mode": "aws_sns",
        }
        with self._sns_lock:
            self._sns_history.insert(0, record)
            self._sns_history = self._sns_history[:100]
        metrics_collector.record_sns_publish()
        return record

    def list_sns_messages(self, limit: int = 50) -> list[dict]:
        with self._sns_lock:
            return list(self._sns_history[:limit])


class PostgresCloudBackend:
    """Render PostgreSQL backend with ACID row-level locking for zero-oversell bookings."""

    def __init__(self, database_url: str, sns_topic_arn: str = "", aws_region: str = "us-east-1"):
        if not database_url:
            raise ValueError("DATABASE_URL is required when STORAGE_BACKEND=postgres.")
        if database_url.startswith("postgres://"):
            database_url = database_url.replace("postgres://", "postgresql://", 1)
        self.database_url = database_url
        self.sns_topic_arn = sns_topic_arn
        self.aws_region = aws_region

        try:
            import psycopg2
            import psycopg2.extras

            self._driver = "psycopg2"
            self._psycopg2 = psycopg2
            self._integrity_err = psycopg2.IntegrityError
        except ImportError:
            import psycopg

            self._driver = "psycopg"
            self._psycopg = psycopg
            self._integrity_err = psycopg.errors.UniqueViolation

        self._init_schema()

    def _connect(self):
        if self._driver == "psycopg2":
            return self._psycopg2.connect(self.database_url)
        return self._psycopg.connect(self.database_url)

    def _init_schema(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS sportsphere_users (
            user_id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            data JSONB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sportsphere_events (
            event_id TEXT PRIMARY KEY,
            organizer_id TEXT NOT NULL,
            status TEXT NOT NULL,
            available_tickets INTEGER NOT NULL,
            data JSONB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_events_organizer ON sportsphere_events (organizer_id);
        CREATE TABLE IF NOT EXISTS sportsphere_bookings (
            booking_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            booking_code TEXT UNIQUE NOT NULL,
            data JSONB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_bookings_user ON sportsphere_bookings (user_id);
        CREATE INDEX IF NOT EXISTS idx_bookings_event ON sportsphere_bookings (event_id);
        CREATE TABLE IF NOT EXISTS sportsphere_audit_logs (
            log_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            data JSONB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sportsphere_sns_messages (
            message_id TEXT PRIMARY KEY,
            topic_arn TEXT NOT NULL,
            subject TEXT NOT NULL,
            message TEXT NOT NULL,
            attributes JSONB NOT NULL,
            published_at TEXT NOT NULL
        );
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()

    @staticmethod
    def _decode(val) -> dict:
        return val if isinstance(val, dict) else json.loads(val)

    # --- Users ---
    def get_user_by_email(self, email: str) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_users WHERE email = %s", (email.lower(),))
                row = cur.fetchone()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return self._decode(row[0]) if row else None

    def get_user_by_id(self, user_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_users WHERE user_id = %s", (user_id,))
                row = cur.fetchone()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return self._decode(row[0]) if row else None

    def create_user(self, user: dict) -> dict:
        t0 = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO sportsphere_users (user_id, email, data) VALUES (%s, %s, %s::jsonb)",
                        (user["user_id"], user["email"].lower(), json.dumps(user)),
                    )
                conn.commit()
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
            return user
        except self._integrity_err as exc:
            metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
            raise DuplicateRecordError("Email already registered.") from exc

    def list_users(self) -> list[dict]:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_users")
                rows = cur.fetchall()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        users = [self._decode(r[0]) for r in rows]
        users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
        return users

    def update_user(self, user_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_users WHERE user_id = %s FOR UPDATE", (user_id,))
                row = cur.fetchone()
                if not row:
                    return None
                user = self._decode(row[0])
                user.update(updates)
                cur.execute(
                    "UPDATE sportsphere_users SET data = %s::jsonb WHERE user_id = %s",
                    (json.dumps(user), user_id),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return user

    # --- Events ---
    def create_event(self, event: dict) -> dict:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sportsphere_events (event_id, organizer_id, status, available_tickets, data) VALUES (%s, %s, %s, %s, %s::jsonb)",
                    (
                        event["event_id"],
                        event["organizer_id"],
                        event["status"],
                        int(event["available_tickets"]),
                        json.dumps(event),
                    ),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def get_event(self, event_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_events WHERE event_id = %s", (event_id,))
                row = cur.fetchone()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return self._decode(row[0]) if row else None

    def list_events(self, organizer_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                if organizer_id:
                    cur.execute("SELECT data FROM sportsphere_events WHERE organizer_id = %s", (organizer_id,))
                else:
                    cur.execute("SELECT data FROM sportsphere_events")
                rows = cur.fetchall()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        events = [self._decode(r[0]) for r in rows]
        events.sort(key=lambda e: e.get("event_date", ""))
        return events

    def update_event(self, event_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_events WHERE event_id = %s FOR UPDATE", (event_id,))
                row = cur.fetchone()
                if not row:
                    return None
                event = self._decode(row[0])
                event.update(updates)
                event["updated_at"] = _now_iso()
                cur.execute(
                    "UPDATE sportsphere_events SET status = %s, available_tickets = %s, data = %s::jsonb WHERE event_id = %s",
                    (event["status"], int(event["available_tickets"]), json.dumps(event), event_id),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def reserve_tickets_atomically(self, event_id: str, quantity: int, tier: str) -> dict:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_events WHERE event_id = %s FOR UPDATE", (event_id,))
                row = cur.fetchone()
                if not row:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Event not found.")

                event = self._decode(row[0])
                if event.get("status") != "published":
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Event is not open for ticket booking.")

                tiers = event.get("tiers", {})
                if tier not in tiers:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError(f"Invalid ticket tier: {tier}")

                tier_info = tiers[tier]
                if int(event["available_tickets"]) < quantity or int(tier_info["available"]) < quantity:
                    conn.rollback()
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Insufficient ticket inventory remaining.")

                event["available_tickets"] = int(event["available_tickets"]) - quantity
                tier_info["available"] = int(tier_info["available"]) - quantity
                event["tickets_sold"] = int(event.get("tickets_sold", 0)) + quantity
                event["revenue"] = round(float(event.get("revenue", 0.0)) + float(tier_info["price"]) * quantity, 2)
                event["updated_at"] = _now_iso()

                cur.execute(
                    "UPDATE sportsphere_events SET available_tickets = %s, data = %s::jsonb WHERE event_id = %s",
                    (event["available_tickets"], json.dumps(event), event_id),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def release_tickets_atomically(self, event_id: str, quantity: int, tier: str, refund_amount: float) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_events WHERE event_id = %s FOR UPDATE", (event_id,))
                row = cur.fetchone()
                if not row:
                    conn.rollback()
                    return None
                event = self._decode(row[0])
                event["available_tickets"] = min(
                    int(event["total_capacity"]),
                    int(event["available_tickets"]) + quantity,
                )
                if tier in event.get("tiers", {}):
                    t_info = event["tiers"][tier]
                    t_info["available"] = min(int(t_info["capacity"]), int(t_info["available"]) + quantity)
                event["tickets_sold"] = max(0, int(event.get("tickets_sold", 0)) - quantity)
                event["revenue"] = round(max(0.0, float(event.get("revenue", 0.0)) - refund_amount), 2)
                event["updated_at"] = _now_iso()

                cur.execute(
                    "UPDATE sportsphere_events SET available_tickets = %s, data = %s::jsonb WHERE event_id = %s",
                    (event["available_tickets"], json.dumps(event), event_id),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    # --- Bookings ---
    def create_booking(self, booking: dict) -> dict:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sportsphere_bookings (booking_id, user_id, event_id, booking_code, data) VALUES (%s, %s, %s, %s, %s::jsonb)",
                    (
                        booking["booking_id"],
                        booking["user_id"],
                        booking["event_id"],
                        booking["booking_code"],
                        json.dumps(booking),
                    ),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    def get_booking(self, booking_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_bookings WHERE booking_id = %s", (booking_id,))
                row = cur.fetchone()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return self._decode(row[0]) if row else None

    def get_booking_by_code(self, booking_code: str) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_bookings WHERE booking_code = %s", (booking_code.upper(),))
                row = cur.fetchone()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return self._decode(row[0]) if row else None

    def list_bookings(self, user_id: str | None = None, event_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                if user_id:
                    cur.execute("SELECT data FROM sportsphere_bookings WHERE user_id = %s", (user_id,))
                elif event_id:
                    cur.execute("SELECT data FROM sportsphere_bookings WHERE event_id = %s", (event_id,))
                else:
                    cur.execute("SELECT data FROM sportsphere_bookings")
                rows = cur.fetchall()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        bookings = [self._decode(r[0]) for r in rows]
        bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
        return bookings

    def update_booking(self, booking_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT data FROM sportsphere_bookings WHERE booking_id = %s FOR UPDATE", (booking_id,))
                row = cur.fetchone()
                if not row:
                    return None
                booking = self._decode(row[0])
                booking.update(updates)
                booking["updated_at"] = _now_iso()
                cur.execute(
                    "UPDATE sportsphere_bookings SET data = %s::jsonb WHERE booking_id = %s",
                    (json.dumps(booking), booking_id),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    # --- Audit Logs & SNS ---
    def write_audit_log(self, entry: dict) -> dict:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sportsphere_audit_logs (log_id, created_at, data) VALUES (%s, %s, %s::jsonb)",
                    (entry["log_id"], entry["created_at"], json.dumps(entry)),
                )
            conn.commit()
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return entry

    def list_audit_logs(self, limit: int = 50) -> list[dict]:
        t0 = time.perf_counter()
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT data FROM sportsphere_audit_logs ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
                rows = cur.fetchall()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        return [self._decode(r[0]) for r in rows]

    def publish_sns(self, topic_arn: str, subject: str, message: str, attributes: dict | None = None) -> dict:
        arn = topic_arn or self.sns_topic_arn
        msg_id = str(uuid.uuid4())
        delivery_mode = "render_postgres_broker"

        if arn:
            try:
                import boto3

                sns = boto3.client("sns", region_name=self.aws_region)
                resp = sns.publish(
                    TopicArn=arn,
                    Subject=subject[:100],
                    Message=message,
                    MessageAttributes={
                        k: {"DataType": "String", "StringValue": str(v)}
                        for k, v in (attributes or {}).items()
                    },
                )
                msg_id = resp.get("MessageId", msg_id)
                delivery_mode = "aws_sns"
            except Exception:
                pass

        payload = {
            "message_id": msg_id,
            "topic_arn": arn or "arn:aws:sns:render:000000000000:SportSphere-Render-Topic",
            "subject": subject[:100],
            "message": message,
            "attributes": attributes or {},
            "published_at": _now_iso(),
            "delivery_mode": delivery_mode,
        }
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sportsphere_sns_messages (message_id, topic_arn, subject, message, attributes, published_at) VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
                    (
                        payload["message_id"],
                        payload["topic_arn"],
                        payload["subject"],
                        payload["message"],
                        json.dumps(payload["attributes"]),
                        payload["published_at"],
                    ),
                )
            conn.commit()
        metrics_collector.record_sns_publish()
        return payload

    def list_sns_messages(self, limit: int = 50) -> list[dict]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT message_id, topic_arn, subject, message, attributes, published_at FROM sportsphere_sns_messages ORDER BY published_at DESC LIMIT %s",
                    (limit,),
                )
                rows = cur.fetchall()
        return [
            {
                "message_id": r[0],
                "topic_arn": r[1],
                "subject": r[2],
                "message": r[3],
                "attributes": self._decode(r[4]),
                "published_at": r[5],
                "delivery_mode": "render_postgres_broker",
            }
            for r in rows
        ]


def create_cloud_backend(config: dict) -> LocalEmulatorBackend | Boto3CloudBackend | PostgresCloudBackend:
    """Factory that builds the configured DynamoDB, Render PostgreSQL, or local emulator backend."""
    mode = config.get("STORAGE_BACKEND", "local").lower()
    if mode == "aws":
        return Boto3CloudBackend(config)
    if mode in ("postgres", "render"):
        return PostgresCloudBackend(
            database_url=config.get("DATABASE_URL", ""),
            sns_topic_arn=config.get("SNS_BOOKING_TOPIC_ARN", ""),
            aws_region=config.get("AWS_REGION", "us-east-1"),
        )
    return LocalEmulatorBackend(config["LOCAL_DB_PATH"])
