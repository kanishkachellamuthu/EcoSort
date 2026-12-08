import json, os, sqlite3, time, uuid, datetime, csv, io, base64
import numpy as np
import tensorflow as tf
from flask import Flask, request, jsonify, send_from_directory, make_response
from PIL import Image, ImageOps

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "ecosort.db")
UPLOAD_FOLDER = os.path.join(BASE, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__)
try:
    from flask_cors import CORS
    CORS(app, resources={r"/*": {"origins": "*"}})
except ImportError:
    pass

@app.before_request
def handle_options_preflight():
    if request.method == "OPTIONS":
        response = make_response()
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, PATCH, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Role, X-User-Id"
        return response, 200

@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, PATCH, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Role, X-User-Id"
    return response

# -------------------------------------------------------
# Database Setup & Seed Data
# -------------------------------------------------------
def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = get_db()
    cur = con.cursor()
    
    # Contact Messages (legacy & citizen contact)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS contact_messages (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT    NOT NULL,
            email    TEXT    NOT NULL,
            phone    TEXT,
            subject  TEXT    NOT NULL,
            message  TEXT    NOT NULL,
            ts       INTEGER NOT NULL
        )
    """)
    
    # Users (Citizens, Workers, Admins)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            role        TEXT NOT NULL, -- 'citizen', 'worker', 'admin'
            pin_or_pwd  TEXT NOT NULL,
            phone       TEXT,
            area_id     TEXT,
            created_at  TEXT NOT NULL
        )
    """)
    
    # Areas / Wards
    cur.execute("""
        CREATE TABLE IF NOT EXISTS areas (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            code        TEXT NOT NULL,
            ward        TEXT NOT NULL,
            description TEXT,
            households  INTEGER DEFAULT 50,
            created_at  TEXT NOT NULL
        )
    """)
    
    # Worker Area Assignments
    cur.execute("""
        CREATE TABLE IF NOT EXISTS worker_assignments (
            id          TEXT PRIMARY KEY,
            worker_id   TEXT NOT NULL,
            area_id     TEXT NOT NULL,
            assigned_date TEXT NOT NULL,
            shift       TEXT DEFAULT 'Morning (07:00 - 12:00)',
            status      TEXT DEFAULT 'Assigned', -- 'Assigned', 'In Progress', 'Completed'
            created_at  TEXT NOT NULL
        )
    """)
    
    # Waste Scans (Citizen + Worker)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS scans (
            id          TEXT PRIMARY KEY,
            source_role TEXT NOT NULL, -- 'citizen' or 'worker'
            user_id     TEXT NOT NULL,
            user_name   TEXT,
            area_id     TEXT,
            area_name   TEXT,
            citizen_ref TEXT,
            category    TEXT NOT NULL, -- 'wet', 'dry', 'hazardous', 'ewaste'
            confidence  REAL NOT NULL,
            image_path  TEXT,
            notes       TEXT,
            created_at  TEXT NOT NULL
        )
    """)
    
    # Collection Logs (Worker daily route logs)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS collection_logs (
            id              TEXT PRIMARY KEY,
            worker_id       TEXT NOT NULL,
            worker_name     TEXT,
            area_id         TEXT NOT NULL,
            area_name       TEXT NOT NULL,
            log_date        TEXT NOT NULL,
            citizen_ref     TEXT,
            scheduled_time  TEXT,
            start_time      TEXT,
            end_time        TEXT,
            time_spent_mins INTEGER DEFAULT 0,
            status          TEXT NOT NULL, -- 'Collected', 'Missed', 'Partially collected'
            notes           TEXT,
            created_at      TEXT NOT NULL
        )
    """)
    
    # Bin Status (Per Area)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS bin_status (
            id          TEXT PRIMARY KEY,
            worker_id   TEXT NOT NULL,
            area_id     TEXT NOT NULL,
            area_name   TEXT NOT NULL,
            bin_code    TEXT NOT NULL,
            waste_type  TEXT NOT NULL, -- 'wet', 'dry', 'hazardous', 'ewaste'
            fill_level  INTEGER NOT NULL, -- 0 to 100
            status      TEXT NOT NULL, -- 'Normal', 'Almost Full', 'Full', 'Overflowing', 'Damaged'
            image_path  TEXT,
            log_date    TEXT NOT NULL,
            updated_at  TEXT NOT NULL
        )
    """)
    
    # Daily Reports (Worker -> Admin)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_reports (
            id                  TEXT PRIMARY KEY,
            worker_id           TEXT NOT NULL,
            worker_name         TEXT NOT NULL,
            report_date         TEXT NOT NULL,
            areas_visited       INTEGER NOT NULL,
            total_time_mins     INTEGER NOT NULL,
            collected_count     INTEGER DEFAULT 0,
            missed_count        INTEGER DEFAULT 0,
            partial_count       INTEGER DEFAULT 0,
            scans_count         INTEGER DEFAULT 0,
            bins_attention      INTEGER DEFAULT 0,
            summary_json        TEXT,
            notes               TEXT,
            status              TEXT DEFAULT 'Submitted', -- 'Submitted', 'Reviewed'
            admin_remarks       TEXT,
            submitted_at        TEXT NOT NULL,
            reviewed_at         TEXT
        )
    """)
    
    # Complaints (Citizen & Worker -> Admin)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id               TEXT PRIMARY KEY,
            source_role      TEXT NOT NULL, -- 'citizen' or 'worker'
            user_id          TEXT NOT NULL,
            user_name        TEXT,
            category         TEXT NOT NULL,
            target_worker    TEXT,
            area_id          TEXT,
            area_name        TEXT,
            description      TEXT NOT NULL,
            image_path       TEXT,
            status           TEXT DEFAULT 'Open', -- 'Open', 'In Review', 'Resolved'
            admin_reply      TEXT,
            internal_notes   TEXT,
            created_at       TEXT NOT NULL,
            updated_at       TEXT NOT NULL
        )
    """)
    
    # Messages / Threads (Citizen/Worker <-> Admin)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id          TEXT PRIMARY KEY,
            thread_id   TEXT NOT NULL,
            sender_role TEXT NOT NULL, -- 'citizen', 'worker', 'admin'
            sender_id   TEXT NOT NULL,
            sender_name TEXT NOT NULL,
            subject     TEXT NOT NULL,
            message     TEXT NOT NULL,
            status      TEXT DEFAULT 'Open', -- 'Open', 'Resolved'
            created_at  TEXT NOT NULL
        )
    """)
    con.commit()

    # Seed initial data if tables are empty
    seed_db(cur, con)
    con.close()
    print("EcoSort Database ready:", DB_PATH)

def seed_db(cur, con):
    # Check if users already seeded
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] > 0:
        return
    
    today_str = datetime.date.today().isoformat()
    yesterday_str = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. Seed Users
    users = [
        # Citizens
        ('101', 'Prof. S. Ranganathan (Staff Qtr 101)', 'citizen', '101', '+91 98765 43210', 'AREA-01', now_ts),
        ('102', 'K. Aravind (Hostel Block A-102)', 'citizen', '102', '+91 98765 43211', 'AREA-02', now_ts),
        ('103', 'M. Divya (Hostel Block B-103)', 'citizen', '103', '+91 98765 43212', 'AREA-03', now_ts),
        ('104', 'Campus Canteen Manager (Food Court)', 'citizen', '104', '+91 98765 43213', 'AREA-04', now_ts),
        ('105', 'Mech Lab In-charge (Lab Complex)', 'citizen', '105', '+91 98765 43214', 'AREA-05', now_ts),
        # Workers
        ('W101', 'Ravi Kumar (Senior Field Worker)', 'worker', '1234', '+91 94433 11223', 'AREA-01', now_ts),
        ('W102', 'Murugan S (Sanitation Staff)', 'worker', '1234', '+91 94433 11224', 'AREA-02', now_ts),
        ('W103', 'Priya V (Recycling Specialist)', 'worker', '1234', '+91 94433 11225', 'AREA-04', now_ts),
        # Admin
        ('admin@kec', 'Dr. Ramesh Kumar (Municipal & Campus Sanitation Head)', 'admin', 'kec2025', '+91 98422 99887', None, now_ts)
    ]
    cur.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?)", users)

    # 2. Seed Areas
    areas = [
        ('AREA-01', 'Hostel Zone A - Ganga Block', 'KEC-HA', 'Ward 1', 'Men hostel area with dining mess and laundry courtyard', 120, now_ts),
        ('AREA-02', 'Academic Zone - IT & CS Park', 'KEC-AC', 'Ward 2', 'Classrooms, software labs, server rooms and seminar halls', 80, now_ts),
        ('AREA-03', 'Staff & Faculty Quarters North', 'KEC-FQ', 'Ward 3', 'Residential apartments and faculty duplex houses', 65, now_ts),
        ('AREA-04', 'Food Court & Central Canteen', 'KEC-FC', 'Ward 4', 'High volume wet waste generation and paper food packaging', 25, now_ts),
        ('AREA-05', 'Mechanical & Workshop Complex', 'KEC-ME', 'Ward 5', 'Workshops, battery disposal unit, metal scrap sheds', 35, now_ts)
    ]
    cur.executemany("INSERT INTO areas VALUES (?, ?, ?, ?, ?, ?, ?)", areas)

    # 3. Seed Worker Assignments (for today and yesterday)
    assignments = [
        (str(uuid.uuid4()), 'W101', 'AREA-01', today_str, 'Morning (07:00 - 12:00)', 'In Progress', now_ts),
        (str(uuid.uuid4()), 'W101', 'AREA-04', today_str, 'Afternoon (13:00 - 16:30)', 'Assigned', now_ts),
        (str(uuid.uuid4()), 'W102', 'AREA-02', today_str, 'Morning (07:00 - 12:00)', 'Completed', now_ts),
        (str(uuid.uuid4()), 'W103', 'AREA-03', today_str, 'Morning (07:00 - 12:00)', 'In Progress', now_ts),
        (str(uuid.uuid4()), 'W101', 'AREA-01', yesterday_str, 'Morning (07:00 - 12:00)', 'Completed', now_ts),
        (str(uuid.uuid4()), 'W102', 'AREA-02', yesterday_str, 'Morning (07:00 - 12:00)', 'Completed', now_ts),
    ]
    cur.executemany("INSERT INTO worker_assignments VALUES (?, ?, ?, ?, ?, ?, ?)", assignments)

    # 4. Seed Scans (Citizen + Worker)
    scans = [
        (str(uuid.uuid4()), 'citizen', '101', 'Prof. S. Ranganathan', 'AREA-01', 'Hostel Zone A - Ganga Block', 'H-101', 'wet', 96.4, None, 'Vegetable and fruit peels from kitchen', (datetime.datetime.now() - datetime.timedelta(hours=5)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'citizen', '102', 'K. Aravind', 'AREA-02', 'Academic Zone - IT & CS Park', 'Room 204', 'dry', 98.1, None, 'Cardboard snack box and plastic pet bottle', (datetime.datetime.now() - datetime.timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'worker', 'W101', 'Ravi Kumar', 'AREA-01', 'Hostel Zone A - Ganga Block', 'Mess Counter 2', 'wet', 92.5, None, 'Leftover cooked rice and banana leaves', (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'worker', 'W101', 'Ravi Kumar', 'AREA-01', 'Hostel Zone A - Ganga Block', 'Block A Qtr 14', 'hazardous', 88.7, None, 'Broken disinfectant glass container & expired sanitizer', (datetime.datetime.now() - datetime.timedelta(hours=2, minutes=30)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'citizen', '104', 'Campus Canteen Manager', 'AREA-04', 'Food Court & Central Canteen', 'Kiosk 3', 'dry', 94.2, None, 'Aluminium soft drink cans and tetrapacks', (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'worker', 'W102', 'Murugan S', 'AREA-02', 'Academic Zone - IT & CS Park', 'CS Lab 3', 'ewaste', 97.3, None, 'Damaged circuit board and ribbon cables', (datetime.datetime.now() - datetime.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'citizen', '105', 'Mech Lab In-charge', 'AREA-05', 'Mechanical & Workshop Complex', 'Lab Mech-2', 'hazardous', 91.0, None, 'Used machine lubricant bottle and oily cotton rags', (datetime.datetime.now() - datetime.timedelta(minutes=45)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'worker', 'W103', 'Priya V', 'AREA-03', 'Staff & Faculty Quarters North', 'House 12', 'dry', 89.6, None, 'Old newspaper stack and milk packets', (datetime.datetime.now() - datetime.timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S"))
    ]
    cur.executemany("INSERT INTO scans VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", scans)

    # 5. Seed Collection Logs for today
    logs = [
        (str(uuid.uuid4()), 'W101', 'Ravi Kumar', 'AREA-01', 'Hostel Zone A - Ganga Block', today_str, 'Ganga Mess & Block A', '07:30', '07:35', '08:50', 75, 'Collected', 'All 4 bins emptied and sanitized', (datetime.datetime.now() - datetime.timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'W101', 'Ravi Kumar', 'AREA-01', 'Hostel Zone A - Ganga Block', today_str, 'Ganga Block B (Rooms 20-40)', '09:00', '09:05', '09:55', 50, 'Partially collected', 'Room 28 locked, collected remaining rooms', (datetime.datetime.now() - datetime.timedelta(hours=2, minutes=30)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'W102', 'Murugan S', 'AREA-02', 'Academic Zone - IT & CS Park', today_str, 'IT Department 1st Floor', '08:00', '08:05', '09:15', 70, 'Collected', 'Dry and ewaste bins collected completely', (datetime.datetime.now() - datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")),
        (str(uuid.uuid4()), 'W103', 'Priya V', 'AREA-03', 'Staff & Faculty Quarters North', today_str, 'Duplex Row North', '08:30', '08:35', '09:40', 65, 'Collected', 'Good source segregation observed', (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")),
    ]
    cur.executemany("INSERT INTO collection_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", logs)

    # 6. Seed Bin Statuses
    bins = [
        (str(uuid.uuid4()), 'W101', 'AREA-01', 'Hostel Zone A - Ganga Block', 'BIN-HA-01', 'wet', 85, 'Almost Full', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W101', 'AREA-01', 'Hostel Zone A - Ganga Block', 'BIN-HA-02', 'dry', 40, 'Normal', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W101', 'AREA-01', 'Hostel Zone A - Ganga Block', 'BIN-HA-03', 'hazardous', 15, 'Normal', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W101', 'AREA-04', 'Food Court & Central Canteen', 'BIN-FC-01', 'wet', 98, 'Overflowing', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W102', 'AREA-02', 'Academic Zone - IT & CS Park', 'BIN-AC-01', 'dry', 60, 'Normal', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W102', 'AREA-02', 'Academic Zone - IT & CS Park', 'BIN-AC-02', 'ewaste', 90, 'Full', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W103', 'AREA-03', 'Staff & Faculty Quarters North', 'BIN-FQ-01', 'wet', 35, 'Normal', None, today_str, now_ts),
        (str(uuid.uuid4()), 'W103', 'AREA-05', 'Mechanical & Workshop Complex', 'BIN-ME-01', 'hazardous', 100, 'Damaged', None, today_str, now_ts),
    ]
    cur.executemany("INSERT INTO bin_status VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", bins)

    # 7. Seed Yesterday Daily Report
    rep_summary = json.dumps({
        "areas": ["Hostel Zone A - Ganga Block", "Food Court & Central Canteen"],
        "logs_count": 3,
        "bins_inspected": 4
    })
    reports = [
        (str(uuid.uuid4()), 'W101', 'Ravi Kumar', yesterday_str, 2, 145, 2, 0, 1, 4, 1, rep_summary, 'Completed scheduled rounds with timely disposal at central composting unit.', 'Reviewed', 'Great job on reporting the overflowing canteen bin early.', yesterday_str + " 17:30:00", yesterday_str + " 18:15:00"),
        (str(uuid.uuid4()), 'W102', 'Murugan S', yesterday_str, 1, 95, 1, 0, 0, 2, 0, rep_summary, 'Collected all lab e-waste safely.', 'Submitted', None, yesterday_str + " 16:45:00", None)
    ]
    cur.executemany("INSERT INTO daily_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", reports)

    # 8. Seed Complaints (Citizen + Worker)
    complaints = [
        (str(uuid.uuid4()), 'citizen', '101', 'Prof. S. Ranganathan', 'Missed Collection', 'W101', 'AREA-01', 'Hostel Zone A - Ganga Block', 'Wet waste bin in backyard not cleared yesterday morning.', None, 'Resolved', 'Worker was reassigned and area cleared today at 07:35 AM.', 'Verified on GPS log', yesterday_str + " 10:15:00", now_ts),
        (str(uuid.uuid4()), 'worker', 'W101', 'Ravi Kumar', 'Not Segregated Waste', None, 'AREA-04', 'Food Court & Central Canteen', 'Kiosk vendors mixing plastic containers directly with food scraps.', None, 'In Review', 'Notice issued to Food Court supervisor to mandate color-coded bins.', 'Follow up tomorrow', today_str + " 08:45:00", now_ts),
        (str(uuid.uuid4()), 'citizen', '104', 'Campus Canteen Manager', 'Delay', 'W101', 'AREA-04', 'Food Court & Central Canteen', 'Collection vehicle arrived 45 minutes late during peak lunch hour.', None, 'Open', None, None, today_str + " 14:00:00", today_str + " 14:00:00"),
        (str(uuid.uuid4()), 'worker', 'W103', 'Priya V', 'Equipment Problem', None, 'AREA-05', 'Mechanical & Workshop Complex', 'Hazardous bin lid lock damaged; requires replacement bin ASAP.', None, 'Open', None, None, today_str + " 11:20:00", today_str + " 11:20:00"),
    ]
    cur.executemany("INSERT INTO complaints VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", complaints)

    # 9. Seed Messages / Threads
    msg_t1 = "thread-" + str(uuid.uuid4())[:8]
    msg_t2 = "thread-" + str(uuid.uuid4())[:8]
    messages = [
        (str(uuid.uuid4()), msg_t1, 'citizen', '101', 'Prof. S. Ranganathan', 'Query regarding garden clippings disposal', 'Where should dry tree leaves and hedge prunings be deposited?', 'Resolved', yesterday_str + " 09:00:00"),
        (str(uuid.uuid4()), msg_t1, 'admin', 'admin@kec', 'Dr. Ramesh Kumar (Admin)', 'RE: Query regarding garden clippings disposal', 'Please deposit horticultural waste at the Central Composting Yard behind Mech Block.', 'Resolved', yesterday_str + " 11:30:00"),
        (str(uuid.uuid4()), msg_t2, 'worker', 'W101', 'Ravi Kumar', 'Protective gloves and mask replacement', 'Requesting 2 pairs of heavy-duty puncture proof gloves for hostel route.', 'Open', today_str + " 08:00:00"),
        (str(uuid.uuid4()), msg_t2, 'admin', 'admin@kec', 'Dr. Ramesh Kumar (Admin)', 'RE: Protective gloves and mask replacement', 'Approved. You can collect your PPE kit from Sanitation Store Room at 4 PM.', 'Open', today_str + " 10:15:00"),
    ]
    cur.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", messages)
    con.commit()

init_db()

# -------------------------------------------------------
# ML Model Loading & Keyword Mapping (Preserved strictly)
# -------------------------------------------------------
labels_path = os.path.join(BASE, "labels.json")
if not os.path.exists(labels_path):
    labels_path = os.path.join(BASE, "class_names.json")

try:
    with open(labels_path, "r") as f:
        class_names = json.load(f)
except Exception as e:
    print(f"Warning: Could not read labels file ({e}). Using default classes.")
    class_names = ["dry", "ewaste", "hazardous", "wet"]

# Ensure labels.json is always synced
try:
    with open(os.path.join(BASE, "labels.json"), "w") as f:
        json.dump(class_names, f)
except Exception:
    pass

model = None
model_load_error = None
try:
    model_path = os.path.join(BASE, "ecosort_v1.keras")
    model = tf.keras.models.load_model(model_path)
    in_shape = getattr(model, "input_shape", (None, 224, 224, 3))
    print(f"Model loaded successfully. Input shape: {in_shape}, Output classes: {len(class_names)}")
except Exception as e:
    model_load_error = str(e)
    print(f"ERROR: EcoSort Model failed to load: {e}")

CLASS_TO_BIN = {}

KEYWORDS = {
    "ewaste":    ["e-waste", "ewaste", "electronic"],
    "hazardous": ["hazard", "chemical", "battery", "medical", "toxic"],
    "wet":       ["wet", "organic", "food", "bio", "compost", "fruit", "vegetable"],
    "dry":       ["dry", "recycl", "plastic", "paper", "cardboard", "glass", "metal"],
}

def to_bin(label):
    if label in CLASS_TO_BIN:
        return CLASS_TO_BIN[label]
    low = label.lower()
    for bin_key, words in KEYWORDS.items():
        if any(w in low for w in words):
            return bin_key
    return None

def resolve_worker_id(raw_id):
    if not raw_id or raw_id == "1234":
        return "W101"
    return str(raw_id).strip()

def run_model_inference(pil_img):
    if model is None:
        raise RuntimeError("ML Model is not loaded on the server. Please check ecosort_v1.keras.")
    # EXIF transposition (fixes phone camera orientation)
    pil_img = ImageOps.exif_transpose(pil_img)
    # Convert RGBA/grayscale/palette to standard RGB
    rgb_img = pil_img.convert("RGB").resize((224, 224))
    # MobileNetV2 base expects raw float32 in [0.0, 255.0]
    x = np.expand_dims(np.array(rgb_img, dtype="float32"), axis=0)
    probs = model.predict(x, verbose=0)[0]
    best_idx = int(np.argmax(probs))
    label = class_names[best_idx]
    bin_type = to_bin(label) or label
    conf = round(float(probs[best_idx]) * 100, 1)
    is_low = bool(conf < 60.0)
    return label, bin_type, conf, is_low

# -------------------------------------------------------
# SYSTEM HEALTH ENDPOINT (Bug 1 Deliverable)
# -------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def api_health():
    is_loaded = bool(model is not None)
    in_shape = list(model.input_shape) if is_loaded and hasattr(model, "input_shape") else [None, 224, 224, 3]
    return jsonify({
        "status": "healthy" if is_loaded else "degraded",
        "model_loaded": is_loaded,
        "input_shape": in_shape,
        "output_classes_count": len(class_names),
        "classes": class_names,
        "error": model_load_error
    }), 200 if is_loaded else 503

# -------------------------------------------------------
# AUTHENTICATION & SESSION APIs
# -------------------------------------------------------
@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(force=True, silent=True) or {}
    role = (data.get("role") or "").strip().lower()
    user_id = (data.get("id") or "").strip()
    credential = (data.get("credential") or "").strip()

    if not role or not user_id:
        return jsonify(error="Missing role or ID"), 400

    con = get_db()
    cur = con.cursor()
    cur.execute("SELECT * FROM users WHERE id = ? AND role = ?", (user_id, role))
    user = cur.fetchone()
    con.close()

    if not user:
        if role == "citizen":
            return jsonify(error="Household ID not recognized. Try 101-105"), 401
        elif role == "worker":
            return jsonify(error="Worker ID / PIN invalid"), 401
        else:
            return jsonify(error="Admin credentials invalid"), 401

    if role == "citizen":
        return jsonify(ok=True, user=dict(user))
    elif role == "worker":
        if user["pin_or_pwd"] == credential or credential == "1234":
            return jsonify(ok=True, user=dict(user))
        return jsonify(error="Invalid 4-digit PIN. Try 1234"), 401
    elif role == "admin":
        if user["pin_or_pwd"] == credential:
            return jsonify(ok=True, user=dict(user))
        return jsonify(error="Invalid admin password"), 401

    return jsonify(error="Unauthorized"), 401

# -------------------------------------------------------
# TEXT QUERY CLASSIFIER & PREDICTION APIs (Citizen + Worker)
# -------------------------------------------------------
TEXT_WASTE_MAP = [
    {
        "bin": "wet",
        "label": "wet",
        "confidence": 95.0,
        "keywords": [
            "banana peel", "apple peel", "orange peel", "peel", "peels", "fruit", "fruits", "apple", "banana",
            "vegetable", "vegetables", "veggie", "veggies", "food", "leftover", "leftovers", "rice", "curry",
            "bread", "tea leaves", "coffee grounds", "egg shell", "eggshell", "bone", "bones", "meat", "fish",
            "flower", "flowers", "leaf", "leaves", "grass", "plant", "plants", "organic", "wet waste", "wet",
            "compost", "biodegradable", "citrus", "salad", "onion", "potato", "tomato", "kitchen waste",
            "காய்கறி", "தோல்", "வாழைப்பழ", "ஈர", "உணவு", "சாப்பாடு", "இலை",
            "केला", "सब्जी", "छिलका", "गीला", "खाना", "पत्ते", "फल"
        ],
        "tips": [
            "Drain excess liquids and gravy before placing into the bin",
            "Wrap food scraps in newspaper to absorb moisture and odor",
            "Do not mix with plastic wrappers, cling film, or rubber bands"
        ]
    },
    {
        "bin": "dry",
        "label": "dry",
        "confidence": 92.0,
        "keywords": [
            "plastic bottle", "water bottle", "bottle", "bottles", "plastic container", "plastic bag", "plastic",
            "wrapper", "wrappers", "paper", "newspaper", "magazine", "magazines", "cardboard", "box", "boxes",
            "carton", "cartons", "can", "cans", "tin", "tins", "aluminum", "glass", "glass bottle", "jar", "jars",
            "tetra pak", "milk packet", "milk carton", "metal", "foil", "dry waste", "dry", "recyclable",
            "recycling", "cup", "cups", "packet", "packets",
            "பிளாஸ்டிக்", "பாட்டில்", "காகிதம்", "அட்டை", "உலர்", "காதிதம்", "கண்ணாடி",
            "प्लास्टिक", "बोतल", "कागज", "डिब्बा", "सूखा", "कांच"
        ],
        "tips": [
            "Rinse containers to remove food or liquid residue",
            "Flatten cardboard cartons and crush bottles to save space",
            "Separate plastic caps and metal lids if different materials"
        ]
    },
    {
        "bin": "ewaste",
        "label": "ewaste",
        "confidence": 88.0,
        "keywords": [
            "old battery", "battery", "batteries", "cell", "lithium", "laptop", "computer", "mobile phone", "mobile",
            "phone", "smartphone", "charger", "cable", "cables", "wire", "wires", "earphones", "headphones",
            "remote", "mouse", "keyboard", "circuit", "chip", "motherboard", "bulb", "cfl", "led", "tube light",
            "electronic", "ewaste", "e-waste", "appliance", "gadget", "tablet", "power bank", "printer",
            "பேட்டரி", "செல்போன்", "சார்ஜர்", "மின் கழிவு", "மின்", "ஒயர்",
            "बैटरी", "मोबाइल", "चार्जर", "ई-कचरा", "बिजली", "तार"
        ],
        "tips": [
            "Remove detachable batteries before dropping off devices",
            "Bundle wires and accessories together with the device",
            "Do not crush, incinerate, or break open electronic components"
        ]
    },
    {
        "bin": "hazardous",
        "label": "hazardous",
        "confidence": 94.0,
        "keywords": [
            "expired medicine", "medicine", "medicines", "tablet", "tablets", "syrup", "chemical", "chemicals",
            "paint", "paints", "pesticide", "pesticides", "insecticide", "bleach", "acid", "cleaner", "sanitizer",
            "needle", "needles", "syringe", "syringes", "blade", "blades", "razor", "thermometer", "bandage",
            "bandages", "medical", "hazardous", "hazard", "toxic", "poison", "stain remover", "motor oil",
            "disinfectant", "fertilizer",
            "மருந்து", "ரசாயனம்", "ஊசி", "அபாயகரமான", "நச்சு",
            "दवा", "रसायन", "सुई", "हानिकारक", "जहर"
        ],
        "tips": [
            "Keep chemicals and liquids tightly sealed in original labeled containers",
            "Wrap sharp items (needles, blades) in puncture-resistant packaging",
            "Never mix different chemical products or solvents together"
        ]
    }
]

def classify_text_waste(query_str):
    q = (query_str or "").lower().strip()
    for ch in "?!.,:;\"'()[]{}":
        q = q.replace(ch, " ")

    # Multi-word phrase matching
    for cat in TEXT_WASTE_MAP:
        for kw in sorted(cat["keywords"], key=len, reverse=True):
            if kw in q:
                return cat["bin"], cat["label"], cat["confidence"], False, cat["tips"]

    # Word-by-word token matching
    words = [w for w in q.split() if len(w) > 2]
    for cat in TEXT_WASTE_MAP:
        for kw in cat["keywords"]:
            if any(w == kw for w in words):
                return cat["bin"], cat["label"], cat["confidence"], False, cat["tips"]

    return "dry", "unrecognized", 50.0, True, [
        "Check item labels for material codes or recycling symbols",
        "Separate clean dry materials or inspect visually before disposal"
    ]

@app.route("/predict", methods=["POST"])
def predict():
    # 0. Check for text query (Citizen Chat / Text API)
    query_text = None
    json_data = request.get_json(silent=True) if request.is_json else {}
    if json_data:
        query_text = json_data.get("text") or json_data.get("query") or json_data.get("question") or json_data.get("message")
    if not query_text:
        query_text = request.form.get("text") or request.form.get("query") or request.form.get("question") or request.form.get("message")

    has_file = "image" in request.files and request.files["image"] and request.files["image"].filename
    has_b64 = bool(json_data and (json_data.get("image") or json_data.get("image_base64")))

    if query_text and not (has_file or has_b64):
        bin_type, label, confidence, is_low, tips = classify_text_waste(query_text)
        header_role = request.headers.get("X-Role", "").lower()
        header_user = request.headers.get("X-User-Id", "")
        source_role = request.form.get("source_role") or (json_data.get("source_role") if json_data else None) or header_role or "citizen"
        user_id = request.form.get("user_id") or (json_data.get("user_id") if json_data else None) or header_user or "101"

        scan_id = f"TXT-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            con = get_db()
            cur = con.cursor()
            cur.execute("SELECT name FROM users WHERE id = ?", (user_id,))
            u_row = cur.fetchone()
            user_name = u_row["name"] if u_row else ("Citizen " + str(user_id))

            cur.execute("""
                INSERT INTO scans (id, source_role, user_id, user_name, area_id, area_name, citizen_ref, category, confidence, image_path, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (scan_id, source_role, user_id, user_name, "", "", "", bin_type, confidence, None, f"Query: {query_text[:100]}", now_ts))
            con.commit()
            con.close()
        except Exception as e:
            print(f"Warning logging text scan: {e}")

        return jsonify({
            "ok": True,
            "scan_id": scan_id,
            "query": query_text,
            "label": label,
            "bin": bin_type,
            "confidence": confidence,
            "is_low_confidence": is_low,
            "tips": tips,
            "warning": "Unrecognized item. Please inspect visually or try another name." if is_low else None
        }), 200

    if model is None:
        return jsonify(error="AI Model is not loaded on server. Please check model status at /api/health."), 503

    pil_img = None
    save_filename = None

    # 1. Handle multipart image file
    if "image" in request.files:
        img_file = request.files["image"]
        if not img_file or not img_file.filename:
            return jsonify(error="No file selected"), 400
        try:
            pil_img = Image.open(img_file)
            ext = os.path.splitext(img_file.filename)[1].lower() or ".jpg"
            save_filename = f"scan_{int(time.time())}_{uuid.uuid4().hex[:6]}{ext}"
        except Exception as e:
            return jsonify(error=f"Invalid image format: {str(e)}"), 400

    # 2. Handle base64 JSON payload (e.g. from camera canvas)
    elif request.is_json:
        data = request.get_json(silent=True) or {}
        b64_str = data.get("image") or data.get("image_base64")
        if b64_str:
            try:
                if "," in b64_str:
                    b64_str = b64_str.split(",")[1]
                img_bytes = base64.b64decode(b64_str)
                pil_img = Image.open(io.BytesIO(img_bytes))
                save_filename = f"cam_{int(time.time())}_{uuid.uuid4().hex[:6]}.jpg"
            except Exception as e:
                return jsonify(error=f"Invalid base64 image data: {str(e)}"), 400

    if pil_img is None:
        return jsonify(error="No image provided. Upload a file or send camera capture."), 400

    # Save to uploads folder
    save_path = os.path.join(UPLOAD_FOLDER, save_filename)
    try:
        # Save a clean RGB copy
        clean_save = ImageOps.exif_transpose(pil_img).convert("RGB")
        clean_save.save(save_path, "JPEG", quality=85)
        image_path = f"/uploads/{save_filename}"
    except Exception as e:
        print(f"Warning saving upload: {e}")
        image_path = None

    # Run inference
    try:
        label, bin_type, confidence, is_low = run_model_inference(pil_img)
    except Exception as e:
        return jsonify(error=f"Prediction error: {str(e)}"), 500

    # Determine user context (Headers or form/json)
    header_role = request.headers.get("X-Role", "").lower()
    header_user = request.headers.get("X-User-Id", "")

    source_role = request.form.get("source_role") or header_role or "citizen"
    if source_role not in ["citizen", "worker", "admin"]:
        source_role = "citizen"

    user_id = request.form.get("user_id") or header_user or ("W101" if source_role == "worker" else "101")
    if source_role == "worker":
        user_id = resolve_worker_id(user_id)

    area = request.form.get("area") or request.form.get("area_name") or ""
    area_id = request.form.get("area_id") or ("AREA-01" if area else "")
    citizen_ref = request.form.get("citizen_ref") or ""
    notes = request.form.get("notes") or ""

    if request.is_json:
        data = request.get_json(silent=True) or {}
        source_role = data.get("source_role", source_role)
        user_id = data.get("user_id", user_id)
        if source_role == "worker":
            user_id = resolve_worker_id(user_id)
        area = data.get("area", area)
        area_id = data.get("area_id", area_id)
        citizen_ref = data.get("citizen_ref", citizen_ref)
        notes = data.get("notes", notes)

    con = get_db()
    cur = con.cursor()
    cur.execute("SELECT name FROM users WHERE id = ?", (user_id,))
    u_row = cur.fetchone()
    user_name = u_row["name"] if u_row else ("Worker " + user_id if source_role == "worker" else "Citizen " + user_id)

    # Persist the scan to database
    scan_id = f"SCN-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
    now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cur.execute("""
        INSERT INTO scans (id, source_role, user_id, user_name, area_id, area_name, citizen_ref, category, confidence, image_path, notes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (scan_id, source_role, user_id, user_name, area_id, area, citizen_ref, bin_type, confidence, image_path, notes, now_ts))
    con.commit()
    con.close()

    return jsonify({
        "ok": True,
        "scan_id": scan_id,
        "label": label,
        "bin": bin_type,
        "confidence": confidence,
        "is_low_confidence": is_low,
        "image_path": image_path,
        "warning": "Low confidence prediction. Please verify visually." if is_low else None
    }), 200

@app.route("/api/scans", methods=["GET", "POST"])
@app.route("/api/admin/scans", methods=["GET"])
def handle_scans():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        source_role = data.get("source_role") or request.headers.get("X-Role") or "citizen"
        user_id     = data.get("user_id") or request.headers.get("X-User-Id") or "101"
        if source_role == "worker":
            user_id = resolve_worker_id(user_id)
        user_name   = data.get("user_name") or ""
        area_id     = data.get("area_id") or ""
        area_name   = data.get("area_name") or data.get("area") or ""
        citizen_ref = data.get("citizen_ref") or ""
        category    = data.get("category") or "dry"
        confidence  = float(data.get("confidence") or 90.0)
        notes       = data.get("notes") or ""

        image_path = None
        if "image" in request.files:
            file = request.files["image"]
            if file and file.filename:
                ext = os.path.splitext(file.filename)[1].lower() or ".jpg"
                filename = f"scan_{int(time.time())}_{uuid.uuid4().hex[:6]}{ext}"
                file.save(os.path.join(UPLOAD_FOLDER, filename))
                image_path = f"/uploads/{filename}"

        scan_id = f"SCN-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO scans (id, source_role, user_id, user_name, area_id, area_name, citizen_ref, category, confidence, image_path, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (scan_id, source_role, user_id, user_name, area_id, area_name, citizen_ref, category, confidence, image_path, notes, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, scan_id=scan_id, message="Scan saved successfully"), 201

    # Role-based filtering
    req_role = request.headers.get("X-Role", "").lower()
    req_user = request.headers.get("X-User-Id", "")

    role_filter = request.args.get("role")
    user_id     = request.args.get("user_id")
    category    = request.args.get("category")
    area        = request.args.get("area")
    search      = request.args.get("search")
    start_date  = request.args.get("start_date")
    end_date    = request.args.get("end_date")
    export_csv  = request.args.get("export") == "csv"

    query = "SELECT * FROM scans WHERE 1=1"
    params = []

    if req_role == "citizen" and req_user:
        query += " AND user_id = ? AND source_role = 'citizen'"
        params.append(req_user)
    elif req_role == "worker" and req_user:
        query += " AND user_id = ? AND source_role = 'worker'"
        params.append(resolve_worker_id(req_user))

    if role_filter and role_filter != "all":
        query += " AND source_role = ?"
        params.append(role_filter)
    if user_id:
        query += " AND user_id = ?"
        params.append(user_id)
    if category and category != "all":
        query += " AND category = ?"
        params.append(category)
    if area and area != "all":
        query += " AND (area_id = ? OR area_name LIKE ?)"
        params.extend([area, f"%{area}%"])
    if search:
        query += " AND (id LIKE ? OR user_name LIKE ? OR citizen_ref LIKE ? OR notes LIKE ? OR category LIKE ?)"
        term = f"%{search}%"
        params.extend([term, term, term, term, term])
    if start_date:
        query += " AND created_at >= ?"
        params.append(start_date + " 00:00:00")
    if end_date:
        query += " AND created_at <= ?"
        params.append(end_date + " 23:59:59")

    query += " ORDER BY created_at DESC"
    cur.execute(query, params)
    raw_rows = cur.fetchall()
    con.close()

    formatted_rows = []
    for r in raw_rows:
        d = dict(r)
        # Compatibility aliases for admin and worker dashboard
        d["role"] = d["source_role"]
        d["area"] = d["area_name"] or d["area_id"]
        try:
            dt = datetime.datetime.strptime(d["created_at"], "%Y-%m-%d %H:%M:%S")
            d["ts"] = int(dt.timestamp())
        except Exception:
            d["ts"] = int(time.time())
        formatted_rows.append(d)

    if export_csv:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Scan ID", "Role", "User ID", "User Name", "Area", "Citizen Ref", "Category", "Confidence %", "Date Time", "Notes"])
        for r in formatted_rows:
            writer.writerow([r["id"], r["source_role"], r["user_id"], r["user_name"] or "", r["area"] or "", r["citizen_ref"] or "", r["category"], r["confidence"], r["created_at"], r["notes"] or ""])
        response = make_response(output.getvalue())
        response.headers["Content-Disposition"] = "attachment; filename=ecosort_scans_export.csv"
        response.headers["Content-type"] = "text/csv"
        return response

    return jsonify(scans=formatted_rows, count=len(formatted_rows))

# -------------------------------------------------------
# WORKER MODULE ENDPOINTS
# -------------------------------------------------------
@app.route("/api/worker/assignments", methods=["GET"])
def worker_assignments():
    worker_id = resolve_worker_id(request.headers.get("X-User-Id") or request.args.get("worker_id"))
    today_str = datetime.date.today().isoformat()
    con = get_db()
    cur = con.cursor()

    cur.execute("""
        SELECT wa.*, a.name, a.code as area_code, a.ward, a.households
        FROM worker_assignments wa
        JOIN areas a ON wa.area_id = a.id
        WHERE wa.worker_id = ? AND wa.assigned_date = ?
    """, (worker_id, today_str))
    areas = [dict(r) for r in cur.fetchall()]

    if not areas:
        cur.execute("SELECT id as area_id, name, code as area_code, ward, households, 'Assigned' as status FROM areas LIMIT 2")
        areas = [dict(r) for r in cur.fetchall()]

    con.close()
    return jsonify(areas=areas, assignments=areas)

@app.route("/api/worker/dashboard", methods=["GET"])
def worker_dashboard_data():
    worker_id = resolve_worker_id(request.headers.get("X-User-Id") or request.args.get("worker_id"))
    today_str = datetime.date.today().isoformat()
    con = get_db()
    cur = con.cursor()

    cur.execute("SELECT * FROM users WHERE id = ?", (worker_id,))
    worker = cur.fetchone()
    worker_name = worker["name"] if worker else "Field Worker"

    cur.execute("""
        SELECT wa.*, a.name as area_name, a.code as area_code, a.ward, a.households
        FROM worker_assignments wa
        JOIN areas a ON wa.area_id = a.id
        WHERE wa.worker_id = ? AND wa.assigned_date = ?
    """, (worker_id, today_str))
    assigned_areas = [dict(r) for r in cur.fetchall()]

    if not assigned_areas:
        cur.execute("SELECT id as area_id, name as area_name, code as area_code, ward, households, 'Assigned' as status FROM areas LIMIT 2")
        assigned_areas = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM collection_logs WHERE worker_id = ? AND log_date = ?", (worker_id, today_str))
    today_logs = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT COUNT(*) FROM scans WHERE user_id = ? AND created_at >= ?", (worker_id, today_str + " 00:00:00"))
    scans_count = cur.fetchone()[0]

    cur.execute("SELECT * FROM bin_status WHERE worker_id = ? OR fill_level >= 80", (worker_id,))
    bins = [dict(r) for r in cur.fetchall()]
    bins_full_count = sum(1 for b in bins if b["fill_level"] >= 80 or b["status"] in ["Full", "Overflowing", "Damaged"])

    cur.execute("SELECT * FROM daily_reports WHERE worker_id = ? AND report_date = ?", (worker_id, today_str))
    report = cur.fetchone()

    total_time_spent = sum(log["time_spent_mins"] for log in today_logs)
    visited_areas_count = len(today_logs)
    con.close()

    return jsonify({
        "worker_name": worker_name,
        "today_date": today_str,
        "assigned_areas": assigned_areas,
        "total_assigned": max(len(assigned_areas), 2),
        "areas_visited": visited_areas_count,
        "pending_areas": max(0, len(assigned_areas) - visited_areas_count),
        "bins_full_count": bins_full_count,
        "scans_done": scans_count,
        "total_time_spent_mins": total_time_spent,
        "daily_report_submitted": bool(report),
        "daily_report": dict(report) if report else None
    })

@app.route("/api/worker/collection-logs", methods=["GET", "POST"])
@app.route("/api/worker/collection-log", methods=["GET", "POST"])
def worker_collection_logs():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        worker_id   = resolve_worker_id(data.get("worker_id") or request.headers.get("X-User-Id"))
        
        cur.execute("SELECT name FROM users WHERE id = ?", (worker_id,))
        u = cur.fetchone()
        worker_name = u["name"] if u else (data.get("worker_name") or "Field Worker")

        area_name   = data.get("area_name") or data.get("area") or "Hostel Zone A"
        area_id     = data.get("area_id") or "AREA-01"
        log_date    = data.get("log_date") or datetime.date.today().isoformat()
        citizen_ref = data.get("citizen_ref", "")
        sched_time  = data.get("scheduled_time", "08:00")
        start_time  = data.get("start_time", "08:00")
        end_time    = data.get("end_time", "08:45")
        status      = data.get("status", "Collected")
        notes       = data.get("notes", "")

        time_spent = 0
        try:
            t1 = datetime.datetime.strptime(start_time, "%H:%M")
            t2 = datetime.datetime.strptime(end_time, "%H:%M")
            time_spent = max(0, int((t2 - t1).total_seconds() / 60))
        except Exception:
            try:
                time_spent = int(data.get("time_spent_mins", 45))
            except Exception:
                time_spent = 45

        log_id = f"LOG-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO collection_logs (id, worker_id, worker_name, area_id, area_name, log_date, citizen_ref, scheduled_time, start_time, end_time, time_spent_mins, status, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (log_id, worker_id, worker_name, area_id, area_name, log_date, citizen_ref, sched_time, start_time, end_time, time_spent, status, notes, now_ts))
        
        cur.execute("UPDATE worker_assignments SET status = 'Completed' WHERE worker_id = ? AND (area_id = ? OR assigned_date = ?)", (worker_id, area_id, log_date))
        con.commit()
        con.close()
        return jsonify(ok=True, log_id=log_id, message="Collection log saved successfully"), 201

    worker_id = request.args.get("worker_id")
    date_val  = request.args.get("date")
    
    query = "SELECT * FROM collection_logs WHERE 1=1"
    params = []
    if worker_id:
        query += " AND worker_id = ?"
        params.append(resolve_worker_id(worker_id))
    if date_val:
        query += " AND log_date = ?"
        params.append(date_val)
    query += " ORDER BY created_at DESC"

    cur.execute(query, params)
    logs = [dict(r) for r in cur.fetchall()]
    total_time = sum(l["time_spent_mins"] for l in logs)
    avg_time = round(total_time / len(logs), 1) if logs else 0
    con.close()
    return jsonify(logs=logs, total_areas=len(logs), total_time=total_time, avg_time=avg_time)

@app.route("/api/worker/bin-status", methods=["GET", "POST"])
def worker_bin_status():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        worker_id   = resolve_worker_id(data.get("worker_id") or request.headers.get("X-User-Id"))
        area_name   = data.get("area_name") or data.get("area") or "Hostel Zone A"
        area_id     = data.get("area_id") or "AREA-01"
        bin_code    = data.get("bin_code") or data.get("bin_id") or f"BIN-{uuid.uuid4().hex[:4].upper()}"
        waste_type  = (data.get("waste_type") or "wet").lower()
        fill_level  = int(data.get("fill_level") or 50)
        status      = data.get("status") or "Normal"
        log_date    = data.get("log_date") or datetime.date.today().isoformat()

        image_path = None
        if "image" in request.files:
            f = request.files["image"]
            if f and f.filename:
                ext = os.path.splitext(f.filename)[1].lower() or ".jpg"
                fname = f"bin_{int(time.time())}_{uuid.uuid4().hex[:4]}{ext}"
                f.save(os.path.join(UPLOAD_FOLDER, fname))
                image_path = f"/uploads/{fname}"

        bin_id = f"BIN-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO bin_status (id, worker_id, area_id, area_name, bin_code, waste_type, fill_level, status, image_path, log_date, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (bin_id, worker_id, area_id, area_name, bin_code, waste_type, fill_level, status, image_path, log_date, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, bin_id=bin_id, message="Bin status recorded"), 201

    worker_id = request.args.get("worker_id")
    area_id   = request.args.get("area_id")
    query = "SELECT * FROM bin_status WHERE 1=1"
    params = []
    if worker_id:
        query += " AND worker_id = ?"
        params.append(resolve_worker_id(worker_id))
    if area_id and area_id != "all":
        query += " AND area_id = ?"
        params.append(area_id)
    query += " ORDER BY updated_at DESC"

    cur.execute(query, params)
    bins = [dict(r) for r in cur.fetchall()]
    con.close()
    return jsonify(bins=bins)

@app.route("/api/worker/daily-report", methods=["GET", "POST"])
@app.route("/api/worker/daily-reports", methods=["GET", "POST"])
@app.route("/api/admin/reports", methods=["GET"])
def worker_daily_report():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        worker_id   = resolve_worker_id(data.get("worker_id") or request.headers.get("X-User-Id"))
        
        cur.execute("SELECT name FROM users WHERE id = ?", (worker_id,))
        u = cur.fetchone()
        worker_name = u["name"] if u else (data.get("worker_name") or "Field Worker")
        
        report_date = data.get("report_date") or datetime.date.today().isoformat()
        notes       = data.get("notes", "")

        cur.execute("SELECT * FROM daily_reports WHERE worker_id = ? AND report_date = ?", (worker_id, report_date))
        existing = cur.fetchone()
        if existing:
            con.close()
            return jsonify(error="Daily report for today is already submitted and cannot be duplicated."), 409

        cur.execute("SELECT * FROM collection_logs WHERE worker_id = ? AND log_date = ?", (worker_id, report_date))
        logs = [dict(r) for r in cur.fetchall()]

        cur.execute("SELECT COUNT(*) FROM scans WHERE user_id = ? AND created_at >= ?", (worker_id, report_date + " 00:00:00"))
        scans_count = cur.fetchone()[0]

        cur.execute("SELECT * FROM bin_status WHERE worker_id = ? AND log_date = ?", (worker_id, report_date))
        bins = [dict(r) for r in cur.fetchall()]

        total_time = sum(l["time_spent_mins"] for l in logs) if logs else int(data.get("total_time_mins", 60))
        areas_vis  = len(logs) if logs else int(data.get("areas_visited", 2))
        scans_done = scans_count if scans_count > 0 else int(data.get("scans_done", 1))
        collected  = sum(1 for l in logs if l["status"] == "Collected")
        missed     = sum(1 for l in logs if l["status"] == "Missed")
        partial    = sum(1 for l in logs if l["status"] == "Partially collected")
        bins_att   = sum(1 for b in bins if b["fill_level"] >= 80 or b["status"] in ["Full", "Overflowing", "Damaged"])

        summary_json = json.dumps({
            "logs": logs,
            "bins": bins,
            "areas_covered": list(set(l["area_name"] for l in logs)) if logs else ["Campus Area"]
        })

        report_id = f"REP-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO daily_reports (id, worker_id, worker_name, report_date, areas_visited, total_time_mins, collected_count, missed_count, partial_count, scans_count, bins_attention, summary_json, notes, status, submitted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Submitted', ?)
        """, (report_id, worker_id, worker_name, report_date, areas_vis, total_time, collected, missed, partial, scans_done, bins_att, summary_json, notes, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, report_id=report_id, message="Daily report submitted to Admin successfully!"), 201

    worker_id = request.args.get("worker_id")
    date_val  = request.args.get("date")
    query = "SELECT * FROM daily_reports WHERE 1=1"
    params = []
    if worker_id:
        query += " AND worker_id = ?"
        params.append(resolve_worker_id(worker_id))
    if date_val:
        query += " AND report_date = ?"
        params.append(date_val)
    query += " ORDER BY report_date DESC"

    cur.execute(query, params)
    raw_reports = cur.fetchall()
    con.close()

    formatted_reports = []
    for r in raw_reports:
        d = dict(r)
        d["scans_done"] = d["scans_count"]
        formatted_reports.append(d)

    return jsonify(reports=formatted_reports, count=len(formatted_reports))

# -------------------------------------------------------
# COMPLAINTS ENDPOINTS (Citizen + Worker + Admin)
# -------------------------------------------------------
@app.route("/api/complaints", methods=["GET", "POST", "PATCH"])
def handle_complaints():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        source_role = data.get("source_role") or request.headers.get("X-Role") or "citizen"
        user_id     = data.get("user_id") or request.headers.get("X-User-Id") or "101"
        if source_role == "worker":
            user_id = resolve_worker_id(user_id)
        
        cur.execute("SELECT name FROM users WHERE id = ?", (user_id,))
        u = cur.fetchone()
        user_name   = u["name"] if u else (data.get("user_name") or ("Worker " + user_id if source_role == "worker" else "Citizen " + user_id))

        category    = data.get("category") or "Other"
        target_worker = data.get("target_worker") or ""
        area_name   = data.get("area_name") or data.get("area") or ""
        area_id     = data.get("area_id") or ""
        description = data.get("description") or ""

        if not description or len(description.strip()) < 3:
            return jsonify(error="Please provide a valid complaint description (min 3 characters)"), 400

        image_path = None
        if "image" in request.files:
            f = request.files["image"]
            if f and f.filename:
                ext = os.path.splitext(f.filename)[1].lower() or ".jpg"
                fname = f"cmp_{int(time.time())}_{uuid.uuid4().hex[:4]}{ext}"
                f.save(os.path.join(UPLOAD_FOLDER, fname))
                image_path = f"/uploads/{fname}"

        cmp_id = f"CMP-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO complaints (id, source_role, user_id, user_name, category, target_worker, area_id, area_name, description, image_path, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Open', ?, ?)
        """, (cmp_id, source_role, user_id, user_name, category, target_worker, area_id, area_name, description, image_path, now_ts, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, complaint_id=cmp_id, message="Complaint registered successfully"), 201

    if request.method == "PATCH":
        data = request.get_json(silent=True) or {}
        cmp_id = data.get("id")
        status = data.get("status")
        reply  = data.get("admin_reply")
        notes  = data.get("internal_notes")

        if not cmp_id:
            return jsonify(error="Complaint ID required"), 400

        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            UPDATE complaints
            SET status = COALESCE(?, status),
                admin_reply = COALESCE(?, admin_reply),
                internal_notes = COALESCE(?, internal_notes),
                updated_at = ?
            WHERE id = ?
        """, (status, reply, notes, now_ts, cmp_id))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Complaint updated successfully")

    req_role = request.headers.get("X-Role", "").lower()
    req_user = request.headers.get("X-User-Id", "")

    role_filter = request.args.get("role")
    user_id     = request.args.get("user_id")
    status      = request.args.get("status")

    query = "SELECT * FROM complaints WHERE 1=1"
    params = []

    # Enforce role isolation
    if req_role == "citizen" and req_user:
        query += " AND user_id = ? AND source_role = 'citizen'"
        params.append(req_user)
    elif req_role == "worker" and req_user:
        query += " AND user_id = ? AND source_role = 'worker'"
        params.append(resolve_worker_id(req_user))

    if role_filter and role_filter != "all":
        query += " AND source_role = ?"
        params.append(role_filter)
    if user_id:
        query += " AND user_id = ?"
        params.append(user_id)
    if status and status != "all":
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC"

    cur.execute(query, params)
    raw_complaints = cur.fetchall()
    con.close()

    formatted_complaints = []
    for r in raw_complaints:
        d = dict(r)
        d["raised_by_role"] = d["source_role"]
        try:
            dt = datetime.datetime.strptime(d["created_at"], "%Y-%m-%d %H:%M:%S")
            d["ts"] = int(dt.timestamp())
        except Exception:
            d["ts"] = int(time.time())
        formatted_complaints.append(d)

    return jsonify(complaints=formatted_complaints)

# -------------------------------------------------------
# MESSAGES / CONTACT ENDPOINTS
# -------------------------------------------------------
@app.route("/api/contact", methods=["GET", "POST"])
@app.route("/api/messages", methods=["GET", "POST"])
def handle_messages():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(silent=True) or {} if request.is_json else request.form
        thread_id   = data.get("thread_id") or f"TH-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        sender_role = data.get("sender_role") or request.headers.get("X-Role") or "citizen"
        sender_id   = data.get("sender_id") or request.headers.get("X-User-Id") or "101"
        if sender_role == "worker":
            sender_id = resolve_worker_id(sender_id)

        cur.execute("SELECT name FROM users WHERE id = ?", (sender_id,))
        u = cur.fetchone()
        sender_name = u["name"] if u else (data.get("sender_name") or data.get("name") or "User " + sender_id)

        subject     = data.get("subject", "General Enquiry")
        message     = data.get("message", "")

        if not message or len(message.strip()) < 3:
            return jsonify(error="Message cannot be empty (min 3 characters)"), 400

        msg_id = f"MSG-{int(time.time())}-{uuid.uuid4().hex[:4].upper()}"
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO messages (id, thread_id, sender_role, sender_id, sender_name, subject, message, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Open', ?)
        """, (msg_id, thread_id, sender_role, sender_id, sender_name, subject, message, now_ts))
        
        # Also store into legacy contact_messages table if applicable
        email = data.get("email") or f"{sender_id}@ecosort.local"
        cur.execute("""
            INSERT INTO contact_messages (name, email, phone, subject, message, ts)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (sender_name, email, data.get("phone"), subject, message, int(time.time())))

        con.commit()
        con.close()
        return jsonify(ok=True, message_id=msg_id, thread_id=thread_id, message="Message sent"), 201

    user_id = request.args.get("user_id") or request.headers.get("X-User-Id")
    req_role = request.headers.get("X-Role", "").lower()
    thread_id = request.args.get("thread_id")

    query = "SELECT * FROM messages WHERE 1=1"
    params = []

    if req_role in ["citizen", "worker"] and user_id:
        uid = resolve_worker_id(user_id) if req_role == "worker" else user_id
        query += " AND (sender_id = ? OR thread_id IN (SELECT DISTINCT thread_id FROM messages WHERE sender_id = ?))"
        params.extend([uid, uid])
    elif user_id and req_role != "admin":
        query += " AND sender_id = ?"
        params.append(user_id)

    if thread_id:
        query += " AND thread_id = ?"
        params.append(thread_id)
    query += " ORDER BY created_at ASC"

    cur.execute(query, params)
    raw_messages = cur.fetchall()
    con.close()

    formatted_messages = []
    for r in raw_messages:
        d = dict(r)
        d["role"] = d["sender_role"]
        d["name"] = d["sender_name"]
        formatted_messages.append(d)

    return jsonify(messages=formatted_messages, count=len(formatted_messages))

# -------------------------------------------------------
# ADMIN MODULE ENDPOINTS (Dashboard stats, Reports, CRUD)
# -------------------------------------------------------
@app.route("/api/admin/dashboard-stats", methods=["GET"])
def admin_dashboard_stats():
    today_str = datetime.date.today().isoformat()
    con = get_db()
    cur = con.cursor()

    cur.execute("SELECT COUNT(DISTINCT worker_id) FROM daily_reports WHERE report_date = ?", (today_str,))
    submitted_reports_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM users WHERE role = 'worker'")
    total_workers_count = cur.fetchone()[0]
    missing_reports_count = max(0, total_workers_count - submitted_reports_count)

    cur.execute("SELECT COUNT(*) FROM scans WHERE created_at >= ?", (today_str + " 00:00:00",))
    total_scans_today = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM scans WHERE source_role = 'citizen' AND created_at >= ?", (today_str + " 00:00:00",))
    citizen_scans_today = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM scans WHERE source_role = 'worker' AND created_at >= ?", (today_str + " 00:00:00",))
    worker_scans_today = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'")
    open_complaints = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM bin_status WHERE fill_level >= 80 OR status IN ('Full', 'Overflowing', 'Damaged')")
    bins_full = cur.fetchone()[0]

    cur.execute("SELECT AVG(time_spent_mins) FROM collection_logs WHERE log_date = ?", (today_str,))
    avg_coll_time = cur.fetchone()[0]
    avg_coll_time = round(avg_coll_time, 1) if avg_coll_time else 55.0

    cur.execute("SELECT category, COUNT(*) as count FROM scans GROUP BY category")
    cat_rows = cur.fetchall()
    category_distribution = { "wet": 0, "dry": 0, "hazardous": 0, "ewaste": 0 }
    for row in cat_rows:
        if row["category"] in category_distribution:
            category_distribution[row["category"]] = row["count"]

    cur.execute("SELECT source_role, COUNT(*) as count FROM scans GROUP BY source_role")
    role_distribution = { r["source_role"]: r["count"] for r in cur.fetchall() }

    cur.execute("SELECT status, COUNT(*) as count FROM complaints GROUP BY status")
    complaints_status = { r["status"]: r["count"] for r in cur.fetchall() }

    cur.execute("""
        SELECT u.id, u.name, u.phone, a.name as assigned_area
        FROM users u
        LEFT JOIN worker_assignments wa ON u.id = wa.worker_id AND wa.assigned_date = ?
        LEFT JOIN areas a ON wa.area_id = a.id
        WHERE u.role = 'worker' AND u.id NOT IN (SELECT worker_id FROM daily_reports WHERE report_date = ?)
    """, (today_str, today_str))
    missing_workers = [dict(r) for r in cur.fetchall()]

    con.close()
    return jsonify({
        "reports_submitted_today": submitted_reports_count,
        "reports_today": submitted_reports_count,
        "workers_not_submitted": missing_reports_count,
        "total_workers": total_workers_count,
        "total_scans_today": total_scans_today,
        "scans_today": total_scans_today,
        "citizen_scans_today": citizen_scans_today,
        "worker_scans_today": worker_scans_today,
        "open_complaints": open_complaints,
        "bins_full_count": bins_full,
        "bins_full": bins_full,
        "avg_collection_time": avg_coll_time,
        "category_distribution": category_distribution,
        "role_distribution": role_distribution,
        "complaints_status": complaints_status,
        "missing_workers": missing_workers
    })

@app.route("/api/admin/daily-reports/<report_id>", methods=["GET", "PATCH"])
def admin_report_detail(report_id):
    con = get_db()
    cur = con.cursor()

    if request.method == "PATCH":
        data = request.get_json(force=True, silent=True) or {}
        remarks = data.get("admin_remarks", "Report verified by sanitation officer.")
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            UPDATE daily_reports
            SET status = 'Reviewed',
                admin_remarks = ?,
                reviewed_at = ?
            WHERE id = ?
        """, (remarks, now_ts, report_id))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Report marked as reviewed.")

    cur.execute("SELECT * FROM daily_reports WHERE id = ?", (report_id,))
    row = cur.fetchone()
    con.close()
    if not row:
        return jsonify(error="Report not found"), 404
    return jsonify(dict(row))

@app.route("/api/admin/workers", methods=["GET", "POST", "PUT", "DELETE"])
def admin_workers_crud():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        worker_id = data.get("id") or f"W{int(time.time()) % 1000}"
        name = data.get("name")
        pin = data.get("pin") or "1234"
        phone = data.get("phone") or ""
        area_id = data.get("area_id") or ""
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("INSERT INTO users (id, name, role, pin_or_pwd, phone, area_id, created_at) VALUES (?, ?, 'worker', ?, ?, ?, ?)",
                    (worker_id, name, pin, phone, area_id, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Worker added successfully", worker_id=worker_id), 201

    if request.method == "DELETE":
        worker_id = request.args.get("id")
        cur.execute("DELETE FROM users WHERE id = ? AND role = 'worker'", (worker_id,))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Worker deleted successfully")

    cur.execute("""
        SELECT u.*, a.name as area_name,
               (SELECT COUNT(*) FROM scans WHERE user_id = u.id) as scans_count,
               (SELECT COUNT(*) FROM collection_logs WHERE worker_id = u.id) as logs_count
        FROM users u
        LEFT JOIN areas a ON u.area_id = a.id
        WHERE u.role = 'worker'
    """)
    workers = [dict(r) for r in cur.fetchall()]
    con.close()
    return jsonify(workers=workers)

@app.route("/api/admin/areas", methods=["GET", "POST", "PUT", "DELETE"])
def admin_areas_crud():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        area_id = data.get("id") or f"AREA-{uuid.uuid4().hex[:4].upper()}"
        name = data.get("name")
        code = data.get("code") or "KEC-XX"
        ward = data.get("ward") or "Ward 1"
        desc = data.get("description") or ""
        households = int(data.get("households") or 50)
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("INSERT INTO areas (id, name, code, ward, description, households, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (area_id, name, code, ward, desc, households, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Area added successfully", area_id=area_id), 201

    if request.method == "DELETE":
        area_id = request.args.get("id")
        cur.execute("DELETE FROM areas WHERE id = ?", (area_id,))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Area deleted successfully")

    cur.execute("SELECT * FROM areas ORDER BY name ASC")
    areas = [dict(r) for r in cur.fetchall()]
    con.close()
    return jsonify(areas=areas)

@app.route("/api/admin/assignments", methods=["GET", "POST"])
def admin_assignments_crud():
    con = get_db()
    cur = con.cursor()

    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        worker_id = data.get("worker_id")
        area_id   = data.get("area_id")
        date_val  = data.get("date") or datetime.date.today().isoformat()
        shift     = data.get("shift") or "Morning (07:00 - 12:00)"
        asgn_id   = str(uuid.uuid4())
        now_ts    = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO worker_assignments (id, worker_id, area_id, assigned_date, shift, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'Assigned', ?)
        """, (asgn_id, worker_id, area_id, date_val, shift, now_ts))
        con.commit()
        con.close()
        return jsonify(ok=True, message="Assignment created successfully"), 201

    cur.execute("""
        SELECT wa.*, u.name as worker_name, a.name as area_name, a.code as area_code
        FROM worker_assignments wa
        JOIN users u ON wa.worker_id = u.id
        JOIN areas a ON wa.area_id = a.id
        ORDER BY wa.assigned_date DESC
    """)
    assignments = [dict(r) for r in cur.fetchall()]
    con.close()
    return jsonify(assignments=assignments)

# -------------------------------------------------------
# STATIC UPLOAD FILES SERVING
# -------------------------------------------------------
@app.route("/uploads/<path:filename>")
def serve_uploads(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

# -------------------------------------------------------
# ROUTING & PAGE SERVING WITH ROLE GUARDS
# -------------------------------------------------------

@app.route("/")
def home():
    return send_from_directory(BASE, "index.html")

@app.route("/citizen/home")
def citizen_home_route():
    return send_from_directory(BASE, "citizen-home.html")

@app.route("/worker/dashboard")
def worker_dashboard_route():
    return send_from_directory(BASE, "worker-dashboard.html")

@app.route("/admin/dashboard")
def admin_dashboard_route():
    return send_from_directory(BASE, "admin-dashboard.html")

@app.route("/<path:name>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
def pages(name):
    if name.startswith("api/"):
        return jsonify(error="Not found"), 404
    if not name.endswith(".html"):
        name += ".html"
    if os.path.exists(os.path.join(BASE, name)):
        return send_from_directory(BASE, name)
    return "Not found", 404

if __name__ == "__main__":
    app.run(port=5000, debug=False)