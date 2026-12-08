import os
import json
import sqlite3
import datetime
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "ecosort.db")

def test_worker_storage():
    print("=" * 60)
    print("EcoSort Worker Data Storage & Admin Visibility Verification")
    print("=" * 60)
    
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    
    test_run_id = uuid.uuid4().hex[:6].upper()
    now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today_str = datetime.date.today().isoformat()
    
    worker_id = "W101"
    worker_name = "Ravi Kumar (Test Worker)"
    area_id = "AREA-01"
    area_name = "Hostel Zone A - Ganga Block"
    
    print(f"\n[*] Using Test Run ID: {test_run_id}, Timestamp: {now_ts}")
    
    # 1. Test Scan Storage
    scan_id = f"TEST-SCN-{test_run_id}"
    cur.execute("""
        INSERT INTO scans (id, source_role, user_id, user_name, area_id, area_name, citizen_ref, category, confidence, image_path, notes, created_at)
        VALUES (?, 'worker', ?, ?, ?, ?, 'House-101', 'wet', 95.8, '/uploads/sample.jpg', 'Test scan record', ?)
    """, (scan_id, worker_id, worker_name, area_id, area_name, now_ts))
    print(f"  [+] Inserted Worker Scan: {scan_id}")

    # 2. Test Collection Log Storage
    log_id = f"TEST-LOG-{test_run_id}"
    cur.execute("""
        INSERT INTO collection_logs (id, worker_id, worker_name, area_id, area_name, log_date, citizen_ref, scheduled_time, start_time, end_time, time_spent_mins, status, notes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'House-101', '08:00', '08:15', '09:00', 45, 'Collected', 'Test collection log', ?)
    """, (log_id, worker_id, worker_name, area_id, area_name, today_str, now_ts))
    print(f"  [+] Inserted Collection Log: {log_id}")

    # 3. Test Bin Status Storage
    bin_id = f"TEST-BIN-{test_run_id}"
    cur.execute("""
        INSERT INTO bin_status (id, worker_id, area_id, area_name, bin_code, waste_type, fill_level, status, image_path, log_date, updated_at)
        VALUES (?, ?, ?, ?, 'BIN-HA-99', 'dry', 85, 'Almost Full', NULL, ?, ?)
    """, (bin_id, worker_id, area_id, area_name, today_str, now_ts))
    print(f"  [+] Inserted Bin Status: {bin_id}")

    # 4. Test Daily Report Storage
    report_id = f"TEST-REP-{test_run_id}"
    summary_json = json.dumps({"test": True, "run_id": test_run_id})
    cur.execute("""
        INSERT INTO daily_reports (id, worker_id, worker_name, report_date, areas_visited, total_time_mins, collected_count, missed_count, partial_count, scans_count, bins_attention, summary_json, notes, status, submitted_at)
        VALUES (?, ?, ?, ?, 1, 45, 1, 0, 0, 1, 1, ?, 'Test end-of-day report', 'Submitted', ?)
    """, (report_id, worker_id, worker_name, today_str, summary_json, now_ts))
    print(f"  [+] Inserted Daily Report: {report_id}")

    # 5. Test Complaint Storage
    cmp_id = f"TEST-CMP-{test_run_id}"
    cur.execute("""
        INSERT INTO complaints (id, source_role, user_id, user_name, category, target_worker, area_id, area_name, description, image_path, status, created_at, updated_at)
        VALUES (?, 'worker', ?, ?, 'Safety Risk', NULL, ?, ?, 'Test worker complaint regarding blocked route', NULL, 'Open', ?, ?)
    """, (cmp_id, worker_id, worker_name, area_id, area_name, now_ts, now_ts))
    print(f"  [+] Inserted Worker Complaint: {cmp_id}")

    # Commit transactions
    con.commit()
    print("\n[*] Commit successful. Verifying retrieval (Admin Visibility)...")

    # Verification: Read back each record
    cur.execute("SELECT * FROM scans WHERE id = ?", (scan_id,))
    s = cur.fetchone()
    assert s is not None and s["source_role"] == "worker", "Scan record verification failed!"
    print(f"  [OK] Scan verified: {s['id']} | Role: {s['source_role']} | Cat: {s['category']} | Conf: {s['confidence']}%")

    cur.execute("SELECT * FROM collection_logs WHERE id = ?", (log_id,))
    l = cur.fetchone()
    assert l is not None and l["time_spent_mins"] == 45, "Collection log verification failed!"
    print(f"  [OK] Collection log verified: {l['id']} | Status: {l['status']} | Time: {l['time_spent_mins']} mins")

    cur.execute("SELECT * FROM bin_status WHERE id = ?", (bin_id,))
    b = cur.fetchone()
    assert b is not None and b["fill_level"] == 85, "Bin status verification failed!"
    print(f"  [OK] Bin status verified: {b['id']} | Code: {b['bin_code']} | Fill: {b['fill_level']}%")

    cur.execute("SELECT * FROM daily_reports WHERE id = ?", (report_id,))
    r = cur.fetchone()
    assert r is not None and r["status"] == "Submitted", "Daily report verification failed!"
    print(f"  [OK] Daily report verified: {r['id']} | Worker: {r['worker_name']} | Status: {r['status']}")

    cur.execute("SELECT * FROM complaints WHERE id = ?", (cmp_id,))
    c = cur.fetchone()
    assert c is not None and c["source_role"] == "worker", "Complaint verification failed!"
    print(f"  [OK] Complaint verified: {c['id']} | Role: {c['source_role']} | Status: {c['status']}")

    con.close()
    print("\n" + "=" * 60)
    print("ALL WORKER STORAGE & RETRIEVAL CHECKS PASSED!")
    print("=" * 60)

if __name__ == "__main__":
    test_worker_storage()
