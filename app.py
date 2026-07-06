from flask import (
    Flask, render_template, request, jsonify, redirect, url_for,
    session, flash, send_from_directory, abort
)
from database import get_db, init_db, SUBSCRIPTION_PLANS
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
import os, functools, uuid, math

# Load variables from a local .env file if present (development convenience).
# In production, set these as real environment variables instead of a file.
load_dotenv()

app = Flask(__name__)

# ── Environment-driven configuration ──────────────────────────────
# SECRET_KEY MUST be overridden via env var in any real deployment — the
# fallback below is only for quick local testing and prints a loud warning.
_default_dev_secret = "dev-only-insecure-secret-change-me"
app.secret_key = os.environ.get("SECRET_KEY", _default_dev_secret)
if app.secret_key == _default_dev_secret and os.environ.get("FLASK_ENV") == "production":
    raise RuntimeError(
        "Refusing to start: SECRET_KEY is not set. "
        "Set a strong random SECRET_KEY environment variable before running in production."
    )

FLASK_ENV = os.environ.get("FLASK_ENV", "development")
DEBUG = FLASK_ENV != "production"

# ── Upload configuration ─────────────────────────────────────────
UPLOAD_FOLDER   = "static/uploads"           # profile photos (public)
GALLERY_FOLDER  = os.path.join(UPLOAD_FOLDER, "gallery")   # work-gallery photos (public)
DOCS_FOLDER     = "uploads/documents"        # supporting documents (NOT public — served via admin route only)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB hard cap per request

ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
ALLOWED_DOCUMENT_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024     # 5MB per image
MAX_DOCUMENT_SIZE = 8 * 1024 * 1024  # 8MB per document
GALLERY_MAX_IMAGES = 5

# Services that must supply a supporting document at registration.
DOCUMENT_REQUIRED_SERVICES = {"Doctor", "Driver", "Yoga Trainer", "Home Tutor"}

SERVICE_TYPES = [
    "Electrician", "Plumber", "Doctor", "Home Tutor", "Carpenter", "Maid",
    "Mechanic", "Cook", "Driver", "Salon", "Yoga Trainer", "Other",
]

CITIES = [
    "Kharagpur", "Asansol", "Durgapur", "Siliguri", "Bardhaman", "Haldia",
    "Berhampore", "Malda", "Purulia", "Bankura", "Krishnanagar", "Midnapore",
]

DAYS_OF_WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# ── Subscription plans ───────────────────────────────────────────
# Higher-tier vendors are shown first across search, emergency mode, and
# the admin panel. SUBSCRIPTION_PLANS (from database.py) is ordered
# highest-priority-first: ["premium", "pro", "free"].
PLAN_LABELS = {"premium": "Premium", "pro": "Pro", "free": "Free"}
PLAN_RANK = {plan: rank for rank, plan in enumerate(SUBSCRIPTION_PLANS)}

# ── Pagination ────────────────────────────────────────────────────
PUBLIC_PAGE_SIZE = 6   # vendors per page on /search and /emergency
ADMIN_PAGE_SIZE = 8     # vendors per page, per status tab, in /admin

app.jinja_env.globals["PLAN_LABELS"] = PLAN_LABELS
app.jinja_env.globals["SUBSCRIPTION_PLANS"] = SUBSCRIPTION_PLANS

for folder in (UPLOAD_FOLDER, GALLERY_FOLDER, DOCS_FOLDER):
    os.makedirs(folder, exist_ok=True)


def paginate_page_param(name="page"):
    """Reads a 1-indexed page number from the query string, defaulting to 1
    and guarding against 0/negative/non-numeric values."""
    try:
        page = int(request.args.get(name, 1))
    except (TypeError, ValueError):
        page = 1
    return max(page, 1)


def slice_page(rows, page, per_page):
    """Slices an already-fetched, already-sorted list of rows for the given
    page. Returns (page_rows, total_pages). Used for the admin panel, where
    each of the three status tabs needs independent pagination over lists
    that are cheap to fetch in full (vendor counts are small for a college
    project deployment; swap for SQL LIMIT/OFFSET if this ever needs to
    scale to thousands of vendors per status)."""
    total = len(rows)
    total_pages = max(1, math.ceil(total / per_page))
    page = min(page, total_pages)
    start = (page - 1) * per_page
    return rows[start:start + per_page], total_pages, page


# ── Template filters / globals ───────────────────────────────────
@app.template_filter("wa_link")
def wa_link(number):
    """Builds a click-to-chat WhatsApp link from a stored phone number."""
    digits = "".join(ch for ch in (number or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}"


@app.template_filter("split_list")
def split_list(value):
    """Turns a comma-separated DB string into a clean list for templates."""
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]


app.jinja_env.globals["DOCUMENT_REQUIRED_SERVICES"] = DOCUMENT_REQUIRED_SERVICES


# ── Auth helpers ────────────────────────────────────────────────
def login_required(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def vendor_required(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "vendor":
            return redirect(url_for("vendor_login"))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


# ── File upload helpers ───────────────────────────────────────────
def _allowed_ext(filename, allowed_exts):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_exts


def save_upload(file_storage, folder, allowed_exts, max_bytes):
    """Validates and saves an uploaded file with a randomised filename.

    Returns (filename, error). If no file was supplied, returns (None, None)
    so callers can treat that as "nothing to do" rather than a failure.
    """
    if not file_storage or not file_storage.filename:
        return None, None

    if not _allowed_ext(file_storage.filename, allowed_exts):
        allowed = ", ".join(sorted(allowed_exts))
        return None, f"'{file_storage.filename}' must be one of: {allowed}."

    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size > max_bytes:
        return None, f"'{file_storage.filename}' is too large (max {max_bytes // (1024 * 1024)}MB)."
    if size == 0:
        return None, None

    os.makedirs(folder, exist_ok=True)
    ext = file_storage.filename.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(os.path.join(folder, unique_name))
    return unique_name, None


def remove_file_quietly(folder, filename):
    if not filename:
        return
    try:
        os.remove(os.path.join(folder, filename))
    except OSError:
        pass


# ── DB helpers ──────────────────────────────────────────────────
def get_approved_vendors(city=None, service=None, query=None, page=1, per_page=None):
    """Returns approved vendors matching the given filters, ordered so that
    Premium vendors show first, then Pro, then Free (each group newest-first).

    If per_page is given, the query is paginated at the SQL level and this
    returns (rows, total_count, total_pages). Otherwise it returns the full
    result set (used by /emergency and any internal caller that wants
    everything, e.g. building the city/service filter dropdowns)."""
    conn = get_db()
    sql = "SELECT * FROM vendors WHERE approved = 1"
    params = []
    if city:
        sql += " AND LOWER(city) = LOWER(?)"
        params.append(city)
    if service:
        sql += " AND LOWER(service) = LOWER(?)"
        params.append(service)
    if query:
        sql += " AND (LOWER(name) LIKE ? OR LOWER(business_name) LIKE ? OR LOWER(locality) LIKE ?)"
        params += [f"%{query}%", f"%{query}%", f"%{query}%"]

    order_by = """
        ORDER BY
            CASE COALESCE(subscription_plan, 'free')
                WHEN 'premium' THEN 0
                WHEN 'pro' THEN 1
                ELSE 2
            END,
            id DESC
    """

    if per_page is None:
        results = conn.execute(sql + order_by, params).fetchall()
        conn.close()
        return results

    total = conn.execute(
        sql.replace("SELECT *", "SELECT COUNT(*)"), params
    ).fetchone()[0]
    total_pages = max(1, math.ceil(total / per_page))
    page = min(max(page, 1), total_pages)
    offset = (page - 1) * per_page

    results = conn.execute(
        sql + order_by + " LIMIT ? OFFSET ?", params + [per_page, offset]
    ).fetchall()
    conn.close()
    return results, total, total_pages


def get_distinct_values():
    conn = get_db()
    cities = [r[0] for r in conn.execute("SELECT DISTINCT city FROM vendors WHERE approved=1 ORDER BY city").fetchall()]
    services = [r[0] for r in conn.execute("SELECT DISTINCT service FROM vendors WHERE approved=1 ORDER BY service").fetchall()]
    conn.close()
    return cities, services


def attach_vendor_extras(rows, conn):
    """Expands plain vendor rows into dicts with gallery + doc-required info,
    used anywhere a template needs more than the bare columns."""
    out = []
    for r in rows:
        d = dict(r)
        d["gallery"] = [dict(g) for g in conn.execute(
            "SELECT * FROM vendor_gallery WHERE vendor_id=? ORDER BY id", (d["id"],)
        ).fetchall()]
        d["doc_required"] = d["service"] in DOCUMENT_REQUIRED_SERVICES
        out.append(d)
    return out


# ── Public routes ───────────────────────────────────────────────
@app.route("/")
def index():
    cities, services = get_distinct_values()
    return render_template("index.html", cities=cities, services=services)


@app.route("/search")
def search():
    city = request.args.get("city", "").strip()
    service = request.args.get("service", "").strip()
    query = request.args.get("q", "").strip().lower()
    page = paginate_page_param()
    results, total, total_pages = get_approved_vendors(
        city, service, query, page=page, per_page=PUBLIC_PAGE_SIZE
    )
    cities, services = get_distinct_values()
    return render_template("search.html", vendors=results, city=city,
                           service=service, cities=cities, services=services, query=query,
                           page=page, total_pages=total_pages, total=total)


@app.route("/vendor/<int:vid>")
def vendor_detail(vid):
    conn = get_db()
    v = conn.execute("SELECT * FROM vendors WHERE id=? AND approved=1", (vid,)).fetchone()
    if not v:
        conn.close()
        return redirect(url_for("index"))
    gallery = conn.execute("SELECT * FROM vendor_gallery WHERE vendor_id=? ORDER BY id", (vid,)).fetchall()
    conn.close()
    doc_required = v["service"] in DOCUMENT_REQUIRED_SERVICES
    document_verified = bool(doc_required and v["document_file"] and v["verified"])
    return render_template("vendor_detail.html", vendor=v, gallery=gallery,
                           doc_required=doc_required, document_verified=document_verified)


# ── Vendor Registration ─────────────────────────────────────────
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name             = request.form.get("name", "").strip()
        phone            = request.form.get("phone", "").strip()
        whatsapp_number  = request.form.get("whatsapp_number", "").strip()
        service          = request.form.get("service", "").strip()
        business_name    = request.form.get("business_name", "").strip()
        city             = request.form.get("city", "").strip().title()
        locality         = request.form.get("locality", "").strip()
        experience       = request.form.get("experience", "").strip()
        price            = request.form.get("price", "").strip()
        working_hours    = request.form.get("working_hours", "").strip()
        available_days   = request.form.getlist("available_days")
        languages_known  = request.form.get("languages_known", "").strip()
        emergency_service = 1 if request.form.get("emergency_service") == "yes" else 0
        home_service       = 1 if request.form.get("home_service") == "yes" else 0
        about            = request.form.get("about", "").strip()
        username         = request.form.get("username", "").strip()
        password         = request.form.get("password", "").strip()

        photo = request.files.get("photo")
        document = request.files.get("document")
        gallery_files = [f for f in request.files.getlist("gallery_images") if f and f.filename]

        # ── Backend validation (mirrors the frontend JS) ──────────
        required_ok = all([
            name, phone, whatsapp_number, service, business_name, city, locality,
            experience, price, working_hours, languages_known, about, username, password,
        ]) and len(available_days) > 0

        if not required_ok:
            flash("Please fill in all required fields, including working days and languages known.", "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        if service in DOCUMENT_REQUIRED_SERVICES and (not document or not document.filename):
            flash(f"A supporting document is required for the '{service}' service.", "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        if len(gallery_files) > GALLERY_MAX_IMAGES:
            flash(f"You can upload a maximum of {GALLERY_MAX_IMAGES} gallery photos.", "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        conn = get_db()
        existing = conn.execute("SELECT id FROM vendors WHERE username=?", (username,)).fetchone()
        if existing:
            conn.close()
            flash("Username already taken. Please choose another.", "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        # ── File uploads ───────────────────────────────────────────
        photo_filename, err = save_upload(photo, UPLOAD_FOLDER, ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE)
        if err:
            conn.close()
            flash(err, "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        document_filename, err = save_upload(document, DOCS_FOLDER, ALLOWED_DOCUMENT_EXTENSIONS, MAX_DOCUMENT_SIZE)
        if err:
            remove_file_quietly(UPLOAD_FOLDER, photo_filename)
            conn.close()
            flash(err, "error")
            return render_template("register.html", success=False, cities=CITIES,
                                   services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                                   doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

        pw_hash = generate_password_hash(password)
        cur = conn.execute("""
            INSERT INTO vendors (
                name, phone, service, city, locality, experience, price, about,
                username, password_hash, photo, approved, verified,
                business_name, whatsapp_number, working_hours, available_days,
                languages_known, emergency_service, home_service, document_file
            )
            VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0,?,?,?,?,?,?,?,?)
        """, (
            name, phone, service, city, locality, experience, price, about,
            username, pw_hash, photo_filename,
            business_name, whatsapp_number, working_hours, ",".join(available_days),
            languages_known, emergency_service, home_service, document_filename,
        ))
        vendor_id = cur.lastrowid

        # ── Gallery uploads (optional, up to 5) ─────────────────────
        gallery_errors = []
        for gf in gallery_files:
            gname, gerr = save_upload(gf, GALLERY_FOLDER, ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE)
            if gerr:
                gallery_errors.append(gerr)
                continue
            if gname:
                conn.execute("INSERT INTO vendor_gallery (vendor_id, image_path) VALUES (?,?)", (vendor_id, gname))

        conn.commit()
        conn.close()

        if gallery_errors:
            flash("Profile submitted, but some gallery photos were skipped: " + " ".join(gallery_errors), "info")

        return render_template("register.html", success=True, cities=CITIES,
                               services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                               doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))

    return render_template("register.html", success=False, cities=CITIES,
                           services=SERVICE_TYPES, days=DAYS_OF_WEEK,
                           doc_required_services=sorted(DOCUMENT_REQUIRED_SERVICES))


# ── Login / Dashboard ────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        conn = get_db()

        admin = conn.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session["user_id"] = admin["id"]
            session["role"] = "admin"
            session["user_name"] = admin["username"]
            conn.close()
            return redirect("/admin")

        vendor = conn.execute("SELECT * FROM vendors WHERE username=?", (username,)).fetchone()
        if vendor and check_password_hash(vendor["password_hash"], password):
            session["user_id"] = vendor["id"]
            session["role"] = "vendor"
            session["user_name"] = vendor["name"]
            conn.close()
            return redirect("/vendor/dashboard")

        conn.close()
        flash("Invalid username or password")

    return render_template("login.html")


# ── Vendor Login / Dashboard ────────────────────────────────────
@app.route("/vendor/login", methods=["GET", "POST"])
def vendor_login():
    if session.get("role") == "vendor":
        return redirect(url_for("vendor_dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        conn = get_db()
        vendor = conn.execute("SELECT * FROM vendors WHERE username=?", (username,)).fetchone()
        conn.close()
        if vendor and check_password_hash(vendor["password_hash"], password):
            session["user_id"] = vendor["id"]
            session["role"] = "vendor"
            session["user_name"] = vendor["name"]
            return redirect(url_for("vendor_dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("vendor_login.html")


@app.route("/vendor/dashboard")
@login_required
def vendor_dashboard():
    conn = get_db()
    vendor = conn.execute("SELECT * FROM vendors WHERE id=?", (session["user_id"],)).fetchone()
    gallery = conn.execute("SELECT * FROM vendor_gallery WHERE vendor_id=? ORDER BY id", (session["user_id"],)).fetchall()
    conn.close()
    if not vendor:
        return redirect(url_for("vendor_login"))
    doc_required = vendor["service"] in DOCUMENT_REQUIRED_SERVICES
    return render_template("vendor_dashboard.html", vendor=vendor, gallery=gallery,
                           doc_required=doc_required, gallery_max=GALLERY_MAX_IMAGES)


@app.route("/vendor/edit", methods=["GET", "POST"])
@login_required
def edit_vendor():
    conn = get_db()
    vendor = conn.execute("SELECT * FROM vendors WHERE id=?", (session["user_id"],)).fetchone()
    if not vendor:
        conn.close()
        return redirect(url_for("vendor_login"))

    if request.method == "POST":
        name             = request.form.get("name", "").strip() or vendor["name"]
        business_name    = request.form.get("business_name", "").strip()
        phone            = request.form.get("phone", "").strip()
        whatsapp_number  = request.form.get("whatsapp_number", "").strip()
        experience       = request.form.get("experience", "").strip()
        price            = request.form.get("price", "").strip()
        working_hours    = request.form.get("working_hours", "").strip()
        available_days   = request.form.getlist("available_days")
        languages_known  = request.form.get("languages_known", "").strip()
        emergency_service = 1 if request.form.get("emergency_service") == "yes" else 0
        home_service       = 1 if request.form.get("home_service") == "yes" else 0
        about            = request.form.get("about", "").strip()

        photo = request.files.get("photo")
        photo_filename = vendor["photo"]
        if photo and photo.filename:
            new_filename, err = save_upload(photo, UPLOAD_FOLDER, ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE)
            if err:
                conn.close()
                flash(err, "error")
                return redirect(url_for("edit_vendor"))
            if new_filename:
                remove_file_quietly(UPLOAD_FOLDER, vendor["photo"])
                photo_filename = new_filename

        conn.execute("""
            UPDATE vendors
            SET name=?, business_name=?, phone=?, whatsapp_number=?, experience=?,
                price=?, working_hours=?, available_days=?, languages_known=?,
                emergency_service=?, home_service=?, about=?, photo=?
            WHERE id=?
        """, (
            name, business_name, phone, whatsapp_number, experience,
            price, working_hours, ",".join(available_days), languages_known,
            emergency_service, home_service, about, photo_filename,
            session["user_id"],
        ))
        conn.commit()
        conn.close()

        flash("Profile updated successfully.", "success")
        return redirect("/vendor/dashboard")

    gallery = conn.execute("SELECT * FROM vendor_gallery WHERE vendor_id=? ORDER BY id", (vendor["id"],)).fetchall()
    conn.close()
    return render_template("edit_vendor.html", vendor=vendor, gallery=gallery,
                           days=DAYS_OF_WEEK, gallery_max=GALLERY_MAX_IMAGES)


@app.route("/vendor/gallery/upload", methods=["POST"])
@vendor_required
def gallery_upload():
    vendor_id = session["user_id"]
    conn = get_db()
    current_count = conn.execute(
        "SELECT COUNT(*) FROM vendor_gallery WHERE vendor_id=?", (vendor_id,)
    ).fetchone()[0]

    files = [f for f in request.files.getlist("gallery_images") if f and f.filename]
    added, errors = 0, []

    for f in files:
        if current_count + added >= GALLERY_MAX_IMAGES:
            errors.append(f"Maximum {GALLERY_MAX_IMAGES} gallery photos allowed — some photos were not uploaded.")
            break
        filename, err = save_upload(f, GALLERY_FOLDER, ALLOWED_IMAGE_EXTENSIONS, MAX_IMAGE_SIZE)
        if err:
            errors.append(err)
            continue
        if filename:
            conn.execute("INSERT INTO vendor_gallery (vendor_id, image_path) VALUES (?,?)", (vendor_id, filename))
            added += 1

    conn.commit()
    conn.close()

    if added:
        flash(f"{added} gallery photo(s) uploaded.", "success")
    if errors:
        flash(" ".join(errors), "error")
    return redirect(url_for("edit_vendor"))


@app.route("/vendor/gallery/delete/<int:image_id>")
@vendor_required
def gallery_delete(image_id):
    conn = get_db()
    img = conn.execute(
        "SELECT * FROM vendor_gallery WHERE id=? AND vendor_id=?", (image_id, session["user_id"])
    ).fetchone()
    if img:
        remove_file_quietly(GALLERY_FOLDER, img["image_path"])
        conn.execute("DELETE FROM vendor_gallery WHERE id=?", (image_id,))
        conn.commit()
        flash("Gallery photo removed.", "success")
    conn.close()
    return redirect(url_for("edit_vendor"))


@app.route("/vendor/logout")
def vendor_logout():
    session.clear()
    return redirect(url_for("index"))


# ── Admin Auth ──────────────────────────────────────────────────
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin_panel"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        conn = get_db()
        admin = conn.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        conn.close()
        if admin and check_password_hash(admin["password_hash"], password):
            session["user_id"] = admin["id"]
            session["role"] = "admin"
            session["user_name"] = admin["username"]
            return redirect(url_for("admin_panel"))
        flash("Invalid admin credentials.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("login"))


# ── Admin Panel ─────────────────────────────────────────────────
@app.route("/admin")
@admin_required
def admin_panel():
    conn = get_db()

    plan_order = """
        ORDER BY
            CASE COALESCE(subscription_plan, 'free')
                WHEN 'premium' THEN 0
                WHEN 'pro' THEN 1
                ELSE 2
            END,
            id DESC
    """
    pending_raw  = conn.execute("SELECT * FROM vendors WHERE approved=0 " + plan_order).fetchall()
    approved_raw = conn.execute("SELECT * FROM vendors WHERE approved=1 " + plan_order).fetchall()
    rejected_raw = conn.execute("SELECT * FROM vendors WHERE approved=-1 " + plan_order).fetchall()

    # Each status tab paginates independently, e.g. ?pending_page=2&approved_page=3
    pending_rows, pending_total_pages, pending_page_num = slice_page(
        pending_raw, paginate_page_param("pending_page"), ADMIN_PAGE_SIZE
    )
    approved_rows, approved_total_pages, approved_page_num = slice_page(
        approved_raw, paginate_page_param("approved_page"), ADMIN_PAGE_SIZE
    )
    rejected_rows, rejected_total_pages, rejected_page_num = slice_page(
        rejected_raw, paginate_page_param("rejected_page"), ADMIN_PAGE_SIZE
    )

    pending  = attach_vendor_extras(pending_rows, conn)
    approved = attach_vendor_extras(approved_rows, conn)
    rejected = attach_vendor_extras(rejected_rows, conn)

    stats = {
        "total": conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0],
        "pending": len(pending_raw),
        "approved": len(approved_raw),
        "rejected": len(rejected_raw),
        "premium": conn.execute(
            "SELECT COUNT(*) FROM vendors WHERE approved=1 AND subscription_plan='premium'"
        ).fetchone()[0],
        "pro": conn.execute(
            "SELECT COUNT(*) FROM vendors WHERE approved=1 AND subscription_plan='pro'"
        ).fetchone()[0],
    }
    conn.close()
    return render_template(
        "admin.html", pending=pending, approved=approved, rejected=rejected, stats=stats,
        plans=SUBSCRIPTION_PLANS,
        pending_page=pending_page_num, pending_total_pages=pending_total_pages,
        approved_page=approved_page_num, approved_total_pages=approved_total_pages,
        rejected_page=rejected_page_num, rejected_total_pages=rejected_total_pages,
    )


@app.route("/admin/subscription/<int:vid>", methods=["POST"])
@admin_required
def update_subscription(vid):
    plan = request.form.get("subscription_plan", "free").strip().lower()
    expiry = request.form.get("subscription_expiry", "").strip() or None
    if plan not in SUBSCRIPTION_PLANS:
        flash("Invalid subscription plan.", "error")
        return redirect(url_for("admin_panel"))

    conn = get_db()
    conn.execute(
        "UPDATE vendors SET subscription_plan=?, subscription_expiry=? WHERE id=?",
        (plan, expiry, vid),
    )
    conn.commit()
    conn.close()
    flash(f"Subscription updated to {PLAN_LABELS.get(plan, plan.title())}.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/admin/document/<int:vid>")
@admin_required
def admin_view_document(vid):
    conn = get_db()
    v = conn.execute("SELECT document_file, name FROM vendors WHERE id=?", (vid,)).fetchone()
    conn.close()
    if not v or not v["document_file"]:
        flash("No supporting document on file for this vendor.", "error")
        return redirect(url_for("admin_panel"))
    as_attachment = request.args.get("download") == "1"
    return send_from_directory(
        os.path.abspath(DOCS_FOLDER), v["document_file"], as_attachment=as_attachment
    )


@app.route("/admin/approve/<int:vid>")
@admin_required
def approve_vendor(vid):
    conn = get_db()
    conn.execute("UPDATE vendors SET approved=1, verified=1 WHERE id=?", (vid,))
    conn.commit()
    conn.close()
    flash("Vendor approved successfully.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/admin/reject/<int:vid>")
@admin_required
def reject_vendor(vid):
    conn = get_db()
    conn.execute("UPDATE vendors SET approved=-1 WHERE id=?", (vid,))
    conn.commit()
    conn.close()
    flash("Vendor rejected.", "info")
    return redirect(url_for("admin_panel"))


@app.route("/admin/delete/<int:vid>")
@admin_required
def delete_vendor(vid):
    conn = get_db()
    vendor = conn.execute("SELECT * FROM vendors WHERE id=?", (vid,)).fetchone()
    gallery = conn.execute("SELECT * FROM vendor_gallery WHERE vendor_id=?", (vid,)).fetchall()
    if vendor:
        remove_file_quietly(UPLOAD_FOLDER, vendor["photo"])
        remove_file_quietly(DOCS_FOLDER, vendor["document_file"])
        for g in gallery:
            remove_file_quietly(GALLERY_FOLDER, g["image_path"])
    conn.execute("DELETE FROM vendor_gallery WHERE vendor_id=?", (vid,))
    conn.execute("DELETE FROM vendors WHERE id=?", (vid,))
    conn.commit()
    conn.close()
    flash("Vendor deleted.", "info")
    return redirect(url_for("admin_panel"))


@app.route("/emergency")
def emergency():
    city = request.args.get("city", "").strip()
    page = paginate_page_param()

    conn = get_db()
    sql = "SELECT * FROM vendors WHERE approved = 1 AND emergency_service = 1"
    params = []
    if city:
        sql += " AND LOWER(city) = LOWER(?)"
        params.append(city)

    total = conn.execute(sql.replace("SELECT *", "SELECT COUNT(*)"), params).fetchone()[0]
    total_pages = max(1, math.ceil(total / PUBLIC_PAGE_SIZE))
    page = min(max(page, 1), total_pages)
    offset = (page - 1) * PUBLIC_PAGE_SIZE

    sql += """
        ORDER BY
            CASE COALESCE(subscription_plan, 'free')
                WHEN 'premium' THEN 0
                WHEN 'pro' THEN 1
                ELSE 2
            END,
            id DESC
        LIMIT ? OFFSET ?
    """
    vendors = conn.execute(sql, params + [PUBLIC_PAGE_SIZE, offset]).fetchall()
    conn.close()

    cities, services = get_distinct_values()

    return render_template(
        "emergency.html",
        vendors=vendors,
        cities=cities,
        selected_city=city,
        page=page, total_pages=total_pages, total=total,
    )


@app.route("/pricing")
def pricing():
    return render_template("pricing.html")


# ── Error handlers ────────────────────────────────────────────────
@app.errorhandler(404)
def not_found(e):
    return render_template("404.html"), 404


@app.errorhandler(413)
def too_large(e):
    flash("That upload was too large. Please check the size limits and try again.", "error")
    return redirect(request.referrer or url_for("index")), 302


@app.errorhandler(500)
def server_error(e):
    return render_template("500.html"), 500


# Run schema creation/migration at import time too, so it also happens
# under a production WSGI server (gunicorn) which never executes the
# __main__ block below.
init_db()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 5000))
    app.run(host=host, port=port, debug=DEBUG)
