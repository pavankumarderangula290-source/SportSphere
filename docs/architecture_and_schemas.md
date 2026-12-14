# SportSphere Architecture, Database Schemas, Security & Scalability Guide

## 1. Cloud & Web Architecture (Objective 1)

SportSphere separates presentation, application compute, persistence, and asynchronous messaging into a multi-tier cloud architecture on AWS:

```mermaid
flowchart LR
    U[Attendees / Organizers / Admins] -->|HTTPS / HTTP :80| N[Nginx Reverse Proxy]
    N -->|WSGI 127.0.0.1:8000| G[Gunicorn + Flask App on EC2]
    G -->|IAM Instance Profile + Boto3| D[(Amazon DynamoDB)]
    G -->|IAM Instance Profile + Boto3| S[Amazon SNS Topic]
    S -->|Email / SMS / Webhook| U
    G -->|Scoped Logs| CW[Amazon CloudWatch Logs]
```

- **Flask Blueprint Architecture**: Modularized across `auth`, `events`, `bookings`, `organizer`, `admin`, and `api` blueprints with an application factory (`create_app`).
- **Dual-Mode Cloud Adapter (`app/services/aws_client.py`)**: Uses `Boto3CloudBackend` in production (`STORAGE_BACKEND=aws`) and `LocalEmulatorBackend` (`STORAGE_BACKEND=local`) for deterministic offline development and automated concurrency testing.

---

## 2. Role-Based Access Control & DynamoDB Schemas (Objective 2)

### Entity-Relationship Mapping (NoSQL)

| Entity | Table Name | Partition Key | Global Secondary Indexes (GSIs) | Core Attributes |
| --- | --- | --- | --- | --- |
| **User** | `SportSphere_Users` | `user_id` (S) | `email-index` (`email`) | `name`, `email`, `password_hash`, `role`, `status`, `created_at` |
| **Event** | `SportSphere_Events` | `event_id` (S) | `organizer-index` (`organizer_id`) | `title`, `sport`, `venue`, `city`, `event_date`, `status`, `total_capacity`, `available_tickets`, `tickets_sold`, `revenue`, `tiers` |
| **Booking** | `SportSphere_Bookings` | `booking_id` (S) | `user-index` (`user_id`), `event-index` (`event_id`) | `booking_code`, `user_id`, `event_id`, `tier`, `quantity`, `unit_price`, `total_amount`, `status`, `checked_in` |
| **AuditLog** | `SportSphere_AuditLogs` | `log_id` (S) | — | `actor_id`, `actor_email`, `actor_role`, `action`, `target`, `outcome`, `ip_address`, `created_at` |

### Role-Based Access Control (RBAC) Matrix

| Stakeholder Role | Permitted Actions | Denied / Guarded Boundaries |
| --- | --- | --- |
| **Attendee** | Browse events, book tickets (1–10 per tx), view own digital passes, cancel own bookings | Cannot create/moderate events, check in attendees, or access `/organizer` & `/admin` |
| **Organizer** | Create/update own events, check in passes for own events, broadcast SNS updates, plus attendee actions | Cannot moderate other organizers' events, manage users, or access `/admin` |
| **Admin** | Manage user roles/status, moderate all events, view telemetry, inspect SNS feed & audit logs, audit IAM policy | All denied attempts by non-admins are logged with `outcome=DENY` |

---

## 3. Atomic Concurrency & Performance Analysis (Objectives 3 & 4)

- **Zero-Oversell Guarantee**: Ticket booking uses DynamoDB `UpdateItem` with `ConditionExpression`:
  `#st = :published AND available_tickets >= :qty AND tiers.#tier.#avail >= :qty`
  This prevents double-selling under match-day traffic spikes without external distributed locks.
- **Latency & Capacity Telemetry**: Every HTTP request and DynamoDB operation is timed in `MetricsCollector` (`app/services/metrics_service.py`) and exposed via `/api/metrics` and the Admin Command Center (p50, p95, p99 latencies, read/write ops, and conditional conflict counts).
- **Cloud Cost Optimization**:
  - DynamoDB `PAY_PER_REQUEST` (On-Demand) eliminates idle provisioned capacity costs during off-season days while auto-scaling seamlessly during match-day flash sales.
  - Nginx serves `/static/` assets directly and offloads connection buffering from Gunicorn workers.

---

## 4. Security Policies & Deployment Reliability (Objective 5)

- **Zero Hardcoded AWS Keys**: EC2 authenticates to DynamoDB and SNS exclusively via an attached **IAM Instance Profile** (`SportSphereEC2Role`).
- **Least-Privilege Scoping** (`infra/iam/ec2_instance_profile_policy.json`):
  - DynamoDB permissions (`GetItem`, `PutItem`, `UpdateItem`, `Query`, `Scan`) are restricted strictly to the four `SportSphere_*` tables and their indexes (no `DeleteTable`, no `Resource: "*"`).
  - SNS permissions are restricted strictly to `sns:Publish` on `SportSphere-Notifications`.
  - Automated policy verification is built into `scripts/security_audit.py` and the Admin UI.
- **Reliability**: `systemd` (`Restart=always`), Nginx reverse proxy, and `/health` + `/api/health` readiness probes keep the EC2 service resilient.
