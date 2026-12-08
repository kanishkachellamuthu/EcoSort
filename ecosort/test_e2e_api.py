import os
import io
import json
import time
import datetime
import unittest
from app import app, get_db

class TestEcoSortE2E(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_01_health_endpoint(self):
        print("\n--- Testing 1: GET /api/health ---")
        res = self.client.get("/api/health")
        data = res.get_json()
        print("Health response:", data)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(data.get("model_loaded"))
        self.assertEqual(data.get("output_classes_count"), 4)

    def test_02_predict_and_scan_citizen(self):
        print("\n--- Testing 2: POST /predict (Citizen Scan) ---")
        sample_img_path = os.path.join(os.path.dirname(__file__), "sample_test.jpg")
        with open(sample_img_path, "rb") as f:
            img_bytes = f.read()

        data = {
            "image": (io.BytesIO(img_bytes), "waste.jpg"),
            "source_role": "citizen",
            "user_id": "101",
            "notes": "E2E Citizen Scan Test"
        }
        res = self.client.post("/predict", data=data, content_type="multipart/form-data", headers={"X-Role": "citizen", "X-User-Id": "101"})
        json_data = res.get_json()
        print("Citizen Predict response:", json_data)
        self.assertEqual(res.status_code, 200)
        self.assertIn("bin", json_data)
        self.assertIn("confidence", json_data)
        self.assertIn("scan_id", json_data)

    def test_03_predict_and_scan_worker(self):
        print("\n--- Testing 3: POST /predict (Worker Scan with Area Details) ---")
        sample_img_path = os.path.join(os.path.dirname(__file__), "sample_test.jpg")
        with open(sample_img_path, "rb") as f:
            img_bytes = f.read()

        data = {
            "image": (io.BytesIO(img_bytes), "worker_waste.jpg"),
            "source_role": "worker",
            "user_id": "W101",
            "area": "Hostel Zone A - Ganga Block",
            "citizen_ref": "Block A Qtr 101",
            "notes": "Doubt assist scan by worker"
        }
        res = self.client.post("/predict", data=data, content_type="multipart/form-data", headers={"X-Role": "worker", "X-User-Id": "W101"})
        json_data = res.get_json()
        print("Worker Predict response:", json_data)
        self.assertEqual(res.status_code, 200)
        self.assertIn("scan_id", json_data)

    def test_04_worker_collection_log(self):
        print("\n--- Testing 4: POST /api/worker/collection-log ---")
        payload = {
            "worker_id": "W101",
            "area": "Hostel Zone A - Ganga Block",
            "start_time": "08:15",
            "end_time": "09:00",
            "status": "Collected",
            "notes": "Route cleared cleanly"
        }
        res = self.client.post("/api/worker/collection-log", json=payload, headers={"X-Role": "worker", "X-User-Id": "W101"})
        data = res.get_json()
        print("Collection log response:", data)
        self.assertEqual(res.status_code, 201)
        self.assertTrue(data.get("ok"))

    def test_05_worker_bin_status(self):
        print("\n--- Testing 5: POST /api/worker/bin-status ---")
        payload = {
            "worker_id": "W101",
            "area": "Hostel Zone A - Ganga Block",
            "bin_id": "BIN-TEST-01",
            "waste_type": "wet",
            "fill_level": 75,
            "status": "Almost Full"
        }
        res = self.client.post("/api/worker/bin-status", json=payload, headers={"X-Role": "worker", "X-User-Id": "W101"})
        data = res.get_json()
        print("Bin status response:", data)
        self.assertEqual(res.status_code, 201)
        self.assertTrue(data.get("ok"))

    def test_06_worker_daily_report(self):
        print("\n--- Testing 6: POST /api/worker/daily-report & GET /api/admin/reports ---")
        unique_day = (datetime.date.today() + datetime.timedelta(days=int(time.time()) % 1000 + 10)).isoformat()
        payload = {
            "worker_id": "W101",
            "report_date": unique_day,
            "areas_visited": 3,
            "scans_done": 4,
            "notes": "Completed daily shift on time."
        }
        res = self.client.post("/api/worker/daily-report", json=payload, headers={"X-Role": "worker", "X-User-Id": "W101"})
        data = res.get_json()
        print("Daily report submission response:", data)
        self.assertEqual(res.status_code, 201)

        # Verify Admin can see this report via /api/admin/reports
        res_admin = self.client.get("/api/admin/reports", headers={"X-Role": "admin", "X-User-Id": "admin@kec"})
        admin_data = res_admin.get_json()
        self.assertEqual(res_admin.status_code, 200)
        self.assertGreater(len(admin_data.get("reports", [])), 0)
        print(f"Admin saw {len(admin_data['reports'])} reports successfully.")

    def test_07_complaints_flow(self):
        print("\n--- Testing 7: Complaints Flow (Worker & Citizen -> Admin) ---")
        # Worker complaint
        payload = {
            "source_role": "worker",
            "user_id": "W101",
            "category": "Blocked Access",
            "area": "Hostel Zone A",
            "description": "Vehicle parked in front of collection bin at Mess 2."
        }
        res = self.client.post("/api/complaints", json=payload, headers={"X-Role": "worker", "X-User-Id": "W101"})
        self.assertEqual(res.status_code, 201)
        print("Worker complaint created:", res.get_json())

        # Admin fetches complaints
        res_admin = self.client.get("/api/complaints", headers={"X-Role": "admin", "X-User-Id": "admin@kec"})
        self.assertEqual(res_admin.status_code, 200)
        complaints = res_admin.get_json().get("complaints", [])
        self.assertGreater(len(complaints), 0)
        print(f"Admin fetched {len(complaints)} complaints.")

    def test_08_admin_scans_and_stats(self):
        print("\n--- Testing 8: Admin Scans & Dashboard Stats ---")
        # Scans table
        res_scans = self.client.get("/api/admin/scans", headers={"X-Role": "admin", "X-User-Id": "admin@kec"})
        self.assertEqual(res_scans.status_code, 200)
        scans = res_scans.get_json().get("scans", [])
        self.assertGreater(len(scans), 0)
        # Verify role badges
        has_citizen = any(s.get("source_role") == "citizen" for s in scans)
        has_worker  = any(s.get("source_role") == "worker" for s in scans)
        print(f"Scans in Admin table: {len(scans)} (Has Citizen: {has_citizen}, Has Worker: {has_worker})")
        self.assertTrue(has_citizen and has_worker)

        # Dashboard stats
        res_stats = self.client.get("/api/admin/dashboard-stats", headers={"X-Role": "admin", "X-User-Id": "admin@kec"})
        self.assertEqual(res_stats.status_code, 200)
        stats = res_stats.get_json()
        print("Admin Dashboard Stats:", stats)
        self.assertIn("reports_today", stats)
        self.assertIn("scans_today", stats)
        self.assertIn("category_distribution", stats)
        self.assertIn("role_distribution", stats)

if __name__ == "__main__":
    unittest.main()
