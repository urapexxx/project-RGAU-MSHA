import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analysis
import scout


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = patch.object(scout, "DB", Path(self.temp.name) / "data.db")
        self.db.start()
        buffer = io.BytesIO()
        Image.new("RGB", (100, 80), (30, 140, 50)).save(buffer, "JPEG")
        self.photo = buffer.getvalue()
        self.field = json.loads((scout.ROOT / "data/fields.geojson").read_text())[
            "features"
        ][0]["id"]

    def tearDown(self):
        self.db.stop()
        self.temp.cleanup()

    def save(self, **kwargs):
        return scout.save(
            self.field,
            self.photo,
            None,
            {"lat": 46.26, "lon": 41.47},
            "=unsafe",
            **kwargs
        )

    def test_double_submit_and_new_intent(self):
        a = self.save(request_key="one", analysis_state="ambiguous")
        self.assertEqual(a, self.save(request_key="one"))
        self.assertNotEqual(a, self.save(request_key="two"))
        self.assertEqual(2, len(scout.inspections()))

    def test_review_history_and_concurrent_edit(self):
        a = self.save()
        scout.review(a, "repeat", "Повторить через день", 0)
        with self.assertRaises(ValueError):
            scout.review(a, "reviewed", "Старое решение", 0, "late")
        scout.review(a, "reviewed", "Проверено агрономом", 1, "late")
        self.assertEqual(2, len(scout.history(a)))
        self.assertEqual("reviewed", scout.inspections()[0]["status"])
        self.assertEqual("late", scout.inspections()[0]["confirmed_label"])
        with self.assertRaises(ValueError):
            scout.review(a, "repeat", " ")

    def test_repeat_and_crop_validation(self):
        a = self.save(crop_box=[0, 0, 70, 70])
        b = self.save(parent_id=a)
        self.assertEqual(a, scout.inspections()[0]["parent_id"])
        with self.assertRaises(ValueError):
            self.save(parent_id=999)
        with self.assertRaises(ValueError):
            self.save(crop_box=[0, 0, 120, 70])
        self.assertEqual(self.photo, scout.photo(b))

    def test_invalid_inputs(self):
        for point in (
            {"lat": True, "lon": 1},
            {"lat": float("nan"), "lon": 1},
            {"lat": 91, "lon": 0},
            {"lat": 0},
        ):
            with self.assertRaises(ValueError):
                scout.save(self.field, self.photo, None, point, "")
        with self.assertRaises(ValueError):
            scout.save("missing", self.photo, None, None, "")
        with self.assertRaises(ValueError):
            scout.save(self.field, b"bad", None, None, "")
        with self.assertRaises(ValueError):
            scout.save(self.field, self.photo, ("late", float("nan")), None, "")

    def test_exports_and_backup(self):
        self.save(model_version="test")
        scout.save(self.field, self.photo, None, None, "без точки")
        rows = scout.inspections()
        exported = scout.csv_export(rows, {self.field: "Тест"}).decode("utf-8-sig")
        self.assertIn("'=unsafe", exported)
        geo = json.loads(scout.geojson_export(rows))
        self.assertEqual([41.47, 46.26], geo["features"][0]["geometry"]["coordinates"])
        self.assertEqual(1, len(geo["features"]))
        target = scout.backup(Path(self.temp.name) / "backup.db")
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual("ok", db.execute("PRAGMA integrity_check").fetchone()[0])
            self.assertEqual(
                2, db.execute("SELECT count(*) FROM inspections").fetchone()[0]
            )
        with self.assertRaises(ValueError):
            scout.backup(target)

    def test_concurrent_first_save_is_idempotent(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(
                pool.map(lambda _: self.save(request_key="simultaneous"), range(2))
            )
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(1, len(scout.inspections()))

    def test_review_needs_separate_conclusion(self):
        a = self.save()
        with self.assertRaises(ValueError):
            scout.review(a, "reviewed", "Проверил лист", 0)
        scout.review(a, "reviewed", "Проверил лист", 0, "other")
        self.assertEqual("other", scout.inspections()[0]["confirmed_label"])
        self.assertEqual("other", scout.history(a)[0]["confirmed_label"])

    def test_existing_database_upgrade(self):
        with closing(sqlite3.connect(scout.DB)) as db:
            db.execute(
                """CREATE TABLE inspections(id INTEGER PRIMARY KEY, field_id TEXT, captured_at TEXT,
                lat REAL,lon REAL,photo BLOB,predicted TEXT,score REAL,note TEXT,parent_id INTEGER,
                status TEXT,review TEXT,reviewed_at TEXT)"""
            )
            db.execute(
                "INSERT INTO inspections VALUES(1,?,'2026-12-10 12:00:00',NULL,NULL,?,NULL,NULL,'',NULL,'reviewed','Старое решение','2026-12-10 13:00:00')",
                (self.field, self.photo),
            )
            db.commit()
        self.assertEqual("legacy", scout.inspections()[0]["analysis_state"])
        self.assertEqual(1, len(scout.history(1)))
        self.assertEqual(1, len(scout.history(1)))
        self.assertEqual(self.photo, scout.photo(1))

    def test_polygon_holes(self):
        field = {
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]],
                    [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]],
                ],
            }
        }
        self.assertTrue(scout.contains_point(field, {"lat": 3, "lon": 3}))
        self.assertFalse(scout.contains_point(field, {"lat": 1.5, "lon": 1.5}))
        self.assertFalse(scout.contains_point(field, {"lat": 6, "lon": 3}))


class FakeGate:
    classes_ = np.array([1, 0])  # Positive class is deliberately first.

    def __init__(self, score):
        self.score = score

    def predict_proba(self, x):
        return np.array([[self.score, 1 - self.score]])


class FakeClassifier:
    classes_ = np.array(["early", "healthy", "late"])

    def __init__(self, score):
        self.score = score

    def predict_proba(self, x):
        return np.array([[1 - self.score, 0, self.score]])


class AnalysisTests(unittest.TestCase):
    def measure(self, gate, class_score):
        bundle = {"gate": FakeGate(gate), "classifier": FakeClassifier(class_score)}
        with patch.object(
            analysis, "looks_like_screen", return_value=False
        ), patch.object(
            analysis,
            "load_model",
            return_value=(lambda im: np.zeros(1280), bundle, "version"),
        ):
            return analysis.analyze(Image.new("RGB", (80, 80)))

    def test_thresholds_and_class_order(self):
        self.assertEqual("uncertain", self.measure(0.719, 0.99)["state"])
        self.assertEqual("ambiguous", self.measure(0.72, 0.899)["state"])
        accepted = self.measure(0.72, 0.90)
        self.assertEqual(("late", 0.90), accepted["prediction"])
        self.assertEqual("version", accepted["version"])

    def test_model_failure_leaves_manual_path(self):
        with patch.object(
            analysis, "looks_like_screen", return_value=False
        ), patch.object(
            analysis, "load_model", side_effect=OSError("broken")
        ), self.assertLogs(
            analysis.LOG, level="ERROR"
        ):
            self.assertEqual("unavailable", analysis.analyze(None)["state"])


if __name__ == "__main__":
    unittest.main()
