# Ollama and AI report troubleshooting

## What the latest uploaded Colab log shows

In the latest run, Ollama did start successfully: the launcher found an existing server, downloaded `qwen3.5:4b`, received a non-empty `READY` response, and then passed the protected FastAPI `/api/llm/test` request. This means that particular run did not fail at Ollama startup. The remaining problem was that long report requests were being held open through the Cloudflare tunnel and could appear not to respond.

## What this update changes

- Area, route and overall summary requests can be started as background report jobs.
- The browser polls a short authenticated status endpoint instead of keeping one long HTTP request open while Ollama generates the report.
- The Copilot and route screens show progress and display an explicit error if the job fails.
- The API keeps the synchronous report endpoints for compatibility, while the UI uses the background job endpoints.
- All text-report and image-review calls use the same `_ollama_chat_text` helper with Qwen thinking disabled and installed backup-model support.
- Synthetic pothole SVGs are served from both `/demo-evidence/...` and the older `/api/demo-evidence/...` path, avoiding 404s from stale frontend URLs.

## How to check it

1. In Colab, confirm the startup output says `Backend-to-Ollama generation: VERIFIED` (or check the specific model named there).
2. Open AI Copilot and press **Test model**.
3. Generate an area report. The button should change to a preparation state and show progress while the background job runs.
4. The report should show either an Ollama AI report or a clearly labelled facts-only fallback. It must not silently remain blank.
5. Check a synthetic pothole image on the defect register; it should load through either supported evidence URL.

## Colab logs

- `/content/ollama-install.log`: installation and model pull output.
- `/content/ollama-server.log`: Ollama server process output.
- `/content/sri-backend.log`: FastAPI and background report-job errors.

Remove passwords, tokens, database URLs and private data before sharing diagnostic logs. Colab disconnects stop the local model and backend; rerun the notebook after a runtime reset.
