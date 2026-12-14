"""Concurrent match-day load test & zero-oversell verification for SportSphere."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.services.aws_client import reset_moto_state
from app.services.metrics_service import metrics_collector


def run_load_test(workers: int = 20, browse_per_worker: int = 8, limited_seats: int = 15, competitors: int = 40) -> int:
    reset_moto_state()
    app = create_app("testing", config_overrides={"USE_LOCAL_MOCK": True, "SEED_DEMO_DATA": True})
    aws = app.extensions["aws_client"]

    hot_event_id = "EVT-FLASH-FINAL"
    aws.create_event(
        {
            "event_id": hot_event_id,
            "organizer_id": "usr-org-001",
            "organizer_name": "Apex Sports Promotions",
            "title": "Flash-Sale Championship Finals",
            "team_a": "Mumbai Titans",
            "team_b": "Metro United",
            "sport": "Cricket",
            "venue": "Wankhede National Stadium",
            "city": "Mumbai",
            "event_date": "2026-12-30 19:30",
            "description": "High-demand flash sale match for concurrency verification.",
            "status": "approved",
            "featured": False,
            "total_seats": limited_seats,
            "available_seats": limited_seats,
            "tickets_sold": 0,
            "revenue": 0.0,
            "tiers": {
                "General Stand": {"price": 50.0, "capacity": limited_seats, "available": limited_seats},
                "Premium": {"price": 120.0, "capacity": 0, "available": 0},
                "VIP Hospitality Box": {"price": 250.0, "capacity": 0, "available": 0},
            },
            "created_at": "2026-12-14T00:00:00Z",
            "updated_at": "2026-12-14T00:00:00Z",
        }
    )

    t_start = time.perf_counter()

    # Phase 1: Concurrent browsing load
    def browse_worker():
        client = app.test_client()
        lats = []
        for _ in range(browse_per_worker):
            t0 = time.perf_counter()
            resp = client.get("/events/live")
            assert resp.status_code == 200
            lats.append((time.perf_counter() - t0) * 1000.0)
        return lats

    read_latencies = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fut in as_completed([pool.submit(browse_worker) for _ in range(workers)]):
            read_latencies.extend(fut.result())

    # Phase 2: Match-day flash-sale contention (40 buyers competing for 15 seats)
    def buyer_worker():
        client = app.test_client()
        client.post(
            "/login",
            data={"email": "attendee@sportsphere.cloud", "password": "Attendee@123"},
            follow_redirects=False,
        )
        resp = client.post(
            f"/events/{hot_event_id}/book",
            json={"tier": "General Stand", "quantity": 1},
        )
        return resp.status_code

    outcomes = []
    with ThreadPoolExecutor(max_workers=competitors) as pool:
        for fut in as_completed([pool.submit(buyer_worker) for _ in range(competitors)]):
            outcomes.append(fut.result())

    elapsed = time.perf_counter() - t_start
    confirmed = sum(1 for c in outcomes if c == 201)
    rejected = sum(1 for c in outcomes if c == 409)
    final_event = aws.get_event(hot_event_id)
    snap = metrics_collector.snapshot()

    read_sorted = sorted(read_latencies)
    p50 = read_sorted[int(0.50 * (len(read_sorted) - 1))]
    p95 = read_sorted[int(0.95 * (len(read_sorted) - 1))]

    print("=== SportSphere Load & Concurrency Benchmark ===")
    print(f"Elapsed Time          : {elapsed:.2f}s")
    print(f"Live Browse Requests  : {len(read_latencies)} (p50={p50:.2f}ms, p95={p95:.2f}ms)")
    print(f"Flash-Sale Contention : {competitors} concurrent buyers for {limited_seats} seats")
    print(f"Confirmed Bookings    : {confirmed}")
    print(f"Rejected (Sold Out)   : {rejected}")
    print(f"Final Seats Remaining : {final_event['available_seats']} / {final_event['total_seats']}")
    print(
        f"DynamoDB Telemetry    : {snap['dynamodb']['read_ops']} reads, "
        f"{snap['dynamodb']['write_ops']} writes, "
        f"{snap['dynamodb']['conditional_conflicts']} conditional conflicts"
    )
    print(f"SNS Alerts Published  : {snap['sns']['messages_published']}")

    if confirmed != limited_seats or final_event["available_seats"] != 0:
        print("[FAIL] Seat inventory mismatch detected!", file=sys.stderr)
        return 1

    print("[PASS] Zero overselling verified under concurrent match-day contention.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SportSphere Concurrent Load & Oversell Test")
    parser.add_argument("--workers", type=int, default=20)
    parser.add_argument("--seats", type=int, default=15)
    parser.add_argument("--competitors", type=int, default=40)
    args = parser.parse_args()
    raise SystemExit(run_load_test(workers=args.workers, limited_seats=args.seats, competitors=args.competitors))
