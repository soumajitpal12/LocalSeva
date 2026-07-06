# LocalSeva — Local Services Marketplace

A Flask web app connecting customers with local service vendors (electricians, plumbers, doctors, tutors, etc.) in Tier 2/3 Indian cities. Customers search and call vendors directly — no booking fees, no middleman.

## Features

- **Customer side**: search vendors by city/service/keyword, view a rich vendor profile (hero, quick-info cards, work gallery, verification badges), call or WhatsApp directly, emergency mode driven by each vendor's own "Emergency Service" flag.
- **Vendor side**: advanced self-registration (business details, working hours/days, languages, emergency/home-service flags, conditional supporting document, up to 5 work-gallery photos) with a username/password, vendor login, dashboard, and a dedicated edit page for updating profile + photo + gallery.
- **Admin side**: secure admin login, dashboard with stats, gallery previews, supporting-document view/download, approve / reject / delete vendor applications, and per-vendor **subscription plan management**. Only **approved** vendors are visible in customer search results.
- **Subscription-based visibility**: vendors on a Premium or Pro plan are ranked above Free vendors everywhere customers browse (search, emergency mode) and in the admin panel — highest tier first, newest first within each tier.
- **Pagination everywhere vendor lists can grow**: `/search`, `/emergency`, and each of the three tabs (Pending / Approved / Rejected) on the admin panel are paged instead of dumping every vendor on one screen.
- Minimal, eye-soothing UI built with Tailwind CSS (indigo/gray palette, soft cards, rounded corners, hover animations) with a shared fullscreen image lightbox for profile photos & galleries.
- SQLite database (file-based, zero setup) with safe, additive migrations — your existing data is preserved when upgrading.

## What's New in This Upgrade

- **Subscription plans** (`Free` / `Pro` / `Premium`): a new `subscription_plan` column (plus optional `subscription_expiry`) on each vendor. Admins change a vendor's plan from a dropdown right in the Approved table on `/admin` — it saves instantly, no page reload needed. Vendors see their current plan (and an "Upgrade Plan" link to `/pricing`) on their dashboard. Search results, emergency mode, and the admin panel all sort Premium → Pro → Free (newest first within each group), and Premium/Pro vendors get a badge on their card and profile.
  - There's no payment gateway wired in yet (that needs real Razorpay/Stripe-style API keys, which only you can provide) — plans are activated by the admin after the vendor pays offline/contacts support. The pricing page explains this. See "Adding real payments" below if you want to wire one up later.
- **Pagination**: `/search` and `/emergency` take a `?page=` query param and show up to 12 vendors per page with Prev/Next + numbered controls that preserve your filters. The admin panel paginates Pending, Approved, and Rejected independently (`?pending_page=`, `?approved_page=`, `?rejected_page=`), 8 vendors per tab per page, so a busy platform with hundreds of vendors stays fast and readable instead of listing everyone on one long page.
- **Production-ready configuration**: `SECRET_KEY`, admin credentials, host/port, and environment (`development`/`production`) are now all read from environment variables (via `python-dotenv` + a `.env` file locally) instead of being hardcoded. The app refuses to start in `production` mode with the default secret key. See "Deploying to a live server" below.
- **WSGI + Procfile**: added `wsgi.py` and a `Procfile` so the app can be run under a real production server (`gunicorn`) instead of Flask's development server, on any standard Python host (Render, Railway, PythonAnywhere, a VPS, etc.).
- **Custom error pages**: friendly branded 404 and 500 pages instead of Flask's default traceback/error screens.
- **Cleaned repository**: removed the committed virtual environment, `__pycache__`, and the SQLite database file from the zip (all recreated automatically). Sample/test uploaded photos and documents from development were removed too — `static/uploads/`, `static/uploads/gallery/`, and `uploads/documents/` now ship empty (with `.gitkeep` placeholders) and are populated fresh from real vendor registrations.

## Tech Stack

- Backend: Flask (Python)
- Frontend: HTML + Tailwind CSS (via CDN) + vanilla JavaScript
- Database: SQLite (`localseva.db`, created automatically on first run)
- Auth: Flask sessions + Werkzeug password hashing (passwords are never stored in plain text)
- Production server: Gunicorn (via `wsgi.py` / `Procfile`)

## Setup (local development)

1. **Install Python 3.9+** if you don't already have it.

2. **Create a virtual environment (recommended)**
   ```bash
   python3 -m venv venv
   source venv/bin/activate      # Windows: venv\Scripts\activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up your environment file**
   ```bash
   cp .env.example .env
   ```
   Open `.env` and set a real `SECRET_KEY` (a random string — see the comment inside the file for a one-liner that generates one). For local development you can leave `FLASK_ENV` unset or set it to `development`; leave `ADMIN_USERNAME`/`ADMIN_PASSWORD` as-is if you just want the default `admin` / `admin123` login while testing.

5. **Run the app**
   ```bash
   python3 app.py
   ```
   The database (`localseva.db`) and a default admin account are created automatically the first time you run the app.

6. Open your browser at **http://127.0.0.1:5000**

## Default Admin Login

A default admin account is auto-created on first run, using `ADMIN_USERNAME` / `ADMIN_PASSWORD` from your environment (falls back to `admin` / `admin123` if unset):

| Field    | Value                                           |
|----------|--------------------------------------------------|
| Username | value of `ADMIN_USERNAME` (default `admin`)      |
| Password | value of `ADMIN_PASSWORD` (default `admin123`)   |

Login at: `http://127.0.0.1:5000/admin/login`

**⚠️ Set `ADMIN_USERNAME` and a strong `ADMIN_PASSWORD` in your `.env` (or real environment variables) before deploying anywhere public.** This only takes effect the very first time the app creates the `admins` table — if you already have a database with an admin account, change the password from inside the app instead (or delete the row and restart).

## How the approval flow works

1. A vendor fills the **Register** form (`/register`) — service details **plus** a username & password.
2. The new vendor is saved to SQLite with `approved = 0` (pending). The password is hashed before storage. Their `subscription_plan` defaults to `free`.
3. The vendor can log in any time at `/vendor/login` to check their status on `/vendor/dashboard`, but their profile is **not** visible to customers yet.
4. The admin logs in at `/admin/login` and sees the vendor under **Pending Approval** on `/admin` (paginated, 8 per page).
5. Admin clicks **Approve** → `approved` becomes `1` and `verified` becomes `1`. The vendor now appears in customer search results (`/search`) and emergency mode (`/emergency`), ranked by their subscription plan.
6. Admin can also **Reject** (hides it, keeps record), **Delete** (removes permanently), or change the vendor's **Subscription** plan (Free / Pro / Premium) at any time from the panel.

## How the subscription system works

- Every vendor has a `subscription_plan` (`free`, `pro`, or `premium`) and an optional `subscription_expiry` date, stored on the `vendors` table.
- **Where it matters**: `/search`, `/emergency`, and the Approved tab of `/admin` all order vendors Premium first, then Pro, then Free — newest registration first within each tier. Premium and Pro vendors get a small badge (⭐ Premium / ◆ Pro) on their search-result card, their public profile, and in the admin table.
- **Changing a plan**: on `/admin`, each row in the Approved table has a plan dropdown — selecting a new value saves immediately (`POST /admin/subscription/<vendor_id>`). There's no self-serve checkout yet; the `/pricing` page tells vendors to contact support, and the admin updates the plan once payment is confirmed offline.
- **Adding real payments later**: if you want vendors to pay online and get upgraded automatically, you'd integrate a gateway like Razorpay or Stripe — that requires you to create an account with the provider and get API keys, which isn't something that can be pre-configured here. The natural integration point is the `/pricing` page buttons (currently linking to `/register` or `/vendor/login`) and a new webhook route that calls the same update logic as `update_subscription()` in `app.py` once a payment succeeds.

## Pagination

- **Public pages** (`/search`, `/emergency`): 12 vendors per page, controlled by `PUBLIC_PAGE_SIZE` in `app.py`. Pass `?page=2` (etc.) — existing filters (city/service/search term) are preserved when you click a page number.
- **Admin panel** (`/admin`): 8 vendors per page, per tab, controlled by `ADMIN_PAGE_SIZE` in `app.py`. Each tab has its own query param (`pending_page`, `approved_page`, `rejected_page`) so paging through one tab doesn't reset the others.
- Both page sizes are simple constants near the top of `app.py` — change them if you want more/fewer vendors per page.

## Project Structure

```
localseva/
├── app.py                  # Flask routes & application logic
├── wsgi.py                 # Production entrypoint (gunicorn wsgi:app)
├── Procfile                # Process definition for Render/Railway/Heroku-style hosts
├── database.py              # SQLite connection + schema + migrations + default admin seeding
├── requirements.txt         # Python dependencies
├── .env.example              # Template for required environment variables (copy to .env)
├── .gitignore
├── localseva.db              # SQLite database (auto-created on first run, not shipped in the zip)
├── templates/
│   ├── base.html              # Shared layout, navbar, footer, image lightbox
│   ├── index.html             # Home page
│   ├── search.html            # Search results (paginated, subscription-ranked)
│   ├── vendor_detail.html     # Single vendor profile (customer view) — hero/info/gallery/verification/contact
│   ├── register.html          # Advanced vendor registration form (conditional document, gallery, validation)
│   ├── vendor_login.html      # Vendor login
│   ├── vendor_dashboard.html  # Vendor's own profile/status/subscription page + gallery preview
│   ├── edit_vendor.html       # Vendor profile + photo + gallery management
│   ├── admin_login.html       # Admin login
│   ├── admin.html             # Admin dashboard (approve/reject/delete, subscription management, pagination)
│   ├── emergency.html         # Emergency mode listing (paginated, subscription-ranked)
│   ├── pricing.html           # Vendor pricing plans
│   ├── _pagination.html       # Shared pagination control, included by search/emergency/admin
│   ├── 404.html                # Custom "not found" page
│   └── 500.html                # Custom server-error page
├── static/
│   ├── uploads/                # Profile photos (public, empty until vendors register)
│   │   └── gallery/              # Vendor work-gallery photos (public)
│   ├── css/
│   └── js/
└── uploads/
    └── documents/               # Supporting documents (NOT public — served only via /admin/document/<id>)
```

## Deploying to a live server

This app is a standard Flask app, so it runs on any host that can run Python (a VPS, Render, Railway, PythonAnywhere, etc.). Steps:

1. **Set environment variables** on your host (not a `.env` file in production — use your platform's secrets/environment settings):
   - `SECRET_KEY` — a long random string (required; the app refuses to boot with the placeholder in `FLASK_ENV=production`)
   - `FLASK_ENV=production`
   - `ADMIN_USERNAME`, `ADMIN_PASSWORD` — your real admin login (only used the very first time the database is created)
   - `PORT` — usually set automatically by the hosting platform

2. **Install dependencies**: `pip install -r requirements.txt`

3. **Run with a real WSGI server** instead of `python app.py` (which uses Flask's development server — fine for local testing, not for production traffic):
   ```bash
   gunicorn -w 4 -b 0.0.0.0:$PORT wsgi:app
   ```
   Platforms that read a `Procfile` (Render, Railway, classic Heroku) will pick this up automatically from the included `Procfile`.

4. **Persistent storage**: SQLite (`localseva.db`) and the `static/uploads/`, `uploads/documents/` folders all live on disk. Most container-based hosts (Render, Railway, Heroku) use an **ephemeral filesystem** — anything written after deploy can be wiped on restart/redeploy. For a real production deployment you have two options:
   - Use a host with a **persistent disk/volume** (e.g. Render's paid disks, a VPS, PythonAnywhere) and point it at this app's working directory, or
   - Migrate to a managed database (Postgres) and object storage (S3-compatible) — a bigger change than this upgrade covers, but the natural next step if you outgrow SQLite + local file uploads.

5. **HTTPS**: put the app behind a reverse proxy (nginx) or use your platform's built-in HTTPS/TLS termination — never expose the Flask app directly over plain HTTP on the public internet.

6. **Backups**: since everything (vendor data, photos, documents) lives in `localseva.db` and the `static/uploads/` / `uploads/documents/` folders, back up all three regularly if you're on a VPS.

## Security notes

- Passwords (vendor & admin) are hashed with Werkzeug's `generate_password_hash` — never stored as plain text.
- File uploads are validated by extension whitelist and size limit, saved under randomised filenames (no path traversal / overwrite risk), with a 20MB total-request cap.
- Supporting documents are stored outside `static/` and are only ever served through the authenticated `/admin/document/<id>` route.
- `SECRET_KEY` must be a real secret in production — Flask uses it to sign session cookies; anyone who has it can forge admin/vendor sessions.
- This project does not currently implement CSRF tokens on forms or rate-limiting on login endpoints. For a public production deployment beyond a college project, consider adding `flask-wtf`'s CSRF protection and a rate-limiter (e.g. `flask-limiter`) on `/login`, `/admin/login`, and `/vendor/login`.

## Notes

- Tailwind CSS is loaded via CDN, so no build step is required.
- The database file is created fresh the first time you run `app.py`; delete `localseva.db` any time to reset all data (you'll get a fresh default admin account too).
- Sample/test data and uploaded files from development are not included in this zip — `static/uploads/`, `static/uploads/gallery/`, and `uploads/documents/` ship empty with `.gitkeep` placeholders so the folder structure is preserved in git.
