"""Storage, validation and exports for local field inspections."""

import csv
import io
import json
import math
import os
import sqlite3
import time
from threading import Lock
from contextlib import contextmanager, closing
from pathlib import Path

_SCHEMA_LOCK = Lock()

ROOT = Path(os.environ.get("POTATO_SCOUT_ROOT", Path(__file__).resolve().parent))
DB = Path(os.environ.get("POTATO_SCOUT_DB", ROOT / "local" / "scout.db"))
LABELS = {
    "healthy": "Признаки двух болезней не распознаны",
    "early": "Похоже на альтернариоз",
    "late": "Похоже на фитофтороз",
}
STATUSES = {
    "new": "Ожидает проверки",
    "repeat": "Нужен повторный осмотр",
    "reviewed": "Проверено",
}
ANALYSIS_STATES = {
    "accept": "Есть подсказка модели",
    "uncertain": "Лист не подтверждён фильтром",
    "ambiguous": "Болезнь не определена",
    "unavailable": "Анализ недоступен",
    "screen": "Участок похож на скриншот",
    "legacy": "Ранее сохранённый осмотр",
}
REVIEW_LABELS = {
    "early": "Альтернариоз",
    "late": "Фитофтороз",
    "healthy": "Признаки двух болезней не обнаружены",
    "other": "Другая причина",
    "uncertain": "Не удалось определить",
}


def valid_point(point):
    if not isinstance(point, dict):
        return False
    lat, lon = point.get("lat"), point.get("lon")
    return (
        type(lat) in (int, float)
        and type(lon) in (int, float)
        and math.isfinite(lat)
        and math.isfinite(lon)
        and abs(lat) <= 90
        and abs(lon) <= 180
    )


@contextmanager
def database():
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            with _SCHEMA_LOCK:
                for attempt in range(5):
                    try:
                        if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                            conn.execute("PRAGMA journal_mode=WAL")
                        break
                    except sqlite3.OperationalError as error:
                        if "locked" not in str(error).lower() or attempt == 4:
                            raise
                        time.sleep(0.05 * 2**attempt)
                if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
                    conn.execute("BEGIN IMMEDIATE")
                    if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
                        conn.execute(
                            """CREATE TABLE IF NOT EXISTS inspections (
                            id INTEGER PRIMARY KEY, field_id TEXT NOT NULL,
                            captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                            lat REAL CHECK(lat BETWEEN -90 AND 90), lon REAL CHECK(lon BETWEEN -180 AND 180),
                            photo BLOB NOT NULL, predicted TEXT, score REAL, note TEXT NOT NULL,
                            parent_id INTEGER REFERENCES inspections(id),
                            status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','repeat','reviewed')),
                            review TEXT, reviewed_at TEXT, CHECK((lat IS NULL) = (lon IS NULL)))"""
                        )
                        columns = {
                            row["name"]
                            for row in conn.execute("PRAGMA table_info(inspections)")
                        }
                        for name, kind in [
                            ("request_key", "TEXT"),
                            ("analysis_state", "TEXT NOT NULL DEFAULT 'legacy'"),
                            ("model_version", "TEXT"),
                            ("revision", "INTEGER NOT NULL DEFAULT 0"),
                        ]:
                            if name not in columns:
                                conn.execute(
                                    f"ALTER TABLE inspections ADD COLUMN {name} {kind}"
                                )
                        conn.execute(
                            "CREATE UNIQUE INDEX IF NOT EXISTS inspection_request ON inspections(request_key)"
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS inspection_field ON inspections(field_id, id)"
                        )
                        conn.execute(
                            """CREATE TABLE IF NOT EXISTS inspection_areas (
                            inspection_id INTEGER PRIMARY KEY REFERENCES inspections(id), crop_box TEXT NOT NULL)"""
                        )
                        conn.execute(
                            """CREATE TABLE IF NOT EXISTS review_events (
                            id INTEGER PRIMARY KEY, inspection_id INTEGER NOT NULL REFERENCES inspections(id),
                            status TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
                        )
                        # Preserve the last decision when upgrading an existing database.
                        conn.execute(
                            """INSERT INTO review_events(inspection_id,status,note,created_at)
                            SELECT id,status,COALESCE(review,''),COALESCE(reviewed_at,captured_at)
                            FROM inspections WHERE reviewed_at IS NOT NULL AND NOT EXISTS
                            (SELECT 1 FROM review_events WHERE inspection_id=inspections.id)"""
                        )
                        conn.execute("PRAGMA user_version=1")
                conn.commit()
                if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
                    conn.execute("BEGIN IMMEDIATE")
                    if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
                        conn.execute(
                            "ALTER TABLE inspections ADD COLUMN confirmed_label TEXT"
                        )
                        conn.execute(
                            "ALTER TABLE review_events ADD COLUMN confirmed_label TEXT"
                        )
                        conn.execute("PRAGMA user_version=2")
                conn.commit()
                if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
                    conn.execute("BEGIN IMMEDIATE")
                    if conn.execute("PRAGMA user_version").fetchone()[0] < 3:
                        conn.execute("""CREATE TABLE IF NOT EXISTS analysis_events (
                            id INTEGER PRIMARY KEY, inspection_id INTEGER NOT NULL REFERENCES inspections(id),
                            predicted TEXT, score REAL, analysis_state TEXT, model_version TEXT, crop_box TEXT,
                            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
                        conn.execute("PRAGMA user_version=3")
                    conn.commit()
                if conn.execute("PRAGMA user_version").fetchone()[0] < 4:
                    conn.execute("BEGIN IMMEDIATE")
                    if conn.execute("PRAGMA user_version").fetchone()[0] < 4:
                        conn.execute(
                            "CREATE TABLE inspection_ids (id INTEGER PRIMARY KEY CHECK(id=1), last_id INTEGER NOT NULL)"
                        )
                        conn.execute(
                            "INSERT INTO inspection_ids SELECT 1,COALESCE(MAX(id),0) FROM inspections"
                        )
                        conn.execute("PRAGMA user_version=4")
                    conn.commit()
            yield conn
    finally:
        conn.close()


def save(
    field_id,
    photo,
    prediction,
    point,
    note,
    parent_id=None,
    crop_box=None,
    *,
    request_key=None,
    analysis_state="legacy",
    model_version=None,
):
    if field_id != "unassigned" and field_id not in {
        f["id"]
        for f in json.loads((ROOT / "data/fields.geojson").read_text())["features"]
    }:
        raise ValueError("Выберите существующее поле.")
    if not isinstance(photo, bytes) or not photo or len(photo) > 12 * 1024 * 1024:
        raise ValueError("Нужно фото размером до 12 МБ.")
    from vision import prepare

    try:
        image, _ = prepare(photo)
    except (OSError, ValueError) as error:
        raise ValueError("Не удалось прочитать фотографию.") from error
    if point is not None and not valid_point(point):
        raise ValueError("Некорректные координаты осмотра.")
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError("Заметка должна содержать не более 500 символов.")
    if analysis_state not in ANALYSIS_STATES:
        raise ValueError("Неизвестный результат анализа.")
    lat, lon = (point["lat"], point["lon"]) if point is not None else (None, None)
    label, score = prediction if prediction else (None, None)
    if prediction and (
        label not in LABELS
        or type(score) not in (int, float)
        or not math.isfinite(score)
        or not 0 <= score <= 1
    ):
        raise ValueError("Некорректная подсказка модели.")
    if crop_box is not None:
        if not (
            isinstance(crop_box, (list, tuple))
            and len(crop_box) == 4
            and all(type(v) is int for v in crop_box)
            and 0 <= crop_box[0] < crop_box[2] <= image.width
            and 0 <= crop_box[1] < crop_box[3] <= image.height
        ):
            raise ValueError("Участок выходит за границы фото.")
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if request_key:
            existing = conn.execute(
                "SELECT id FROM inspections WHERE request_key=?", (request_key,)
            ).fetchone()
            if existing:
                return existing["id"]
        if parent_id is not None:
            parent = conn.execute(
                "SELECT field_id FROM inspections WHERE id=?", (parent_id,)
            ).fetchone()
            if parent is None or parent["field_id"] != field_id:
                raise ValueError("Повторный осмотр должен относиться к тому же полю.")
        next_id = conn.execute(
            "SELECT MAX(last_id,(SELECT COALESCE(MAX(id),0) FROM inspections))+1 FROM inspection_ids WHERE id=1"
        ).fetchone()[0]
        cursor = conn.execute(
            """INSERT INTO inspections
            (id,field_id,lat,lon,photo,predicted,score,note,parent_id,request_key,analysis_state,model_version)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(request_key) DO NOTHING RETURNING id""",
            (
                next_id,
                field_id,
                lat,
                lon,
                photo,
                label,
                score,
                note.strip(),
                parent_id,
                request_key,
                analysis_state,
                model_version,
            ),
        )
        inserted = cursor.fetchone()
        if inserted is None:
            return conn.execute(
                "SELECT id FROM inspections WHERE request_key=?", (request_key,)
            ).fetchone()["id"]
        record_id = inserted["id"]
        conn.execute("UPDATE inspection_ids SET last_id=? WHERE id=1", (record_id,))
        if crop_box is not None:
            conn.execute(
                "INSERT INTO inspection_areas VALUES (?,?)",
                (record_id, json.dumps(crop_box)),
            )
        return record_id


def inspections(field_id=None):
    with database() as conn:
        return [
            dict(row)
            for row in conn.execute(
                """SELECT id,field_id,captured_at,lat,lon,predicted,
            score,note,parent_id,status,review,reviewed_at,crop_box,analysis_state,model_version,revision,confirmed_label
            FROM inspections LEFT JOIN inspection_areas ON inspections.id=inspection_areas.inspection_id
            WHERE (? IS NULL OR field_id=?) ORDER BY id DESC""",
                (field_id, field_id),
            )
        ]


def photo(inspect_id):
    with database() as conn:
        row = conn.execute(
            "SELECT photo FROM inspections WHERE id=?", (inspect_id,)
        ).fetchone()
        return row["photo"] if row else None


def review(inspect_id, status, note, expected_revision=None, confirmed_label=None):
    if status not in ("reviewed", "repeat"):
        raise ValueError("Неизвестный статус проверки.")
    if not isinstance(note, str) or not note.strip() or len(note) > 500:
        raise ValueError("Запишите решение по осмотру (до 500 символов).")
    if confirmed_label is not None and confirmed_label not in REVIEW_LABELS:
        raise ValueError("Неизвестный результат проверки.")
    if status == "reviewed" and confirmed_label is None:
        raise ValueError("Выберите результат проверки агрономом.")
    confirmed_label = confirmed_label or "uncertain"
    with database() as conn:
        updated = conn.execute(
            """UPDATE inspections SET status=?,review=?,reviewed_at=CURRENT_TIMESTAMP,
            revision=revision+1,confirmed_label=? WHERE id=? AND (? IS NULL OR revision=?)""",
            (
                status,
                note.strip(),
                confirmed_label,
                inspect_id,
                expected_revision,
                expected_revision,
            ),
        )
        if updated.rowcount != 1:
            raise ValueError(
                "Запись уже изменена или недоступна. Обновите журнал и повторите проверку."
            )
        conn.execute(
            "INSERT INTO review_events(inspection_id,status,note,confirmed_label) VALUES (?,?,?,?)",
            (inspect_id, status, note.strip(), confirmed_label),
        )


def history(inspect_id):
    with database() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM review_events WHERE inspection_id=? ORDER BY id DESC",
                (inspect_id,),
            )
        ]


def csv_export(rows, names):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "№",
            "Дата UTC",
            "Поле",
            "Широта",
            "Долгота",
            "Подсказка",
            "Статус",
            "Заметка",
            "Решение",
            "Вывод агронома",
            "Версия модели",
        ]
    )

    def safe(value):
        text = str(value or "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text

    for r in rows:
        writer.writerow(
            [
                r["id"],
                r["captured_at"],
                safe(names.get(r["field_id"], r["field_id"])),
                r["lat"],
                r["lon"],
                LABELS.get(r["predicted"], "На ручную проверку"),
                STATUSES[r["status"]],
                safe(r["note"]),
                safe(r["review"]),
                REVIEW_LABELS.get(r["confirmed_label"], ""),
                r["model_version"],
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def geojson_export(rows):
    features = []
    for r in rows:
        if r["lat"] is None:
            continue
        features.append(
            {
                "type": "Feature",
                "id": r["id"],
                "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                "properties": {
                    k: v for k, v in r.items() if k not in ("lat", "lon", "crop_box")
                },
            }
        )
    return json.dumps(
        {"type": "FeatureCollection", "features": features}, ensure_ascii=False
    ).encode()


def backup(destination):
    destination = Path(destination)
    if destination.resolve() == DB.resolve() or destination.exists():
        raise ValueError("Укажите новое имя резервной копии.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not DB.is_file():
        raise ValueError("Журнал ещё не создан.")
    with destination.open("xb"):
        pass
    try:
        with closing(
            sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True)
        ) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination


def contains_point(field, point):
    """Point-in-polygon for GeoJSON Polygon/MultiPolygon, respecting holes."""

    def ring_contains(ring):
        x, y = point["lon"], point["lat"]
        inside = False
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (
                abs((x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)) < 1e-12
                and min(x1, x2) <= x <= max(x1, x2)
                and min(y1, y2) <= y <= max(y1, y2)
            ):
                return True
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside

    geometry = field["geometry"]
    polygons = (
        [geometry["coordinates"]]
        if geometry["type"] == "Polygon"
        else geometry["coordinates"]
    )
    return any(
        ring_contains(poly[0]) and not any(ring_contains(hole) for hole in poly[1:])
        for poly in polygons
    )


def delete_inspection(inspect_id, expected_revision):
    """Remove one inspection; preserve later visits and never reuse its ID."""
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT revision FROM inspections WHERE id=?", (inspect_id,)
        ).fetchone()
        if row is None:
            raise LookupError("Осмотр не найден.")
        if row["revision"] != expected_revision:
            raise ValueError("Осмотр изменён. Обновите журнал перед удалением.")
        conn.execute(
            "UPDATE inspections SET parent_id=NULL,revision=revision+1 WHERE parent_id=?",
            (inspect_id,),
        )
        for table in ("inspection_areas", "review_events", "analysis_events"):
            conn.execute(f"DELETE FROM {table} WHERE inspection_id=?", (inspect_id,))
        conn.execute("DELETE FROM inspections WHERE id=?", (inspect_id,))
