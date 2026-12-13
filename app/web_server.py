"""Local website API. Uses only model/field.joblib and model/mobilenetv2.onnx."""

from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from threading import Lock, BoundedSemaphore
import time
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

import analysis
import scout
from vision import prepare

LOG = logging.getLogger(__name__)
STATIC = Path(os.environ.get("POTATO_SCOUT_STATIC", scout.ROOT / "web" / "static"))
MAX_UPLOAD = 12 * 1024 * 1024
DRAFT_TTL = 3600
MODEL_SLOTS = BoundedSemaphore(2)
CACHE_LOCK = Lock()
DRAFTS = OrderedDict()


@dataclass
class Draft:
    photo: bytes
    image: Image.Image
    report: dict
    crop: list | None
    created: float


def get_draft(token):
    with CACHE_LOCK:
        draft = DRAFTS.get(token)
        if draft is None or time.monotonic() - draft.created > DRAFT_TTL:
            DRAFTS.pop(token, None)
            raise HTTPException(410, "Черновик устарел. Добавьте фото заново.")
        return draft


def put_draft(draft):
    token = uuid4().hex
    with CACHE_LOCK:
        expired = [
            k for k, v in DRAFTS.items() if time.monotonic() - v.created > DRAFT_TTL
        ]
        for k in expired:
            DRAFTS.pop(k)
        while len(DRAFTS) >= 16:
            DRAFTS.popitem(last=False)
        DRAFTS[token] = draft
    return draft_json(token, draft)


def draft_json(token, draft):
    return {
        "id": token,
        "photo_url": f"/api/drafts/{token}/photo",
        "width": draft.image.width,
        "height": draft.image.height,
        "crop_box": draft.crop,
        **draft.report,
    }


def crop_box(box, image):
    if box is None:
        return None
    if not (
        len(box) == 4
        and all(type(v) is int for v in box)
        and 0 <= box[0] < box[2] <= image.width
        and 0 <= box[1] < box[3] <= image.height
        and box[2] - box[0] >= min(64, image.width)
        and box[3] - box[1] >= min(64, image.height)
    ):
        raise HTTPException(
            422, "Выделите участок внутри фото размером не меньше 64 × 64."
        )
    return None if box == [0, 0, image.width, image.height] else box


def infer(image, box=None):
    with MODEL_SLOTS:
        return analysis.analyze(image.crop(box) if box else image)


def make_draft(raw):
    if not raw or len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Выберите фото размером до 12 МБ.")
    try:
        image, clean = prepare(raw)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(
            422,
            "Не удалось открыть фото. Выберите JPG, PNG или WebP до 25 мегапикселей.",
        ) from error
    return put_draft(Draft(clean, image, infer(image), None, time.monotonic()))


def row_or_404(record_id):
    row = next((r for r in scout.inspections() if r["id"] == record_id), None)
    if row is None:
        raise HTTPException(404, "Осмотр не найден.")
    return row


def record_json(row):
    box = json.loads(row["crop_box"]) if row.get("crop_box") else None
    return {**row, "crop_box": box, "photo_url": f"/api/inspections/{row['id']}/photo"}


@asynccontextmanager
async def lifespan(app):
    # Snapshot before upgrading an existing journal; no demo records are inserted.
    if scout.DB.exists():
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(scout.DB)) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 4:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            scout.backup(
                scout.DB.parent / "backups" / f"before-web-{stamp}-{uuid4().hex[:6]}.db"
            )
    with scout.database():
        pass
    try:
        await run_in_threadpool(analysis.load_model)
    except Exception:
        LOG.exception("Primary model is unavailable; manual review remains available")
    yield


app = FastAPI(
    title="Осмотр картофеля",
    version="0.3.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


@app.middleware("http")
async def local_origin(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        expected = f'{request.url.scheme}://{request.headers.get("host","")}'
        if (origin and origin != expected) or request.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return JSONResponse(
                {"detail": "Запрос с другого сайта отклонён."}, status_code=403
            )
        try:
            if int(request.headers.get("content-length", "0")) > MAX_UPLOAD + 65536:
                return JSONResponse(
                    {"detail": "Выберите фото размером до 12 МБ."}, status_code=413
                )
        except ValueError:
            return JSONResponse({"detail": "Некорректный запрос."}, status_code=400)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https://tile.openstreetmap.org; "
        "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
    )
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(self)"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    return JSONResponse(
        {
            "detail": "Проверьте данные: координаты, результат проверки и выбранное фото."
        },
        status_code=422,
    )


@app.exception_handler(Exception)
async def server_error(request, error):
    LOG.exception("Website request failed", exc_info=error)
    return JSONResponse(
        {"detail": "Не удалось выполнить действие. Повторите попытку."}, status_code=500
    )


@app.get("/api/config")
def config():
    return {
        "fields": json.loads((scout.ROOT / "data/fields.geojson").read_text())[
            "features"
        ],
        "satellite": {
            **json.loads((scout.ROOT / "data/satellite.json").read_text()),
            "url": "/assets/satellite.jpg",
        },
        "labels": scout.LABELS,
        "review_labels": scout.REVIEW_LABELS,
        "statuses": scout.STATUSES,
    }


@app.get("/api/metrics")
def metrics():
    report = json.loads((scout.ROOT / "model/field_metrics.json").read_text())
    return report


@app.get("/api/health")
def health():
    try:
        _, _, version = analysis.load_model()
        return {"model": "primary", "version": version, "ready": True}
    except Exception:
        return {"model": "primary", "version": None, "ready": False}


@app.post("/api/drafts")
async def upload_photo(file: Annotated[UploadFile, File()]):
    try:
        raw = await file.read(MAX_UPLOAD + 1)
    finally:
        await file.close()
    return await run_in_threadpool(make_draft, raw)


@app.get("/api/drafts/{token}/photo")
def draft_photo(token: str):
    return Response(get_draft(token).photo, media_type="image/jpeg")


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CropBody(StrictBody):
    box: list[Annotated[int, Field(strict=True)]] | None = None


@app.post("/api/drafts/{token}/crop")
def crop_draft(token: str, body: CropBody):
    draft = get_draft(token)
    box = crop_box(body.box, draft.image)
    return put_draft(
        Draft(draft.photo, draft.image, infer(draft.image, box), box, time.monotonic())
    )


class SaveBody(StrictBody):
    draft_id: str = Field(min_length=32, max_length=32, pattern=r"^[a-f0-9]+$")
    request_key: UUID
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False, strict=True)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False, strict=True)
    note: str = Field(default="", max_length=500)
    parent_id: int | None = Field(default=None, ge=1, strict=True)


@app.post("/api/inspections")
def save_inspection(body: SaveBody):
    key = "web:" + str(body.request_key)
    with scout.database() as conn:
        prior = conn.execute(
            "SELECT id FROM inspections WHERE request_key=?", (key,)
        ).fetchone()
    if prior:
        return record_json(row_or_404(prior["id"]))
    draft = get_draft(body.draft_id)
    point = {"lat": body.lat, "lon": body.lon}
    fields = config()["fields"]
    field_id = next(
        (f["id"] for f in fields if scout.contains_point(f, point)), "unassigned"
    )
    if body.parent_id:
        parent = row_or_404(body.parent_id)
        if (
            parent["field_id"] != field_id
            and parent["field_id"] != "unassigned"
            and field_id != "unassigned"
        ):
            raise HTTPException(
                422, "Точка повтора относится к другому полю. Проверьте геометку."
            )
        field_id = parent["field_id"]
    try:
        rid = scout.save(
            field_id,
            draft.photo,
            draft.report["prediction"],
            point,
            body.note,
            body.parent_id,
            draft.crop,
            request_key=key,
            analysis_state=draft.report["state"],
            model_version=draft.report["version"],
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return record_json(row_or_404(rid))


@app.get("/api/inspections")
def list_inspections():
    return [record_json(r) for r in scout.inspections()]


@app.get("/api/inspections/{record_id}/photo")
def inspection_photo(record_id: int):
    raw = scout.photo(record_id)
    if raw is None:
        raise HTTPException(404, "Фото не найдено.")
    return Response(raw, media_type="image/jpeg")


@app.get("/api/inspections/{record_id}/history")
def history(record_id: int):
    row_or_404(record_id)
    return scout.history(record_id)


class ReviewBody(StrictBody):
    status: str = Field(pattern=r"^(reviewed|repeat)$")
    conclusion: str | None = None
    note: str = Field(default="", max_length=500)
    revision: int = Field(ge=0, strict=True)


@app.post("/api/inspections/{record_id}/review")
def review(record_id: int, body: ReviewBody):
    row_or_404(record_id)
    if body.conclusion is not None and body.conclusion not in scout.REVIEW_LABELS:
        raise HTTPException(422, "Выберите результат проверки.")
    if body.status == "reviewed" and body.conclusion is None:
        raise HTTPException(422, "Выберите результат проверки.")
    note = body.note.strip() or (
        scout.REVIEW_LABELS.get(body.conclusion)
        if body.status == "reviewed"
        else "Нужен повторный осмотр"
    )
    try:
        scout.review(record_id, body.status, note, body.revision, body.conclusion)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return record_json(row_or_404(record_id))


class SavedCropBody(CropBody):
    revision: int = Field(ge=0, strict=True)


@app.post("/api/inspections/{record_id}/crop")
def crop_saved(record_id: int, body: SavedCropBody):
    row = row_or_404(record_id)
    image, _ = prepare(scout.photo(record_id))
    box = crop_box(body.box, image)
    report = infer(image, box)
    label, score = report["prediction"] if report["prediction"] else (None, None)
    with scout.database() as conn:
        updated = conn.execute(
            """UPDATE inspections SET predicted=?,score=?,analysis_state=?,model_version=?,revision=revision+1
            WHERE id=? AND revision=?""",
            (
                label,
                score,
                report["state"],
                report["version"],
                record_id,
                body.revision,
            ),
        )
        if updated.rowcount != 1:
            raise HTTPException(409, "Запись уже изменена. Обновите журнал.")
        conn.execute(
            """INSERT INTO analysis_events(inspection_id,predicted,score,analysis_state,model_version,crop_box)
                        VALUES (?,?,?,?,?,?)""",
            (
                record_id,
                row["predicted"],
                row["score"],
                row["analysis_state"],
                row["model_version"],
                row["crop_box"],
            ),
        )
        if box:
            conn.execute(
                "INSERT INTO inspection_areas VALUES (?,?) ON CONFLICT(inspection_id) DO UPDATE SET crop_box=excluded.crop_box",
                (record_id, json.dumps(box)),
            )
        else:
            conn.execute(
                "DELETE FROM inspection_areas WHERE inspection_id=?", (record_id,)
            )
    return record_json(row_or_404(record_id))


@app.get("/api/export.csv")
def export_csv(status: str | None = None, q: str = ""):
    names = {f["id"]: f["properties"]["name"] for f in config()["fields"]}
    rows = [
        r
        for r in scout.inspections()
        if (status is None or status == r["status"])
        and (
            not q
            or q.casefold()
            in (
                str(r["id"])
                + " "
                + names.get(r["field_id"], "Точка осмотра")
                + " "
                + r["note"]
                + " "
                + (r["review"] or "")
            ).casefold()
        )
    ]
    names["unassigned"] = "Точка осмотра"
    return Response(
        scout.csv_export(rows, names),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="potato-inspections.csv"'
        },
    )


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.delete("/api/inspections/{record_id}", status_code=204)
def delete_inspection(record_id: int, revision: Annotated[int, Query(ge=0)]):
    try:
        scout.delete_inspection(record_id, revision)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return Response(status_code=204)
