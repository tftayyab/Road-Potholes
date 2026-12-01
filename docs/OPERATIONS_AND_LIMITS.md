# Operations, security and known limits

## Run modes

- **Local:** FastAPI on port 8000, Vite development server on port 5173, MongoDB Community Server or MongoDB Atlas.
- **Google Colab:** clone the user's GitHub repository, install/start a temporary local MongoDB Community Server, reset and reseed the demo database, choose an Ollama model using currently free NVIDIA VRAM, run FastAPI, build the production Vite assets, serve them from the API process, and expose the UI/API with a temporary Cloudflare Quick Tunnel.
- **Docker Compose:** MongoDB, Ollama, FastAPI and Nginx frontend, with persistent volumes for database, model cache, imported road graph and citizen photos.

## Roles

- **Super administrator:** user access, audit trail, settings, imports and all application modules.
- **Government official:** road operations, import and maintenance workflows; cannot administer accounts or view the super-admin audit page.
- **Field inspector:** review defects and citizen reports, collect sensor data, record repairs and use location rules.
- **Data analyst:** analytical and road data; cannot view private citizen identities/submissions or export the citizen queue.
- **Citizen:** submit and track only their own reports and photos; cannot access inspection devices, staff repair records, or administrative functions.

All public temporary tunnels are internet-accessible. Use only synthetic data in the Colab demo. The JWT secret is generated per launch and the admin password is prompted without echo.

## Persistence

MongoDB stores application entities and the active OSM graph snapshot in separate collections. In Colab, `mongod` runs locally on `127.0.0.1:27017` and stores files under `/content/sri-mongodb-data`. The launcher drops the app database before each cell execution; FastAPI's startup seeder then restores the original sample dataset. The graph cache and uploaded files are also cleared on each launcher run. All Colab data is temporary and disappears when the runtime is deleted. The Docker configuration uses persistent Docker volumes. A durable private object-storage service must be integrated before relying on photo persistence outside that deployment.

## AI request flow

The AI Copilot offers both grounded executive-report jobs and a free-form question endpoint (`POST /api/llm/ask`). Free-form questions may cover the current MongoDB dataset or general technical topics. The backend uses Ollama's chat API first, then installed fallback models and the generate API if no final answer text is returned. Private model reasoning is never shown as the answer. The Colab launcher verifies generation through the same FastAPI helper used by the application.

## External dependency limits

- OpenStreetMap / Overpass availability, rate limits, and data freshness are outside the application. The free public tile server is not a general-purpose production tile CDN.
- Ollama model availability and performance depend on Colab GPU assignment, remaining VRAM, internet speed, and current model registry. The launcher uses fallback behavior, but cannot guarantee a GPU or that a selected model will load.
- Qwen vision provides descriptive triage only. It does not guarantee detection or severity accuracy.
- No road-damage model weights or labelled Karachi training set are bundled. Colab can optionally fetch a checkpoint from the external RDD-YOLO GitHub repository; review its AGPL-3.0 licence and model/data terms. RDD-YOLO evaluation results are not evidence of Karachi accuracy.
- The risk, condition, confidence, and maintenance-priority formulas are starter heuristics and require engineering review and field calibration. The API hides road condition scores until at least two sensor observations exist; unverified AI, citizen and sensor anomaly records do not by themselves alter the verified-defect score.
- The root-cause page explicitly shows unavailable datasets instead of claiming unverified causal relationships.

## Before operational deployment

Add database migrations, rate limiting, monitoring, backup/restore tests, TLS, secret rotation, durable private media storage, validation on labelled local data, hardware calibration, accessibility/security review, municipal dataset permissions, and load/penetration testing.
