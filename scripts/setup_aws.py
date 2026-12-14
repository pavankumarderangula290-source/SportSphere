"""Standalone Boto3 script to provision SportSphere DynamoDB tables, SNS topic, and seed data."""

import argparse
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.aws_client import SportSphereAWSClient, provision_aws_resources
from app.services.seed_service import seed_sample_data


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Provision SportSphere AWS DynamoDB tables, SNS topic, and seed matches.")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    parser.add_argument("--users-table", default=os.environ.get("DYNAMODB_USERS_TABLE", "SportSphere_Users"))
    parser.add_argument("--events-table", default=os.environ.get("DYNAMODB_EVENTS_TABLE", "SportSphere_Events"))
    parser.add_argument("--bookings-table", default=os.environ.get("DYNAMODB_BOOKINGS_TABLE", "SportSphere_Bookings"))
    parser.add_argument("--sns-topic", default=os.environ.get("SNS_TOPIC_NAME", "SportSphere-Alerts"))
    parser.add_argument("--sns-email", default=None, help="Optional email address to subscribe to SNS notifications.")
    parser.add_argument("--mock", action="store_true", help="Run against local Moto mock instead of live AWS.")
    args = parser.parse_args()

    cfg = {
        "USE_LOCAL_MOCK": args.mock,
        "AWS_REGION": args.region,
        "AWS_ACCESS_KEY_ID": os.environ.get("AWS_ACCESS_KEY_ID", ""),
        "AWS_SECRET_ACCESS_KEY": os.environ.get("AWS_SECRET_ACCESS_KEY", ""),
        "DYNAMODB_USERS_TABLE": args.users_table,
        "DYNAMODB_EVENTS_TABLE": args.events_table,
        "DYNAMODB_BOOKINGS_TABLE": args.bookings_table,
        "SNS_TOPIC_NAME": args.sns_topic,
        "SNS_TOPIC_ARN": "",
    }

    client = SportSphereAWSClient(cfg)
    if not args.mock:
        topic_arn = provision_aws_resources(
            client.dynamodb_client,
            client.sns,
            args.users_table,
            args.events_table,
            args.bookings_table,
            args.sns_topic,
        )
        client.sns_topic_arn = topic_arn
    else:
        topic_arn = client.sns_topic_arn

    if args.sns_email and topic_arn:
        client.sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=args.sns_email)
        print(f"[SNS] Subscription confirmation requested for: {args.sns_email}")

    seed_sample_data(client)

    print("=== SportSphere AWS Provisioning Complete ===")
    print(f"Mode          : {'Moto Mock' if args.mock else 'Live AWS'}")
    print(f"Region        : {args.region}")
    print(f"Tables Ready  : {args.users_table}, {args.events_table}, {args.bookings_table}")
    print(f"SNS Topic ARN : {topic_arn}")
    print("Seeded Users  : admin@sportsphere.cloud / organizer@sportsphere.cloud / attendee@sportsphere.cloud")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
