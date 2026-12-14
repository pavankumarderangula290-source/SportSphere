# SportSphere — Cloud-Based Sports Event Management & Ticketing Platform

SportSphere is a Flask-based, AWS-ready sports event management and ticketing platform integrated with **Amazon DynamoDB**, **Amazon SNS**, **AWS IAM**, and **Amazon EC2** (Gunicorn + Nginx + systemd).

## Features by Stakeholder Role
- **Attendees**: Search and filter live sports events, view tier availability (`VIP`, `Premium`, `Standard`), book tickets atomically (zero overselling), view digital gate pass codes, and cancel bookings with automatic seat restoration.
- **Organizers**: Launch multi-tier sports events, track ticket sales and revenue, validate digital gate passes (`SSP-*`) at venue check-in, and broadcast real-time updates via **Amazon SNS**.
- **Administrators**: Manage user roles and account status, moderate events, inspect live HTTP/DynamoDB latency percentiles (`p50`/`p95`/`p99`), audit the EC2 **IAM Least-Privilege Policy**, inspect **Amazon SNS** delivery logs, and review RBAC security audit trails.

---

## Quick Start (Local Development)

SportSphere includes a thread-safe local DynamoDB & SNS emulator (`STORAGE_BACKEND=local`) so you can run, demo, and test the complete platform immediately without live AWS credentials.

```bash
# 1. Create virtual environment and install dependencies
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt

# 2. Run the Flask development server
python run.py
```

Open `http://127.0.0.1:5050` in your browser.

### Pre-Seeded Demo Accounts
| Role | Email | Password |
| --- | --- | --- |
| **Attendee** | `attendee@sportsphere.cloud` | `Attendee@123` |
| **Organizer** | `organizer@sportsphere.cloud` | `Organizer@123` |
| **Administrator** | `admin@sportsphere.cloud` | `Admin@123` |

---

## Testing, Load Simulation & IAM Audit

```bash
# Run unit & integration test suite
python -m unittest discover -s tests -v

# Run concurrent match-day load test & flash-sale oversell check
python scripts/load_test.py

# Run IAM least-privilege policy audit
python scripts/security_audit.py
```

---

## One-Click Deployment on Render (with Render PostgreSQL)

SportSphere includes a ready-to-deploy [`render.yaml`](render.yaml) Blueprint that provisions:
1. A managed **Render PostgreSQL** database (`sportsphere-db`) with ACID row-level locking (`SELECT ... FOR UPDATE`) via `PostgresCloudBackend`.
2. The **SportSphere Web Service** (`sportsphere-web`) running on Gunicorn with `/api/health` checks and `DATABASE_URL` automatically wired.

To deploy live on Render:
1. Go to [Render Dashboard](https://dashboard.render.com) → **New +** → **Blueprint** (or **Web Service**).
2. Connect your GitHub repository: `pavankumarderangula290-source/SportSphere`.
3. Render automatically reads `render.yaml`, creates `sportsphere-db` and `sportsphere-web`, seeds the demo data, and publishes your live HTTPS URL!

---

## Production Deployment on AWS EC2 (Objective 6)

1. **Provision Infrastructure (Option A — CloudFormation)**:
   Deploy [`infra/cloudformation/sportsphere-stack.yaml`](infra/cloudformation/sportsphere-stack.yaml) to create the 4 DynamoDB tables (`PAY_PER_REQUEST` with GSIs), the `SportSphere-Notifications` SNS topic, the least-privilege `SportSphereEC2Role` Instance Profile, Security Group, and EC2 instance.

2. **Provision Infrastructure (Option B — Python Boto3 Setup Script)**:
   Attach [`infra/iam/ec2_instance_profile_policy.json`](infra/iam/ec2_instance_profile_policy.json) to your EC2 IAM Role, then run:
   ```bash
   python infra/aws_setup.py --region us-east-1 --sns-email ops@yourdomain.com
   ```

3. **Configure `.env` on EC2**:
   ```env
   FLASK_ENV=production
   STORAGE_BACKEND=aws
   AWS_REGION=us-east-1
   SECRET_KEY=<strong-random-secret>
   SNS_BOOKING_TOPIC_ARN=arn:aws:sns:us-east-1:<ACCOUNT_ID>:SportSphere-Notifications
   ```

4. **Start Production Service (Gunicorn + Nginx + systemd)**:
   Use [`infra/ec2/user_data.sh`](infra/ec2/user_data.sh), [`infra/ec2/sportsphere.service`](infra/ec2/sportsphere.service), and [`infra/ec2/nginx_sportsphere.conf`](infra/ec2/nginx_sportsphere.conf).

See [`docs/architecture_and_schemas.md`](docs/architecture_and_schemas.md) for architecture diagrams, DynamoDB schema definitions, RBAC matrices, and scalability/security documentation.
