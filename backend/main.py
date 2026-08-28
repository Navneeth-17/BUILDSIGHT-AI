from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from PIL import Image
from ultralytics import YOLO

from backend.services.safety_scoring import risk_level, score_detections

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
ANNOTATION_DIR = DATA_DIR / "annotated"
DB_PATH = DATA_DIR / "buildsight.db"

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
MAX_FILE_SIZE = 10 * 1024 * 1024

MODEL_CANDIDATES = [
    BASE_DIR / "runs" / "detect" / "buildsight_training" / "ppe_detector" / "weights" / "best.pt",
    BASE_DIR / "runs" / "detect" / "buildsight_training" / "weights" / "best.pt",
    BASE_DIR / "runs" / "detect" / "buildsight_training" / "ppe_detector" / "weights" / "last.pt",
    BASE_DIR / "runs" / "detect" / "runs" / "test_training" / "weights" / "best.pt",
    BASE_DIR / "runs" / "detect" / "runs" / "test_training" / "weights" / "last.pt",
]

model = None

ACTIVE_TOKENS: dict[str, dict[str, str]] = {}


def resolve_model_path() -> str:
    for candidate in MODEL_CANDIDATES:
        if candidate.exists():
            return str(candidate)
    return ""


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ANNOTATION_DIR.mkdir(parents=True, exist_ok=True)

    conn = get_db_connection()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS inspections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            site_name TEXT,
            latitude REAL,
            longitude REAL,
            address TEXT,
            original_filename TEXT,
            score INTEGER,
            severity TEXT,
            detections TEXT,
            risk_factors TEXT,
            recommendations TEXT,
            annotated_image TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inspection_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            remarks TEXT,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (inspection_id) REFERENCES inspections(id)
        );
        """
    )
    inspection_columns = {row["name"] for row in conn.execute("PRAGMA table_info(inspections)").fetchall()}
    if "risk_factors" not in inspection_columns:
        conn.execute("ALTER TABLE inspections ADD COLUMN risk_factors TEXT NOT NULL DEFAULT '[]'")
    conn.execute("UPDATE reports SET status = 'Open' WHERE status = 'Pending'")
    conn.commit()
    conn.close()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, password_hash: str) -> bool:
    salt, stored_hash = password_hash.split("$", 1)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000)
    return digest.hex() == stored_hash


def create_token(username: str, role: str) -> str:
    token = secrets.token_urlsafe(32)
    ACTIVE_TOKENS[token] = {"username": username, "role": role}
    return token


def get_current_user(authorization: Optional[str] = Header(default=None, alias="Authorization")) -> dict[str, str]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required.")

    token = authorization.replace("Bearer ", "", 1).strip()
    user = ACTIVE_TOKENS.get(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return user


def ensure_authority(user: dict[str, str]) -> dict[str, str]:
    if user.get("role") not in {"authority", "admin"}:
        raise HTTPException(status_code=403, detail="Authority access required.")
    return user


app = FastAPI(title="BuildSight-AI")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()


@app.on_event("startup")
def startup_event() -> None:
    init_db()
    model_path = resolve_model_path()
    if model_path:
        globals()["model"] = YOLO(model_path)
    else:
        globals()["model"] = None


def sanitize_filename(name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name or "upload")
    return safe[:120]


def build_safety_result(detections: list[dict[str, Any]]) -> dict[str, Any]:
    return score_detections(detections)


@app.get("/")
def home() -> dict[str, str]:
    return {"message": "BuildSight-AI Backend is Running!"}


@app.get("/health")
def health() -> dict[str, str | bool]:
    model_loaded = globals().get("model") is not None
    return {
        "status": "healthy",
        "model": "loaded" if model_loaded else "not_configured",
        "model_loaded": model_loaded,
    }


@app.get("/static/results/{filename}")
def get_result_image(filename: str):
    requested_path = (ANNOTATION_DIR / filename).resolve()
    annotation_root = ANNOTATION_DIR.resolve()
    try:
        requested_path.relative_to(annotation_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid result path.") from exc

    if not requested_path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")
    return FileResponse(requested_path)


def _predict_with_model(model_obj, upload_path: Path, file_content: bytes):
    predict_method = getattr(model_obj, "predict", model_obj)
    if predict_method is None:
        return []
    return predict_method(source=str(upload_path), imgsz=640, conf=0.25, max_det=50, verbose=False)


@app.post("/predict")
async def predict(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file selected.")

    extension = Path(file.filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Please upload a valid image file (.jpg, .png, .jpeg, .bmp, .webp).")

    file_content = await file.read()
    if len(file_content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="Image exceeds the 10MB limit.")
    try:
        with Image.open(io.BytesIO(file_content)) as uploaded_image:
            uploaded_image.verify()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="The uploaded file is not a readable image.") from exc

    safe_name = sanitize_filename(file.filename)
    upload_path = UPLOAD_DIR / f"{uuid.uuid4()}_{safe_name}"
    upload_path.write_bytes(file_content)

    model_obj = globals().get("model")
    if model_obj is None:
        raise HTTPException(
            status_code=503,
            detail="Construction YOLO model is not configured. Place best.pt in the documented runs directory and restart the backend.",
        )
    try:
        results = _predict_with_model(model_obj, upload_path, file_content)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Model inference failed: {str(exc)}") from exc

    detections: list[dict[str, Any]] = []
    class_counts: dict[str, int] = {}
    image_array = None

    if results:
        for result in results:
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            image_array = getattr(result, "plot", lambda: None)()
            for box in boxes:
                class_id = int(box.cls[0])
                confidence = float(box.conf[0])
                names = getattr(model_obj, "names", {}) or {}
                class_name = names[class_id] if isinstance(names, list) and class_id < len(names) else names.get(class_id, str(class_id))
                detection = {
                    "class": class_name,
                    "confidence": round(confidence, 3),
                    "risk_level": risk_level(class_name),
                    "bounding_box": [round(float(value), 2) for value in box.xyxy[0]],
                }
                detections.append(detection)
                class_counts[class_name] = class_counts.get(class_name, 0) + 1

    if image_array is None:
        try:
            image_array = Image.open(io.BytesIO(file_content)).convert("RGB")
            image_array = image_array.copy()
        except Exception:
            image_array = Image.new("RGB", (640, 480), color=(244, 244, 245))

    annotated_filename = f"annotated_{uuid.uuid4().hex}.jpg"
    annotated_path = ANNOTATION_DIR / annotated_filename
    try:
        if hasattr(image_array, "save"):
            image_array.save(annotated_path)
        else:
            image = Image.fromarray(image_array)
            image.save(annotated_path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not save annotated image: {str(exc)}") from exc

    score_result = build_safety_result(detections)
    response = {
        "filename": file.filename,
        "detections": detections,
        "detection_count": len(detections),
        "summary": {
            "total_detections": len(detections),
            "hazard_count": sum(1 for item in detections if item["risk_level"] in {"High", "Medium"}),
            "high_risk": any(item["risk_level"] == "High" for item in detections),
            "class_counts": class_counts,
        },
        "annotated_image": f"/static/results/{annotated_filename}",
        "result_image": f"/static/results/{annotated_filename}",
        "model_status": "loaded",
        "safety_score": score_result["safety_score"],
        "severity": score_result["severity"],
        "hazards": score_result["hazards"],
        "risk_factors": score_result["risk_factors"],
        "recommendations": score_result["recommendations"],
    }
    return response


@app.post("/auth/register")
def register_user(payload: dict[str, Any]):
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    role = str(payload.get("role", "user")).strip().lower()

    if not username or len(password) < 6:
        raise HTTPException(status_code=400, detail="Username and password are required. Password must be at least 6 characters.")
    if role not in {"user", "authority", "admin"}:
        role = "user"

    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username already exists.")

        token = create_token(username, role)
        password_hash = hash_password(password)
        conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (username, password_hash, role, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    return {"username": username, "role": role, "token": token}


@app.post("/auth/login")
def login_user(payload: dict[str, Any]):
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))

    conn = get_db_connection()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()

    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials.")

    token = create_token(username, row["role"])
    return {"username": username, "role": row["role"], "token": token}


@app.post("/inspections")
def create_inspection(payload: dict[str, Any]):
    site_name = str(payload.get("site_name", "")).strip() or "Unnamed site"
    latitude_value = payload.get("latitude")
    longitude_value = payload.get("longitude")
    latitude = float(latitude_value) if latitude_value is not None else None
    longitude = float(longitude_value) if longitude_value is not None else None
    address = str(payload.get("address", "")).strip()
    original_filename = str(payload.get("original_filename", "")).strip() or "inspection-image"
    score = int(payload.get("score", 0) or 0)
    severity = str(payload.get("severity", "LOW")).upper()
    detections = json.dumps(payload.get("detections", []))
    risk_factors = json.dumps(payload.get("risk_factors", []))
    recommendations = json.dumps(payload.get("recommendations", []))
    annotated_image = str(payload.get("annotated_image", ""))

    conn = get_db_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO inspections (site_name, latitude, longitude, address, original_filename, score, severity,
            detections, risk_factors, recommendations, annotated_image, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (site_name, latitude, longitude, address, original_filename, score, severity, detections, risk_factors, recommendations, annotated_image, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        inspection_id = cursor.lastrowid
    finally:
        conn.close()

    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO reports (inspection_id, status, remarks, updated_at) VALUES (?, ?, ?, ?)",
            (inspection_id, "Open", "Inspection received and awaiting review.", datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    return {"id": inspection_id, "message": "Inspection stored successfully."}


@app.get("/inspections")
def list_inspections():
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT i.*, COALESCE(r.status, 'Open') AS repair_status
        FROM inspections i
        LEFT JOIN reports r ON r.inspection_id = i.id
        ORDER BY i.created_at DESC
        """
    ).fetchall()
    conn.close()

    items = []
    for row in rows:
        items.append({
            "id": row["id"],
            "site_name": row["site_name"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "address": row["address"],
            "original_filename": row["original_filename"],
            "score": row["score"],
            "severity": row["severity"],
            "detections": json.loads(row["detections"] or "[]"),
            "risk_factors": json.loads(row["risk_factors"] or "[]"),
            "recommendations": json.loads(row["recommendations"] or "[]"),
            "annotated_image": row["annotated_image"],
            "repair_status": row["repair_status"],
            "created_at": row["created_at"],
        })
    return items


@app.get("/inspections/{inspection_id}")
def get_inspection(inspection_id: int):
    conn = get_db_connection()
    row = conn.execute(
        """
        SELECT i.*, COALESCE(r.status, 'Open') AS repair_status
        FROM inspections i
        LEFT JOIN reports r ON r.inspection_id = i.id
        WHERE i.id = ?
        """,
        (inspection_id,),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Inspection not found.")

    return {
        "id": row["id"],
        "site_name": row["site_name"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "address": row["address"],
        "original_filename": row["original_filename"],
        "score": row["score"],
        "severity": row["severity"],
        "detections": json.loads(row["detections"] or "[]"),
        "risk_factors": json.loads(row["risk_factors"] or "[]"),
        "recommendations": json.loads(row["recommendations"] or "[]"),
        "annotated_image": row["annotated_image"],
        "repair_status": row["repair_status"],
        "created_at": row["created_at"],
    }


@app.get("/reports")
def get_reports(user: dict[str, str] = Depends(get_current_user)):
    ensure_authority(user)
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT r.id, r.status, r.remarks, r.updated_at, i.id inspection_id, i.site_name, i.severity, i.score, i.latitude, i.longitude FROM reports r JOIN inspections i ON i.id = r.inspection_id ORDER BY r.updated_at DESC"
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.patch("/reports/{report_id}/status")
def update_report_status(report_id: int, payload: dict[str, Any], user: dict[str, str] = Depends(get_current_user)):
    ensure_authority(user)
    status = str(payload.get("status", "Pending")).strip()
    remarks = str(payload.get("remarks", "")).strip()
    status_aliases = {"Pending": "Open", "Resolved": "Repaired"}
    status = status_aliases.get(status, status)
    if status not in {"Open", "Assigned", "In Progress", "Repaired", "Verified"}:
        raise HTTPException(status_code=400, detail="Unsupported status.")

    conn = get_db_connection()
    try:
        row = conn.execute("SELECT id FROM reports WHERE id = ?", (report_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Report not found.")
        conn.execute(
            "UPDATE reports SET status = ?, remarks = ?, updated_at = ? WHERE id = ?",
            (status, remarks, datetime.now(timezone.utc).isoformat(), report_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": report_id, "status": status, "message": "Report updated."}


@app.post("/flood/predict")
async def flood_predict(file: UploadFile = File(...)):
    if not file.filename or Path(file.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Please upload a valid image file for flood analysis.")

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="Image exceeds the 10MB limit.")

    try:
        with Image.open(io.BytesIO(content)) as uploaded_image:
            uploaded_image.verify()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="The uploaded file is not a readable image.") from exc

    raise HTTPException(
        status_code=503,
        detail="Flood detection model is not configured. This endpoint is separate from construction PPE YOLO inference.",
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
