# Roylio Backend - Django REST Framework

Single-vendor physical-goods store: authentication with email verification, catalog (categories, brands, products, variants, images), inventory ledger, cart, idempotent checkout, order lifecycle (incl. courier, failed delivery, returns), COD payment, audit log, background email. Modular monolith sized for 100-500 initial registered users; not a measured concurrency guarantee. BDT and a flat 80 BDT shipping fee are editable defaults, not business-approved rates.

## Project layout

```
manage.py   requirements.txt   requirements.lock.txt   .env.example
roylio_backend/   settings, root urls, API root + docs permission, celery app, wsgi/asgi
users/        User (email login, verified flag), addresses (default address, limit), JWT auth, verification & password flows, staff groups
categories/   category tree + staff API, active-category service
products/     brands, products, variants, images, StockMovement ledger, inventory service, low-stock APIs, media cleanup command
cart/         cart + items
orders/       checkout, order lifecycle, returns, invoices, filters, confirmation email task
payments/     Payment (current state), PaymentTransaction (money events), COD collection
audit/        append-only AuditLog of sensitive staff operations
utils/        permissions, validators, logging/request-id, health checks, task dispatch helper, shared admin/viewset bases
tests/        API, security, concurrency and workflow tests (PostgreSQL)
```

Dependencies flow one way: `users`, `categories` -> `products` -> `cart` -> `payments`/`orders` (`orders` calls `payments.services`; `payments` refers to `orders.Order` by string). `audit` and `utils` are shared.

## Quick start (Windows PowerShell, Python 3.12+)

```powershell
cd roylio-backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.lock.txt   # exact tested versions (requirements.txt = ranges)
copy .env.example .env                            # edit DB_* ; DJANGO_DEBUG=1 for local work
python manage.py migrate
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```

- PostgreSQL is the default; create the role/database first (`CREATE USER roylio WITH PASSWORD '...' CREATEDB; CREATE DATABASE roylio OWNER roylio;`). `CREATEDB` is needed so tests can create `test_roylio`. Tests never fall back to SQLite; concurrency tests fail loudly on any other database.
- **DEBUG is off unless `DJANGO_DEBUG=1`.** Dev mode: console email, Swagger open, tasks run inline when `REDIS_URL` is empty.
- Swagger: http://127.0.0.1:8000/api/docs/ (dev). Admin: `/admin/`. Liveness: `/health/`. Readiness (DB + cache, 503 on failure): `/health/ready/`. API index: `/api/v1/`.

## Redis, Celery and email

Redis provides (1) the shared cache behind DRF throttling and the password-reset cooldown and (2) the Celery broker. **Production requires `REDIS_URL`**; the app refuses to start without it. Use separate databases, e.g. `REDIS_URL=redis://localhost:6379/0` and `CELERY_BROKER_URL=redis://localhost:6379/1`.

Tasks (all retried up to 5 times with exponential backoff + jitter, `acks_late`): `users.send_verification_email`, `users.send_password_reset_email`, `orders.send_order_confirmation`. Order tasks are queued only **after the database commit** (`transaction.on_commit`); a broker outage is logged and never fails checkout. Order confirmations are deduplicated by `Order.confirmation_email_sent_at` under a row lock.

**Local development, no Redis (simplest):** `DJANGO_DEBUG=1` and empty `REDIS_URL` -> tasks execute inline, emails print to the runserver console.

**Local development with Redis + worker (Windows):** Redis is not shipped for Windows; use WSL, Memurai or a remote instance. Then in `.env` set `REDIS_URL` and `CELERY_BROKER_URL`, and in a second terminal (venv active):

```powershell
celery -A roylio_backend worker -l info -P solo        # 'solo' (or --pool=threads) is required on Windows; prefork is unsupported
```

**Linux production** (systemd unit sketch, same env file as the web process):

```ini
# /etc/systemd/system/roylio-worker.service
[Service]
User=roylio
WorkingDirectory=/srv/roylio/roylio-backend
EnvironmentFile=/srv/roylio/.env
ExecStart=/srv/roylio/.venv/bin/celery -A roylio_backend worker -l info --concurrency=2 --max-tasks-per-child=200
Restart=always
```
Gunicorn: `gunicorn roylio_backend.wsgi:application --workers 2 --threads 2 --timeout 30`.

**Email:** development uses the console backend. Production uses SMTP: set `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` (a real, SPF/DKIM-aligned sender) and `FRONTEND_URL` (https). Links point to `<FRONTEND_URL>/verify-email?token=...` and `<FRONTEND_URL>/reset-password?uid=...&token=...`; the storefront posts those values to the API.

### Notification reliability (broker / SMTP outages)

Publication failure is handled in three steps (`utils/tasks.py`): log it, run the task **once inline** so the email still leaves if SMTP is up, otherwise log `task_inline_fallback_failed`. Checkout/registration never fail because of notifications. Anything still unsent is recoverable: order confirmations carry `confirmation_email_sent_at`, and a sweep re-sends the unsent ones (skips cancelled orders, orders younger than 10 minutes and older than 72 hours; idempotent):

```
python manage.py resend_pending_order_emails            # queue via Celery
python manage.py resend_pending_order_emails --inline  # send directly (broker down)
```
Run it every ~10 minutes from cron or a systemd timer. Verification and reset emails are recovered by the user re-requesting them (`auth/resend-verification/`, `auth/password-reset/`). Watch for the `task_dispatch_failed` / `task_inline_fallback_failed` log events.

### Sessions and JWT invalidation

Every token carries a `tv` claim equal to `User.token_version`; the version is bumped by `User.save()` whenever the password hash changes (API change/reset, Django admin password form, shell, `changepassword`). All earlier access **and** refresh tokens are refused immediately, even within the same second; a new login after the change works. Deactivated users cannot refresh. A `password_changed_at` timestamp is kept for display only.

## Reverse proxy and client IP (throttling)

`NUM_PROXIES` has **no default in production** because the right value depends on your topology: `0` Gunicorn directly exposed (X-Forwarded-For ignored), `1` Nginx/Caddy or one load balancer, `2` e.g. Cloudflare -> Nginx. Too high lets clients spoof their IP and bypass limits; too low makes everyone share the proxy's IP. Behind a proxy, **bind Gunicorn to `127.0.0.1` or a unix socket (or firewall it)** so clients cannot reach it directly and send their own `X-Forwarded-For`; the app trusts only the N rightmost hops, so extra left-hand entries a client prepends are ignored (covered by tests). The proxy must append the real client address to `X-Forwarded-For` and overwrite `X-Forwarded-Proto`. Audit-log IPs use the same trusted-address logic. Set `TRUST_PROXY_HTTPS=1` only when the proxy sets `X-Forwarded-Proto` itself. Startup validation rejects `SECURE_SSL_REDIRECT=1` behind a proxy without `TRUST_PROXY_HTTPS=1` (redirect-loop guard).

## Production configuration (enforced at startup when DEBUG=0)

`DJANGO_SECRET_KEY` (50+ chars, not a dev value), `DJANGO_ALLOWED_HOSTS`, PostgreSQL with `DB_PASSWORD`, `REDIS_URL`, SMTP host + real `DEFAULT_FROM_EMAIL`, https `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS`, and `NUM_PROXIES`. Secure cookies, HTTPS redirect, HSTS (3600s by default; raise after verifying HTTPS), nosniff and `X-Frame-Options: DENY` are on. Swagger/schema require a logged-in **staff** admin session in production (`API_DOCS_PUBLIC=1` opens them). Logs are one JSON object per line with an `X-Request-ID` correlation id; audit events log under the `audit` logger.

Remaining operator tasks: TLS and proxy, static files (`collectstatic`) and `/media/` served by the proxy or object storage, DB + media backups with a tested restore, uptime monitoring on `/health/ready/`, staff MFA/IP restriction for `/admin/`, a periodic `python manage.py cleanup_orphan_media --apply` (dry-run by default; never touches files < 24h old).

## API overview

Base `/api/v1/` (index at `GET /api/v1/`). Private endpoints use `Authorization: Bearer <access>`. Errors: 400 `{field: [msgs]}`, 401/403/404 `{detail}`, 409 `{detail}` (stock change, invalid order transition, idempotency-key reuse), 429 throttled.

| Method | Path | Purpose |
|---|---|---|
| POST | auth/register/ | Email + password (+ name, BD phone); sends verification email |
| POST | auth/login/, auth/token/refresh/, auth/logout/ | JWT pair, rotate, blacklist refresh |
| GET/PATCH | auth/me/ | Profile (`email_verified` read-only) |
| POST | auth/verify-email/ | `{token}`; 24h, bound to the email address |
| POST | auth/resend-verification/ | Authenticated; 5/hour |
| POST | auth/password-reset/ | `{email}`; **always 202** with the same body (no account enumeration); per-address cooldown |
| POST | auth/password-reset/confirm/ | `{uid, token, new_password}`; 1h, single use |
| POST | auth/password-change/ | `{old_password, new_password}` |
| GET/POST | addresses/ | First address becomes default; limit `MAX_ADDRESSES_PER_USER` |
| GET/PATCH/DELETE | addresses/{id}/ | Own address; deleting the default promotes another |
| POST | addresses/{id}/set-default/ | Make default |
| GET | categories/, brands/, products/ (+ `{slug}/`) | Public catalog; filters `category`, `brand`, `min_price`, `max_price`, `featured`, `search`, `ordering` |
| GET/DELETE | cart/ | View/clear |
| POST/PATCH/DELETE | cart/items/, cart/items/{id}/ | Add / set quantity / remove |
| POST | checkout/ | COD order. `Idempotency-Key` header required; `address_id` optional (default address); **requires verified email** |
| GET | orders/, orders/{id}/ | Own orders. Filters: repeatable `status`, `payment_status`, `created_after`, `created_before`, `min_total`, `max_total`, `q` (number/product), `ordering` |
| POST | orders/{id}/cancel/ | Pending only; optional `{reason}` |
| GET | orders/{id}/invoice/ | Printable HTML invoice (browser Print / Save as PDF) |
| CRUD | staff/categories/, brands/, products/, variants/, images/ | Catalog (Django model permissions); soft delete via `is_active` |
| GET | staff/variants/?low_stock=true, ?out_of_stock=true, staff/variants/low-stock/ | Stock reporting (`LOW_STOCK_THRESHOLD`) |
| POST | staff/variants/{id}/adjust-stock/ | `{delta, note}`; recorded in the ledger |
| GET | staff/stock-movements/ | Ledger; filters `variant`, `reason`, `order_number` |
| GET | staff/orders/, staff/orders/{id}/, staff/orders/{id}/invoice/ | Same filters + `payment__status`, `tracking_number`, `user` |
| POST | staff/orders/{id}/status/ | `{status, reason?, courier_name?, tracking_number?}`; `cancelled` requires `reason` |
| POST | staff/orders/{id}/shipping/ | `{courier_name, tracking_number}` |
| POST | staff/orders/{id}/receive-return/ | `{restock=true, note}`; confirms goods physically returned |
| POST | staff/orders/{id}/collect-cod/ | Record cash collection (idempotent) |

### Order lifecycle

```
pending -> confirmed -> processing -> shipped -> delivered
   \          \            \            \-> failed_delivery -> shipped (re-attempt)
    +----------+------------+-> cancelled
delivered | failed_delivery --(receive-return)--> returned
```
- Stock leaves the shelf at checkout (ledger `purchase`). `cancelled` (only before shipping) restores it immediately. `failed_delivery` and `delivered` do **not** restock; only `receive-return` (physical confirmation) does, once, guarded by `Order.stock_restored_at` and row locks. `restock=false` records damaged goods without restocking.
- `returned` is reachable only via `receive-return`. A returned order whose COD was already collected keeps `payment.status=paid` and gets an event note that a refund must be handled manually (refunds are not implemented).
- Order status and payment status are separate. COD collection requires `delivered`, locks order and payment, and a unique constraint permits one `cod_collection` transaction per payment.

### Staff permissions (groups are created/synced automatically after `migrate`)

Staff need `is_staff` **and** group membership (a bare `is_staff` account can do nothing). Superusers can do everything.

| Group | Rights |
|---|---|
| Catalog Manager | CRUD categories, brands, products, variants, images; `adjust_stock` (needed for the `stock` field) |
| Inventory Manager | view variants and stock ledger; `adjust_stock` |
| Order Manager | view orders, change status/shipping, `receive_return` |
| Payment Manager | view payments, `collect_cod`, view orders |

Every staff write (catalog CRUD, stock, status, shipping, returns, COD, permission changes in admin) is written to `audit.AuditLog` (read-only in admin) and the `audit` log stream. The Django admin shows catalog, order, payment, ledger and audit data **read-only for everyone including superusers** (add/change/delete are denied), so it cannot bypass the ledger, order transitions or audit logging; read access follows the group permissions. Permission definitions (`Group`) and the JWT token tables are superuser-only. In the User admin, non-superusers cannot see superuser accounts or edit `is_staff`, `is_superuser`, groups, permissions or `email_verified`, cannot delete users, and every user edit, password change (which revokes sessions), deletion and group edit is audit-logged. Gap to be aware of: anyone with database or Django-shell access is outside these controls.

## Testing

`python manage.py test` runs the full suite (tests/ directory) on PostgreSQL (isolated `test_<DB_NAME>` database): the original API tests plus authentication, verification, reset, JWT invalidation, phone/address rules, staff permissions, uploads, JSON limits, category cycles, inactive catalog items, ledger, returns, filters, invoices, email dispatch/dedup, COD idempotency, DB constraints, production-config validation, Swagger validity and real multi-threaded concurrency (checkout overselling, idempotency, cancel/return/COD races). Validate the schema any time with `python manage.py spectacular --validate --fail-on-warn`.

## Dependencies

`requirements.txt` holds ranges (Django 5.2 LTS line); `requirements.lock.txt` pins the exact tested closure (Pillow 13 and DRF 3.18.2+ because earlier versions have published security advisories; `pip-audit` reports none for the lock). Regenerate the lock in a clean venv after changing `requirements.txt`, and re-audit periodically.

## Deferred / not implemented

Wishlist, reviews, coupons, online payment gateways and webhooks (the `Payment`/`PaymentTransaction` models and unique provider references are ready for them), refunds, courier API integrations, guest checkout, tax/shipping zones, SMS notifications, staff MFA. Existing migrations were preserved; pre-existing staff accounts are marked email-verified by migration `users.0003`, ordinary customers must verify before ordering.
