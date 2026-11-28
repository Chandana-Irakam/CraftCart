# CraftCart

A jewellery storefront and seller dashboard built with React, TypeScript, Vite, Tailwind CSS, Django REST Framework and PostgreSQL. Checkout reserves inventory, snapshots prices and addresses, verifies payment signatures, and handles duplicate and late payment notifications.

**Status: implemented local project, not a publicly deployed or fully verified release.** The production frontend build and 17 backend tests pass. One PostgreSQL concurrency test is skipped in the available SQLite environment. Browser tests are included but were not executed here. Razorpay, Cloudinary and SMTP integrations require credentials and end-to-end provider testing. See [verification](docs/VERIFICATION.md) before making deployment or reliability claims.

## Quick start — Docker Desktop

Install Docker Desktop and ensure its engine is running. From the extracted `craftcart` directory:

```sh
docker compose up --build
```

Open **http://localhost:8000**. This starts PostgreSQL, applies migrations, seeds six jewellery products, serves the built React app and API from one origin, and starts reservation expiry once per minute. The first build needs internet access.

Register a customer through the account icon. No public administrator credentials are created. In a second terminal, create your own seller account:

```sh
docker compose exec web python manage.py createsuperuser
```

Sign in through the storefront with that username and password. The **Seller studio** link appears only for staff. Django administration is available at `/django-admin/` for category/product maintenance. Order/payment audit records are read-only there.

Optional local customer account:

```sh
docker compose exec web python manage.py seed_demo --with-demo-user
```

Username `demo`, password `CraftCartDemo!2026`. This option is refused when `DEBUG=false`; never reuse this password outside a local demo.

Stop with `docker compose down`. The PostgreSQL volume persists. `docker compose down -v` permanently deletes that local database, so use it only when deliberately resetting the demo.

## Local development without Docker

Python 3.12+ and Node 22+ are required. SQLite is an explicit convenience fallback, **not evidence for concurrent inventory safety**.

```sh
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
python backend/manage.py migrate
python backend/manage.py seed_demo
cd frontend
npm ci
cd ..
```

Run `python backend/manage.py runserver` and `npm --prefix frontend run dev` in separate terminals. Open http://localhost:5173. Run `python backend/manage.py expire_reservations` manually, or schedule it every minute. To use PostgreSQL, export `DATABASE_URL` before all backend commands; Django does not automatically load `.env` outside Compose.

## What works in the code

- Searchable/filterable catalogue, price sorting, product details and finish variants.
- Registration, session login/logout, CSRF protection and password reset flow.
- Per-customer saved addresses and persistent cart.
- Server-calculated INR paise totals, configurable shipping, order snapshots.
- Transactional inventory reservations with deterministic row lock order.
- Per-customer checkout idempotency keys, reservation expiry and late-payment reconciliation.
- Local payment simulator, Razorpay test-order creation, signature verification, captured-payment verification, signed webhook deduplication.
- Customer order history and cancellation requests.
- Staff-only product/category creation, variant price/stock edits, image upload, order fulfilment and confirmed-sales summaries.
- Mobile styles, empty/loading/error states, keyboard modal focus handling.
- Docker Compose, migrations, seed command, health endpoint, structured API error responses and GitHub Actions configuration.

### Local simulation versus Razorpay

The default local mode is **simulator**. It explicitly labels itself and calls no payment provider. Use “Simulate success” or “Simulate failure” in the payment dialog. This validates the application's state transitions, not payment-provider integration.

For Razorpay test mode, copy `.env.example` to `.env`, set `PAYMENT_MODE=razorpay`, and supply a test key ID (`rzp_test_...`), secret and webhook secret. Configure the provider to send **payment.captured** events to `https://YOUR_HOST/api/payments/webhook/`. Live Razorpay keys are intentionally rejected. See [deployment](docs/DEPLOYMENT.md).

The backend verifies the Checkout signature against its saved provider order ID, then retrieves the payment and confirms only `captured` payments with matching order, amount and INR currency. Authorized-but-not-captured payments remain pending. A late capture becomes `reconciliation` and does not silently consume inventory.

Provider order creation is deliberately not blindly retried after a timeout. The order remains recoverable. An operator finds the matching receipt in Razorpay, then runs:

```sh
python backend/manage.py reconcile_provider_order LOCAL_ORDER_UUID PROVIDER_ORDER_ID
```

The command checks receipt, amount and currency before attaching the provider reference. Retry the signed webhook afterwards. Manual refunds and reconciliation decisions remain operator work; automated refunds are out of scope.

### Images and password reset

Seed photographs are remote illustrative Unsplash images, not photographs of a real seller's inventory. Replace them before selling. Cloudinary uploads validate size and format, decode and re-encode images, and store the returned HTTPS URL. Set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` to activate uploads.

In local development, password reset emails print to backend logs. Production requires SMTP configuration and `FRONTEND_URL` set to the public HTTPS origin.

## Checks

```sh
python backend/manage.py test shop --verbosity 2
python backend/manage.py makemigrations --check --dry-run
npm --prefix frontend run build
```

Run backend tests against PostgreSQL to execute the final-item race test. The CI workflow provisions PostgreSQL 16, runs these checks, seeds its test app and runs the included desktop/mobile Playwright journeys. CI configuration exists; there has been no GitHub run yet.

For browser tests locally, activate the Python environment, migrate/seed the development database, then:

```sh
cd frontend
npx playwright install chromium
npx playwright test
```

These create synthetic customers and simulator orders. Use a disposable development database.

## Project map

```text
backend/config/            Settings, URL routing and same-origin frontend serving
backend/shop/models.py     Inventory, orders, snapshots and audit records
backend/shop/services.py   Checkout, capture, expiry and signature rules
backend/shop/views.py      Customer and staff APIs
backend/shop/tests.py      Business, permission and concurrency tests
frontend/src/              Storefront and seller dashboard
frontend/tests/            Desktop/mobile customer journey tests
.github/workflows/ci.yml   PostgreSQL, backend, frontend and browser checks
docs/                     API, architecture, deployment and verification notes
```

See [API](docs/API.md), [architecture](docs/ARCHITECTURE.md), [deployment](docs/DEPLOYMENT.md), and [portfolio/demo script](docs/PORTFOLIO.md).
