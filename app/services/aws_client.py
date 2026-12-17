"""Dual-mode AWS Boto3 service layer for Amazon DynamoDB and Amazon SNS.

- Production Mode (USE_LOCAL_MOCK=False): Connects to live AWS DynamoDB & SNS
  using AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and AWS_REGION.
- Local Mock Mode (USE_LOCAL_MOCK=True): Runs identical Boto3 calls against
  Moto's in-memory AWS DynamoDB & SNS emulator so the full stack works offline.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
from decimal import Decimal
import os
import threading
import time

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from app.services.metrics_service import metrics_collector


SPORT_CATEGORIES = ["Cricket", "Football", "Kabaddi", "Tennis", "Motorsport"]
TICKET_TIERS = ["General Stand", "Premium", "VIP Hospitality Box"]

_MOCK_LOCK = threading.Lock()
_MOCK_INSTANCE = None


class ConditionalCheckFailedError(Exception):
    """Raised when DynamoDB ConditionExpression fails (e.g., sold out or inactive)."""


class DuplicateRecordError(Exception):
    """Raised when attempting to register an already existing user email."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_dynamo(obj):
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_dynamo(v) for v in obj]
    return obj


def _from_dynamo(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _from_dynamo(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_dynamo(v) for v in obj]
    return obj


def ensure_moto_started() -> None:
    """Start Moto mock_aws() once per process for local mock execution."""
    global _MOCK_INSTANCE
    with _MOCK_LOCK:
        if _MOCK_INSTANCE is None:
            from moto import mock_aws

            os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
            os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
            os.environ.setdefault("AWS_SECURITY_TOKEN", "testing")
            os.environ.setdefault("AWS_SESSION_TOKEN", "testing")
            _MOCK_INSTANCE = mock_aws()
            _MOCK_INSTANCE.start()


def reset_moto_state() -> None:
    """Reset Moto mock state (primarily used between isolated unit tests)."""
    global _MOCK_INSTANCE
    with _MOCK_LOCK:
        if _MOCK_INSTANCE is not None:
            _MOCK_INSTANCE.stop()
            _MOCK_INSTANCE = None


def provision_aws_resources(
    dynamodb_client,
    sns_client,
    users_table: str,
    events_table: str,
    bookings_table: str,
    sns_topic_name: str = "SportSphere-Alerts",
) -> str:
    """Create the 3 DynamoDB tables (with GSIs) and SNS topic if they do not exist."""
    existing = set(dynamodb_client.list_tables().get("TableNames", []))
    table_specs = [
        {
            "TableName": users_table,
            "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "email", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "email-index",
                    "KeySchema": [{"AttributeName": "email", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        },
        {
            "TableName": events_table,
            "KeySchema": [{"AttributeName": "event_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "event_id", "AttributeType": "S"},
                {"AttributeName": "organizer_id", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "organizer-index",
                    "KeySchema": [{"AttributeName": "organizer_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        },
        {
            "TableName": bookings_table,
            "KeySchema": [{"AttributeName": "booking_id", "KeyType": "HASH"}],
            "AttributeDefinitions": [
                {"AttributeName": "booking_id", "AttributeType": "S"},
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "event_id", "AttributeType": "S"},
            ],
            "GlobalSecondaryIndexes": [
                {
                    "IndexName": "user-index",
                    "KeySchema": [{"AttributeName": "user_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "event-index",
                    "KeySchema": [{"AttributeName": "event_id", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        },
    ]

    for spec in table_specs:
        if spec["TableName"] not in existing:
            dynamodb_client.create_table(**spec, BillingMode="PAY_PER_REQUEST")
            waiter = dynamodb_client.get_waiter("table_exists")
            waiter.wait(TableName=spec["TableName"])

    topic_resp = sns_client.create_topic(Name=sns_topic_name)
    return topic_resp["TopicArn"]


class SportSphereAWSClient:
    """Unified Boto3 client for Amazon DynamoDB and Amazon SNS (Live AWS or Moto Mock)."""

    def __init__(self, config: dict):
        self.use_local_mock = bool(config.get("USE_LOCAL_MOCK", True))
        self.region = config.get("AWS_REGION", "us-east-1")
        self.users_table_name = config.get("DYNAMODB_USERS_TABLE", "SportSphere_Users")
        self.events_table_name = config.get("DYNAMODB_EVENTS_TABLE", "SportSphere_Events")
        self.bookings_table_name = config.get("DYNAMODB_BOOKINGS_TABLE", "SportSphere_Bookings")
        self.sns_topic_name = config.get("SNS_TOPIC_NAME", "SportSphere-Alerts")
        self.sns_topic_arn = config.get("SNS_TOPIC_ARN", "")

        # Moto's in-memory Python store requires process-local synchronization under high concurrency;
        # real DynamoDB handles atomicity server-side with zero Python locking.
        self._mock_op_lock = threading.RLock() if self.use_local_mock else None

        if self.use_local_mock:
            ensure_moto_started()

        boto_kwargs = {"region_name": self.region}
        if not self.use_local_mock:
            if config.get("AWS_ACCESS_KEY_ID") and config.get("AWS_SECRET_ACCESS_KEY"):
                boto_kwargs["aws_access_key_id"] = config["AWS_ACCESS_KEY_ID"]
                boto_kwargs["aws_secret_access_key"] = config["AWS_SECRET_ACCESS_KEY"]

        self.dynamodb = boto3.resource("dynamodb", **boto_kwargs)
        self.dynamodb_client = self.dynamodb.meta.client
        self.sns = boto3.client("sns", **boto_kwargs)

        if self.use_local_mock:
            with self._guard():
                arn = provision_aws_resources(
                    self.dynamodb_client,
                    self.sns,
                    self.users_table_name,
                    self.events_table_name,
                    self.bookings_table_name,
                    self.sns_topic_name,
                )
                self.sns_topic_arn = arn

        self.users_table = self.dynamodb.Table(self.users_table_name)
        self.events_table = self.dynamodb.Table(self.events_table_name)
        self.bookings_table = self.dynamodb.Table(self.bookings_table_name)

        self._sns_history: list[dict] = []
        self._sns_lock = threading.Lock()

    def _guard(self):
        return self._mock_op_lock if self._mock_op_lock is not None else nullcontext()

    # --- Users ---
    def get_user_by_email(self, email: str) -> dict | None:
        t0 = time.perf_counter()
        with self._guard():
            resp = self.users_table.query(
                IndexName="email-index",
                KeyConditionExpression=Key("email").eq(email.strip().lower()),
            )
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        items = resp.get("Items", [])
        return _from_dynamo(items[0]) if items else None

    def get_user_by_id(self, user_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._guard():
            resp = self.users_table.get_item(Key={"user_id": user_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def create_user(self, user: dict) -> dict:
        t0 = time.perf_counter()
        with self._guard():
            existing = self.get_user_by_email(user["email"])
            if existing:
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise DuplicateRecordError("An account with this email already exists.")
            item = _to_dynamo({**user, "email": user["email"].strip().lower()})
            try:
                self.users_table.put_item(
                    Item=item,
                    ConditionExpression="attribute_not_exists(user_id)",
                )
            except ClientError as exc:
                if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise DuplicateRecordError("User already exists.") from exc
                raise
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return user

    def list_users(self) -> list[dict]:
        t0 = time.perf_counter()
        with self._guard():
            resp = self.users_table.scan()
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        users = [_from_dynamo(i) for i in resp.get("Items", [])]
        users.sort(key=lambda u: u.get("created_at", ""), reverse=True)
        return users

    def update_user(self, user_id: str, updates: dict) -> dict | None:
        t0 = time.perf_counter()
        with self._guard():
            user = self.get_user_by_id(user_id)
            if not user:
                return None
            user.update(updates)
            self.users_table.put_item(Item=_to_dynamo(user))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return user

    # --- Events ---
    def create_event(self, event: dict) -> dict:
        t0 = time.perf_counter()
        with self._guard():
            self.events_table.put_item(Item=_to_dynamo(event))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def get_event(self, event_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._guard():
            resp = self.events_table.get_item(Key={"event_id": event_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def list_events(self, organizer_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._guard():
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
        t0 = time.perf_counter()
        with self._guard():
            event = self.get_event(event_id)
            if not event:
                return None
            event.update(updates)
            event["updated_at"] = _now_iso()
            self.events_table.put_item(Item=_to_dynamo(event))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return event

    def reserve_seats_atomically(self, event_id: str, quantity: int, tier: str) -> dict:
        """Atomically decrement available_seats & tier availability via DynamoDB ConditionExpression."""
        t0 = time.perf_counter()
        with self._guard():
            event = self.get_event(event_id)
            if not event:
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise ConditionalCheckFailedError("Event not found.")
            if tier not in event.get("tiers", {}):
                metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                raise ConditionalCheckFailedError(f"Invalid ticket tier: {tier}")

            unit_price = Decimal(str(event["tiers"][tier]["price"]))
            total_delta = unit_price * Decimal(str(quantity))

            try:
                resp = self.events_table.update_item(
                    Key={"event_id": event_id},
                    UpdateExpression=(
                        "SET available_seats = available_seats - :qty, "
                        "tiers.#tier.#avail = tiers.#tier.#avail - :qty, "
                        "tickets_sold = tickets_sold + :qty, "
                        "revenue = revenue + :rev, "
                        "updated_at = :now"
                    ),
                    ConditionExpression=(
                        "#st = :approved AND available_seats >= :qty AND tiers.#tier.#avail >= :qty"
                    ),
                    ExpressionAttributeNames={
                        "#st": "status",
                        "#tier": tier,
                        "#avail": "available",
                    },
                    ExpressionAttributeValues={
                        ":qty": quantity,
                        ":rev": total_delta,
                        ":approved": "approved",
                        ":now": _now_iso(),
                    },
                    ReturnValues="ALL_NEW",
                )
            except ClientError as exc:
                if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000, conditional_failed=True)
                    raise ConditionalCheckFailedError("Seats sold out or event not open for booking.") from exc
                raise

        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return _from_dynamo(resp["Attributes"])

    def release_seats_atomically(self, event_id: str, quantity: int, tier: str, refund_amount: float) -> dict | None:
        """Atomically restore seats when a booking is cancelled."""
        t0 = time.perf_counter()
        with self._guard():
            try:
                resp = self.events_table.update_item(
                    Key={"event_id": event_id},
                    UpdateExpression=(
                        "SET available_seats = available_seats + :qty, "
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
            except ClientError:
                return None
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return _from_dynamo(resp["Attributes"])

    # --- Bookings ---
    def create_booking(self, booking: dict) -> dict:
        t0 = time.perf_counter()
        with self._guard():
            self.bookings_table.put_item(Item=_to_dynamo(booking))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    def get_booking(self, booking_id: str) -> dict | None:
        t0 = time.perf_counter()
        with self._guard():
            resp = self.bookings_table.get_item(Key={"booking_id": booking_id})
        metrics_collector.record_db_op("read", (time.perf_counter() - t0) * 1000)
        item = resp.get("Item")
        return _from_dynamo(item) if item else None

    def list_bookings(self, user_id: str | None = None, event_id: str | None = None) -> list[dict]:
        t0 = time.perf_counter()
        with self._guard():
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
        t0 = time.perf_counter()
        with self._guard():
            booking = self.get_booking(booking_id)
            if not booking:
                return None
            booking.update(updates)
            booking["updated_at"] = _now_iso()
            self.bookings_table.put_item(Item=_to_dynamo(booking))
        metrics_collector.record_db_op("write", (time.perf_counter() - t0) * 1000)
        return booking

    # --- SNS Alerts ---
    def publish_sns(self, subject: str, message: str, attributes: dict | None = None) -> dict:
        msg_id = "sns-unconfigured"
        status = "skipped"
        arn = self.sns_topic_arn
        if arn:
            msg_attrs = {
                k: {"DataType": "String", "StringValue": str(v)}
                for k, v in (attributes or {}).items()
            }
            for attempt in range(2):
                try:
                    with self._guard():
                        resp = self.sns.publish(
                            TopicArn=arn,
                            Subject=subject[:100],
                            Message=message,
                            MessageAttributes=msg_attrs,
                        )
                        msg_id = resp.get("MessageId", "unknown")
                        status = "published"
                        break
                except Exception as exc:
                    if attempt == 0:
                        time.sleep(0.25)
                        continue
                    msg_id = f"sns-error:{type(exc).__name__}"
                    status = "failed"

        entry = {
            "message_id": msg_id,
            "topic_arn": arn or "unconfigured",
            "subject": subject[:100],
            "message": message,
            "attributes": attributes or {},
            "status": status,
            "mode": "moto_mock" if self.use_local_mock else "aws_live",
            "published_at": _now_iso(),
        }
        with self._sns_lock:
            self._sns_history.insert(0, entry)
            self._sns_history = self._sns_history[:100]
        metrics_collector.record_sns_publish()
        return entry

    def list_sns_messages(self, limit: int = 30) -> list[dict]:
        with self._sns_lock:
            return list(self._sns_history[:limit])

    # --- Health Check ---
    def check_aws_health(self) -> dict:
        tables_status = {}
        healthy = True
        with self._guard():
            for t_name in (self.users_table_name, self.events_table_name, self.bookings_table_name):
                try:
                    desc = self.dynamodb_client.describe_table(TableName=t_name)["Table"]
                    tables_status[t_name] = {
                        "status": desc.get("TableStatus", "UNKNOWN"),
                        "item_count": desc.get("ItemCount", 0),
                    }
                except Exception as exc:
                    healthy = False
                    tables_status[t_name] = {"status": "ERROR", "error": str(exc)}

            sns_status = {"topic_arn": self.sns_topic_arn or "unconfigured", "status": "UNCONFIGURED"}
            if self.sns_topic_arn:
                try:
                    self.sns.get_topic_attributes(TopicArn=self.sns_topic_arn)
                    sns_status["status"] = "ACTIVE"
                except Exception as exc:
                    healthy = False
                    sns_status["status"] = "ERROR"
                    sns_status["error"] = str(exc)

        return {
            "healthy": healthy,
            "mode": "moto_mock" if self.use_local_mock else "aws_live",
            "region": self.region,
            "dynamodb_tables": tables_status,
            "sns": sns_status,
        }
