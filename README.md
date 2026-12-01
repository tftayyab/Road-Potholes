# RoadIntel — Smart Road Intelligence System (Karachi)

A free-first, extensible prototype for road-condition monitoring, motorcycle survey telemetry, inspection planning, defect review and maintenance records. The interface is map-led and designed for university demonstration and later field integration.

> **Data honesty:** the bundled Karachi node/road graph, seeded condition records, defects, devices, sample citizen report and sample repair are synthetic demonstration records. They are not verified Karachi municipal observations. The app labels synthetic records. Real OpenStreetMap geometry can be imported separately, but OSM geometry does not provide road-condition scores.

## What is included

- **React + Vite dashboard:** responsive operations workspace plus a true edge-to-edge full-screen Leaflet map, explanatory map legend, clickable road / defect / utility details, independent road and defect filters, user-uploaded GeoJSON infrastructure layers, weather chip, road register, defect management, motorcycle fleet, citizen portal, repair history, Ignore System, survey coverage, maintenance outlook, analytics/CSV export, image lab, Ollama copilot and settings.
- **FastAPI backend:** authentication, role checks, input validation, database persistence, REST API, telemetry ingestion, window-based vibration classification with stored GPS-linked event records, CSV reporting, private citizen-photo uploads, administrative audit trail, free Open-Meteo weather context, GeoJSON infrastructure-layer storage, local model integration and optional computer-vision inference.
- **Database:** MongoDB is the primary database. Roads, defects, users, sensor readings, reports, repairs, infrastructure layers, audit records and imported OSM graph snapshots are stored in separate MongoDB collections. The project uses the same MongoDB backend locally, in Docker and in Colab. A legacy SQLAlchemy/SQLite fallback remains only for backwards-compatible automated tests.
- **Routing:** NetworkX graph algorithms, teaching expansion traces, multi-stop inspection planning and optional OpenStreetMap road graph import through OSMnx.
- **Ollama:** grounded plain-English executive reports plus optional vision-language road-photo review. The Colab launcher has an official-install fallback, server health checks, model pull, and a real test prompt before declaring AI ready.
- **Optional YOLO adapter:** accepts a compatible trained road-damage model. No model weights are bundled in this ZIP. The Colab launcher can optionally fetch a pretrained checkpoint from the external [RDD-YOLO GitHub project](https://github.com/ethical0101/RDD-YOLO), install its inference dependency, and configure the adapter. AI detections can be overlaid on the uploaded image and optionally saved as **Needs review** defect records when explicit GPS coordinates are supplied; they are never auto-verified.

## Quick start — Windows 10/11

Requirements: Python 3.10+, Node.js 20+, Git and MongoDB Community Server (or a MongoDB Atlas connection string). An NVIDIA GPU is optional.

1. Extract the ZIP and open a terminal in the project folder.
2. Start MongoDB Community Server locally (default URI `mongodb://localhost:27017`) or set `MONGODB_URI` in `backend/.env` to your MongoDB Atlas connection string. The default database name is `smartroad_intelligence`.
3. Start the backend:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --env-file .env --host 127.0.0.1 --port 8000
```

4. Open a second terminal and start the frontend:

```powershell
cd frontend
npm install
npm run dev
```

5. Open `http://localhost:5173`. API documentation is at `http://localhost:8000/docs`. The login form starts with a blank password field. Use the local demo password shown in the login card for a local run. In Google Colab, use the password entered in the launcher; it replaces the local default on each launch.

The backend writes to MongoDB when `MONGODB_URI` is set. The startup seeder inserts the synthetic demo sample records into MongoDB collections and preserves existing field records in normal local/Docker deployments. The Colab launcher deliberately drops its temporary app database before each new launch, so the demonstration records are rebuilt from the original seed data every time.

### Demo login

- Email: `admin@smartroad.local`
- Password: `RoadIntel@123`

Change the password before exposing the app to the internet. Set `JWT_SECRET` to a long random secret. The Colab launcher asks you for a new admin password and rotates it on each launch.

## Google Colab — one cell

See [`README_COLAB.md`](README_COLAB.md) or copy all of [`colab_launcher.py`](colab_launcher.py) into one Google Colab cell. The cell asks for a public GitHub repository URL and a strong admin password. It installs and starts MongoDB Community Server inside the Colab VM, resets the temporary `smartroad_intelligence` database, and lets FastAPI recreate the original synthetic sample data from `backend/app/seed.py`. It also checks the current GPU and VRAM, chooses a Qwen3.5 vision-language model, launches Ollama and FastAPI, builds the Vite production frontend, and creates a temporary Cloudflare Quick Tunnel. No MongoDB Atlas account or database URL is required.

The Colab database is local and temporary: its files live under `/content/sri-mongodb-data`, are reset on each cell execution, and disappear when the Colab runtime is deleted. This is intended for disposable demonstrations, not persistent records or production hosting.

## Optional data and AI integrations

### 1. Real Karachi driving network (OpenStreetMap)

In the signed-in application, open **System Settings → Import Karachi roads**. The backend needs OSMnx and access to the public Overpass service:

```bash
cd backend
pip install -r requirements-geospatial.txt
```

The import may take several minutes and depends on third-party Overpass service availability. To avoid downloading the entire metropolitan polygon into free Colab memory, it retrieves a connected 12 km network-distance extract around Saddar and caps it at 2,500 nodes. This is a real central-Karachi street extract, not full Karachi coverage. The graph is cached in `backend/data/karachi_osm_network.json` and an active snapshot is persisted in the configured database. New OSM road edges are stored with status **Insufficient data**, zero survey observations and zero confidence until real survey data is added. The original synthetic sample records are retained and identified as simulated.

OpenStreetMap data is available under the ODbL. Attribute OpenStreetMap contributors. The standard public tile service has a usage policy and is not an unrestricted production CDN. Review the [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/) before public or high-volume use.

### 2. Ollama language and image review

Install Ollama, start `ollama serve`, then pull a vision-capable model:

```bash
ollama pull qwen3.5:4b
```

Set these backend environment variables before starting FastAPI:

```env
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3.5:4b
```

The AI Copilot can generate grounded area/route reports and answer free-form questions through its Ask RoadIntel AI panel. Project-specific answers are grounded in a compact snapshot of MongoDB records. The AI copilot reports are generated from metrics supplied by the backend. The Image Lab can send a road photograph to the vision-capable Ollama model for a cautious descriptive review. This is not a calibrated road-damage detector and does not create bounding boxes.

### 3. Vibration-window classifier

The Motorcycle Fleet page can submit a multi-sample accelerometer window to `POST /api/sensors/classify-window`. Its output, GPS coordinates, model mode, extracted features and provenance are stored in `sensor_window_events`, listed by `GET /api/sensors/window-events`, and exportable as `vibration_windows` CSV. The sample test button sends simulated data. Without `backend/vibration_model.joblib`, the result is only a non-trained impact heuristic and must not be described as a pothole prediction. See [`docs/VIBRATION_AI.md`](docs/VIBRATION_AI.md) for data format and training instructions.

### 4. Optional object-detection model

A YOLO-style model is separate from the language model. The Colab cell offers to fetch an external pretrained checkpoint from [RDD-YOLO](https://github.com/ethical0101/RDD-YOLO) and points `YOLO_MODEL_PATH` at it. It does not copy that repository's application source into this project. Review its AGPL-3.0 licence and any model/dataset terms before modifying or redistributing it. Model metrics reported upstream are from its own test datasets, not a Karachi validation study.

For local setup, install the optional dependencies:

```bash
cd backend
pip install -r requirements-vision.txt
```

Place an authorised, compatible road-damage model at `models/road_damage.pt` or set `YOLO_MODEL_PATH` to its location. YOLO detections can optionally be saved to the review queue only when GPS coordinates are supplied; they remain unverified and do not change condition scores until staff review. A training script is included at `scripts/train_yolo.py`; see [`docs/AI_MODEL_SETUP.md`](docs/AI_MODEL_SETUP.md) for a dataset-YAML example and training command. The output must be validated on representative Karachi images before operational use. No trained `.pt` model or labelled Karachi dataset is bundled.

### 5. MongoDB storage

MongoDB is the application's database for local development, Docker and Colab. For a local run, install/start MongoDB Community Server and use:

```env
MONGODB_URI=mongodb://localhost:27017
MONGODB_DATABASE=smartroad_intelligence
```

For Colab, the one-cell launcher installs and starts a temporary local MongoDB Community Server at `mongodb://127.0.0.1:27017`. It uses `/content/sri-mongodb-data` and drops/reseeds `smartroad_intelligence` on each cell run. The Colab runtime is disposable, so database records disappear when that runtime is deleted. For persistent remote deployments, configure a reachable MongoDB Atlas URI and managed backups.

The SQLAlchemy/SQLite compatibility path remains only for the automated test suite; normal project deployments should set `MONGODB_URI` and use MongoDB.

## Five university concepts — code locations

Search the backend for these exact comments. The frontend contains a concept explainer and route visualizer.

1. `=== UNIVERSITY CONCEPT 1: A* SEARCH ===` — `backend/app/graph.py`
   - `f(n) = g(n) + h(n)`; current path objective is road distance.
2. `=== UNIVERSITY CONCEPT 2: UNIFORM COST SEARCH (UCS) ===` — `backend/app/graph.py`
   - Expands the lowest accumulated edge cost. The starter cost is a transparent distance × risk proxy, **not PKR**.
3. `=== UNIVERSITY CONCEPT 3: BREADTH-FIRST SEARCH (BFS) ===` — `backend/app/graph.py`
   - Explores connected junctions by depth and minimizes number of hops.
4. `=== UNIVERSITY CONCEPT 4: GREEDY BEST-FIRST SEARCH ===` — `backend/app/graph.py`
   - Prioritizes heuristic distance to goal; it is not guaranteed optimal.
5. `=== UNIVERSITY CONCEPT 5: STATE-SPACE REPRESENTATION ===` — `backend/app/graph.py`
   - Nodes are junction states; edges are road actions carrying distance, risk, condition and cost.

For the map, weather, utility layers and plain-English reporting guide, see [`docs/MAP_WEATHER_AI_REPORT_GUIDE.md`](docs/MAP_WEATHER_AI_REPORT_GUIDE.md). For model training setup, see [`docs/AI_MODEL_SETUP.md`](docs/AI_MODEL_SETUP.md). For the university explanation and a step-by-step demo plan, see [`docs/UNIVERSITY_DEMO.md`](docs/UNIVERSITY_DEMO.md). Operating limits and roles are documented in [`docs/OPERATIONS_AND_LIMITS.md`](docs/OPERATIONS_AND_LIMITS.md).

`POST /api/route/inspection-plan` orders selected inspection targets by priority and connects each leg with A*. It is a heuristic multi-stop plan, not a globally optimal travelling-salesperson solution.

## Main API routes

| Route | Purpose |
|---|---|
| `GET /api/health` | API, database and graph status |
| `POST /api/auth/login` | Login and bearer token |
| `GET /api/summary` | Dashboard metrics |
| `GET /api/map-data` | Network nodes, road edges and defect markers |
| `GET /api/roads`, `GET /api/roads/{id}` | Road register and detail |
| `POST /api/route` | A*, UCS, BFS or Greedy search |
| `POST /api/route/inspection-plan` | Priority-ordered multi-stop A* legs |
| `POST /api/network/import-osm` | Optional OSMnx network import (admin/official) |
| `GET/POST/PATCH /api/defects` | Defect register and verification |
| `POST /api/sensors/ingest` | Real or simulated device reading |
| `POST /api/sensors/simulate?count=30` | Generate demonstration readings |
| `GET/POST/PATCH /api/citizen/reports` | Citizen reporting workflow |
| `GET/POST /api/repairs` | Repair verification records |
| `GET/POST/DELETE /api/ignore-rules` | Location-specific exclusions |
| `GET/POST /api/devices` | Device registry |
| `GET /api/analytics` | Charts and triage queue |
| `GET /api/survey/coverage` | Survey completeness and stale segments |
| `GET /api/maintenance/outlook` | Transparent heuristic inspection windows, not ML predictions |
| `GET /api/reports/export?kind=roads` | CSV export (roads, defects, observations, citizen, repairs) |
| `GET /api/audit-logs` | Super-admin audit trail (latest 500 events maximum) |
| `GET /api/root-cause` | Evidence availability and missing datasets |
| `GET/POST /api/llm/*` | Ollama status, grounded report and visual review |
| `GET/POST /api/vision/*` | Optional trained YOLO inference |

Interactive API docs: `/docs`.

## Scoring, sensor and root-cause safeguards

- A single accelerometer impact is stored as a **vibration anomaly**, not automatically labelled as a pothole. Speed breakers, crossings, rough patches and manholes can create similar signals.
- Confidence incorporates GPS accuracy, signal quality, calibration and repeated observations. The current formula is a starter heuristic and needs field calibration.
- A road with fewer than two observations is **Insufficient data**. OSM street geometry alone never implies road quality.
- Condition changes from simulated readings are demonstration-only. The default seed contains synthetic road scores; treat them as sample values.
- Location ignore rules are category-specific, radius-based and expire when configured. They do not delete raw sensor readings; matching vibration anomalies do not lower the road-condition score until reviewed.
- The maintenance outlook is a transparent rule-based triage score, not a trained prediction or remaining-life estimate. Survey coverage requires at least two observations and a condition band. Root-cause cards intentionally report missing rainfall, traffic, pipeline, drainage and permit sources rather than inventing causal conclusions.
- Citizen submissions are separate from verified defects. Citizens can read only their own submissions; analysts cannot read the private citizen queue or export it. Uploaded photos can be read only by the owner or authorised inspection staff. In Colab, photo files live on the temporary VM unless a durable object-storage service is configured.

## Automated tests

```bash
cd backend
pip install pytest httpx
PYTHONPATH=. pytest -q
```

The tests cover the four search methods, graph state and OSM snapshot restoration, password hashing, signal classification, authentication, role permissions, private citizen reports and photos, audit logs, protected writes, sensor ingestion, ignore-rule scoring and CSV export.

## Docker option

An optional Compose stack is included. Copy `.env.docker.example` to `.env`, change all passwords/secrets, then run:

```bash
docker compose up --build
```

Open `http://localhost:8080`. To load the model after the stack is up:

```bash
docker compose exec ollama ollama pull qwen3.5:4b
```

## Existing open-source projects reviewed

The design uses established packages and patterns instead of claiming that these functions were invented from scratch:

- [RDD-YOLO](https://github.com/ethical0101/RDD-YOLO) — current GitHub project with FastAPI, React, OSM/Leaflet, computer vision, image/video/live-camera detection and a reproducible training pipeline. GitHub marks it **AGPL-3.0**. This ZIP does not copy its source or weights; check its licence obligations before integrating it.
- [Road Damage Detection Platform](https://github.com/thanhmaitran/road-damage-detection-platform) — modular FastAPI, React/TypeScript, RDD2022 training and evaluation structure. Its README states dataset download, training and evaluation must be run locally and does not claim unverified metrics.
- [OSMnx](https://github.com/gboeing/osmnx) — MIT-licensed street-network download, analysis and routing integration.
- [NetworkX](https://github.com/networkx/networkx) — graph data structures and shortest-path algorithms used in the required search lab.

## Production work still required

This is an extensive working prototype, not a certified municipal system. Before real city use: obtain approvals and real labelled Karachi data; calibrate motorcycle sensors; validate road scores with engineers; add PostGIS geometry and migrations; implement robust background ingestion and monitoring; secure file storage; rate-limit public forms; configure HTTPS and strong role permissions; conduct penetration tests; evaluate computer-vision models on Karachi conditions; and confirm third-party data licences and service policies.

## Window-based Vibration AI
A new window-analysis endpoint and Random Forest training pipeline are included. See `docs/VIBRATION_AI.md` for the API, CSV format, training command, and important validation limitations. The system does **not** ship a trained Karachi pothole vibration classifier; until a model is trained, the API returns a clearly marked heuristic event flag rather than pretending to identify potholes.

### Area reports, map navigation and route briefings

See `docs/MAP_WEATHER_AI_REPORT_GUIDE.md` for area-specific report filters, clickable record-to-map navigation, the map back button, the map-based ignore-rule picker, route-specific AI briefings and the six synthetic utility-map samples.

### Full-screen map, weather and utility networks

Open **Live road map** from the sidebar. The dedicated map fills the browser window; use the Back to previous section button in the top-right to return. The legend explains green / yellow / orange / red / grey road lines, red defect markers, dark junction dots and the bright-green route line. Road condition, defect status and defect type filters are independent. Click a feature for its details.

Open **Utility map layers** to add water, gas, drainage, sewer, power or telecom map data. Upload GeoJSON in WGS84 / EPSG:4326. QGIS can export shapefiles to GeoJSON. The layer is stored in the configured database and can be shown/hidden separately.

Weather context comes from Open-Meteo without an API key. It includes current values, a recent historical summary and the seven-day forecast; attribution is shown in the UI. Historical values are reanalysis estimates and forecast values are model output, not measurements at an individual road.

The seeded pothole images are four synthetic vector illustrations marked as demo evidence. They are not real photos.


Sample GeoJSON utility layers are included in `examples/utility-layers/`. They are synthetic examples for testing the upload screen only.


## Citizen photo location and AI Copilot

The Citizen Reporting Portal includes a map picker inside the photo-evidence section. A reporter can click or tap the map to set the precise report/photo coordinates; those latitude and longitude values are submitted with the photo URL and report record. Coordinates can still be edited manually. Citizen submissions remain unverified until an authorised reviewer checks them.

The AI Copilot uses a shared Ollama chat helper for city-wide, selected-area, route, free-form question-and-answer and image-review requests. The helper disables Qwen thinking using the top-level `think: false` request field, rejects reasoning-only/empty final answers, can retry with an installed smaller Qwen model, and falls back to Ollama’s `/api/generate` endpoint if `/api/chat` returns no final `message.content`. The Copilot's **Test model** button and the Colab launcher's backend-to-Ollama test perform actual generation, not just a model-tag lookup. See [Ollama troubleshooting](docs/OLLAMA_TROUBLESHOOTING.md).


## Long-running AI reports and demo evidence URLs

The area executive report, inspection-route briefing and overall summary UI use authenticated background report jobs. The browser starts a job and polls `/api/llm/jobs/{job_id}` for progress and the final result. This avoids keeping one Cloudflare request open during long Ollama generation or weather retrieval. The synchronous `/api/llm/area-report`, `/api/llm/route-report` and `/api/llm/report` endpoints remain available for compatibility.

Bundled synthetic pothole SVGs are served from both `/demo-evidence/<file>` and `/api/demo-evidence/<file>` to support older frontend asset paths.
