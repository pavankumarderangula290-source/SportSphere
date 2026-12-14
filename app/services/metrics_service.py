"""Real-time performance telemetry, DynamoDB latency tracking, and system metrics."""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import threading
import time


@dataclass
class EndpointStats:
    """Aggregated HTTP latency and error counters for a single route."""

    count: int = 0
    errors: int = 0
    latencies_ms: deque = field(default_factory=lambda: deque(maxlen=500))


class MetricsCollector:
    """Thread-safe in-memory telemetry collector for Objective 4 scalability analysis."""

    def __init__(self):
        self._lock = threading.Lock()
        self._start_time = time.time()
        self._http_latencies = deque(maxlen=2000)
        self._endpoint_stats: dict[str, EndpointStats] = {}
        self._db_latencies = deque(maxlen=2000)
        self._db_ops = {"read": 0, "write": 0, "conditional_fail": 0}
        self._sns_published = 0
        self._total_requests = 0
        self._total_errors = 0

    def record_http_request(self, endpoint: str, status_code: int, duration_ms: float) -> None:
        """Record an HTTP request's duration and status code."""
        with self._lock:
            self._total_requests += 1
            self._http_latencies.append(duration_ms)
            if status_code >= 400:
                self._total_errors += 1

            stats = self._endpoint_stats.setdefault(endpoint, EndpointStats())
            stats.count += 1
            if status_code >= 400:
                stats.errors += 1
            stats.latencies_ms.append(duration_ms)

    def record_db_op(self, op_type: str, duration_ms: float, conditional_failed: bool = False) -> None:
        """Record a DynamoDB (or local emulator) operation latency and capacity unit type."""
        with self._lock:
            self._db_latencies.append(duration_ms)
            if op_type in ("read", "write"):
                self._db_ops[op_type] += 1
            if conditional_failed:
                self._db_ops["conditional_fail"] += 1

    def record_sns_publish(self) -> None:
        """Increment published SNS message counter."""
        with self._lock:
            self._sns_published += 1

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = int(round((pct / 100.0) * (len(sorted_vals) - 1)))
        return round(sorted_vals[idx], 2)

    def snapshot(self) -> dict:
        """Return a structured performance and scalability telemetry snapshot."""
        with self._lock:
            http_sorted = sorted(self._http_latencies)
            db_sorted = sorted(self._db_latencies)
            uptime_sec = round(time.time() - self._start_time, 1)

            endpoint_summary = []
            for ep, st in sorted(self._endpoint_stats.items(), key=lambda x: x[1].count, reverse=True)[:10]:
                ep_sorted = sorted(st.latencies_ms)
                endpoint_summary.append(
                    {
                        "endpoint": ep,
                        "requests": st.count,
                        "errors": st.errors,
                        "avg_ms": round(sum(ep_sorted) / len(ep_sorted), 2) if ep_sorted else 0.0,
                        "p95_ms": self._percentile(ep_sorted, 95),
                    }
                )

            rpm = round((self._total_requests / max(uptime_sec, 1.0)) * 60.0, 2)
            error_rate = round((self._total_errors / max(self._total_requests, 1)) * 100.0, 2)

            return {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "uptime_seconds": uptime_sec,
                "pid": os.getpid(),
                "http": {
                    "total_requests": self._total_requests,
                    "total_errors": self._total_errors,
                    "error_rate_pct": error_rate,
                    "requests_per_min": rpm,
                    "avg_ms": round(sum(http_sorted) / len(http_sorted), 2) if http_sorted else 0.0,
                    "p50_ms": self._percentile(http_sorted, 50),
                    "p95_ms": self._percentile(http_sorted, 95),
                    "p99_ms": self._percentile(http_sorted, 99),
                },
                "dynamodb": {
                    "read_ops": self._db_ops["read"],
                    "write_ops": self._db_ops["write"],
                    "conditional_conflicts": self._db_ops["conditional_fail"],
                    "avg_ms": round(sum(db_sorted) / len(db_sorted), 2) if db_sorted else 0.0,
                    "p95_ms": self._percentile(db_sorted, 95),
                    "p99_ms": self._percentile(db_sorted, 99),
                },
                "sns": {
                    "messages_published": self._sns_published,
                },
                "top_endpoints": endpoint_summary,
            }


metrics_collector = MetricsCollector()
