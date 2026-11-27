# Ollama troubleshooting

## What the uploaded Colab log showed

The uploaded log shows that the official Ollama installer completed, `qwen3.5:9b` was downloaded, and Ollama itself generated the word `READY`. The later `Ollama backend status: READY` message came from checking installed model tags. The old launcher did not make a protected generation request through the FastAPI backend, so it could report an installed model without proving that the application report path could use it.

## What this update changes

- All text-report and image-review calls use the same `_ollama_chat_text` helper.
- Qwen thinking is disabled using the top-level `think: false` parameter.
- Empty final `message.content` is treated as a failed generation; reasoning text is not presented as the report.
- If the selected model is missing or returns no final response, installed backups from `OLLAMA_FALLBACK_MODELS` are tried.
- The old `/api/llm/report` endpoint no longer bypasses that helper.
- The protected `POST /api/llm/test` endpoint performs an actual generation request. The Colab launcher calls this endpoint after starting the backend.
- AI Copilot shows a **Test model** action and reports which model actually generated the response.

## How to check it

1. Open AI Copilot in RoadIntel.
2. Press **Refresh Ollama connection**.
3. Press **Test model**.
4. A success response confirms backend-to-Ollama generation. If a backup model was used, the message identifies it.
5. Generate an area report or open the image lab to test the report and vision paths.

## Colab logs

- `/content/ollama-install.log`: installation and model pull output.
- `/content/ollama-server.log`: Ollama server process output.
- `/content/sri-backend.log`: FastAPI requests and backend errors.

Remove all passwords, access tokens, PostgreSQL URLs and private data before sharing diagnostic logs.

## Important limitation

Ollama and the selected model must be available inside the same live Colab runtime as the backend. Colab disconnection stops the session and its local Ollama process. Re-run the notebook after a runtime reset. This project does not expose port 11434 publicly; only the application tunnel should be used.
