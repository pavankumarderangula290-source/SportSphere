# SportSphere — Cloud-Based Sports Event Management & Ticketing Platform

SportSphere is a stateless, production-ready Flask web application powered by **Amazon DynamoDB**, **Amazon SNS**, **Flask-Login**, **QR Code digital passes**, and **AWS** cloud hosting.

## Architecture Highlights
- **Official Crisp Light Stadium UI**: High-contrast white canvas (`#FFFFFF` / `#F8FAFC`) with pure black typography (`Plus Jakarta Sans` & `Inter`), opening **SportSphere** shield logo animation, real stadium & match photographs, moving featured shows carousel (with mobile touch swipe), official YouTube highlights + local HD MP4 reel fallback, INR (`₹`) pricing, and responsive mobile bottom navigation + tablet layouts.
- **Interactive 2D Stadium Seat Map**: Clickable stadium floorplan sectors (`General Stand`, `Premium`, `VIP Hospitality Box`) with zoomable curved seat rows (`A–D`, 10 seats per row) and real-time occupied seat locking.
- **3 Role-Based Portals**:
  - **Attendee**: Filter matches by sport (`Cricket`, `Football`, `Kabaddi`, `Tennis`, `Motorsport`), city, or date; book up to 6 tickets per checkout via Card / UPI / NetBanking; view/download/print **in-memory Base64 PNG QR passes**; cancel bookings with instant seat restoration.
  - **Organizer**: Submit new matches, edit fixture details and tier pricing, track real-time ticket revenue, and export attendee manifests as **CSV**.
  - **Admin**: Dedicated **Admin Overview**, **Manage Shows**, and **Manage Bookings** portals; check-in or refund bookings, manage user roles, view latency/DB telemetry, and monitor live **AWS DynamoDB & SNS health**.
- **Stateless AWS Cloud Design**: Signed-cookie sessions (`ProxyFix` enabled for AWS ALB/Nginx), zero local filesystem writes (`io.BytesIO` QR codes), atomic DynamoDB `ConditionExpression` seat locking, and real-time `sns.publish()` notifications.

---

## 1. Local Development & Verification (Moto Mock Mode)

With `USE_LOCAL_MOCK=True`, SportSphere executes identical Boto3 calls against `moto`'s in-memory AWS DynamoDB & SNS emulator—no AWS credentials required.

```bash
# 1. Install dependencies
python -m pip install -r requirements.txt

# 2. Run unit & integration tests
python -m unittest discover -s tests -v

# 3. Run concurrent flash-sale load test (verifies zero overselling)
python tests/load_test.py

# 4. Start the local server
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

## 2. Live AWS Account Provisioning (DynamoDB + SNS)

1. **Create Least-Privilege IAM User (`sportsphere-aws-user`)**:
   - In the AWS IAM Console, create user `sportsphere-aws-user` with programmatic access (Access Key).
   - Attach the custom inline/managed policy from [`deploy/iam_policy.json`](deploy/iam_policy.json), scoping access strictly to `SportSphere_Users`, `SportSphere_Events`, `SportSphere_Bookings` (plus GSIs) and `SportSphere-Alerts`.
   - Save the generated `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`.

2. **Provision DynamoDB Tables, SNS Topic & Seed Data**:
   Copy `.env.example` to `.env`, set `USE_LOCAL_MOCK=False`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY`, then run:
   ```bash
   python scripts/setup_aws.py --region ap-south-1 --sns-email ops@yourdomain.com
   ```
   Copy the printed `SNS Topic ARN` (e.g. `arn:aws:sns:ap-south-1:123456789012:SportSphere-Alerts`) into `.env` as `SNS_TOPIC_ARN=...`.

3. **Run Connected to Your Live AWS Account**:
   ```bash
   python run.py
   ```
   Verify `/health` shows `"mode": "aws_live"` and `"healthy": true`.

---

## 3. Production Hosting on AWS (App Runner / Elastic Beanstalk / EC2)

- **AWS App Runner (GitHub Auto-Deploy HTTPS URL):** Connect this GitHub repository (`main` branch) in the AWS App Runner Console. App Runner reads [`apprunner.yaml`](apprunner.yaml) (`gunicorn "app:create_app()" --workers 2 --bind 0.0.0.0:8000`) and exposes an official public `https://*.awsapprunner.com` URL. Add `SECRET_KEY`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY` in App Runner environment variables.
- **AWS Elastic Beanstalk (Free Tier):** Uses [`application.py`](application.py) + [`Procfile`](Procfile) (`gunicorn "app:create_app()" --workers 4 --bind 0.0.0.0:$PORT`) with `/health` check and environment variables (`FLASK_ENV=production`, `USE_LOCAL_MOCK=False`, `SECRET_KEY`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `SNS_TOPIC_ARN`).
- **AWS EC2 (Ubuntu + Gunicorn + Nginx):** Attach an IAM Instance Role with [`deploy/iam_policy.json`](deploy/iam_policy.json), set `.env` (`USE_LOCAL_MOCK=False`), run Gunicorn behind Nginx with TLS (`ProxyFix` handles `X-Forwarded-*` headers), and point target group health checks to `/health`.
