import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from PIL import Image
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analysis
import scout
import web_server as web


class WebsiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = np.random.default_rng(42).integers(0, 255, (130, 180, 3), dtype=np.uint8)
        output = io.BytesIO()
        Image.fromarray(data).save(output, "JPEG")
        cls.photo = output.getvalue()
        cls.primary = hashlib.sha256(
            (scout.ROOT / "model/field.joblib").read_bytes()
        ).hexdigest()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = patch.object(scout, "DB", Path(self.temp.name) / "journal.db")
        self.db.start()
        web.DRAFTS.clear()
        self.client = TestClient(web.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        web.DRAFTS.clear()
        self.db.stop()
        self.temp.cleanup()

    def draft(self):
        response = self.client.post(
            "/api/drafts", files={"file": ("leaf.jpg", self.photo, "image/jpeg")}
        )
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def saved(self, draft=None):
        d = draft or self.draft()
        body = {
            "draft_id": d["id"],
            "request_key": str(uuid4()),
            "lat": 55.75,
            "lon": 37.61,
            "note": "Тест API",
        }
        response = self.client.post("/api/inspections", json=body)
        self.assertEqual(200, response.status_code, response.text)
        return response.json(), body

    def test_primary_model_and_unchanged_files(self):
        h = self.client.get("/api/health").json()
        self.assertTrue(h["ready"])
        self.assertEqual("primary", h["model"])
        self.assertEqual(self.primary[:12], h["version"])
        d = self.draft()
        image, _ = web.prepare(self.photo)
        expected = analysis.analyze(image)
        self.assertEqual(expected["state"], d["state"])
        self.assertEqual(expected["version"], d["version"])
        if expected["prediction"]:
            self.assertEqual(list(expected["prediction"]), d["prediction"])
        self.assertEqual(
            self.primary,
            hashlib.sha256(
                (scout.ROOT / "model/field.joblib").read_bytes()
            ).hexdigest(),
        )

    def test_save_reload_and_retry(self):
        row, body = self.saved()
        self.assertEqual("unassigned", row["field_id"])
        self.assertEqual(1, len(self.client.get("/api/inspections").json()))
        web.DRAFTS.clear()  # A retry remains safe after a draft expires.
        duplicate = self.client.post("/api/inspections", json=body).json()
        self.assertEqual(row["id"], duplicate["id"])
        photo = self.client.get(row["photo_url"])
        self.assertEqual("image/jpeg", photo.headers["content-type"])
        self.assertEqual("no-store", photo.headers["cache-control"])
        self.assertTrue(photo.content.startswith(b"\xff\xd8"))

    def test_server_owns_prediction_and_input_validation(self):
        d = self.draft()
        body = {
            "draft_id": d["id"],
            "request_key": str(uuid4()),
            "lat": 0,
            "lon": 0,
            "prediction": ["late", 1],
        }
        self.assertEqual(
            422, self.client.post("/api/inspections", json=body).status_code
        )
        del body["prediction"]
        body["lat"] = True
        self.assertEqual(
            422, self.client.post("/api/inspections", json=body).status_code
        )
        body["lat"] = 91
        self.assertEqual(
            422, self.client.post("/api/inspections", json=body).status_code
        )
        self.assertEqual(
            422,
            self.client.post(
                "/api/drafts", files={"file": ("bad.jpg", b"bad", "image/jpeg")}
            ).status_code,
        )
        self.assertEqual(
            413,
            self.client.post(
                "/api/drafts",
                files={"file": ("big.jpg", b"x" * (web.MAX_UPLOAD + 1), "image/jpeg")},
            ).status_code,
        )
        self.assertEqual(
            403,
            self.client.post(
                "/api/drafts",
                files={"file": ("leaf.jpg", self.photo)},
                headers={"Origin": "https://example.org"},
            ).status_code,
        )

    def test_review_conflict_history_and_optional_note(self):
        row, _ = self.saved()
        body = {"status": "reviewed", "conclusion": "other", "note": "", "revision": 0}
        r = self.client.post(f"/api/inspections/{row['id']}/review", json=body)
        self.assertEqual(200, r.status_code, r.text)
        self.assertEqual("other", r.json()["confirmed_label"])
        self.assertEqual(
            409,
            self.client.post(
                f"/api/inspections/{row['id']}/review", json=body
            ).status_code,
        )
        self.assertEqual(
            1, len(self.client.get(f"/api/inspections/{row['id']}/history").json())
        )

    def test_crop_and_restore_full_photo(self):
        d = self.draft()
        for box in ([0, 0, 500, 500], [0, 0, 10, 10], [False, 0, 100, 100]):
            self.assertEqual(
                422,
                self.client.post(
                    f"/api/drafts/{d['id']}/crop", json={"box": box}
                ).status_code,
            )
        crop = self.client.post(
            f"/api/drafts/{d['id']}/crop", json={"box": [0, 0, 100, 100]}
        ).json()
        row, _ = self.saved(crop)
        self.assertEqual([0, 0, 100, 100], row["crop_box"])
        before = self.client.get(row["photo_url"]).content
        restored = self.client.post(
            f"/api/inspections/{row['id']}/crop",
            json={"box": None, "revision": row["revision"]},
        )
        self.assertEqual(200, restored.status_code, restored.text)
        self.assertIsNone(restored.json()["crop_box"])
        self.assertEqual(before, self.client.get(row["photo_url"]).content)
        with scout.database() as db:
            self.assertEqual(
                1, db.execute("SELECT count(*) FROM analysis_events").fetchone()[0]
            )

    def test_repeat_and_metrics(self):
        row, _ = self.saved()
        d = self.draft()
        body = {
            "draft_id": d["id"],
            "request_key": str(uuid4()),
            "lat": row["lat"],
            "lon": row["lon"],
            "parent_id": row["id"],
        }
        repeat = self.client.post("/api/inspections", json=body)
        self.assertEqual(200, repeat.status_code, repeat.text)
        self.assertEqual(row["id"], repeat.json()["parent_id"])
        self.assertEqual(
            json.loads((scout.ROOT / "model/field_metrics.json").read_text()),
            self.client.get("/api/metrics").json(),
        )
        self.assertIn("Тест API", self.client.get("/api/export.csv").text)
        self.assertEqual(200, self.client.get("/").status_code)
        self.assertEqual(200, self.client.get("/assets/app.js").status_code)

    def test_delete_preserves_repeat_and_never_reuses_id(self):
        d = self.draft()
        crop = self.client.post(
            f"/api/drafts/{d['id']}/crop", json={"box": [0, 0, 100, 100]}
        ).json()
        parent, _ = self.saved(crop)
        parent = self.client.post(
            f"/api/inspections/{parent['id']}/review",
            json={
                "status": "reviewed",
                "conclusion": "healthy",
                "revision": parent["revision"],
            },
        ).json()
        parent = self.client.post(
            f"/api/inspections/{parent['id']}/crop",
            json={"box": None, "revision": parent["revision"]},
        ).json()
        body = {
            "draft_id": d["id"],
            "request_key": str(uuid4()),
            "lat": parent["lat"],
            "lon": parent["lon"],
            "parent_id": parent["id"],
        }
        child = self.client.post("/api/inspections", json=body).json()
        url = f"/api/inspections/{parent['id']}?revision={parent['revision']}"
        self.assertEqual(204, self.client.delete(url).status_code)
        rows = self.client.get("/api/inspections").json()
        self.assertEqual([child["id"]], [r["id"] for r in rows])
        self.assertIsNone(rows[0]["parent_id"])
        self.assertEqual(child["revision"] + 1, rows[0]["revision"])
        self.assertEqual(200, self.client.get(child["photo_url"]).status_code)
        self.assertEqual(404, self.client.get(parent["photo_url"]).status_code)
        self.assertEqual(
            404, self.client.get(f"/api/inspections/{parent['id']}/history").status_code
        )
        with scout.database() as db:
            for table in ("inspection_areas", "review_events", "analysis_events"):
                self.assertEqual(
                    0,
                    db.execute(
                        f"SELECT count(*) FROM {table} WHERE inspection_id=?",
                        (parent["id"],),
                    ).fetchone()[0],
                )
            self.assertEqual([], db.execute("PRAGMA foreign_key_check").fetchall())
        self.assertEqual(
            204,
            self.client.delete(
                f"/api/inspections/{child['id']}?revision={rows[0]['revision']}"
            ).status_code,
        )
        again, _ = self.saved()
        self.assertGreater(again["id"], child["id"])
        self.assertEqual(404, self.client.delete(url).status_code)

    def test_delete_rejects_stale_revision_and_cross_origin(self):
        row, _ = self.saved()
        updated = self.client.post(
            f"/api/inspections/{row['id']}/review",
            json={"status": "repeat", "revision": row["revision"]},
        ).json()
        url = f"/api/inspections/{row['id']}"
        self.assertEqual(422, self.client.delete(url).status_code)
        self.assertEqual(409, self.client.delete(url + "?revision=0").status_code)
        self.assertEqual(
            403,
            self.client.delete(
                url + f"?revision={updated['revision']}",
                headers={"Origin": "https://example.org"},
            ).status_code,
        )
        self.assertEqual(1, len(self.client.get("/api/inspections").json()))
        self.assertEqual(1, len(self.client.get(url + "/history").json()))
        self.assertEqual(200, self.client.get(row["photo_url"]).status_code)


if __name__ == "__main__":
    unittest.main()
