# Project validation report — summary jobs and evidence 404 fix

Validation performed against the updated Road-Potholes source package.

- Backend test suite: **41 passed**. This includes both synthetic SVG URL forms and authenticated background area / overall summary job polling.
- Python compilation: **passed** for the FastAPI app and Colab launcher.
- Frontend JSX / ES module syntax transpilation: **passed** using the installed TypeScript compiler parser.
- Colab launcher: updated API contract checks for background report endpoints and both evidence URLs.
- ZIP package integrity: **passed**; required frontend, backend, launcher, docs, sample utility layers and SVG evidence are included.
- Report behaviour: area, route and overall report jobs execute in a backend worker; browser requests poll for completion rather than holding one long Cloudflare request open.
- Synthetic image delivery: both `/demo-evidence/pothole-01.svg` and `/api/demo-evidence/pothole-01.svg` are covered by backend tests.

## Production-build limitation

A Vite production build could not be run in this packaging environment because the project `node_modules` are not installed here (`vite: not found`). The React source passed syntax transpilation, but that is not a production bundle test. The Colab launcher installs dependencies and runs `npm run build` in the user's runtime, and it stops if that build fails.

## Ollama verification

The latest Colab log supplied with this request reports that `qwen3.5:4b` generated `READY`, and that the protected backend-to-Ollama generation test passed. This establishes that Ollama was running in that specific session. It does not by itself prove the longer report-generation request completed. Background report jobs and polling are now used by the Copilot and route briefing screens to avoid a long Cloudflare request timing out.

## Data and operating limits

- Starter roads, defects, citizen reports, SVG evidence, sensor events, repairs and utility maps are synthetic unless a record explicitly states otherwise.
- The map evidence SVGs are illustrations, not real citizen photos.
- A background job is stored in process memory for the current backend session; restarting Colab clears pending/completed job status.
- Ollama must remain running in the same Colab runtime as FastAPI.
