import base64
import csv
import io
import mimetypes
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "mptc_portal.db")
DEFAULT_UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

DEPARTMENTS = [
    "Roads",
    "Electricity",
    "Drainage",
    "Water Supply",
    "Street Lights",
    "Garbage Collection",
    "Others",
]

STATUSES = ["Pending", "In Progress", "Resolved"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]

DEPARTMENT_COLORS = {
    "Roads": "#2F5C2F",
    "Electricity": "#DA3925",
    "Drainage": "#3F7A3F",
    "Water Supply": "#1F421F",
    "Street Lights": "#FFFF00",
    "Garbage Collection": "#528B52",
    "Others": "#B83222",
}


def utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_ward(value: str) -> str:
    """Extract normalized ward identifier (e.g. 'Ward 03' -> '3', 'A1' -> 'a1')."""
    if not value:
        return ""
    cleaned = re.sub(r"^(ward|w)\s*[-:#]*\s*", "", value.strip(), flags=re.IGNORECASE)
    if cleaned.isdigit():
        return str(int(cleaned))
    return cleaned.lower()


def parse_wards_list(wards_text: str) -> list[str]:
    """Parse comma/space separated ward strings into normalized ward tokens."""
    if not wards_text:
        return []
    parts = re.split(r"[,;/|]+", wards_text)
    tokens = []
    for part in parts:
        norm = normalize_ward(part)
        if norm and norm not in tokens:
            tokens.append(norm)
    return tokens


class DBConnection:
    """Unified thin wrapper supporting both SQLite and PostgreSQL (psycopg)."""

    def __init__(self, conn, is_postgres: bool = False):
        self.conn = conn
        self.is_postgres = is_postgres

    def _adapt_sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def execute(self, sql: str, params=()):
        return self.conn.execute(self._adapt_sql(sql), params)

    def insert_returning_id(self, sql: str, params=()) -> int:
        if self.is_postgres:
            cur = self.conn.execute(self._adapt_sql(sql) + " RETURNING id", params)
            return cur.fetchone()["id"]
        cur = self.conn.execute(sql, params)
        return cur.lastrowid

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    env_db_url = os.environ.get("DATABASE_URL", "").strip()
    if env_db_url.startswith("postgres://"):
        env_db_url = "postgresql://" + env_db_url[len("postgres://") :]

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "mptc-civic-portal-dev-secret-2026"),
        DATABASE=os.environ.get("MPTC_DB_PATH", DEFAULT_DB_PATH),
        DATABASE_URL=env_db_url,
        UPLOAD_FOLDER=os.environ.get("MPTC_UPLOAD_FOLDER", DEFAULT_UPLOAD_FOLDER),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        SEED_DEMO_DATA=True,
    )
    if test_config:
        app.config.update(test_config)
        if "DATABASE" in test_config and "DATABASE_URL" not in test_config:
            app.config["DATABASE_URL"] = ""

    try:
        os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    except OSError:
        pass

    def get_db() -> DBConnection:
        if "db" not in g:
            db_url = app.config.get("DATABASE_URL", "")
            if db_url:
                if psycopg is None:
                    raise RuntimeError("psycopg is required for PostgreSQL DATABASE_URL.")
                conn = psycopg.connect(db_url, row_factory=dict_row)
                g.db = DBConnection(conn, is_postgres=True)
            else:
                conn = sqlite3.connect(app.config["DATABASE"])
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
                g.db = DBConnection(conn, is_postgres=False)
        return g.db

    @app.teardown_appcontext
    def close_db(_exc=None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db() -> None:
        db = get_db()
        id_col = "SERIAL PRIMARY KEY" if db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id {id_col},
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'candidate')),
                full_name TEXT NOT NULL,
                candidate_number TEXT,
                constituency TEXT DEFAULT '',
                wards_covered TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                party_or_affiliation TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS issues (
                id {id_col},
                reference_id TEXT UNIQUE NOT NULL,
                citizen_name TEXT DEFAULT 'Anonymous Citizen',
                citizen_phone TEXT DEFAULT '',
                ward_number TEXT NOT NULL,
                road_number TEXT NOT NULL,
                department TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'Medium'
                    CHECK(priority IN ('Low', 'Medium', 'High', 'Urgent')),
                status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK(status IN ('Pending', 'In Progress', 'Resolved')),
                candidate_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                remarks TEXT DEFAULT '',
                image_filename TEXT DEFAULT '',
                image_data TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        if db.is_postgres:
            db.execute("ALTER TABLE issues ADD COLUMN IF NOT EXISTS image_filename TEXT DEFAULT ''")
            db.execute("ALTER TABLE issues ADD COLUMN IF NOT EXISTS image_data TEXT DEFAULT ''")
        else:
            cols = {
                row["name"]
                for row in db.execute("PRAGMA table_info(issues)").fetchall()
            }
            if "image_filename" not in cols:
                db.execute("ALTER TABLE issues ADD COLUMN image_filename TEXT DEFAULT ''")
            if "image_data" not in cols:
                db.execute("ALTER TABLE issues ADD COLUMN image_data TEXT DEFAULT ''")
        db.commit()
        if app.config.get("SEED_DEMO_DATA", True):
            seed_demo_data(db)

    def seed_demo_data(db: sqlite3.Connection) -> None:
        existing_admin = db.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin:
            return

        now = utc_now_str()
        db.execute(
            """
            INSERT INTO users (
                username, email, password_hash, role, full_name,
                candidate_number, constituency, wards_covered, phone,
                party_or_affiliation, is_active, created_at
            ) VALUES (?, ?, ?, 'admin', ?, '', 'Municipal / MPD Central Office', 'All Wards', ?, 'Municipal Administration', 1, ?)
            """,
            (
                "admin",
                "admin@mptc-portal.local",
                generate_password_hash("Admin@123"),
                "Municipal MPD Admin",
                "9000000000",
                now,
            ),
        )

        demo_candidates = [
            (
                "ramesh_mptc",
                "ramesh@mptc-portal.local",
                generate_password_hash("Candidate@123"),
                "Ramesh Reddy",
                "MPTC-101",
                "Central Mandal Constituency",
                "1, 2, 3",
                "9848011101",
                "People's Civic Front",
            ),
            (
                "lakshmi_mptc",
                "lakshmi@mptc-portal.local",
                generate_password_hash("Candidate@123"),
                "Lakshmi Devi",
                "MPTC-102",
                "East Colony Constituency",
                "4, 5, 6",
                "9848022202",
                "Progressive Ward Alliance",
            ),
            (
                "suresh_mptc",
                "suresh@mptc-portal.local",
                generate_password_hash("Candidate@123"),
                "Suresh Kumar",
                "MPTC-103",
                "South Market Constituency",
                "7, 8, 9",
                "9848033303",
                "Independent",
            ),
        ]

        candidate_ids: list[int] = []
        for uname, email, pwhash, fname, cnum, const, wards, phone, party in demo_candidates:
            cid = db.insert_returning_id(
                """
                INSERT INTO users (
                    username, email, password_hash, role, full_name,
                    candidate_number, constituency, wards_covered, phone,
                    party_or_affiliation, is_active, created_at
                ) VALUES (?, ?, ?, 'candidate', ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (uname, email, pwhash, fname, cnum, const, wards, phone, party, now),
            )
            candidate_ids.append(cid)

        demo_issues = [
            ("MPTC-2026-0001", "Anitha Rao", "9876501111", "1", "Road No. 4", "Roads", "Deep potholes near primary school", "Large potholes causing two-wheeler accidents during evening commute.", "High", "Pending", candidate_ids[0], "Scheduled site inspection with municipal engineer."),
            ("MPTC-2026-0002", "Kiran Babu", "9876502222", "2", "Road No. 7", "Drainage", "Blocked storm water drain overflowing", "Drainage water entering nearby houses after light rain.", "Urgent", "In Progress", candidate_ids[0], "Desilting crew assigned for tomorrow morning."),
            ("MPTC-2026-0003", "Padma Kumari", "", "2", "Road No. 1", "Water Supply", "Low water pressure in morning supply", "Tap water supply only lasts 15 minutes at very low pressure.", "High", "Pending", candidate_ids[0], ""),
            ("MPTC-2026-0004", "Venkat Goud", "9876504444", "3", "Main Cross Road 2", "Street Lights", "Six street lights non-functional", "Entire stretch from junction to temple has been dark for a week.", "Medium", "Resolved", candidate_ids[0], "LED fixtures replaced and tested."),
            ("MPTC-2026-0005", "Farhan Ali", "9876505555", "4", "Road No. 9", "Garbage Collection", "Irregular garbage tractor pickup", "Waste bins overflowing for 4 days near community hall.", "High", "Pending", candidate_ids[1], ""),
            ("MPTC-2026-0006", "Swapna Varma", "", "5", "Road No. 3", "Electricity", "Frequent voltage fluctuation and sparking pole", "Electric pole near transformer sparks during peak evening load.", "Urgent", "In Progress", candidate_ids[1], "Escalated to Electricity AE."),
            ("MPTC-2026-0007", "Mahesh Chary", "9876507777", "6", "Road No. 12", "Roads", "Damaged speed breaker and missing signage", "Unmarked broken speed breaker causing vehicle damage.", "Medium", "Resolved", candidate_ids[1], "Repaired and painted reflective strips."),
            ("MPTC-2026-0008", "Divya Sri", "9876508888", "5", "Lane 2, Road 6", "Water Supply", "Broken pipeline leaking drinking water", "Main supply pipe cracked near water tank junction.", "High", "Pending", candidate_ids[1], ""),
            ("MPTC-2026-0009", "Nagaraju K", "", "7", "Market Road 1", "Garbage Collection", "Open waste dumping near vegetable market", "Needs covered bins and daily morning clearance.", "High", "In Progress", candidate_ids[2], "Requested two additional bins from sanitation wing."),
            ("MPTC-2026-0010", "Sravani M", "9876509999", "8", "Road No. 5", "Drainage", "Broken manhole cover on main lane", "Uncovered manhole poses danger to pedestrians and children.", "Urgent", "Pending", candidate_ids[2], ""),
            ("MPTC-2026-0011", "Prakash Reddy", "", "9", "Station Road 3", "Others", "Stray dog menace and park bench repair", "Public park seating broken and stray dogs gathering near gate.", "Low", "Pending", candidate_ids[2], ""),
            ("MPTC-2026-0012", "Kavitha N", "9876512345", "1", "Road No. 2", "Electricity", "Low hanging service wire across street", "Cable sagging after windy night, unsafe for trucks.", "High", "Resolved", candidate_ids[0], "Lineman tightened and secured cable."),
        ]

        for ref, cname, cphone, ward, road, dept, title, desc, prio, status, cid, remarks in demo_issues:
            db.execute(
                """
                INSERT INTO issues (
                    reference_id, citizen_name, citizen_phone, ward_number,
                    road_number, department, title, description, priority,
                    status, candidate_id, remarks, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ref, cname, cphone, ward, road, dept, title, desc, prio, status, cid, remarks, now, now),
            )
        db.commit()

    def get_current_user():
        uid = session.get("user_id")
        if not uid:
            return None
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not user or not user["is_active"]:
            session.clear()
            return None
        return user

    @app.context_processor
    def inject_globals():
        return {
            "current_user": get_current_user(),
            "departments": DEPARTMENTS,
            "statuses": STATUSES,
            "priorities": PRIORITIES,
            "department_colors": DEPARTMENT_COLORS,
        }

    def login_required(role: str | None = None):
        def decorator(fn):
            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = get_current_user()
                if not user:
                    flash("Please log in to continue.", "warning")
                    return redirect(url_for("login", next=request.path))
                if role and user["role"] != role:
                    flash("You do not have permission to access that portal.", "danger")
                    target = "admin_dashboard" if user["role"] == "admin" else "candidate_dashboard"
                    return redirect(url_for(target))
                return fn(*args, **kwargs)

            return wrapper

        return decorator

    def find_matching_candidate_id(db: sqlite3.Connection, ward_number: str) -> int | None:
        target_ward = normalize_ward(ward_number)
        if not target_ward:
            return None
        candidates = db.execute(
            "SELECT id, wards_covered FROM users WHERE role = 'candidate' AND is_active = 1 ORDER BY id ASC"
        ).fetchall()
        for cand in candidates:
            if target_ward in parse_wards_list(cand["wards_covered"]):
                return cand["id"]
        return None

    def generate_reference_id(db: sqlite3.Connection) -> str:
        year = datetime.now(timezone.utc).year
        row = db.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM issues").fetchone()
        next_num = (row["max_id"] if row else 0) + 1
        return f"MPTC-{year}-{next_num:04d}"

    def build_candidate_filter_sql(user: sqlite3.Row) -> tuple[str, list]:
        wards = parse_wards_list(user["wards_covered"])
        if wards:
            placeholders = ",".join("?" for _ in wards)
            sql = (
                f"(i.candidate_id = ? OR (i.candidate_id IS NULL AND "
                f"LOWER(TRIM(REPLACE(REPLACE(LOWER(i.ward_number), 'ward', ''), '#', ''))) IN ({placeholders})))"
            )
            params: list = [user["id"], *wards]
            return sql, params
        return "i.candidate_id = ?", [user["id"]]

    def query_issues(
        db: sqlite3.Connection,
        candidate_user: sqlite3.Row | None = None,
        department: str = "",
        status: str = "",
        ward: str = "",
        search: str = "",
        candidate_filter_id: str = "",
    ) -> list[sqlite3.Row]:
        clauses = ["1=1"]
        params: list = []

        if candidate_user is not None:
            cand_sql, cand_params = build_candidate_filter_sql(candidate_user)
            clauses.append(cand_sql)
            params.extend(cand_params)

        if department and department in DEPARTMENTS:
            clauses.append("i.department = ?")
            params.append(department)

        if status and status in STATUSES:
            clauses.append("i.status = ?")
            params.append(status)

        if ward:
            clauses.append("LOWER(i.ward_number) LIKE ?")
            params.append(f"%{ward.strip().lower()}%")

        if candidate_filter_id and candidate_filter_id.isdigit():
            clauses.append("i.candidate_id = ?")
            params.append(int(candidate_filter_id))

        if search:
            term = f"%{search.strip().lower()}%"
            clauses.append(
                "(LOWER(i.reference_id) LIKE ? OR LOWER(i.title) LIKE ? OR "
                "LOWER(i.description) LIKE ? OR LOWER(i.road_number) LIKE ? OR "
                "LOWER(i.citizen_name) LIKE ?)"
            )
            params.extend([term, term, term, term, term])

        where_sql = " AND ".join(clauses)
        return db.execute(
            f"""
            SELECT i.*, u.full_name AS candidate_name, u.candidate_number AS candidate_number,
                   u.constituency AS candidate_constituency
            FROM issues i
            LEFT JOIN users u ON i.candidate_id = u.id
            WHERE {where_sql}
            ORDER BY
                CASE i.status WHEN 'Pending' THEN 1 WHEN 'In Progress' THEN 2 ELSE 3 END,
                CASE i.priority WHEN 'Urgent' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END,
                i.id DESC
            """,
            params,
        ).fetchall()

    def compute_analytics(rows: list[sqlite3.Row]) -> dict:
        dept_counts = {dept: 0 for dept in DEPARTMENTS}
        status_counts = {st: 0 for st in STATUSES}
        priority_counts = {pr: 0 for pr in PRIORITIES}
        ward_counts: dict[str, int] = {}

        for row in rows:
            dept = row["department"]
            dept_counts[dept] = dept_counts.get(dept, 0) + 1

            st = row["status"]
            status_counts[st] = status_counts.get(st, 0) + 1

            pr = row["priority"]
            priority_counts[pr] = priority_counts.get(pr, 0) + 1

            w_label = f"Ward {normalize_ward(row['ward_number']).upper() or row['ward_number']}"
            ward_counts[w_label] = ward_counts.get(w_label, 0) + 1

        sorted_wards = sorted(ward_counts.items(), key=lambda x: (-x[1], x[0]))[:10]
        top_dept = max(dept_counts.items(), key=lambda x: x[1])[0] if rows else "N/A"
        top_dept_count = dept_counts.get(top_dept, 0) if rows else 0
        top_ward = sorted_wards[0][0] if sorted_wards else "N/A"
        top_ward_count = sorted_wards[0][1] if sorted_wards else 0

        total = len(rows)
        resolved = status_counts["Resolved"]
        resolution_rate = round((resolved / total) * 100) if total else 0

        return {
            "total": total,
            "pending": status_counts["Pending"],
            "in_progress": status_counts["In Progress"],
            "resolved": resolved,
            "resolution_rate": resolution_rate,
            "top_department": top_dept,
            "top_department_count": top_dept_count,
            "top_ward": top_ward,
            "top_ward_count": top_ward_count,
            "department_labels": list(dept_counts.keys()),
            "department_values": list(dept_counts.values()),
            "department_colors": [DEPARTMENT_COLORS[d] for d in dept_counts.keys()],
            "status_labels": list(status_counts.keys()),
            "status_values": list(status_counts.values()),
            "priority_labels": list(priority_counts.keys()),
            "priority_values": list(priority_counts.values()),
            "ward_labels": [w[0] for w in sorted_wards],
            "ward_values": [w[1] for w in sorted_wards],
        }

    # Ensure DB exists before first request
    with app.app_context():
        init_db()

    # ---------------------- PUBLIC ROUTES ----------------------

    def allowed_image(filename: str) -> bool:
        return (
            "." in filename
            and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS
        )

    @app.errorhandler(413)
    def file_too_large(_err):
        flash("Uploaded image is too large. Maximum allowed size is 5 MB.", "danger")
        return redirect(url_for("index"))

    @app.route("/uploads/<path:filename>", methods=["GET"])
    def uploaded_file(filename: str):
        safe_name = os.path.basename(filename)
        disk_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
        if os.path.isfile(disk_path):
            return send_from_directory(app.config["UPLOAD_FOLDER"], safe_name)
        db = get_db()
        row = db.execute(
            "SELECT image_data FROM issues WHERE image_filename = ? LIMIT 1",
            (safe_name,),
        ).fetchone()
        if not row or not row["image_data"]:
            abort(404)
        mime_type = mimetypes.guess_type(safe_name)[0] or "image/png"
        return Response(base64.b64decode(row["image_data"]), mimetype=mime_type)

    @app.route("/", methods=["GET"])
    def index():
        db = get_db()
        active_candidate_count = db.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE role = 'candidate' AND is_active = 1"
        ).fetchone()["cnt"]

        all_issues = query_issues(db)
        analytics = compute_analytics(all_issues)
        return render_template(
            "index.html",
            active_candidate_count=active_candidate_count,
            analytics=analytics,
        )

    @app.route("/submit-issue", methods=["POST"])
    def submit_issue():
        db = get_db()
        citizen_name = (request.form.get("citizen_name") or "").strip() or "Anonymous Citizen"
        citizen_phone = (request.form.get("citizen_phone") or "").strip()
        ward_number = (request.form.get("ward_number") or "").strip()
        road_number = (request.form.get("road_number") or "").strip()
        department = (request.form.get("department") or "").strip()
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        priority = (request.form.get("priority") or "Medium").strip()
        image_file = request.files.get("problem_image")

        errors = []
        if not ward_number:
            errors.append("Ward number is required.")
        if not road_number:
            errors.append("Road number or street name is required.")
        if department not in DEPARTMENTS:
            errors.append("Please select a valid department.")
        if not description:
            errors.append("Please describe the issue.")
        if priority not in PRIORITIES:
            priority = "Medium"

        if image_file and image_file.filename:
            if not allowed_image(image_file.filename):
                errors.append(
                    "Invalid image format. Please upload PNG, JPG, JPEG, WEBP, or GIF."
                )

        if not title and description:
            title = description[:72] + ("..." if len(description) > 72 else "")

        if errors:
            for err in errors:
                flash(err, "danger")
            return redirect(url_for("index"))

        candidate_id = find_matching_candidate_id(db, ward_number)
        ref_id = generate_reference_id(db)
        saved_image = ""
        image_data_b64 = ""
        if image_file and image_file.filename:
            clean_name = secure_filename(image_file.filename)
            ext = clean_name.rsplit(".", 1)[1].lower()
            saved_image = f"{ref_id}_{uuid.uuid4().hex[:8]}.{ext}"
            raw_bytes = image_file.read()
            image_data_b64 = base64.b64encode(raw_bytes).decode("ascii")
            try:
                with open(os.path.join(app.config["UPLOAD_FOLDER"], saved_image), "wb") as f:
                    f.write(raw_bytes)
            except OSError:
                pass

        now = utc_now_str()
        db.execute(
            """
            INSERT INTO issues (
                reference_id, citizen_name, citizen_phone, ward_number,
                road_number, department, title, description, priority,
                status, candidate_id, remarks, image_filename, image_data, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, '', ?, ?, ?, ?)
            """,
            (
                ref_id,
                citizen_name,
                citizen_phone,
                normalize_ward(ward_number) or ward_number,
                road_number,
                department,
                title,
                description,
                priority,
                candidate_id,
                saved_image,
                image_data_b64,
                now,
                now,
            ),
        )
        db.commit()

        flash(
            f"Issue submitted successfully! Your tracking Reference ID is {ref_id}.",
            "success",
        )
        return redirect(url_for("track_issue", ref=ref_id))

    @app.route("/track", methods=["GET"])
    def track_issue():
        db = get_db()
        ref = (request.args.get("ref") or "").strip().upper()
        issue = None
        if ref:
            issue = db.execute(
                """
                SELECT i.*, u.full_name AS candidate_name,
                       u.candidate_number AS candidate_number,
                       u.phone AS candidate_phone,
                       u.constituency AS candidate_constituency
                FROM issues i
                LEFT JOIN users u ON i.candidate_id = u.id
                WHERE UPPER(i.reference_id) = ?
                """,
                (ref,),
            ).fetchone()
            if not issue:
                flash(f"No issue found with Reference ID '{ref}'.", "warning")

        recent_issues = db.execute(
            """
            SELECT i.reference_id, i.ward_number, i.road_number, i.department,
                   i.title, i.status, i.priority, i.image_filename, i.created_at
            FROM issues i
            ORDER BY i.id DESC
            LIMIT 8
            """
        ).fetchall()

        return render_template(
            "track.html",
            ref=ref,
            issue=issue,
            recent_issues=recent_issues,
        )

    # ---------------------- AUTH ROUTES ----------------------

    @app.route("/login", methods=["GET", "POST"])
    def login():
        current = get_current_user()
        if current and request.method == "GET":
            return redirect(
                url_for("admin_dashboard" if current["role"] == "admin" else "candidate_dashboard")
            )

        if request.method == "POST":
            db = get_db()
            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""
            expected_role = (request.form.get("role") or "").strip()

            user = db.execute(
                """
                SELECT * FROM users
                WHERE LOWER(username) = LOWER(?)
                   OR LOWER(email) = LOWER(?)
                   OR LOWER(candidate_number) = LOWER(?)
                LIMIT 1
                """,
                (identifier, identifier, identifier),
            ).fetchone()

            if not user or not check_password_hash(user["password_hash"], password):
                flash("Invalid login credentials. Please check your ID and password.", "danger")
                return render_template("login.html", selected_role=expected_role or "candidate")

            if not user["is_active"]:
                flash("This account is currently deactivated. Contact the MPD Admin.", "danger")
                return render_template("login.html", selected_role=expected_role or "candidate")

            if expected_role in ("admin", "candidate") and user["role"] != expected_role:
                flash(
                    f"Those credentials belong to a {user['role']} account. Switched portal check failed — please select the matching login tab.",
                    "warning",
                )
                return render_template("login.html", selected_role=user["role"])

            session.clear()
            session["user_id"] = user["id"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['full_name']}!", "success")

            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("candidate_dashboard"))

        selected_role = request.args.get("role", "candidate")
        return render_template("login.html", selected_role=selected_role)

    @app.route("/register", methods=["GET", "POST"])
    def register_candidate():
        if request.method == "POST":
            db = get_db()
            full_name = (request.form.get("full_name") or "").strip()
            candidate_number = (request.form.get("candidate_number") or "").strip().upper()
            constituency = (request.form.get("constituency") or "").strip()
            wards_covered = (request.form.get("wards_covered") or "").strip()
            phone = (request.form.get("phone") or "").strip()
            party = (request.form.get("party_or_affiliation") or "").strip() or "Independent"
            username = (request.form.get("username") or "").strip()
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            errors = []
            if not full_name:
                errors.append("Candidate full name is required.")
            if not candidate_number:
                errors.append("Candidate number / MPTC ID is required.")
            if not wards_covered:
                errors.append("Please enter the ward number(s) covered.")
            if not username:
                errors.append("Username is required.")
            if len(password) < 6:
                errors.append("Password must be at least 6 characters.")
            if password != confirm_password:
                errors.append("Passwords do not match.")

            if not errors:
                dup = db.execute(
                    """
                    SELECT id FROM users
                    WHERE LOWER(username) = LOWER(?)
                       OR (email IS NOT NULL AND email != '' AND LOWER(email) = LOWER(?))
                       OR (candidate_number IS NOT NULL AND candidate_number != '' AND LOWER(candidate_number) = LOWER(?))
                    """,
                    (username, email, candidate_number),
                ).fetchone()
                if dup:
                    errors.append(
                        "Username, email, or Candidate Number is already registered."
                    )

            if errors:
                for err in errors:
                    flash(err, "danger")
                return render_template("register.html", form_data=request.form)

            normalized_wards = ", ".join(parse_wards_list(wards_covered)) or wards_covered
            now = utc_now_str()
            new_cid = db.insert_returning_id(
                """
                INSERT INTO users (
                    username, email, password_hash, role, full_name,
                    candidate_number, constituency, wards_covered, phone,
                    party_or_affiliation, is_active, created_at
                ) VALUES (?, ?, ?, 'candidate', ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    username,
                    email or None,
                    generate_password_hash(password),
                    full_name,
                    candidate_number,
                    constituency or "MPTC Area",
                    normalized_wards,
                    phone,
                    party,
                    now,
                ),
            )

            # Auto-link unassigned issues whose ward matches this candidate
            for ward_token in parse_wards_list(normalized_wards):
                unassigned = db.execute(
                    "SELECT id, ward_number FROM issues WHERE candidate_id IS NULL"
                ).fetchall()
                for row in unassigned:
                    if normalize_ward(row["ward_number"]) == ward_token:
                        db.execute(
                            "UPDATE issues SET candidate_id = ? WHERE id = ?",
                            (new_cid, row["id"]),
                        )

            db.commit()
            session.clear()
            session["user_id"] = new_cid
            session["role"] = "candidate"
            flash(
                f"Candidate account registered for {full_name} ({candidate_number}).",
                "success",
            )
            return redirect(url_for("candidate_dashboard"))

        return render_template("register.html", form_data={})

    @app.route("/logout", methods=["POST", "GET"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    # ---------------------- CANDIDATE PORTAL ----------------------

    @app.route("/candidate/dashboard", methods=["GET"])
    @login_required("candidate")
    def candidate_dashboard():
        db = get_db()
        user = get_current_user()
        dept_filter = request.args.get("department", "")
        status_filter = request.args.get("status", "")
        ward_filter = request.args.get("ward", "")
        search_q = request.args.get("q", "")

        all_candidate_issues = query_issues(db, candidate_user=user)
        analytics = compute_analytics(all_candidate_issues)
        filtered_issues = query_issues(
            db,
            candidate_user=user,
            department=dept_filter,
            status=status_filter,
            ward=ward_filter,
            search=search_q,
        )

        return render_template(
            "candidate_dashboard.html",
            candidate=user,
            issues=filtered_issues,
            analytics=analytics,
            filters={
                "department": dept_filter,
                "status": status_filter,
                "ward": ward_filter,
                "q": search_q,
            },
        )

    @app.route("/candidate/issues/<int:issue_id>/update", methods=["POST"])
    @login_required("candidate")
    def candidate_update_issue(issue_id: int):
        db = get_db()
        user = get_current_user()
        new_status = (request.form.get("status") or "").strip()
        remarks = (request.form.get("remarks") or "").strip()

        if new_status not in STATUSES:
            flash("Invalid issue status.", "danger")
            return redirect(url_for("candidate_dashboard"))

        cand_sql, cand_params = build_candidate_filter_sql(user)
        issue = db.execute(
            f"SELECT i.* FROM issues i WHERE i.id = ? AND {cand_sql}",
            [issue_id, *cand_params],
        ).fetchone()
        if not issue:
            abort(404)

        assigned_cid = issue["candidate_id"] or user["id"]
        db.execute(
            """
            UPDATE issues
            SET status = ?, remarks = ?, candidate_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, remarks, assigned_cid, utc_now_str(), issue_id),
        )
        db.commit()
        flash(f"Updated {issue['reference_id']} to '{new_status}'.", "success")
        return redirect(url_for("candidate_dashboard"))

    @app.route("/candidate/export.csv", methods=["GET"])
    @login_required("candidate")
    def candidate_export_csv():
        db = get_db()
        user = get_current_user()
        rows = query_issues(
            db,
            candidate_user=user,
            department=request.args.get("department", ""),
            status=request.args.get("status", ""),
            ward=request.args.get("ward", ""),
            search=request.args.get("q", ""),
        )
        return build_csv_response(rows, f"mptc_{user['candidate_number'] or 'candidate'}_issues.csv")

    # ---------------------- ADMIN PORTAL ----------------------

    @app.route("/admin/dashboard", methods=["GET"])
    @login_required("admin")
    def admin_dashboard():
        db = get_db()
        dept_filter = request.args.get("department", "")
        status_filter = request.args.get("status", "")
        ward_filter = request.args.get("ward", "")
        cand_filter = request.args.get("candidate_id", "")
        search_q = request.args.get("q", "")

        all_issues = query_issues(db)
        analytics = compute_analytics(all_issues)
        filtered_issues = query_issues(
            db,
            department=dept_filter,
            status=status_filter,
            ward=ward_filter,
            candidate_filter_id=cand_filter,
            search=search_q,
        )

        candidates = db.execute(
            """
            SELECT u.*,
                   COUNT(i.id) AS total_issues,
                   SUM(CASE WHEN i.status = 'Pending' THEN 1 ELSE 0 END) AS pending_issues,
                   SUM(CASE WHEN i.status = 'Resolved' THEN 1 ELSE 0 END) AS resolved_issues
            FROM users u
            LEFT JOIN issues i ON i.candidate_id = u.id
            WHERE u.role = 'candidate'
            GROUP BY u.id
            ORDER BY u.id DESC
            """
        ).fetchall()

        cand_chart_labels = [
            f"{c['full_name']} ({c['candidate_number']})" for c in candidates
        ]
        cand_chart_values = [c["total_issues"] for c in candidates]

        return render_template(
            "admin_dashboard.html",
            issues=filtered_issues,
            candidates=candidates,
            analytics=analytics,
            cand_chart_labels=cand_chart_labels,
            cand_chart_values=cand_chart_values,
            filters={
                "department": dept_filter,
                "status": status_filter,
                "ward": ward_filter,
                "candidate_id": cand_filter,
                "q": search_q,
            },
        )

    @app.route("/admin/issues/<int:issue_id>/update", methods=["POST"])
    @login_required("admin")
    def admin_update_issue(issue_id: int):
        db = get_db()
        new_status = (request.form.get("status") or "").strip()
        remarks = (request.form.get("remarks") or "").strip()
        cand_raw = (request.form.get("candidate_id") or "").strip()

        if new_status not in STATUSES:
            flash("Invalid issue status.", "danger")
            return redirect(url_for("admin_dashboard"))

        issue = db.execute("SELECT * FROM issues WHERE id = ?", (issue_id,)).fetchone()
        if not issue:
            abort(404)

        candidate_id = int(cand_raw) if cand_raw.isdigit() else None
        db.execute(
            """
            UPDATE issues
            SET status = ?, remarks = ?, candidate_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, remarks, candidate_id, utc_now_str(), issue_id),
        )
        db.commit()
        flash(f"Updated issue {issue['reference_id']}.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/candidates/<int:candidate_id>/toggle", methods=["POST"])
    @login_required("admin")
    def admin_toggle_candidate(candidate_id: int):
        db = get_db()
        cand = db.execute(
            "SELECT * FROM users WHERE id = ? AND role = 'candidate'", (candidate_id,)
        ).fetchone()
        if not cand:
            abort(404)
        new_state = 0 if cand["is_active"] else 1
        db.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_state, candidate_id))
        db.commit()
        state_text = "activated" if new_state else "deactivated"
        flash(f"Candidate {cand['full_name']} ({cand['candidate_number']}) {state_text}.", "info")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/export.csv", methods=["GET"])
    @login_required("admin")
    def admin_export_csv():
        db = get_db()
        rows = query_issues(
            db,
            department=request.args.get("department", ""),
            status=request.args.get("status", ""),
            ward=request.args.get("ward", ""),
            candidate_filter_id=request.args.get("candidate_id", ""),
            search=request.args.get("q", ""),
        )
        return build_csv_response(rows, "mptc_municipality_all_issues.csv")

    # ---------------------- JSON ANALYTICS API ----------------------

    @app.route("/api/analytics", methods=["GET"])
    def api_analytics():
        db = get_db()
        user = get_current_user()
        scope = request.args.get("scope", "public")
        if scope == "candidate" and user and user["role"] == "candidate":
            rows = query_issues(db, candidate_user=user)
        else:
            rows = query_issues(db)
        return jsonify(compute_analytics(rows))

    def build_csv_response(rows: list[sqlite3.Row], filename: str) -> Response:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Reference ID",
                "Ward Number",
                "Road Number",
                "Department",
                "Title",
                "Description",
                "Priority",
                "Status",
                "Candidate Name",
                "Candidate Number",
                "Citizen Name",
                "Citizen Phone",
                "Remarks",
                "Created At",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r["reference_id"],
                    r["ward_number"],
                    r["road_number"],
                    r["department"],
                    r["title"],
                    r["description"],
                    r["priority"],
                    r["status"],
                    r["candidate_name"] or "Unassigned",
                    r["candidate_number"] or "-",
                    r["citizen_name"],
                    r["citizen_phone"],
                    r["remarks"],
                    r["created_at"],
                ]
            )
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
