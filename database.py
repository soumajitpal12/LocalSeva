import sqlite3
import os
from werkzeug.security import generate_password_hash

DB_PATH = os.path.join(os.path.dirname(__file__), "localseva.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added on top of the original vendors table.
# Stored as (column_name, column_ddl) so migrate_vendors_table() can add
# any that are missing on an existing database without touching old data.
NEW_VENDOR_COLUMNS = [
    ("business_name",     "TEXT"),
    ("whatsapp_number",   "TEXT"),
    ("working_hours",     "TEXT"),
    ("available_days",    "TEXT"),
    ("languages_known",   "TEXT"),
    ("emergency_service", "INTEGER DEFAULT 0"),
    ("home_service",      "INTEGER DEFAULT 0"),
    ("document_file",     "TEXT"),
    # Subscription plan the vendor is on ('free' / 'pro' / 'premium').
    # Drives listing order across search, emergency mode, and admin views.
    ("subscription_plan",   "TEXT DEFAULT 'free'"),
    # Optional expiry date (YYYY-MM-DD) for paid plans; NULL = no expiry set.
    ("subscription_expiry", "TEXT"),
]

# Valid subscription plans, in priority order (index 0 = shown first).
SUBSCRIPTION_PLANS = ["premium", "pro", "free"]


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS vendors (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT NOT NULL,
            phone         TEXT NOT NULL,
            service       TEXT NOT NULL,
            city          TEXT NOT NULL,
            locality      TEXT NOT NULL,
            experience    TEXT,
            price         TEXT,
            about         TEXT,
            photo         TEXT,
            username      TEXT UNIQUE,
            password_hash TEXT,
            approved      INTEGER DEFAULT 0,
            verified      INTEGER DEFAULT 0,
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Vendor work-gallery photos (electrician wiring shots, salon styling
    # shots, etc). Each vendor can have up to 5 — enforced in app.py.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS vendor_gallery (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            vendor_id   INTEGER NOT NULL,
            image_path  TEXT NOT NULL,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (vendor_id) REFERENCES vendors (id) ON DELETE CASCADE
        )
    """)

    # Create default admin if none exists. Username/password can be set via
    # the ADMIN_USERNAME / ADMIN_PASSWORD environment variables (recommended
    # for any real deployment) — falls back to admin/admin123 for local dev.
    existing = conn.execute("SELECT id FROM admins LIMIT 1").fetchone()
    if not existing:
        default_username = os.environ.get("ADMIN_USERNAME", "admin")
        default_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        conn.execute(
            "INSERT INTO admins (username, password_hash) VALUES (?,?)",
            (default_username, generate_password_hash(default_password))
        )
        print(f"Default admin created: username={default_username}, password={'*' * len(default_password)}")
        if default_password == "admin123":
            print("[WARNING] Using the default admin password. Set ADMIN_PASSWORD before deploying publicly.")

    conn.commit()
    conn.close()

    # Bring older databases (created before this upgrade) up to date
    # without touching any existing rows.
    migrate_vendors_table()


def migrate_vendors_table():
    """Adds any new vendor columns that don't exist yet. Safe to run
    every time the app starts — already-present columns are skipped."""
    conn = get_db()
    existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(vendors)").fetchall()}

    for col_name, col_ddl in NEW_VENDOR_COLUMNS:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE vendors ADD COLUMN {col_name} {col_ddl}")
            print(f"[migration] vendors: added column '{col_name}'")

    conn.commit()
    conn.close()


# ── Manual migration reference ───────────────────────────────────
# If you ever need to run these by hand (e.g. via `sqlite3 localseva.db`),
# here are the equivalent raw SQL migration commands:
#
#   ALTER TABLE vendors ADD COLUMN business_name TEXT;
#   ALTER TABLE vendors ADD COLUMN whatsapp_number TEXT;
#   ALTER TABLE vendors ADD COLUMN working_hours TEXT;
#   ALTER TABLE vendors ADD COLUMN available_days TEXT;
#   ALTER TABLE vendors ADD COLUMN languages_known TEXT;
#   ALTER TABLE vendors ADD COLUMN emergency_service INTEGER DEFAULT 0;
#   ALTER TABLE vendors ADD COLUMN home_service INTEGER DEFAULT 0;
#   ALTER TABLE vendors ADD COLUMN document_file TEXT;
#   ALTER TABLE vendors ADD COLUMN subscription_plan TEXT DEFAULT 'free';
#   ALTER TABLE vendors ADD COLUMN subscription_expiry TEXT;
#
#   CREATE TABLE IF NOT EXISTS vendor_gallery (
#       id INTEGER PRIMARY KEY AUTOINCREMENT,
#       vendor_id INTEGER NOT NULL,
#       image_path TEXT NOT NULL,
#       created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
#       FOREIGN KEY (vendor_id) REFERENCES vendors (id) ON DELETE CASCADE
#   );
