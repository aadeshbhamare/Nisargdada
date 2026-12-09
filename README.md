# Technomax Corporation — product and service website

A responsive product catalogue and service-request website for Technomax Corporation, Pune, built with Flask and SQLite. The structured company profile and catalogue in `data/tmcorp_company.json` and `data/tmcorp_catalog.json` are based on the public TMCorp website. Product images link to TMCorp-hosted assets. Confirm current product specifications, availability, pricing, warranties, and service coverage with the company before publication or commercial use.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:ADMIN_PASSWORD = "choose-a-long-unique-password"
python app.py
```

Open http://127.0.0.1:5000. The SQLite database is created as `instance/nova.db` on first run. The initial catalogue import is versioned; existing orders, enquiries, and product references are preserved.

## Production deployment (Windows)

Use the included Waitress WSGI server behind a TLS-terminating reverse proxy; do not expose Flask's development server to the internet. Keep the database and service-upload directory on persistent storage, back them up together, and run a single application instance when using SQLite.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

$env:FLASK_DEBUG = "0"
$env:FLASK_SECRET_KEY = "<stable secret from your deployment secret manager>"
$env:ADMIN_PASSWORD = "<unique password of at least 12 characters>"
$env:SITE_URL = "https://your-business-domain.example"
$env:DATABASE_PATH = "D:\app-data\nova.db"
$env:SERVICE_UPLOAD_FOLDER = "D:\app-data\service_uploads"
$env:COOKIE_SECURE = "1"
waitress-serve --listen=127.0.0.1:8000 app:app
```

Configure the reverse proxy to provide HTTPS and forward requests to `127.0.0.1:8000`. TMCorp's published listings are quote-led; all imported products are configured as request-quote items, so the website does not imply online purchasing is enabled. Configure a product for direct purchase only after the business confirms the terms. Razorpay checkout additionally requires verified pricing, both Razorpay credentials, and `STORE_LIVE=1`. Configure the Razorpay webhook at `https://your-business-domain.example/payments/razorpay/webhook`. Keep all credentials in the deployment secret manager, not in source control.

## Included workflows

- Browse the SQLite-backed catalog with search, category/brand/availability/type/purchase-mode/price filters, sorting, grid/list views, and pagination.
- View dynamic product detail pages with image galleries, specifications, applications, accessories, documents, warranty information, FAQs, and related products.
- Add eligible direct-purchase products to the session cart or quick-cart drawer; update or remove cart items.
- Create customer accounts with hashed passwords; customer order history is scoped to the signed-in customer record, not email-only lookup.
- Complete address-validated checkout with server-calculated shipping, tax, and admin-managed coupons.
- Create Razorpay orders server-side and confirm payment only after signature verification plus a server-side gateway status/amount check. A signed `payment.captured` webhook can independently reconcile captured orders. Card details are never handled or stored by the application.
- Create product-specific, general, or multi-product quote enquiries using the quote list; enquiries receive a unique reference, capture customer/contact and product details, and are stored in SQLite.
- Manage quote enquiries at `/admin/quotes`: search/filter, update status, add private notes, review history, and export filtered results to CSV.
- Browse six service workflows at `/services`: installation, maintenance, equipment repair, technical support, training, and warranty support. Each submission is validated, stored in SQLite with a unique `NST-...` ticket reference, and recorded in ticket history.
- Use `/contact` to route product and quotation enquiries, technical support, or service requests to the corresponding working workflow. A direct email link is only shown when a verified business email is configured.
- Equipment repair requests may include one optional JPEG, PNG, WebP, or PDF attachment up to 8 MB. Attachments are stored outside the static web root and can only be downloaded by an authenticated administrator.
- Manage service tickets at `/admin/service-tickets`: search/filter requests, update workflow status, add private internal notes, review ticket history, and download repair attachments. Supported statuses are `New`, `Assigned`, `In Progress`, `Waiting for Customer`, `Resolved`, and `Closed`.
- Sign in to `/admin` using `ADMIN_PASSWORD` to view submissions, review order/customer/item/address/payment details at `/admin/orders/<id>`, update fulfilment status, manage product metadata, publication, availability, pricing, and purchase mode at `/admin/products`, and configure coupon codes at `/admin/coupons`.
- Use the dedicated admin workspace navigation for overview, quotes, service tickets, orders, products, and coupons; private management pages omit the public storefront footer and announcement bar.

The source listings in `data/tmcorp_catalog.json` are imported once per catalogue version. On an existing installation, known NOVA demo products are unpublished without deleting historical records. Product edits made in the admin area remain in SQLite; increment `TM_CORP_CATALOG_VERSION` in `app.py` only when intentionally applying a later source-data import. Source-listed prices are retained as catalogue information and should not be treated as a current quotation.

## Backend and database

The application keeps its established Flask and SQLite stack. `init_db()` creates the relational schema and applies additive migrations before serving requests; existing customer, quote, order, and service-ticket records are retained. The database includes users and admin users, customer profiles, categories and brands, products and their specifications/media, persistent carts, quotes and their line items/history/notes, orders and their line items, payment records, service tickets and private attachments/history/notes, website content, testimonials, and public site settings. Foreign keys are enabled for each database connection.

Customer credentials are stored as password hashes in `users`; `customers` is the linked commerce profile. Product, cart, quote, order, payment, and service records are persisted in SQLite rather than relying on browser storage. Payment confirmation remains server-verified through Razorpay; card details are never stored. Repair attachments are private files outside the static directory and are only downloadable through an authenticated admin workflow.

## JSON API

The same-origin versioned API is under `/api/v1`. It uses the Flask session cookie for authentication and returns JSON errors in the shape `{"error":"Bad Request","message":"..."}`.

- Public reads: `GET /csrf-token`, `/categories`, `/brands`, `/products`, `/products/<slug>`, `/settings`, and `/content?type=faq`.
- Customer session: `POST /auth/register`, `/auth/login`, `/auth/logout`; `GET /me` and `/orders`.
- Quotes and cart: `POST /quotes`; `GET /cart`; `POST /cart/items`; `PUT` or `DELETE /cart/items/<slug>`; `DELETE /cart`.
- Admin authentication: `POST /auth/admin/login`. Admin CRUD is available for products, categories, brands, website content, testimonials, site settings, customer users, and administrator users. Admin workflows also expose quote and service-ticket list/update endpoints plus order and payment lists.

All `POST`, `PUT`, `PATCH`, and `DELETE` API requests require the session-bound CSRF token. Fetch `GET /api/v1/csrf-token`, then send its `csrf_token` value in the `X-CSRF-Token` request header along with the session cookie. This applies to login and logout as well. Never place credentials or service secrets in JSON sent to a browser. Public settings only return rows explicitly marked public; the settings write API accepts a limited non-secret allowlist.

Example same-origin request:

```javascript
const tokenResponse = await fetch("/api/v1/csrf-token", { credentials: "same-origin" });
const { csrf_token } = await tokenResponse.json();
const response = await fetch("/api/v1/quotes", {
  method: "POST",
  credentials: "same-origin",
  headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf_token },
  body: JSON.stringify({
    customer: {
      name: "Asha Rao",
      email: "asha@example.com",
      phone: "+91 99999 99999",
      preferred_contact: "Email"
    },
    items: [{ product_slug: "cvein-vein-viewer", quantity: 1 }],
    message: "Please share current pricing and availability."
  })
});
```

Admin bootstrap uses `ADMIN_USERNAME` (default `admin`) and `ADMIN_PASSWORD` (at least 12 characters). The password is hashed into `admin_users` once; changing the environment variable later does not silently replace an existing account. Create or manage additional administrators through the authenticated admin-user API. Set `FLASK_SECRET_KEY` to a stable, secret value in deployments so sessions remain valid across restarts, and use `COOKIE_SECURE=1` behind HTTPS. `LOG_LEVEL` controls application logging and defaults to `INFO`.

## SEO, accessibility, and performance

Public product and category pages use distinct titles and descriptions, clean product/category URLs, canonical links, breadcrumbs, and product structured data. Product offers are only emitted when live purchasing is enabled. `/sitemap.xml` is generated from published products, categories, company pages, and public service pages; legacy TMCorp `.html` paths redirect to the redesigned routes. `/robots.txt` points crawlers to the sitemap and excludes the JSON API. Account, cart, checkout, admin, and confirmation pages emit `noindex` metadata. Set `SITE_URL` to the canonical production origin (for example `https://www.example.com`) so canonical links, structured data, `robots.txt`, and the sitemap use the deployment domain rather than the incoming request host.

The shared layout includes a skip link, semantic landmarks, visible keyboard focus, labelled controls, and responsive navigation. Reduced-motion preferences disable reveal and transition effects. The site uses deferred vanilla JavaScript rather than a frontend framework; static CSS/JS URLs receive a content fingerprint for cache invalidation. Below-the-fold imagery is lazy-loaded and asynchronously decoded; the homepage hero uses responsive image sources and high fetch priority.

## Checkout and payment configuration

Checkout is fail-closed by default. It remains disabled until both Razorpay credentials are set **and** `STORE_LIVE=1` is explicitly enabled. Confirm product purchase mode, current prices, availability, legal policies, contact information, and shipping/tax rules before enabling live checkout. Imported TMCorp products currently use quote-only purchase mode.

```powershell
$env:RAZORPAY_KEY_ID = "your_razorpay_key_id"
$env:RAZORPAY_KEY_SECRET = "your_razorpay_key_secret"
$env:STORE_LIVE = "1"
$env:SHIPPING_FLAT_RATE = "0"       # Whole INR; default 0
$env:FREE_SHIPPING_THRESHOLD = "50000" # Optional whole INR threshold; omit to disable
$env:TAX_RATE_PERCENT = "0"          # Percentage; default 0
$env:RAZORPAY_WEBHOOK_SECRET = "your_webhook_secret"
```

The Razorpay webhook endpoint is `/payments/razorpay/webhook`; configure it for the `payment.captured` event and keep its secret private. Gateway amounts are converted from whole INR catalog prices to paise. Test gateway credentials may be used for a controlled test; the app never fabricates a successful payment. Coupons are created, limited, and disabled in the admin workspace. Shipping is a configurable flat rate with an optional free-shipping threshold; the tax percentage is configurable at deployment.

Customer checkout requires a customer account. Passwords are stored as password hashes, and order history is restricted by the authenticated customer ID. Use HTTPS, a stable `FLASK_SECRET_KEY`, `COOKIE_SECURE=1`, a strong `ADMIN_PASSWORD`, and an appropriate production WSGI server; protect operational credentials with the deployment platform’s secret manager.

Service ticket attachments default to `instance/service_uploads`, which must be writable by the application and must not be exposed as a static or public directory. Set `SERVICE_UPLOAD_FOLDER` to a private persistent location when deploying. Requests may include clinic and equipment details, but customers are instructed not to submit patient or other protected health information.

Quote confirmation and admin notification emails are sent when all of these environment variables are configured: `SMTP_HOST`, `SMTP_FROM`, and `ADMIN_NOTIFICATION_EMAIL`. Optional SMTP settings are `SMTP_PORT` (default `587`), `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_USE_TLS` (default `1`). Do not commit credentials. Quote statuses are `New`, `Contacted`, `Quotation Sent`, `Converted`, and `Closed`.

Run the integration tests with `python -m unittest discover -s tests -v`.

Configure a stable, secret `FLASK_SECRET_KEY` and a strong `ADMIN_PASSWORD` for deployment. Set `FLASK_DEBUG=0`; use a production WSGI server and HTTPS.

## Netlify and Render deployment

The application stays on its existing Flask/SQLite stack. Netlify serves as the Git-connected public entry point and proxies all requests to the persistent Python service on Render. The database and private repair uploads are mounted on Render's persistent disk; do not remove that disk or switch this service to an ephemeral/free instance.

The included `render.yaml` defines a Singapore web service with a 1 GB persistent disk. Its current minimum compute and disk pricing is approximately **US$7.25/month** (US$7/month compute plus US$0.25/GB/month disk); provider prices and usage charges can change. The Netlify plan and any usage charges are separate.

1. Push this repository to `aadeshbhamare/Nisargdada` on GitHub.
2. In Render, create a Blueprint from that GitHub repository and review the service and disk costs before confirming. Enter a unique `ADMIN_PASSWORD` of at least 12 characters when prompted. Keep the generated `FLASK_SECRET_KEY` private.
3. In Netlify, import the same GitHub repository as a new site and use the site name `technomax-nisargdada`, which matches `SITE_URL` in `render.yaml`. The `netlify.toml` rewrite proxies every page and form/API request to `https://technomax-nisargdada-api.onrender.com`; deploy the Render service before publishing the Netlify site.
4. Confirm Render's assigned service URL matches the proxy destination in `netlify.toml`. If either Netlify or Render assigns a different subdomain, update the corresponding `SITE_URL` or proxy URL and redeploy.
5. Verify `/`, `/products`, `/services`, `/api/v1/csrf-token`, and `/admin` through the Netlify URL. Configure a custom domain and update Render's `SITE_URL` only after DNS and HTTPS are active.

The Render Blueprint does not configure SMTP or Razorpay. Quotes and service requests persist without email; order checkout remains disabled unless the Razorpay credentials and `STORE_LIVE=1` are deliberately configured. Never commit production credentials, a live database, or uploaded customer files.