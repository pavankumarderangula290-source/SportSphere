"""Provision Amazon DynamoDB tables (with GSIs) and Amazon SNS topic via Boto3."""

import argparse
import os
import sys

import boto3
from botocore.exceptions import ClientError


TABLE_DEFINITIONS = [
    {
        "TableName": "SportSphere_Users",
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
        "TableName": "SportSphere_Events",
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
        "TableName": "SportSphere_Bookings",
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
    {
        "TableName": "SportSphere_AuditLogs",
        "KeySchema": [{"AttributeName": "log_id", "KeyType": "HASH"}],
        "AttributeDefinitions": [{"AttributeName": "log_id", "AttributeType": "S"}],
    },
]


def ensure_tables(region: str, endpoint_url: str | None = None) -> None:
    ddb = boto3.client("dynamodb", region_name=region, endpoint_url=endpoint_url)
    existing = set(ddb.list_tables().get("TableNames", []))

    for spec in TABLE_DEFINITIONS:
        name = spec["TableName"]
        if name in existing:
            print(f"[OK] DynamoDB table already exists: {name}")
            continue
        params = {
            **spec,
            "BillingMode": "PAY_PER_REQUEST",
        }
        print(f"[CREATE] Creating DynamoDB table {name} (PAY_PER_REQUEST)...")
        ddb.create_table(**params)
        waiter = ddb.get_waiter("table_exists")
        waiter.wait(TableName=name)
        print(f"[READY] Table active: {name}")


def ensure_sns_topic(region: str, topic_name: str = "SportSphere-Notifications", email_sub: str | None = None) -> str:
    sns = boto3.client("sns", region_name=region)
    resp = sns.create_topic(Name=topic_name)
    topic_arn = resp["TopicArn"]
    print(f"[READY] SNS Topic ARN: {topic_arn}")

    if email_sub:
        sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email_sub)
        print(f"[SUBSCRIBED] Confirmation email sent to {email_sub}")
    return topic_arn


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision SportSphere AWS DynamoDB & SNS resources.")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--endpoint-url", default=os.environ.get("DYNAMODB_ENDPOINT_URL") or None)
    parser.add_argument("--sns-email", default=None, help="Optional email address to subscribe to SNS topic.")
    parser.add_argument("--skip-sns", action="store_true", help="Skip SNS creation (e.g., DynamoDB Local).")
    args = parser.parse_args()

    try:
        ensure_tables(args.region, args.endpoint_url)
        if not args.skip_sns:
            ensure_sns_topic(args.region, email_sub=args.sns_email)
    except ClientError as exc:
        print(f"[ERROR] AWS ClientError: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
