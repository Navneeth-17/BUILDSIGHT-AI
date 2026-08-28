BuildSight-AI

BuildSight-AI is a construction-site safety monitoring platform that combines a YOLO-based PPE inspection pipeline with a FastAPI backend and a React dashboard.

Features

- PPE hazard detection from uploaded site photos
- Safety scoring and severity classification
- Inspection storage and history tracking
- Authority workflow for review and repair status updates
- Flood-risk heuristic endpoint for separate site monitoring
- Local development setup for Windows and Linux/macOS

Project structure

- backend/main.py: FastAPI application and inference logic
- backend/services/safety_scoring.py: reusable scoring and risk evaluation
- frontend/: React + Vite dashboard
- data/: uploaded images, processed outputs, and SQLite database
- tests/test_api.py: regression coverage for API behaviors

Architecture

The React/Vite frontend sends multipart image uploads and JSON inspection records to the FastAPI backend. FastAPI loads the repository's trained Ultralytics YOLO weights, writes annotated images under `data/annotated`, calculates deterministic safety scores in `backend/services/safety_scoring.py`, and stores inspection/report records in SQLite at `data/buildsight.db`.

Quick start on Windows PowerShell

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python backend\main.py
```

In a second PowerShell window:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Use `http://127.0.0.1:8000/health` to check the backend and the Vite URL shown in the frontend terminal to open the dashboard.

Python dependencies

`requirements.txt` declares FastAPI, Uvicorn, python-multipart, Pillow, Ultralytics, pytest, and httpx. Ultralytics may require a compatible PyTorch installation for the local machine.

YOLO model and dataset

The backend searches these existing project-relative locations, in order:

- `runs/detect/buildsight_training/ppe_detector/weights/best.pt`
- `runs/detect/buildsight_training/weights/best.pt`
- `runs/detect/runs/test_training/weights/best.pt`

The model is loaded only when one of those files exists. This repository currently contains no `.pt` artifact, so `/health` reports `model: "not_configured"` and `/predict` returns an empty, honest analysis rather than fabricated detections. Place the trained `best.pt` at the first path above to enable real inference; never replace it with a generic COCO model. The source dataset is under `data/raw/Construction-Hazard-Detection.v1i.yolov8/`.

The application uses the trained YOLO weights when available. If no model artifact is present, the backend falls back to a safe demo mode so the API remains functional while preserving the expected response contracts.

API summary

- GET /health
- GET /
- POST /predict
- POST /auth/register
- POST /auth/login
- POST /inspections
- GET /inspections
- GET /inspections/{inspection_id}
- GET /reports
- PATCH /reports/{report_id}/status
- POST /flood/predict

Inspection and authority workflow

The dashboard saves site name, address, optional GPS coordinates, filename, score, severity, detections, risk factors, recommendations, timestamp, and a report-backed repair status. History reads from SQLite. Authority and admin tokens can view reports and move them through `Open` -> `Assigned` -> `In Progress` -> `Repaired` -> `Verified`; normal users receive 403 for these actions.

GPS and map

GPS is optional and uses `navigator.geolocation`, which requires browser permission and a secure context in many deployments. Coordinates are stored only when the browser provides them. The Map tab lists saved coordinate-bearing inspections and links to OpenStreetMap; it does not invent a default location.

Flood detection limitation

Flood analysis is intentionally separate from PPE YOLO inference. No flood model is configured in this repository. `/flood/predict` returns `503 Model not configured` until a dedicated flood model is added; it never presents the construction model or fabricated heuristic output as flood detection.

Tests and SIH demo workflow

```powershell
python -m pytest -q
```

For the demo: start both services, confirm `/health`, log in or register, upload a real construction image, enter site details, optionally capture GPS, analyze, review the annotated result and recommendations, then open History and Map. Log in with an authority/admin account to review the generated report and persist repair status changes.

Known limitations

- The current token store is in memory and is intended for local/demo use; production should use expiring signed tokens and a managed identity store.
- Safety scores are deterministic engineering heuristics, not certified safety assessments.
- The current frontend uses an OpenStreetMap link workflow rather than a full interactive marker map library.
- Generated uploads and SQLite data are local runtime files and should be managed separately from source control.
