# SportSphere — Cloud-Based Sports Event Management & Ticketing Platform

SportSphere is a stateless, production-ready Flask web application powered by **Amazon DynamoDB**, **Amazon SNS**, **Flask-Login**, **QR Code digital passes**, and **Render** zero-downtime deployment.

## Architecture Highlights
- **Dark-Mode Stadium UI**: BookMyShow/Ticketmaster-inspired design (`#0B0F19` stadium canvas, `#111827` cards, `#10B981` emerald & `#F59E0B` amber accents) built with responsive Tailwind CSS.
- **3 Role-Based Portals**:
  - **Attendee**: Filter matches by sport (`Cricket`, `Football`, `Kabaddi`, `Tennis`, `Motorsport`), city, or date; book up to 6 tickets per checkout across `General Stand`, `Premium`, and `VIP Hospitality Box`; view/download/print **in-memory Base64 PNG QR passes**; cancel bookings with instant seat restoration.
  - **Organizer**: Submit new matches, edit fixture details and tier pricing, track real-time ticket revenue, and export attendee manifests as **CSV**.
  - **Admin**: Approve or reject submitted organizer events, manage user roles, view platform revenue/latency telemetry, and monitor live **AWS DynamoDB & SNS health**.
- **Stateless Render Design**: Signed-cookie sessions (`ProxyFix` enabled), zero local filesystem writes (`io.BytesIO` QR codes), atomic DynamoDB `ConditionExpression` seat locking, and real-time `sns.publish()` notifications.

---

## 1. Local Development & Verification (Moto Mock Mode)

With `USE_LOCAL_MOCK=True`, SportSphere executes identical Boto3 calls against `moto`'s in-memory AWS DynamoDB & SNS emulator—no AWS credentials required.

```bash
# 1. Install dependencies
pip install -r requirements.txt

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

## 2. AWS IAM User & Resource Provisioning

1. **Create Least-Privilege IAM User (`sportsphere-render-user`)**:
   - In the AWS IAM Console, create user `sportsphere-render-user` with programmatic access.
   - Attach the custom inline/managed policy from [`deploy/iam_policy.json`](deploy/iam_policy.json), scoping access strictly to `SportSphere_Users`, `SportSphere_Events`, `SportSphere_Bookings` (plus GSIs) and `SportSphere-Alerts`.
   - Save the generated `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`.

2. **Provision DynamoDB Tables, SNS Topic & Seed Data**:
   ```bash
   export AWS_ACCESS_KEY_ID="<your-key>"
   export AWS_SECRET_ACCESS_KEY="<your-secret>"
   export AWS_REGION="us-east-1"

   python scripts/setup_aws.py --region us-east-1 --sns-email ops@yourdomain.com
   ```
   Copy the printed `SNS Topic ARN` (e.g. `arn:aws:sns:us-east-1:123456789012:SportSphere-Alerts`).

---

## 3. Deploy to Render via Blueprint (`render.yaml`)

1. Push this repository to GitHub.
2. In the [Render Dashboard](https://dashboard.render.com), click **New +** → **Blueprint** and connect your GitHub repository.
3. Render reads [`render.yaml`](render.yaml) (`gunicorn "app:create_app()" --workers 4 --bind 0.0.0.0:$PORT`, health check `/health`).
4. Enter your secret environment variables when prompted:
   - `AWS_ACCESS_KEY_ID`
   - `AWS_SECRET_ACCESS_KEY`
   - `SNS_TOPIC_ARN`
5. Click **Apply** — Render builds and deploys your live HTTPS platform with zero-downtime health checks at `/health`.
