# Roylio Store API

**Frontend developer handover · API v1 · Schema version 1.1.0**  
Source baseline: [8c61ff3 (December 2, 2026)](https://github.com/nafijur-rahaman/roylio-backend/commit/8c61ff30b179fbb2cc5b975778e0e547f6f99122)  
Audience: storefront and staff dashboard developers. Scope: single-vendor physical goods, authenticated checkout, Cash on Delivery (COD).

This reference is based on the committed routes, models, serializers, services, settings and tests, not on a live deployed API. Examples are illustrative, not captured HTTP responses. The backend team's local report states 103 PostgreSQL tests passed and 49 OpenAPI paths validated without warnings; these results were not rerun for this document.

## 1. Connection and conventions

| Item | Value |
|---|---|
| Local API origin | `http://127.0.0.1:8000` |
| API base URL | `http://127.0.0.1:8000/api/v1/` |
| Production base URL | To be supplied by backend owner; use HTTPS |
| Swagger UI | `/api/docs/` (outside `/api/v1/`) |
| OpenAPI schema | `/api/schema/` (outside `/api/v1/`) |
| API index | `GET /api/v1/` |
| Liveness / readiness | `GET /health/`, `GET /health/ready/` |
| Authentication | JWT bearer access token |
| Default currency / shipping | BDT / 80.00 BDT; configurable, not confirmed commercial rates |
| Page size | 20, page-number pagination (`?page=2`) |
| Time zone | Asia/Dhaka by default; timezone-aware ISO 8601 timestamps |

All paths below are relative to `/api/v1/` unless marked otherwise. Retain trailing slashes. For JSON requests use `Content-Type: application/json` and `Accept: application/json`. Authenticated calls also send `Authorization: Bearer <access>`. Omit authorization on public calls if no session exists; invalid tokens may cause 401 even on public views. Use multipart form data for image uploads. A 204 response has no body; do not call `response.json()` on it.

List endpoints generally return:

```json
{
  "count": 42,
  "next": "http://127.0.0.1:8000/api/v1/products/?page=2",
  "previous": null,
  "results": []
}
```

`results` contains the corresponding objects (empty here for illustration). Follow `next`/`previous` or use `page`; page size is fixed at 20 in current settings. Cart is an unpaginated object. Monetary values are decimal strings (e.g. `"1000.00"`), not floats. Use backend totals as authoritative. Numeric IDs are distinct from human-readable order numbers and public catalog slugs. Nullable dates, brand and sale prices must be handled safely. The response `X-Request-ID` can assist backend support; cross-origin exposure may need explicit configuration.

## 2. Authentication and session handling

| Method | Path | Auth | Body | Success |
|---|---|---|---|---|
| POST | `auth/register/` | Public | Registration fields | 201 registration object |
| POST | `auth/login/` | Public | `email`, `password` | 200 token pair |
| POST | `auth/token/refresh/` | Public | `refresh` | 200 rotated pair |
| POST | `auth/logout/` | Bearer | `refresh` | 204 |
| GET | `auth/me/` | Bearer | — | 200 profile |
| PATCH / PUT | `auth/me/` | Bearer | Profile fields | 200 profile |
| POST | `auth/verify-email/` | Public | `token` | 200 detail |
| POST | `auth/resend-verification/` | Bearer | None | 202 queued / 200 already verified |
| POST | `auth/password-reset/` | Public | `email` | 202 generic detail |
| POST | `auth/password-reset/confirm/` | Public | `uid`, `token`, `new_password` | 200 detail |
| POST | `auth/password-change/` | Bearer | `old_password`, `new_password` | 200 detail |

### Register

Request:
```json
{"email":"buyer@example.com","password":"Example-Secure-987!","first_name":"Amin","last_name":"Rahman","phone":"+8801712345678"}
```
Response 201:
```json
{"id":12,"email":"buyer@example.com","first_name":"Amin","last_name":"Rahman","phone":"01712345678"}
```

Email and password are required; names and phone are optional. Email is normalized to lowercase; duplicate email is a validation error. Django password validators reject weak/common/numeric-only passwords and passwords too similar to user details (default minimum eight characters); API maximum is 128. Registration does **not** return JWTs. It queues a verification email. Login is allowed before verification, but checkout is blocked by default.

### Login and refresh

`POST auth/login/`:
```json
{"email":"buyer@example.com","password":"Example-Secure-987!"}
```
Response 200:
```json
{"refresh":"<refresh-jwt>","access":"<access-jwt>"}
```

`POST auth/token/refresh/`:
```json
{"refresh":"<current-refresh-jwt>"}
```
Response 200 contains new `access` and `refresh`. Access lifetime is 15 minutes; refresh lifetime is 7 days. Refresh tokens rotate and previous refresh tokens are blacklisted. Use one shared refresh operation for simultaneous 401s; replace both tokens atomically, retry the original request once, and redirect to login on refresh failure. Do not retry 403 by refreshing. Do not log tokens. Choose a secure session-storage approach with the frontend architect (this API does not issue an HttpOnly authentication cookie).

`GET auth/me/`:
```json
{"id":12,"email":"buyer@example.com","first_name":"Amin","last_name":"Rahman","phone":"01712345678","is_staff":false,"email_verified":false}
```
`PATCH auth/me/` accepts only writable `first_name`, `last_name`, `phone` (use PATCH for partial edits). `id`, `email`, `is_staff`, `email_verified` are read-only. No group/permission list is returned. `POST auth/logout/` requires the bearer access token and current refresh token in JSON; clears that refresh token on the server. Clear both tokens in client storage. Logout does not revoke the existing access token immediately; password change/reset does.

### Verification and password flows

| Action | Example JSON body | Actual success detail |
|---|---|---|
| Verify email | `{"token":"<email-token>"}` | `Email verified.` |
| Resend verification | No body | `Verification email queued.` / `Email already verified.` |
| Request reset | `{"email":"buyer@example.com"}` | `If an account exists for that email, a reset link has been sent.` |
| Confirm reset | `{"uid":"<uid>","token":"<token>","new_password":"New-Secure-987!"}` | `Password has been reset. Please log in.` |
| Change password | `{"old_password":"<old>","new_password":"<new>"}` | `Password changed. All sessions were signed out; please log in again.` |

All success messages above are returned as `{"detail":"..."}`. Build frontend routes `/verify-email?token=...` and `/reset-password?uid=...&token=...` matching the configured `FRONTEND_URL`. POST query values to the corresponding API; do not assume visiting the frontend link verifies anything. Remove sensitive query parameters from browser history after reading them where possible. Verification expires after 24h; reset expires after 1h and is single-use. Reset request gives the same 202 for known and unknown valid email addresses; default per-address cooldown 60 seconds. Invalid/expired links produce 400 validation errors. After verification refetch `/auth/me/`; after successful reset/change discard tokens and require fresh login. Reset also marks email verified. JWT token version invalidates previously issued access and refresh tokens after password changes, including same-second issuance.

## 3. Delivery addresses

All endpoints require bearer authentication; only own records are accessible.

| Method | Path | Success |
|---|---|---|
| GET | `addresses/` | 200 paginated addresses, default first |
| POST | `addresses/` | 201 address |
| GET | `addresses/{id}/` | 200 address |
| PATCH / PUT | `addresses/{id}/` | 200 address |
| DELETE | `addresses/{id}/` | 204 |
| POST | `addresses/{id}/set-default/` | 200 address (no body) |

Create example:
```json
{"recipient":"Amin Rahman","phone":"01712345678","line1":"House 1, Road 2","line2":"Flat 3A","city":"Dhaka","region":"Dhaka","postal_code":"1207","country":"BD","is_default":true}
```
Response example:
```json
{"id":31,"recipient":"Amin Rahman","phone":"01712345678","line1":"House 1, Road 2","line2":"Flat 3A","city":"Dhaka","region":"Dhaka","postal_code":"1207","country":"BD","is_default":true,"created_at":"2026-12-02T08:00:00Z"}
```
Required: `recipient` (120 chars), `phone` (25 input chars), `line1` (255), `city` (100). Optional: `line2` (255), `region` (100), `postal_code` (20), `country` (2-letter code, defaults `BD`), `is_default`. Phone is normalized to an 11-digit Bangladesh mobile number beginning 013–019; `+880` format is accepted. First address is automatically default; another can be selected with set-default. Cannot unset the current default without selecting another. Deleting the default promotes the most recent remaining address. Default cap is 10 addresses. Accessing another user's address returns 404. Order shipping address is snapshotted, so later changes do not alter historical orders.

## 4. Public catalog

No login needed. Use slugs for public detail routes (not numeric IDs).

| Method | Path | Response |
|---|---|---|
| GET | `categories/` | Paginated Category |
| GET | `categories/{slug}/` | Category |
| GET | `brands/` | Paginated Brand |
| GET | `brands/{slug}/` | Brand |
| GET | `products/` | Paginated Product |
| GET | `products/{slug}/` | Product |

Category object (flat hierarchy, not nested children):
```json
{"id":3,"name":"Shirts","slug":"shirts","parent":2,"description":"Casual shirts","is_active":true}
```
`parent` is a numeric category ID or null; build navigation by linking parents and children. Active ancestors are required for a category to be visible. Brand object:
```json
{"id":5,"name":"Acme","slug":"acme","is_active":true}
```
Product object (list and detail share the read serializer):
```json
{
  "id":10,"name":"Cotton Shirt","slug":"cotton-shirt",
  "category":{"id":3,"name":"Shirts","slug":"shirts","parent":2,"description":"Casual shirts","is_active":true},
  "brand":{"id":5,"name":"Acme","slug":"acme","is_active":true},
  "short_description":"Comfortable cotton shirt","description":"Full product description",
  "specifications":{"material":"Cotton"},"is_featured":true,
  "variants":[
    {"id":21,"sku":"SH-M","attributes":{"size":"M","color":"Black"},"price":"1200.00","sale_price":"1000.00","effective_price":"1000.00","in_stock":true},
    {"id":22,"sku":"SH-L","attributes":{"size":"L","color":"Black"},"price":"1200.00","sale_price":null,"effective_price":"1200.00","in_stock":false}
  ],
  "images":[{"id":9,"product":10,"image":"http://127.0.0.1:8000/media/products/2026/12/shirt.jpg","alt_text":"Black shirt","position":0}],
  "min_price":"1000.00","created_at":"2026-12-02T08:00:00Z"
}
```

`brand` may be null. Images are ordered by `position`, then ID; no guaranteed primary image or thumbnails. Image URL may be relative or absolute depending on serializer context; resolve against the API origin, not `/api/v1/`. Use an empty-state placeholder. Each sellable SKU is a variant, including simple products (one variant with `{}` attributes). Add to cart with the selected variant ID, never product ID. Use `effective_price` for the selected variant and `min_price` for the listing's starting price. Exact stock is private; public variants expose only `in_stock`. Even out-of-stock active variants can appear, and their price can determine `min_price`. Inactive products/variants, categories with inactive ancestors and products with inactive brands are hidden as applicable. Products require an active variant to be publicly listed; no inventory count guarantee until checkout.

### Product query parameters

| Parameter | Example / behavior |
|---|---|
| `category` | `fashion` — category slug, includes descendants |
| `brand` | `acme` — brand slug |
| `min_price`, `max_price` | `500`, `1500` — filters the product's annotated minimum effective active-variant price, not every variant |
| `featured` | `true` / `false` |
| `search` | `cotton` — name, short description, description, brand name |
| `ordering` | `min_price`, `-min_price`, `name`, `-name`, `created_at`, `-created_at`; default newest first |
| `page` | `2` |

Example: `GET products/?category=fashion&brand=acme&max_price=1500&ordering=min_price&page=1`. No public variant detail endpoint, no product reviews, wishlist or recommendations API.

## 5. Cart

All endpoints require authentication. No guest cart. Cart GET lazily creates an empty cart if necessary.

| Method | Path | Body | Success |
|---|---|---|---|
| GET | `cart/` | — | 200 cart |
| DELETE | `cart/` | — | 204 clear all |
| POST | `cart/items/` | `variant_id`, optional `quantity` (default 1) | 201 new item / 200 merged item |
| PATCH | `cart/items/{id}/` | `quantity` | 200 cart |
| DELETE | `cart/items/{id}/` | — | 204 |

Add:
```json
{"variant_id":21,"quantity":2}
```
Response (also GET and PATCH):
```json
{"id":4,"items":[{"id":51,"variant_id":21,"product":"Cotton Shirt","sku":"SH-M","attributes":{"size":"M","color":"Black"},"quantity":2,"unit_price":"1000.00","line_total":"2000.00","available":true}],"subtotal":"2000.00","currency":"BDT"}
```

POST adds quantity to existing matching variant; it does not replace the quantity. PATCH `cart/items/51/` with `{"quantity":3}` sets the total quantity. For PATCH/DELETE use cart item ID `51`, not variant ID `21`. Quantity must be 1–100 inclusive; zero is not supported (DELETE instead). Cart totals use current variant pricing. A cart can contain unavailable items after stock/catalog changes; `available=false` means block checkout until corrected. Cart does not reserve stock or include shipping/discount/tax amounts. The checkout cap is 100 distinct items. Refetch after DELETE (no body); use returned cart for POST/PATCH. Unknown variant/item or another user's item returns 404; invalid stock/quantity is 400.

## 6. Checkout and order contracts

### Place COD order

`POST checkout/` (bearer required). Required header: `Idempotency-Key` (1–100 characters, unique per user and intended purchase). Generate a UUID for each intended purchase, keep it for retries with the same payload, and never generate a new key merely because a response timed out. A replay returns the existing order (200); first success is 201; a changed payload with the same key is 409. Do not assume replay is a fresh stock reservation. Request contains no price, total, items or shipping amount; server reads cart and prices.

```http
POST /api/v1/checkout/ HTTP/1.1
Authorization: Bearer <access>
Content-Type: application/json
Idempotency-Key: 83e9ba54-2a5d-4d30-b661-62302d48699d
```
```json
{"address_id":31,"customer_note":"Call before delivery","payment_method":"cod"}
```
All body fields are optional: `address_id` defaults to user's default address; `customer_note` defaults to empty (max 500); `payment_method` defaults to `cod` (only supported method). `{}` is valid when a default address exists. Email verification required by default. Checkout validates address ownership, active product/variant/brand/category, quantities and stock, calculates subtotal/shipping/total, snapshots items/address, creates pending order and unpaid COD payment, deducts stock, clears cart, queues confirmation. Payment is not taken online. Stock and price can change before checkout; display final server response, not frontend estimates. No quote endpoint exposes shipping separately before checkout: 80 BDT is only the current configurable default.

Response example 201 (same shape for replay 200, customer list/detail/cancel):
```json
{
  "id":75,"number":"ORD-0123456789ABCDEF0123456789ABCDEF","status":"pending",
  "address":{"recipient":"Amin Rahman","phone":"01712345678","line1":"House 1, Road 2","line2":"Flat 3A","city":"Dhaka","region":"Dhaka","postal_code":"1207","country":"BD"},
  "customer_note":"Call before delivery","currency":"BDT","subtotal":"2000.00","shipping_fee":"80.00","total":"2080.00",
  "items":[{"id":81,"variant":21,"product_name":"Cotton Shirt","sku":"SH-M","attributes":{"size":"M","color":"Black"},"unit_price":"1000.00","quantity":2,"line_total":"2000.00"}],
  "payment":{"method":"cod","status":"unpaid","amount":"2080.00","currency":"BDT","paid_at":null},
  "events":[{"action":"placed","note":"","created_at":"2026-12-02T08:00:00Z"}],
  "cancel_reason":"","courier_name":"","tracking_number":"","shipped_at":null,"delivered_at":null,"returned_at":null,
  "created_at":"2026-12-02T08:00:00Z","updated_at":"2026-12-02T08:00:00Z"
}
```

The human order number is for display/search; use numeric `id` in detail/action URLs. Items are historical snapshots. Staff order responses add numeric `user`. `cancelled_at`, internal idempotency fingerprint and notification markers are not exposed. A payment record is nested; no standalone customer payment endpoint.

Common checkout failures: 400 missing/oversized key, no default address, empty cart, >100 distinct items, unavailable/insufficient stock, invalid payment method; 403 unverified email; 404 unknown/not-owned address; 409 reused key with different normalized body or stock conflict. See integration caveats (§11) for the actual wire format of the verification error and CORS header.

### Customer orders

| Method | Path | Body | Success |
|---|---|---|---|
| GET | `orders/` | — | 200 paginated Order |
| GET | `orders/{id}/` | — | 200 Order |
| POST | `orders/{id}/cancel/` | optional `{"reason":"Changed my mind"}` (max 500) | 200 Order |
| GET | `orders/{id}/invoice/` | — | 200 HTML |

Only own orders. Customers can cancel pending orders only (repeat cancel of already cancelled order is safe); other statuses yield 409. Invoice is HTML, not PDF/JSON; use authenticated fetch with `Accept: */*` (the view returns HTML directly), then present in a safe print view or a blob URL opened from a user action; browser Print / Save as PDF. Do not expose tokens in invoice URLs or use an unauthenticated direct link. Server sends private/no-store and a restrictive CSP; avoid iframe dependency (`X-Frame-Options: DENY` in production). Revoke blob URLs when done.

Order filters (customer and staff): repeat `status` (`?status=pending&status=shipped`), `payment_status`, `created_after` / `created_before` (`YYYY-MM-DD`, inclusive dates), `min_total`, `max_total`, `q` (order number or product name), `ordering=created_at|-created_at|total|-total`, `page`. Staff `q` also searches user email.

### Lifecycle / UI action rules

| Status | Next allowed staff status | Customer action |
|---|---|---|
| pending | confirmed, cancelled | Cancel |
| confirmed | processing, cancelled | View |
| processing | shipped, cancelled | View |
| shipped | delivered, failed_delivery | Track |
| failed_delivery | shipped (retry), returned via receive-return | Track |
| delivered | returned via receive-return | View invoice |
| returned | None | View |
| cancelled | None | View |

Same-status staff requests are idempotent. `returned` cannot be set via generic status action. Courier info can be set in processing, shipped or failed_delivery; shipping action and status action differ. Cancellation before shipment restocks and cancels unpaid payment. Failed delivery itself does not restock; staff must confirm physical return. `restock=false` records a return without adding damaged stock back. Payment state is separate: enum `unpaid`, `pending`, `paid`, `failed`, `refunded`, `cancelled`. Current COD normally uses unpaid → paid on collection or unpaid → cancelled on cancellation/return. Returned paid orders stay paid and require manual refund; no refund API. Do not mark delivered orders automatically paid. Events include `placed`, status values, `shipping_updated`, `cod_collected` and `returned` (some notes may be empty).

## 7. Staff dashboard API

All staff routes require a valid bearer token, `is_staff=true` and the relevant permission. Superusers have all permissions. Staff and customers use the same auth API. `auth/me/` exposes `is_staff` but not groups or permission claims. Use 403 handling rather than assuming all staff can perform all operations. There is no public API for staff creation, group assignments or audit log browsing; these are operator tasks in Django Admin. Domain records in Django Admin are read-only, so catalog/order writes use the API.

### Staff catalog CRUD (10 paths)

| Resource | List/create path | Detail path | Access |
|---|---|---|---|
| Categories | `staff/categories/` | `staff/categories/{id}/` | Catalog model permissions |
| Brands | `staff/brands/` | `staff/brands/{id}/` | Catalog model permissions |
| Products | `staff/products/` | `staff/products/{id}/` | Catalog model permissions |
| Variants | `staff/variants/` | `staff/variants/{id}/` | Catalog CRUD; Inventory read + adjustment |
| Images | `staff/images/` | `staff/images/{id}/` | Catalog model permissions |

Each collection supports GET (200 paginated) and POST (201 resource). Each detail supports GET (200), PUT/PATCH (200) and DELETE (204). All use numeric IDs. Staff list endpoints show inactive records. Deleting category, brand, product or variant sets `is_active=false`; image delete removes the row (file cleanup after commit). Use PATCH `{"is_active":true}` to reactivate where permitted. For category/product/brand staff lists, do not assume undocumented search/filter support. Required fields below refer to creation; PATCH sends only changed fields. Full PUT must supply required fields.

**Category create** — name (150 chars) and unique slug (160) required; parent ID or null, description and is_active optional. Parent cycles rejected.
```json
{"name":"Shirts","slug":"shirts","parent":2,"description":"Casual shirts","is_active":true}
```
Response: Category object from §4. `parent` defaults to null. To create a root category set `parent:null`.

**Brand create** — name (120 chars), unique slug (140) required; is_active defaults true.
```json
{"name":"Acme","slug":"acme","is_active":true}
```
Response: Brand object from §4.

**Product create** — category ID, name (200), unique slug (220) required; brand ID/null, short_description (500), description, specifications, is_active (default false), is_featured (default false) optional. A product's write/read staff representation uses numeric category/brand IDs, not nested objects or variants. Timestamps are read-only.
```json
{"category":3,"brand":5,"name":"Cotton Shirt","slug":"cotton-shirt","short_description":"Comfortable cotton shirt","description":"Full description","specifications":{"material":"Cotton"},"is_active":false,"is_featured":true}
```
Response example:
```json
{"id":10,"category":3,"brand":5,"name":"Cotton Shirt","slug":"cotton-shirt","short_description":"Comfortable cotton shirt","description":"Full description","specifications":{"material":"Cotton"},"is_active":false,"is_featured":true,"created_at":"2026-12-02T08:00:00Z","updated_at":"2026-12-02T08:00:00Z"}
```
Specifications must be an object, maximum 50 keys, 8,000 serialized characters, nesting limited by validator (3 levels), nonblank keys up to 60 characters. Keep payloads modest. To publish: create inactive product → create variant(s) → upload image(s) → PATCH product `is_active:true`. Active category/ancestors, brand if present, and at least one active variant are required for public visibility. No nested product/variant/image create endpoint.

**Variant create** — product ID, unique SKU (100), regular price required. Attributes default `{}`, sale_price nullable, stock default 0, is_active default true. Prices positive, max 12 digits including 2 decimal places; sale cannot exceed regular. Product cannot be changed after creation. Creating nonzero stock or editing stock requires `products.adjust_stock` in addition to catalog write rights. Use stock adjustment action for inventory deltas.
```json
{"product":10,"sku":"SH-M","attributes":{"size":"M","color":"Black"},"price":"1200.00","sale_price":"1000.00","stock":5,"is_active":true}
```
Response example:
```json
{"id":21,"product":10,"sku":"SH-M","attributes":{"size":"M","color":"Black"},"price":"1200.00","sale_price":"1000.00","effective_price":"1000.00","stock":5,"is_active":true}
```
Attributes object: maximum 10 keys, 1,000 serialized characters, nonblank keys ≤60 chars, flat string/number/boolean values only; strings ≤100 chars. No nulls or nested arrays/objects as values. Public serializer hides exact stock. Staff variant filters: `product=<id>`, `is_active=true|false`, `low_stock=true|false`, `out_of_stock=true|false`, `search` (SKU/product name), `ordering=stock|-stock|price|-price|id|-id`, `page`.

**Image upload** — `POST staff/images/` multipart, `product` numeric ID, `image` actual file, optional `alt_text` (200), `position` (nonnegative integer, defaults 0). Do not set the multipart Content-Type manually in browser code; browser adds boundary.
```javascript
const form = new FormData();
form.append('product', '10');
form.append('image', file);
form.append('alt_text', 'Black cotton shirt');
form.append('position', '0');
const res = await fetch(`${API_BASE}staff/images/`, {
  method: 'POST', headers: { Authorization: `Bearer ${access}` }, body: form
});
```
Response 201: Image object from §4. Defaults: JPEG/JPG, PNG, WebP only; extension must match content; ≤5 MiB; each dimension 100–6000 px; maximum 10 images per product. Settings are configurable. Image cannot move to another product. `GET staff/images/?product=10` filters by product ID. Use PATCH for position/alt text; use multipart to replace image. No thumbnail endpoint.

### Stock management

| Method | Path | Body | Success |
|---|---|---|---|
| GET | `staff/variants/low-stock/` | — | 200 paginated LowStock |
| POST | `staff/variants/{id}/adjust-stock/` | `delta`, `note` | 200 Variant |
| GET | `staff/stock-movements/` | — | 200 paginated movement |
| GET | `staff/stock-movements/{id}/` | — | 200 movement |

Low-stock threshold default 5, active variants only, lowest stock first; supports variant filters. LowStock shape:
```json
{"id":21,"sku":"SH-M","product":10,"product_name":"Cotton Shirt","stock":3,"is_active":true}
```
Adjustment example `{"delta":5,"note":"Received new inventory"}`; negative delta subtracts, zero prohibited, signed range -1,000,000 to 1,000,000; note required, max 300 characters. Negative resulting stock is rejected. The response is the updated full Variant. Avoid sending absolute stock when inventory is managed by another operator. This endpoint is not documented as idempotent: do not automatically retry an ambiguous adjustment without checking the ledger.

Ledger example:
```json
{"id":92,"variant":21,"sku":"SH-M","change":-2,"stock_after":3,"reason":"purchase","order_number":"ORD-0123456789ABCDEF0123456789ABCDEF","note":"","actor":12,"created_at":"2026-12-02T08:00:00Z"}
```
Reasons: `purchase`, `cancellation`, `return`, `adjustment`. `actor` may be null; `order_number`/`note` may be empty. Filters `variant` (ID), `reason`, `order_number`, `page`. Read-only; no delete/edit route.

### Staff order and payment operations

| Method | Path | Body | Success |
|---|---|---|---|
| GET | `staff/orders/` | — | 200 paginated StaffOrder |
| GET | `staff/orders/{id}/` | — | 200 StaffOrder |
| GET | `staff/orders/{id}/invoice/` | — | 200 HTML |
| POST | `staff/orders/{id}/status/` | status, optional reason/courier_name/tracking_number | 200 StaffOrder |
| POST | `staff/orders/{id}/shipping/` | courier_name, optional tracking_number | 200 StaffOrder |
| POST | `staff/orders/{id}/receive-return/` | optional restock, note | 200 StaffOrder |
| POST | `staff/orders/{id}/collect-cod/` | None | 200 StaffOrder |

StaffOrder is Order from §6 plus `user` (numeric ID). Additional filters: `payment__status` (legacy alias of payment_status), `tracking_number` (case-insensitive exact), `user` (ID), `search` (order number/user email). Apply same pagination and order filters from §6. No staff order create/delete CRUD route.

Action examples (separate requests, follow allowed state transitions):
```json
{"status":"confirmed"}
```
```json
{"status":"shipped","courier_name":"Example Courier","tracking_number":"TRK-1001"}
```
```json
{"status":"cancelled","reason":"Customer requested cancellation"}
```
Cancellation reason required for staff, max 500. Courier/tracking fields max 100 each. Generic status action supports enum values, but invalid transitions yield 409. Separate shipping action body `{"courier_name":"Example Courier","tracking_number":"TRK-1001"}`; courier_name required, tracking_number optional/default empty; only processing, shipped or failed_delivery. Return action body `{"restock":true,"note":"Goods received in sellable condition"}`; restock defaults true, note optional max 300. Only delivered or failed_delivery can be returned; repeated return is a no-op. COD collection takes no body, only delivered COD orders with unpaid status can be collected; repeated collection on a delivered paid order is safe. Payment becomes paid and paid_at set. No gateway, refund or payment transaction list endpoint exists.

### Role mapping (source of truth: users/groups.py)

| Group | Permissions assigned by code |
|---|---|
| Catalog Manager | CRUD category, brand, product, variant, product image |
| Inventory Manager | View variant, adjust_stock, view stock movement |
| Order Manager | View/change order, receive_return, view order items/events |
| Payment Manager | View payment/transaction, collect_cod, view orders |
| Superuser | All API permissions |

Catalog Manager alone does **not** get adjust_stock in the committed group mapping, despite README saying it does. Give Catalog + Inventory groups or explicit adjust_stock permission for catalog staff who must set stock. `staff/variants/low-stock/` uses view-variant permission. UI controls should be gated by configured operator roles and actual 403s; no frontend permissions endpoint is currently implemented.

## 8. Platform and API discovery

| Method | Path (absolute) | Access / response |
|---|---|---|
| GET | `/api/v1/` | Public JSON index: auth, resources, staff maps of paths to absolute URLs; not exhaustive |
| GET | `/health/` | Public 200 `{"status":"ok"}` |
| GET | `/health/ready/` | Public 200 if DB/cache healthy; 503 otherwise |
| GET | `/api/docs/` | Swagger UI: public in development, staff admin session in production by default |
| GET | `/api/schema/` | OpenAPI schema: same access as Swagger |

Readiness response healthy: `{"status":"ok","checks":{"database":"ok","cache":"ok"}}`; failed status is `unavailable` with `error` for a failed component. Django Admin is `/admin/` (session authentication, not frontend JWT). Download exact schema from dev backend with `python manage.py spectacular --format openapi-json --file roylio-openapi.json --validate --fail-on-warn`. The 49 documented API paths are the API index, 10 auth, 3 address, 6 public catalog, 3 cart, 1 checkout, 4 customer order, 10 staff catalog, 2 staff variant actions, 2 stock ledger and 7 staff order/payment paths. Health/admin/docs endpoints are separate.

## 9. Errors and frontend resilience

| HTTP | Meaning | UI behavior |
|---|---|---|
| 400 | Validation; invalid field values, unavailable stock, empty cart, missing key | Display field/global messages; refetch cart when stock changes |
| 401 | Missing/invalid/expired authentication (or bad credentials) | Refresh once only when appropriate; on failure sign in |
| 403 | Authenticated but not permitted; email verification or staff rights | Show access/verification action; do not enter refresh loop |
| 404 | Resource missing/not accessible | Show not found; avoid revealing ownership |
| 409 | Conflicting state or idempotency payload | Refetch state; explain conflict; do not blindly retry changed payload |
| 429 | Rate limit exceeded | Respect Retry-After when available, disable action and show retry time |
| 500/503 | Server/service unavailable | Generic retry UI, include request ID in support reports if accessible |

DRF examples (illustrative):
```json
{"quantity":["Only 3 available for SH-M."]}
```
```json
{"detail":"Verify your email address before placing an order."}
```
```json
{"detail":"Idempotency key already used for a different request."}
```
Validation errors can be field-to-array, `non_field_errors`, list of messages, or `detail`; JWT failures may include `code` and `messages`. No universal custom error envelope is implemented. Do not assume an error has a top-level code. Parse JSON when available and fall back for non-JSON/proxy errors. Avoid displaying raw server exceptions. Default rate limits: anonymous 120/min; authenticated 300/min; auth scope 10/min; checkout 20/min; resend verification 5/hour; password reset 5/hour (plus 60-second per-address cooldown). Scoped views replace default throttle classes. Limits are configurable; account-specific login throttling is not implemented. Public catalog requests may be debounced/cached client-side; never cache private order data across users.

## 10. Integration workflow and acceptance tests

### Storefront sequence

1. Load categories, brands and paginated products; support filters and loading/empty/error states. Select an active variant using `attributes`, `effective_price`, `in_stock`.
2. Register, show verification email instructions, then login. Fetch profile and display verified state. No guest checkout.
3. Create or select delivery address; set default if desired. Add variant IDs to cart, update cart item quantities, show unavailable item warnings.
4. Before order submission, verify account status and selected address. Show COD-only checkout. Generate one idempotency key per intended checkout. Do not submit client-calculated prices.
5. On 201/200 show order number and final totals. Refetch cart; show order history and event timeline, shipment details and payment status separately. For 403 unverified, offer resend and refresh profile. For 400/409 reconcile cart/state. If network result unknown, retry exact payload with same key.
6. Allow pending cancellation, fetch printable invoice with bearer token. On password change/reset clear all sessions locally and redirect to login.

### Staff sequence

1. Login and check staff flag; show assigned modules based on permissions agreed with backend operator.
2. Create category/brand, inactive product, variant and image; adjust stock with authorized role; publish. Verify public detail.
3. Open order list, confirm, process and ship with courier/tracking info. Mark delivered; collect COD separately. Verify invoice and payment state.
4. Test pre-shipment cancellation restores stock; failed delivery does not. Receive returned items with explicit restock choice. Confirm ledger and audit trail with backend operator.

### Handover acceptance checklist

- [ ] All public product/category/brand list and detail screens work with pagination and null/empty data.
- [ ] Register/login/refresh/logout and verification/reset/change pages handle status codes correctly; simultaneous refresh does not reuse a rotated token.
- [ ] Address default, cap, ownership and BD phone validation shown correctly.
- [ ] Cart uses variant IDs for add and cart item IDs for edits; handles stock limits and 204 responses.
- [ ] Browser cross-origin checkout preflight allows Idempotency-Key; retries use same key and body.
- [ ] Checkout refuses unverified email; verification UX works without relying on absent machine code.
- [ ] Order history, filters, timeline, cancellation and authenticated HTML invoice work.
- [ ] Staff UI honors group permissions, multipart uploads, stock ledger, order transitions and COD collection.
- [ ] Verify backend-configured currency/shipping fee and actual frontend origin before showing checkout totals.
- [ ] Live SMTP/Redis/Celery and deployed CORS/TLS verified before launch.

### Basic JavaScript request example

```javascript
const API_BASE = 'http://127.0.0.1:8000/api/v1/'; // move to frontend env
const key = crypto.randomUUID(); // persist for this checkout attempt
const payload = { address_id: 31, payment_method: 'cod' };
const response = await fetch(`${API_BASE}checkout/`, {
  method: 'POST',
  headers: {
    Authorization: `Bearer ${access}`,
    'Content-Type': 'application/json',
    'Idempotency-Key': key,
  },
  body: JSON.stringify(payload),
});
const orderOrError = await response.json();
// Both 201 and 200 are successful; reuse key + exact payload on network retry.
```
This is a contract example, not a complete frontend client. A real client should handle aborts, errors, refresh, token storage and retries as described above.

## 11. Integration caveats and backend handoff items

The following are source-review findings, not confirmed live failures. Resolve the first two before cross-origin browser checkout and stable verification UX; no changes were made to the repository during this documentation task.

1. **CORS checkout header:** `settings.py` uses django-cors-headers and configures allowed origins, but does not extend `CORS_ALLOW_HEADERS` for `Idempotency-Key`. This is not among the library's standard allowed headers. For a cross-origin frontend, add it explicitly, then test the browser preflight. Example backend change:
   ```python
   from corsheaders.defaults import default_headers
   CORS_ALLOW_HEADERS = (*default_headers, 'idempotency-key')
   ```
   If the UI should read `X-Request-ID` cross-origin, also expose it (`CORS_EXPOSE_HEADERS = ['X-Request-ID']`). Same-origin requests do not need CORS. Confirm actual frontend host/port, including localhost vs 127.0.0.1, in `CORS_ALLOWED_ORIGINS`.
2. **Email-verification error code:** `orders/services.py` raises `PermissionDenied(..., code='email_not_verified')`; the workflow test checks `response.data['detail'].code` in Python. The standard DRF JSON renderer serializes that detail as a string, and settings show no custom exception handler to include a top-level machine code. Current UI should check `profile.email_verified` and the 403 message; backend should expose a stable JSON code explicitly and add a rendered-response test if frontend needs it.
3. **Staff permissions mismatch:** README grants Catalog Manager adjust_stock in its table; committed `users/groups.py` grants it to Inventory Manager only. This reference follows code. Confirm group assignments and provide a role/permissions discovery endpoint if dynamic UI menus are required; not currently implemented.
4. **Shipping estimate/config:** cart does not expose shipping, and no public store-config or checkout preview endpoint exists. BDT/80 are backend defaults, not approved final charges. Agree with backend owner on a frontend config source or add a quote/config endpoint before launch.
5. **Repository migration omission:** Git tree contains no migration files, intentionally excluded. Backend owner must supply the exact migration history for a reproducible fresh environment, including data migrations, before others try to run a cloned backend. Do not silently regenerate applied production history. This does not block frontend work against an already-running API.
6. **Production infrastructure:** deployment base URL, staff accounts/roles, live Redis/Celery/SMTP and production CORS/TLS remain operator-owned. In development without Redis, email tasks run inline and links appear in server console. No real SMTP delivery or deployed API verification performed here. Password reset/verification links must point at the actual frontend origin, set via `FRONTEND_URL`.
7. **Not in scope:** wishlist, reviews, coupons, guest checkout, online payment/webhooks, automated refunds, courier integration, tax/shipping zones, SMS, staff MFA. PaymentTransaction and audit log models exist but no public list endpoints for them. Avoid mock buttons implying these features are already available.

## 12. Source references (pinned commit)

- [Root URLs and API index](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/roylio_backend) — urls.py, views.py, settings.py.
- [Users](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/users) — urls.py, views.py, serializers.py, models.py, groups.py, authentication.py.
- [Categories](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/categories) and [Products](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/products) — catalog, filters, stock, image rules.
- [Cart](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/cart) — item and quantity contracts.
- [Orders](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/orders) and [Payments](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/payments) — checkout, lifecycle, invoice, COD.
- [Shared utils](https://github.com/nafijur-rahaman/roylio-backend/tree/8c61ff30b179fbb2cc5b975778e0e547f6f99122/utils) — permissions, validators, stable ordering, health.
- [Customer journey regression test](https://github.com/nafijur-rahaman/roylio-backend/blob/8c61ff30b179fbb2cc5b975778e0e547f6f99122/tests/test_workflow.py) and [platform tests](https://github.com/nafijur-rahaman/roylio-backend/blob/8c61ff30b179fbb2cc5b975778e0e547f6f99122/tests/test_platform.py).
- [Repository README](https://github.com/nafijur-rahaman/roylio-backend/blob/8c61ff30b179fbb2cc5b975778e0e547f6f99122/README.md) — operational context; code takes precedence on discrepancies.

**Document status:** Source-verified integration reference; live browser validation still required. No frontend implementation or repository edits performed.