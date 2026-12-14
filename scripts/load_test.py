"""Concurrent load test & race-condition scalability analyzer for SportSphere (Objective 4)."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.services.metrics_service import metrics_collector


def run_load_simulation(workers: int = 20, requests_per_worker: int = 10, limited_stock: int = 15) -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "load_test.db")
        app = create_app(
            "testing",
            config_overrides={
                "LOCAL_DB_PATH": db_path,
                "STORAGE_BACKEND": "local",
                "SEED_DEMO_DATA": True,
            },
        )
        backend = app.extensions["cloud_backend"]

        # Create a scarce hot event with exact stock = limited_stock to test concurrent oversell protection
        hot_event_id = "EVT-HOTMATCH"
        backend.create_event(
            {
                "event_id": hot_event_id,
                "organizer_id": "usr-org-001",
                "organizer_name": "Apex Sports Events",
                "title": "Derby Flash-Sale Match",
                "sport": "Football",
                "venue": "Apex National Stadium",
                "city": "Seattle, WA",
                "event_date": "2026-12-30 20:00",
                "description": "Scarce flash-sale fixture for concurrency testing.",
                "status": "published",
                "total_capacity": limited_stock,
                "available_tickets": limited_stock,
                "tickets_sold": 0,
                "revenue": 0.0,
                "tiers": {
                    "VIP": {"price": 200.0, "capacity": 0, "available": 0},
                    "Premium": {"price": 100.0, "capacity": 0, "available": 0},
                    "Standard": {"price": 50.0, "capacity": limited_stock, "available": limited_stock},
                },
                "created_at": "2026-12-13T00:00:00Z",
                "updated_at": "2026-12-13T00:00:00Z",
            }
        )

        # Phase 1: Concurrent read browsing
        t_start = time.perf_counter()

        def browse_worker():
            client = app.test_client()
            latencies = []
            for _ in range(requests_per_worker):
                t0 = time.perf_counter()
                resp = client.get("/api/events")
                assert resp.status_code == 200
                latencies.append((time.perf_counter() - t0) * 1000.0)
            return latencies

        read_latencies = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(browse_worker) for _ in range(workers)]
            for fut in as_completed(futures):
                read_latencies.extend(fut.result())

        # Phase 2: Concurrent flash-sale booking race (40 threads competing for 15 seats)
        competitors = 40

        def booking_worker():
            client = app.test_client()
            client.post(
                "/login",
                data={"email": "attendee@sportsphere.cloud", "password": "Attendee@123"},
                follow_redirects=False,
            )
            resp = client.post(
                "/api/bookings",
                json={"event_id": hot_event_id, "tier": "Standard", "quantity": 1},
            )
            return resp.status_code

        results = []
        with ThreadPoolExecutor(max_workers=competitors) as pool:
            futures = [pool.submit(booking_worker) for _ in range(competitors)]
            for fut in as_completed(futures):
                results.append(fut.result())

        total_elapsed = time.perf_counter() - t_start
        confirmed_count = sum(1 for c in results if c == 201)
        rejected_count = sum(1 for c in results if c == 409)
        final_event = backend.get_event(hot_event_id)
        snap = metrics_collector.snapshot()

        read_sorted = sorted(read_latencies)
        p50 = read_sorted[int(0.50 * (len(read_sorted) - 1))]
        p95 = read_sorted[int(0.95 * (len(read_sorted) - 1))]

        print("=== SportSphere Load & Concurrency Simulation ===")
        print(f"Elapsed Time          : {total_elapsed:.2f}s")
        print(f"Browse Requests       : {len(read_latencies)} (p50={p50:.2f}ms, p95={p95:.2f}ms)")
        print(f"Flash-Sale Contention : {competitors} concurrent buyers for {limited_stock} tickets")
        print(f"Confirmed Bookings    : {confirmed_count}")
        print(f"Rejected (Sold Out)   : {rejected_count}")
        print(f"Final Tickets Sold    : {final_event['tickets_sold']} / {final_event['total_capacity']}")
        print(f"Final Available       : {final_event['available_tickets']}")
        print(f"DynamoDB Ops          : {snap['dynamodb']['read_ops']} reads, {snap['dynamodb']['write_ops']} writes, {snap['dynamodb']['conditional_conflicts']} conditional conflicts")

        if confirmed_count != limited_stock or final_event["available_tickets"] != 0:
            print("[FAIL] Oversell or under-allocation detected!", file=sys.stderr)
            return 1

        print("[PASS] Zero overselling verified under concurrent match-day contention.")
        return 0


if __name__ == "__main__":
    raise SystemExit(run_load_simulation())
