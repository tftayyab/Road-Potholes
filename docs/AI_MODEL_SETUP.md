# AI model setup and training

## Ollama (reports and image descriptions)

Ollama is the local language / vision-language runtime used for the AI copilot and cautious road-photo descriptions. The Colab launcher chooses a Qwen3.5 vision-language tag using currently free NVIDIA VRAM. The model does not calculate the route, road score, sensor confidence or maintenance triage score; those are calculated by the backend.

Local setup example:

```bash
ollama serve
ollama pull qwen3.5:4b
```

Then set `OLLAMA_BASE_URL` and `OLLAMA_MODEL` in `backend/.env`. Qwen3.5 model variants available in the Ollama library are vision-capable (text + image); choose a size that leaves VRAM for the context window and operating system.

### Google Colab installer recovery

Colab is a container-like runtime and may not have a normal `systemd` service manager. The official install script can therefore return a non-zero exit code even when the runtime itself is otherwise usable. The launcher now:

1. Downloads and runs the official installer.
2. If it exits unsuccessfully, downloads the official Linux `.tar.zst` package and extracts it manually (including a `zstd` command fallback if the system `tar` cannot read zstd archives).
3. Checks `ollama --version`, starts `ollama serve` in the background, and polls `http://127.0.0.1:11434/api/tags`.
4. Pulls the selected Qwen3.5 model, checks that its tag appears in `/api/tags`, and sends a real test prompt to `/api/chat` before marking AI as ready. The request uses the top-level `"think": false` field because Qwen3.5 can otherwise put its reasoning in `message.thinking` and leave `message.content` empty.
5. Tries smaller Qwen3.5 vision models if the selected model cannot be pulled or loaded.

Diagnostics are written to `/content/ollama-install.log` and `/content/ollama-server.log`. If the installer fails again, open those files in Colab and inspect the last error. The app will still launch without Ollama, but the copilot will show the service as unavailable rather than claiming that it is ready.

## Reuse an existing road-damage model

The YOLO detector is a separate computer-vision component. No pretrained weights or labelled Karachi dataset are bundled in this repository. The Colab launcher optionally downloads checkpoints from the public [RDD-YOLO repository](https://github.com/ethical0101/RDD-YOLO) into a separate folder. It uses the checkpoint as an inference dependency; it does not copy that project's application source. RDD-YOLO declares AGPL-3.0, so review its terms before modifying/redistributing code, checkpoints or derivative work. Its published benchmarks are for its own held-out data and must not be represented as Karachi accuracy.

If you do not use an existing checkpoint, you can train a specialist model. Obtain a dataset whose images and YOLO-format labels you are authorised to use, and prepare a dataset YAML containing `train`, `val`, and `names` entries. Use classes that reflect the defects you want to identify.

Install optional dependencies:

```bash
python -m pip install -r backend/requirements-vision.txt
```

Example training command from the repository root:

```bash
python scripts/train_yolo.py --data path/to/road-damage.yaml --base-model yolo11n.pt --epochs 100 --imgsz 640 --batch -1 --output models/road_damage.pt
```

The script stores the best checkpoint as `models/road_damage.pt` and validation metrics beside it as `models/road_damage.metrics.json`. Training downloads the selected base weights if they are not already available. The validation split is not an independent test set; evaluate on a separate held-out set before reporting accuracy.

Configure the backend to use the resulting file:

```env
YOLO_MODEL_PATH=../models/road_damage.pt
```

If you use a checkpoint that imports custom Python modules from the upstream RDD-YOLO repository, also set `RDD_YOLO_ROOT` to that repository checkout, for example `RDD_YOLO_ROOT=../RDD-YOLO`. The Colab launcher sets this automatically when it downloads the upstream detector.

For Docker, the supplied Compose file mounts the root `models/` folder read-only at `/app/models` and sets `YOLO_MODEL_PATH=/app/models/road_damage.pt`. For Colab, the launcher fetches an upstream checkpoint into a separate temporary folder and sets `YOLO_MODEL_PATH` and `RDD_YOLO_ROOT` automatically. A locally trained model can also be made available by placing it in the project `models/` directory before pushing the repository.

## Model safety and limitations

- Qwen image review is descriptive triage, not object detection and not an engineering verdict.
- YOLO bounding boxes and class confidence are model outputs, not verified defect truth.
- Evaluate class definitions, precision/recall, false positives at manholes and speed breakers, GPS linkage, day/night images, rain, dust, camera angle, and different Karachi road materials.
- Do not train on synthetic demonstration records and then describe the result as accurate on real roads.


### Why a model can be installed but still appear unavailable

Qwen3.5 supports separate thinking and final-answer fields. If thinking is enabled by default, a short test can spend its output budget on the `thinking` field and return no `message.content`. The launcher now uses the documented top-level `think: false` flag on native `/api/chat` requests, and the report / image-review API calls do the same. A model is marked ready only after a non-empty final answer is received. If that check still fails, the app explicitly disables AI instead of reporting a false READY state.
