# Google Colab: single-cell launcher

1. Upload the complete project contents to your GitHub repository root (or make the repository private and provide a GitHub token when asked).
2. In Google Colab, select **Runtime → Change runtime type → GPU** when one is available.
3. Copy the entire `colab_launcher.py` file into a single Colab code cell and run it.
4. Enter the GitHub repository URL and optional branch name. The cell asks whether to fetch a pretrained road-damage checkpoint from the public RDD-YOLO GitHub repository (you can answer `n` to skip it). Then enter an optional GitHub token and a strong administrator password. No MongoDB URI or Atlas credentials are requested: the cell installs and starts a local MongoDB server inside the Colab runtime.
5. The cell clones/pulls your app, installs and starts `mongod` locally, drops the temporary `smartroad_intelligence` database, and then starts FastAPI. FastAPI's existing startup seed routine recreates the original demo roads, defects, devices, reports, sensor events, repairs and utility layers. The launcher also checks free GPU VRAM, selects a vision-capable Qwen3.5 model, installs Ollama, and optionally downloads an RDD-YOLO checkpoint plus its inference dependency. It verifies Node.js 20+ and npm, builds the optimized Vite frontend, checks that `frontend/dist/index.html` exists, and creates a temporary Cloudflare Quick Tunnel. A frontend build failure stops the dashboard launch rather than publishing a broken page.

**Important after updating the project:** replace the old files in your GitHub repository (`https://github.com/tftayyab/Road-Potholes.git`) with the complete contents of the latest project ZIP and push the commit. The Colab cell clones the GitHub repository; it does not automatically read a ZIP left on your computer. Then rerun the updated notebook. The corrected launcher downloads the official Ollama `.tar.zst` archive and extracts it with the Python `zstandard` wheel, so it does not depend on the unavailable Colab APT mirror or a system `zstd` executable. It starts `ollama serve`, downloads a primary and smaller backup model, and checks a real reply. It also stops before publishing a dashboard if Ollama installation or the app-level AI question test fails. Diagnostics are saved to `/content/ollama-install.log` and `/content/ollama-server.log`.

## GPU-based Ollama model selection

The launcher chooses based on **currently free NVIDIA VRAM**, not just the card's advertised memory. Approximate model weights are from the Ollama Qwen3.5 library; runtime memory is also needed for context and activations.

| Free NVIDIA VRAM | Selected model |
|---:|---|
| 27 GB or more | `qwen3.5:35b` |
| 23–26.9 GB | `qwen3.5:27b` |
| 10–22.9 GB | `qwen3.5:9b` |
| 6–9.9 GB | `qwen3.5:4b` |
| 4.5–5.9 GB | `qwen3.5:2b` |
| Less than 4.5 GB or CPU-only | `qwen3.5:0.8b` |

These thresholds include headroom, but no selection can guarantee that a model fits every Colab runtime. If model download or initialization fails, the launcher tries the 0.8B model. If Ollama cannot be installed or cannot generate an answer through the FastAPI backend, the launcher stops and prints the relevant logs instead of starting an AI-disabled dashboard. CPU-only inference can be slow. The model library lists Qwen3.5 models as text-and-image capable, with sizes from about 1.2 GB (0.8B) to 22 GB (35B): https://registry.ollama.com/library/qwen3.5

## Optional RDD-YOLO checkpoint

If enabled, the cell clones only the upstream `models/weights` and `rdd_yolo` paths into a separate Colab folder, looks for a real `.pt` checkpoint, and uses the largest suitable checkpoint it finds. It does not copy the upstream app into this repo. If a `.pt` file is not available (for example, if the upstream model is distributed only as ONNX or Git LFS did not fetch the binary), YOLO remains disabled and Ollama image review still works. The upstream repository declares AGPL-3.0; check licence and model terms before redistributing or deploying. Its benchmark metrics are not proof of accuracy on Karachi roads.

YOLO predictions can be saved from Image Lab to the defect review queue only when you provide GPS coordinates and enable the checkbox. Saved detections begin as `Needs review`; they do not automatically affect road-condition scores.

## Database and uploads

- The Colab launcher downloads MongoDB Community Server 8.0.38 as the official Ubuntu `.tgz` tarball (without using APT) and starts `mongod` bound to `127.0.0.1:27017`. It uses the `smartroad_intelligence` database; no Atlas account, URI or password is required.
- MongoDB's data files live under `/content/sri-mongodb-data`. On every execution of the one-cell launcher, the app database is dropped before FastAPI starts. The existing `backend/app/seed.py` startup routine then recreates the original sample roads, defects, users, sensor readings, repairs, reports, devices and utility layers. This guarantees a clean sample dataset every run rather than retaining earlier manual edits.
- The Colab launcher also recreates `/content/sri-data` on each run, clearing the file-based OSM cache and uploaded photos. All these files are temporary and disappear when the Colab runtime is deleted or reset. Closing only the browser tab does not necessarily terminate the Colab runtime immediately.
- These are synthetic demonstration records, not verified municipal observations. Do not use this disposable Colab database for real field records or production. There is no SQLite fallback or external database dependency in the Colab launcher.

## Security and access

The cell asks for a new admin password, generates a temporary JWT signing secret, and rotates the seeded administrator password on each launch. Both the dashboard and API are exposed through public temporary Quick Tunnel URLs. Do not share them or use real government/citizen data in a public test. Photos can only be retrieved by their owner or authorised staff. Quick Tunnel URLs change after a runtime restart.

## Restarting later / another computer

1. Open the same Colab notebook and select a GPU runtime if available.
2. Run the same cell again.
3. Enter the same GitHub repository URL and branch.
4. Enter a new administrator password. The cell starts a fresh temporary local MongoDB database and reloads the sample data.
5. Open the newly printed dashboard URL.

The GitHub repository stores the application code. MongoDB, database records, uploaded files, cached OSM data and Ollama model files all run inside the Colab VM. The database is reset every time the cell is executed and all local runtime data is lost when the Colab runtime is deleted. Keep the runtime running while using the app.

## New map, weather and utility-map features

- **Full-screen map:** opening Live Road Map hides the app sidebar and top bar. Use the Home icon at the top-right to return to Overview. The map automatically zooms to the currently available network / sample features.
- **Road line colours:** green = Good (80–100), yellow = Fair (60–79), orange = Poor (35–59), red = Critical (below 35), grey = Insufficient data. A thick bright-green line is a calculated inspection route, not a road-condition class.
- **Markers:** red circles are reported defects; marker size reflects reported severity, not the physical size of the pothole. Dark dots are road-network junctions used by route algorithms. Click a road, defect marker or utility feature for its details and provenance.
- **Separate filters:** filter road-condition bands independently from defect review status and defect type. Toggle road lines, defect reports, junctions and utility overlays separately.
- **Weather:** the app uses the free Open-Meteo API without an API key. It is free for non-commercial use and requires attribution; commercial deployments must review Open-Meteo service terms. It shows current conditions, recent daily averages / rain totals, and a seven-day forecast in detailed reports. Weather is an area-level model/reanalysis product, not a sensor at the exact pothole. Open-Meteo attribution is displayed in the app; its data is CC BY 4.0.
- **Upload utility maps:** use Workspace → Utility map layers. Upload `.geojson` / `.json` with WGS84 / EPSG:4326 coordinates. For a shapefile, open it in QGIS, reproject / export to EPSG:4326 GeoJSON, and upload it. Water pipelines, gas mains, drainage, sewer, electric and telecom layers have separate colours and visibility controls. A nearby utility is contextual information, not proof of damage cause.
- **Synthetic pothole evidence:** demo pothole reports use four bundled SVG illustrations with a visible synthetic-data warning. They are not real street photos or citizen submissions. Real private uploads remain separate and access-controlled.


### Try the utility-map uploader with sample files

The repository includes two ready-to-upload demonstration GeoJSON files:

- `examples/utility-layers/demo-water-lines.geojson`
- `examples/utility-layers/demo-gas-pipeline.geojson`

Open Workspace → Utility map layers, enter a layer name, choose Water pipeline or Gas pipeline, upload the matching file, and add it to the map. These route geometries are **synthetic examples**, not real Karachi utility records.


## Colab frontend and Ollama reliability notes

The Colab deployment builds the React UI with a relative API base and serves the frontend, API, and bundled demo evidence from one FastAPI origin and one Cloudflare Quick Tunnel. This avoids relying on two separately generated tunnel URLs. The launcher checks both the local frontend route and the public trycloudflare URL before printing the dashboard link.

Qwen3.5 is a thinking-capable Ollama model. Native `/api/chat` requests set the top-level `think: false` field so its final answer is returned in `message.content` rather than only in the separate `message.thinking` field. The launcher enables AI only after testing an actual model reply.


## Single-origin deployment and model response verification

The current Colab launcher builds the UI with a relative API base and serves the SPA, API and demo evidence from the same FastAPI process. It uses one Cloudflare Quick Tunnel, then checks the public URL response before displaying a successful dashboard link. This replaces the earlier two-tunnel setup, where a local frontend smoke test could pass even though the public UI tunnel had not been verified.

Qwen3.5 is a thinking-capable model. The backend requests final-only output with `think: false`, reads `message.content`, and never mistakes private reasoning text for the user-facing answer. When a chat request returns no final content, it retries with installed backup models and the Ollama `/api/generate` endpoint (preserving the system prompt and image payload when relevant). A model is enabled in the application only after the backend receives a non-empty test answer.


## Single-origin deployment and model response verification

The current Colab launcher builds the UI with a relative API base and serves the SPA, API and demo evidence from the same FastAPI process. It uses one Cloudflare Quick Tunnel, then checks the public URL response before displaying a successful dashboard link. This replaces the earlier two-tunnel setup, where a local frontend smoke test could pass even though the public UI tunnel had not been verified.

Qwen3.5 is a thinking-capable model. The backend requests final-only output with `think: false`, reads `message.content`, and never mistakes private reasoning text for the user-facing answer. When a chat request returns no final content, it retries with installed backup models and the Ollama `/api/generate` endpoint (preserving the system prompt and image payload when relevant). A model is enabled in the application only after the backend receives a non-empty test answer.


### Ollama live-generation verification

The launcher starts `ollama serve`, pulls the GPU-selected Qwen3.5 vision-language model, and installs a smaller backup model when available. After the FastAPI backend starts, it logs in as the temporary admin and calls the protected `/api/llm/test` endpoint. This verifies the same backend-to-Ollama path used by reports and image review. A simple `/api/tags` response only proves that Ollama is reachable and a model tag is installed; it does not prove that generation succeeds. The Copilot screen also has a **Test model** button.

Diagnostic logs: `/content/ollama-install.log`, `/content/ollama-server.log`, and `/content/sri-backend.log`. Do not share the database URL, GitHub token or admin password when sharing logs.


## Report jobs and synthetic evidence compatibility

Area, route and overall executive reports are started as background jobs. The browser polls the authenticated job status endpoint, so long local-model responses do not have to hold one Cloudflare HTTP request open. The report panel displays progress and shows the server error if a job fails. Synthetic SVG evidence is served at both `/demo-evidence/...` and the legacy `/api/demo-evidence/...` path.


## MongoDB collections and local development

The backend stores the same project data in MongoDB collections: `users`, `road_segments`, `defects`, `sensor_observations`, `sensor_window_events`, `citizen_reports`, `repairs`, `ignore_rules`, `devices`, `audit_logs`, `network_snapshots` and `infrastructure_layers`. The seed routine inserts the starter sample data into these collections and avoids overwriting existing real records. For local development, run MongoDB Community Server and configure `MONGODB_URI=mongodb://localhost:27017` plus `MONGODB_DATABASE=smartroad_intelligence` in `backend/.env`. In Colab, the one-cell launcher starts a temporary MongoDB Community Server locally and reseeds the database each time it runs; no external MongoDB service is used.

## Free-form Ollama questions

The AI Copilot has an **Ask RoadIntel AI** panel for custom questions. The `/api/llm/ask` endpoint combines the user's question with a compact current-data snapshot and uses the same Ollama generation helper as reports and vision review. It first checks `/api/chat` final content; if an Ollama build returns reasoning without a final answer, it tries installed backup models and then `/api/generate`, retaining both the system instructions and optional image input. The backend-to-Ollama test runs through FastAPI after the server starts, not only against Ollama's tags endpoint.


## Colab installer recovery (December 2026)

The Colab runtime used in testing may have an unavailable Ubuntu APT mirror. The launcher therefore avoids APT for the database and Ollama installation: MongoDB is installed from MongoDB's official Ubuntu `.tgz` tarball, and Ollama's official `.tar.zst` archive is streamed through Python's `zstandard` package installed by pip. A cached Ollama archive from a previously failed run is reused. The launcher does not publish a dashboard unless MongoDB responds, the original demo records are reseeded, the Ollama model replies, and a real free-form `/api/llm/ask` request succeeds.
