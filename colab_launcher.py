# Paste this entire file into ONE Google Colab cell.
# Paste this entire file into ONE Google Colab cell.
# It clones your GitHub repository, starts a temporary local MongoDB server,
# resets and reseeds the demo database, checks the runtime GPU, installs Ollama, and launches API + UI.
import os, re, sys, time, shutil, subprocess, secrets, getpass, platform, tarfile
from pathlib import Path

try:
    import requests
except ImportError:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "requests"], check=True)
    import requests
from IPython.display import display, HTML

print("ROAD INTELLIGENCE — TEMPORARY LOCAL MONGODB + OLLAMA GOOGLE COLAB LAUNCHER")
repo_url = input("GitHub repository URL: ").strip()
if not re.match(r"^https://github\.com/[^/]+/[^/]+(?:\.git)?/?$", repo_url):
    raise ValueError("Enter a GitHub repository URL such as https://github.com/username/SmartRoadIntelligence")
branch = input("Branch name (press Enter for the repository default): ").strip()
use_upstream_detector = input("Also install the pretrained RDD-YOLO road-damage model from GitHub? [Y/n]: ").strip().lower() not in ("n", "no")
github_token = getpass.getpass("GitHub token (optional; only needed for a private repository): ").strip()
# The database is deliberately local to this Colab VM. No Atlas URI or database credentials are needed.
mongo_uri = "mongodb://127.0.0.1:27017"
mongo_database = "smartroad_intelligence"
admin_password = getpass.getpass("Set a strong admin password for this Colab session (12+ characters): ").strip()
if len(admin_password) < 12:
    raise ValueError("Use an admin password with at least 12 characters. It will not be printed.")

# Stop old app/tunnel processes when this cell is run again in the same notebook.
# Keep Ollama running so the large model does not need to be downloaded a second time.
for process_name in ("backend", "frontend", "api_tunnel", "ui_tunnel", "app_tunnel"):
    previous_process = globals().get(process_name)
    try:
        if previous_process is not None and previous_process.poll() is None:
            previous_process.terminate()
            previous_process.wait(timeout=8)
    except Exception:
        try:
            previous_process.kill()
            previous_process.wait(timeout=5)
        except Exception:
            pass
for log_name in ("backend_log", "frontend_log"):
    previous_log = globals().get(log_name)
    try:
        if previous_log is not None and not previous_log.closed:
            previous_log.close()
    except Exception:
        pass

WORKDIR = Path("/content/SmartRoadIntelligence")
DATA_DIR = Path("/content/sri-data")
# Start each cell execution with a clean app-file workspace: demo graph cache and uploads
# from an earlier run must not leak into the freshly seeded demonstration session.
if DATA_DIR.exists():
    shutil.rmtree(DATA_DIR)
DATA_DIR.mkdir(parents=True, exist_ok=True)
# Reuse the checkout if the cell is rerun in the same live runtime; app data stays outside Git.
clone_env = os.environ.copy()
clone_env["GIT_TERMINAL_PROMPT"] = "0"
askpass_path = Path("/content/sri-git-askpass.sh")
if github_token:
    askpass_path.write_text('#!/bin/sh\ncase "$1" in *Username*) echo x-access-token ;; *Password*) echo "$SRI_GITHUB_TOKEN" ;; esac\n')
    askpass_path.chmod(0o700)
    clone_env["GIT_ASKPASS"] = str(askpass_path)
    clone_env["SRI_GITHUB_TOKEN"] = github_token
if WORKDIR.exists() and (WORKDIR / ".git").exists():
    subprocess.run(["git", "remote", "set-url", "origin", repo_url], cwd=WORKDIR, env=clone_env, check=True)
    if branch:
        subprocess.run(["git", "fetch", "--depth", "1", "origin", branch], cwd=WORKDIR, env=clone_env, check=True)
        subprocess.run(["git", "checkout", "-B", branch, "FETCH_HEAD"], cwd=WORKDIR, check=True)
    else:
        subprocess.run(["git", "pull", "--ff-only"], cwd=WORKDIR, env=clone_env, check=True)
else:
    if WORKDIR.exists():
        shutil.rmtree(WORKDIR)
    clone_cmd = ["git", "clone", "--depth", "1"]
    if branch:
        clone_cmd += ["--branch", branch]
    clone_cmd += [repo_url, str(WORKDIR)]
    subprocess.run(clone_cmd, env=clone_env, check=True)
clone_env.pop("SRI_GITHUB_TOKEN", None)
clone_env.pop("GIT_ASKPASS", None)
if askpass_path.exists():
    askpass_path.unlink()
if not (WORKDIR / "backend" / "app" / "main.py").exists():
    raise FileNotFoundError("The GitHub repository does not contain backend/app/main.py. Upload the complete project ZIP contents to the repository root first.")

# GPU probe: select based on available VRAM, not only the GPU model name.
gpu_info = "CPU-only runtime"
vram_total_gb = 0.0
vram_free_gb = 0.0
try:
    probe = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10)
    if probe.returncode == 0 and probe.stdout.strip():
        gpu_info = probe.stdout.strip().splitlines()[0]
        parts = [part.strip().replace(",", "") for part in gpu_info.split(",")]
        if len(parts) >= 3:
            vram_total_gb = float(parts[1]) / 1024
            vram_free_gb = float(parts[2]) / 1024
except Exception:
    pass
# Model choice is based on FREE VRAM, leaving headroom for the runtime and context cache.
if vram_free_gb >= 27:
    model = "qwen3.5:35b"
elif vram_free_gb >= 23:
    model = "qwen3.5:27b"
elif vram_free_gb >= 10:
    model = "qwen3.5:9b"
elif vram_free_gb >= 6:
    model = "qwen3.5:4b"
elif vram_free_gb >= 4.5:
    model = "qwen3.5:2b"
else:
    model = "qwen3.5:0.8b"
print("Detected runtime:", gpu_info)
print("Total VRAM:", round(vram_total_gb, 1), "GB" if vram_total_gb else "(no NVIDIA GPU detected)")
print("Free VRAM used for model selection:", round(vram_free_gb, 1), "GB")
print("Selected Ollama vision-language model:", model)

# Optional reuse of the existing RDD-YOLO road-damage project. We only use its
# pretrained checkpoint and model package; this app's own backend/frontend are
# not replaced. Read the upstream AGPL-3.0 terms before modifying/redistributing.
RDD_ROOT = Path("/content/RDD-YOLO-upstream")
YOLO_CHECKPOINT = WORKDIR / "models" / "road_damage.pt"
if use_upstream_detector:
    try:
        if not (RDD_ROOT / ".git").exists():
            if RDD_ROOT.exists():
                shutil.rmtree(RDD_ROOT)
            subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
                            "https://github.com/ethical0101/RDD-YOLO.git", str(RDD_ROOT)], check=True)
            subprocess.run(["git", "sparse-checkout", "set", "models/weights", "rdd_yolo"], cwd=RDD_ROOT, check=True)
        # Ensure Git LFS assets are materialised rather than leaving small pointer files.
        lfs_check = subprocess.run(["git", "lfs", "version"], capture_output=True, text=True)
        if lfs_check.returncode == 0:
            subprocess.run(["git", "lfs", "install"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "lfs", "pull"], cwd=RDD_ROOT, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            print("Git LFS is not installed in this Colab image; continuing with any checkpoint already present in the repository.")
        candidates = [p for p in (RDD_ROOT / "models" / "weights").rglob("*.pt")
                      if p.is_file() and p.stat().st_size > 5 * 1024 * 1024]
        if candidates:
            # Prefer the latest/extended YOLO26s checkpoint when checkpoint names are informative.
            candidates.sort(key=lambda p: ("f2" in p.name.lower(), "best" in p.name.lower(), p.stat().st_size), reverse=True)
            YOLO_CHECKPOINT = candidates[0]
            print("RDD-YOLO checkpoint selected:", YOLO_CHECKPOINT.name, "(", round(YOLO_CHECKPOINT.stat().st_size/1024/1024), "MB )")
        else:
            print("No downloaded .pt checkpoint was found (the upstream web demo may use ONNX). YOLO will remain disabled.")
    except Exception as exc:
        print("WARNING: RDD-YOLO could not be downloaded:", exc)
        print("The rest of the application will still run; Ollama vision remains available.")

# Ollama is essential for report generation. Install the official Linux archive without apt/zstd CLI,
# start its local API server, and prove that a vision-language model can generate a real answer.
ollama_process = globals().get("ollama_process")
ollama_ready = False
ollama_log_path = Path("/content/ollama-install.log")
ollama_server_log_path = Path("/content/ollama-server.log")
ollama_log_lines = []

def ollama_log(message):
    print(message)
    ollama_log_lines.append(str(message))
    ollama_log_path.write_text("\n".join(ollama_log_lines) + "\n", encoding="utf-8")

def _download_large_archive(url, destination, minimum_bytes, label, timeout=2400):
    """Download with retries; reuse a complete archive from a failed earlier Colab run."""
    destination = Path(destination)
    if destination.exists() and destination.stat().st_size >= minimum_bytes:
        ollama_log(f"[{label}] reusing cached archive ({destination.stat().st_size / (1024**2):.0f} MiB).")
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.unlink(missing_ok=True)
    if not shutil.which("curl"):
        raise RuntimeError("curl is required to download the official Linux archive, but it is not installed.")
    command = [
        "curl", "-fL", "--retry", "5", "--retry-delay", "3", "--connect-timeout", "30",
        "--output", str(destination), url,
    ]
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if result.returncode != 0 or not destination.exists() or destination.stat().st_size < minimum_bytes:
        detail = (result.stdout or "").strip()[-6000:]
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"{label} download failed (exit {result.returncode}). {detail}")
    ollama_log(f"[{label}] downloaded {destination.stat().st_size / (1024**2):.0f} MiB.")
    return destination


def _import_zstandard():
    """Get the Python wheel; this avoids apt and the missing system zstd executable."""
    try:
        import zstandard
        return zstandard
    except ImportError:
        ollama_log("Installing the Python zstandard wheel with pip (no apt packages are needed)...")
        install = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--prefer-binary", "zstandard"],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600, check=False,
        )
        if install.returncode != 0:
            raise RuntimeError("Could not install the Python zstandard wheel from PyPI: " + (install.stdout or "")[-5000:])
        import zstandard
        return zstandard


def _extract_ollama_archive(archive_path, destination="/usr"):
    """Stream-extract Ollama's official .tar.zst without buffering its 1+ GB contents."""
    zstandard = _import_zstandard()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    ollama_log("Extracting the official Ollama .tar.zst with Python streaming decompression...")
    try:
        with Path(archive_path).open("rb") as compressed:
            with zstandard.ZstdDecompressor().stream_reader(compressed) as decompressed:
                with tarfile.open(fileobj=decompressed, mode="r|") as archive:
                    for member in archive:
                        # Reject paths that could escape /usr; the official archive uses bin/ and lib/.
                        member_path = (destination / member.name).resolve()
                        if not member_path.is_relative_to(destination.resolve()):
                            raise RuntimeError(f"Unsafe path in Ollama archive: {member.name}")
                        archive.extract(member, path=destination, filter="data")
    except Exception as exc:
        raise RuntimeError(f"Could not decompress/extract the Ollama archive: {type(exc).__name__}: {exc}") from exc
    binary_candidates = (Path("/usr/bin/ollama"), Path("/usr/local/bin/ollama"), Path("/usr/ollama"))
    binary = next((candidate for candidate in binary_candidates if candidate.is_file()), None)
    if binary is None:
        raise RuntimeError("The Ollama archive extracted, but its bin/ollama executable was not found under /usr.")
    os.chmod(binary, 0o755)
    return str(binary)


def install_ollama():
    """Install the official Ollama Linux archive without depending on apt or zstd CLI."""
    architecture = platform.machine().lower()
    archive_arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(architecture)
    if not archive_arch:
        raise RuntimeError(f"Ollama does not provide a supported Linux archive for {architecture!r}.")

    existing_binary = shutil.which("ollama")
    if existing_binary:
        existing_check = subprocess.run([existing_binary, "--version"], text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30, check=False)
        if existing_check.returncode == 0:
            ollama_log("Ollama binary already exists: " + existing_binary + " | " + (existing_check.stdout or "").strip())
            return existing_binary
        ollama_log("An existing Ollama executable failed its version check; replacing it with the official archive.")
        try:
            Path(existing_binary).unlink()
        except OSError as exc:
            ollama_log("Could not remove the broken executable; extraction will overwrite it: " + str(exc))

    # Install the small Python decompressor before fetching Ollama's 1+ GB archive.
    # If PyPI is temporarily unavailable, fail early rather than wasting the large download.
    _import_zstandard()
    archive_name = f"ollama-linux-{archive_arch}.tar.zst"
    archive_path = Path("/content") / archive_name
    archive_url = f"https://ollama.com/download/{archive_name}"
    # The user's failed run already downloaded this entire archive. Reuse it instead of
    # downloading another 1.5 GB when this corrected cell is run in the same runtime.
    _download_large_archive(archive_url, archive_path, minimum_bytes=100 * 1024 * 1024,
                            label="Official Ollama Linux archive", timeout=3600)
    binary = _extract_ollama_archive(archive_path, destination="/usr")
    check = subprocess.run([binary, "--version"], text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=45, check=False)
    if check.returncode != 0:
        raise RuntimeError("Ollama was extracted but failed its --version check: " + (check.stdout or "")[-3000:])
    ollama_log("Official Ollama installation completed: " + binary + " | " + (check.stdout or "").strip())
    # Free the large compressed archive after a verified successful extraction.
    archive_path.unlink(missing_ok=True)
    return binary

try:
    ollama_executable = install_ollama()
    ollama_executable = shutil.which("ollama") or ollama_executable
    if not ollama_executable:
        raise RuntimeError("Ollama installation completed but no executable is on PATH. See /content/ollama-install.log")
    version_result = subprocess.run([ollama_executable, "--version"], text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=30, check=False)
    ollama_log("Ollama binary check: " + (version_result.stdout or "").strip())
    if version_result.returncode != 0:
        raise RuntimeError("Ollama executable failed its --version check")
    # Reuse a healthy server when this entire cell is run again.
    try:
        tags_response = requests.get("http://127.0.0.1:11434/api/tags", timeout=3)
        tags_response.raise_for_status()
        ollama_ready = True
        ollama_log("An existing Ollama server is already responding.")
    except Exception:
        ollama_ready = False
    if not ollama_ready:
        server_env = os.environ.copy()
        server_env["OLLAMA_HOST"] = "127.0.0.1:11434"
        server_env["OLLAMA_FLASH_ATTENTION"] = "1"
        server_env["OLLAMA_KV_CACHE_TYPE"] = "q8_0"
        ollama_server_log = open(ollama_server_log_path, "a", encoding="utf-8")
        server_env["OLLAMA_NUM_PARALLEL"] = "1"
        server_env["OLLAMA_MAX_LOADED_MODELS"] = "1"
        server_env["OLLAMA_KEEP_ALIVE"] = "10m"
        ollama_process = subprocess.Popen([ollama_executable, "serve"],
            stdout=ollama_server_log, stderr=subprocess.STDOUT, env=server_env)
        globals()["ollama_server_log"] = ollama_server_log
    for _ in range(90):
        try:
            tags_response = requests.get("http://127.0.0.1:11434/api/tags", timeout=3)
            tags_response.raise_for_status()
            ollama_ready = True
            break
        except Exception:
            if ollama_process is not None and ollama_process.poll() is not None:
                raise RuntimeError(f"Ollama server process exited with code {ollama_process.returncode}. See {ollama_server_log_path}")
            time.sleep(2)
    if not ollama_ready:
        raise RuntimeError(f"Ollama API did not become ready within 3 minutes. See {ollama_server_log_path}")

    # Try the VRAM-selected vision-language model first; if download fails, use a smaller
    # official Qwen3.5 vision model so both text reports and image review still work.
    model_candidates = [model]
    fallback = "qwen3.5:4b" if vram_free_gb >= 6 else "qwen3.5:2b" if vram_free_gb >= 3 else "qwen3.5:0.8b"
    if fallback not in model_candidates:
        model_candidates.append(fallback)
    if "qwen3.5:0.8b" not in model_candidates:
        model_candidates.append("qwen3.5:0.8b")
    model_ready = False
    model_errors = []
    for candidate in model_candidates:
        ollama_log(f"Pulling Ollama model {candidate}. This may take a few minutes on a first run; download output will be saved in /content/ollama-install.log ...")
        try:
            pull = subprocess.run([ollama_executable, "pull", candidate], text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=5400, check=False)
        except Exception as exc:
            model_errors.append(f"{candidate}: pull failed: {exc}")
            ollama_log(f"Model pull failed for {candidate}: {exc}")
            continue
        pull_text = (pull.stdout or "").strip()
        if pull_text:
            print(pull_text[-5000:])
            ollama_log(f"Pull output for {candidate}:\n{pull_text[-10000:]}")
        if pull.returncode != 0:
            model_errors.append(f"{candidate}: pull exit code {pull.returncode}")
            continue
        try:
            tags = requests.get("http://127.0.0.1:11434/api/tags", timeout=10).json().get("models", [])
            installed_names = [item.get("name", "") for item in tags]
            if candidate not in installed_names and candidate + ":latest" not in installed_names:
                model_errors.append(f"{candidate}: model tag missing after pull")
                continue
            # A real prompt proves model loading works, not merely that the server responds.
            test = requests.post("http://127.0.0.1:11434/api/chat", json={
                "model": candidate, "stream": False, "think": False,
                "options": {"num_ctx": 1024, "num_predict": 48, "temperature": 0},
                "messages": [{"role": "user", "content": "Reply with the single word READY."}]}, timeout=240)
            test.raise_for_status()
            reply = test.json().get("message", {}).get("content", "").strip()
            if not reply:
                raise RuntimeError("model loaded but returned an empty test response")
            model = candidate
            model_ready = True
            ollama_log(f"Ollama is healthy. Model {model} replied to a test prompt: {reply[:120]}")
            break
        except Exception as exc:
            model_errors.append(f"{candidate}: {exc}")
    if not model_ready:
        raise RuntimeError("No Qwen3.5 model could be pulled and tested. " + " | ".join(model_errors))

    # Keep the next smaller vision-capable model installed, not a duplicate of the
    # primary model selected after any download fallbacks.
    backup_order = ["qwen3.5:4b", "qwen3.5:2b", "qwen3.5:0.8b"]
    backup_model = backup_order[backup_order.index(model) + 1] if model in backup_order and backup_order.index(model) + 1 < len(backup_order) else (backup_order[0] if model not in backup_order else "")
    if backup_model:
        current_tags = requests.get("http://127.0.0.1:11434/api/tags", timeout=10).json().get("models", [])
        current_names = [item.get("name", "") for item in current_tags]
        if backup_model not in current_names and backup_model + ":latest" not in current_names:
            ollama_log(f"Installing smaller backup Ollama model {backup_model} for report/question/image fallback...")
            backup_pull = subprocess.run([ollama_executable, "pull", backup_model], text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=2400, check=False)
            backup_output = (backup_pull.stdout or "").strip()
            if backup_output:
                ollama_log(f"Backup model pull output for {backup_model}:\n{backup_output[-8000:]}")
            if backup_pull.returncode == 0:
                ollama_log(f"Backup model {backup_model} installed.")
            else:
                ollama_log(f"Backup model {backup_model} could not be installed (exit {backup_pull.returncode}); primary model remains selected.")
    else:
        ollama_log("The smallest 0.8B model is selected; no smaller backup is available.")
except Exception as exc:
    ollama_ready = False
    model = ""
    print("\nFATAL: Ollama setup did not pass its installation/model-generation checks.")
    print("Install log: /content/ollama-install.log")
    print("Server log: /content/ollama-server.log")
    raise RuntimeError(
        "Ollama is required for this deployment, so the launcher stopped instead of publishing an AI-disabled dashboard. "
        f"Root cause: {type(exc).__name__}: {exc}"
    ) from exc

# Colab normally includes Node.js. This block is safe to run by itself too:
# initialise the flag before the try/except so NameError cannot occur.
def get_node_major_version():
    node_executable = shutil.which("node")
    if not node_executable:
        return None
    try:
        version_text = subprocess.check_output([node_executable, "--version"], text=True, stderr=subprocess.STDOUT).strip()
        match = re.fullmatch(r"v?(\d+)\.\d+\.\d+", version_text)
        return int(match.group(1)) if match else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None

node_major = get_node_major_version()
node_ok = node_major is not None and node_major >= 20
if not node_ok:
    raise RuntimeError(
        "Node.js 20 or newer is required for the React production build. "
        "This launcher does not use apt because the current Colab apt mirror is unavailable; "
        "select a standard Colab runtime with Node.js 20+ or install Node.js before rerunning."
    )
if not shutil.which("npm"):
    raise RuntimeError("Node.js is installed, but npm is missing. Re-run the Node.js installation step.")
print("Node.js:", subprocess.check_output(["node", "--version"], text=True).strip(),
      "| npm:", subprocess.check_output(["npm", "--version"], text=True).strip())

# Runtime environment (secrets are never printed).
env = os.environ.copy()
env["MONGODB_URI"] = mongo_uri
env["MONGODB_DATABASE"] = mongo_database
env.pop("MONGO_URI", None)
env.pop("DATABASE_URL", None)
env["SMARTROAD_GRAPH_CACHE"] = str(DATA_DIR / "karachi_osm_network.json")
env["UPLOAD_DIR"] = str(DATA_DIR / "uploads")
env["JWT_SECRET"] = secrets.token_urlsafe(48)
env["ADMIN_EMAIL"] = "admin@smartroad.local"
env["ADMIN_PASSWORD"] = admin_password
env["ROTATE_ADMIN_PASSWORD"] = "1"
env["OLLAMA_BASE_URL"] = "http://127.0.0.1:11434"
env["OLLAMA_MODEL"] = model or "qwen3.5:4b"
env["OLLAMA_ENABLED"] = "1" if model else "0"
env["OLLAMA_NUM_CTX"] = "8192"
env["OLLAMA_MAX_CONTEXT"] = "12288"
env["OLLAMA_FALLBACK_MODELS"] = "qwen3.5:4b,qwen3.5:2b,qwen3.5:0.8b"
env["OLLAMA_FLASH_ATTENTION"] = "1"
env["OLLAMA_KV_CACHE_TYPE"] = "q8_0"
env["YOLO_MODEL_PATH"] = str(YOLO_CHECKPOINT) if YOLO_CHECKPOINT.is_file() else ""
env["RDD_YOLO_ROOT"] = str(RDD_ROOT) if RDD_ROOT.exists() else ""
env["OLLAMA_NUM_PARALLEL"] = "1"
env["OLLAMA_MAX_LOADED_MODELS"] = "1"
env["OLLAMA_KEEP_ALIVE"] = "10m"
env["CORS_ORIGINS"] = "*"
env["PYTHONUNBUFFERED"] = "1"

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", "backend/requirements.txt"], cwd=WORKDIR, check=True)

# Install MongoDB Community Server inside the Colab VM and run mongod locally.
# Its files live under /content, not on an external/managed database service.
from pymongo import MongoClient

MONGO_DATA_DIR = Path("/content/sri-mongodb-data")
MONGO_LOG_PATH = Path("/content/sri-mongod.log")
MONGO_URI = "mongodb://127.0.0.1:27017"
MONGO_DB_NAME = "smartroad_intelligence"


def _local_mongo_client(timeout_ms=2500):
    return MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=timeout_ms,
        connectTimeoutMS=timeout_ms,
        tz_aware=True,
    )


def install_local_mongodb():
    """Install the official MongoDB Community .tgz directly; do not depend on apt mirrors."""
    release = {}
    try:
        release = platform.freedesktop_os_release()
    except Exception:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                release[key] = value.strip().strip('"')

    distro = release.get("ID", "").lower()
    codename = release.get("VERSION_CODENAME") or release.get("UBUNTU_CODENAME") or ""
    machine = platform.machine().lower()
    archive_arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(machine)
    ubuntu_platform = {"focal": "ubuntu2004", "jammy": "ubuntu2204", "noble": "ubuntu2404"}.get(codename)
    if distro != "ubuntu" or not ubuntu_platform or not archive_arch:
        raise RuntimeError(
            "The temporary MongoDB tarball installer supports Ubuntu 20.04/22.04/24.04 on x86_64 or ARM64; "
            f"detected distro={distro!r}, codename={codename!r}, architecture={machine!r}."
        )

    mongodb_version = "8.0.38"
    archive_name = f"mongodb-linux-{archive_arch}-{ubuntu_platform}-{mongodb_version}.tgz"
    archive_path = Path("/content") / archive_name
    archive_url = f"https://fastdl.mongodb.org/linux/{archive_name}"
    install_root = Path("/content/sri-mongodb-install")
    install_root.mkdir(parents=True, exist_ok=True)
    mongod_binary = None

    # Reuse a previously extracted binary if the notebook is being rerun in the same runtime.
    existing = list(install_root.glob("mongodb-linux-*/bin/mongod"))
    if existing:
        mongod_binary = existing[0]
    else:
        print(f"Downloading official MongoDB Community {mongodb_version} tarball for {ubuntu_platform} ({archive_arch})...")
        if archive_path.exists() and archive_path.stat().st_size < 20 * 1024 * 1024:
            archive_path.unlink()
        if not archive_path.exists():
            command = [
                "curl", "-fL", "--retry", "5", "--retry-delay", "3", "--connect-timeout", "30",
                "--output", str(archive_path), archive_url,
            ]
            result = subprocess.run(command, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=2400, check=False)
            if result.returncode != 0 or not archive_path.exists() or archive_path.stat().st_size < 20 * 1024 * 1024:
                archive_path.unlink(missing_ok=True)
                raise RuntimeError(
                    "Could not download MongoDB's official tarball. "
                    f"URL: {archive_url}\n{(result.stdout or '')[-5000:]}"
                )
        print(f"MongoDB archive ready ({archive_path.stat().st_size / (1024**2):.0f} MiB); extracting...")
        extract_result = subprocess.run(
            ["tar", "-xzf", str(archive_path), "-C", str(install_root)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900, check=False,
        )
        if extract_result.returncode != 0:
            raise RuntimeError("MongoDB tarball extraction failed: " + (extract_result.stdout or "")[-5000:])
        candidates = list(install_root.glob("mongodb-linux-*/bin/mongod"))
        if not candidates:
            raise RuntimeError("MongoDB archive extracted, but bin/mongod was not found.")
        mongod_binary = candidates[0]

    # Check shared libraries before attempting to start mongod. Colab's Ubuntu image
    # usually already has these runtime libraries; this reveals exactly what's missing.
    if shutil.which("ldd"):
        dependencies = subprocess.run(["ldd", str(mongod_binary)], text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        missing = [line.strip() for line in (dependencies.stdout or "").splitlines() if "not found" in line]
        if missing:
            raise RuntimeError("MongoDB is missing OS shared libraries in this Colab image:\n" + "\n".join(missing))

    version_check = subprocess.run([str(mongod_binary), "--version"], text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45, check=False)
    if version_check.returncode != 0:
        raise RuntimeError("MongoDB mongod failed its --version check: " + (version_check.stdout or "")[-4000:])
    path_link = Path("/usr/local/bin/mongod")
    try:
        if path_link.exists() or path_link.is_symlink():
            path_link.unlink()
        path_link.symlink_to(mongod_binary)
    except OSError:
        # The absolute path is returned below, so a PATH symlink is only a convenience.
        pass
    print("MongoDB Community Server installed:", (version_check.stdout or "").splitlines()[0])
    print("MongoDB executable:", mongod_binary)
    return str(mongod_binary)


def ensure_local_mongodb():
    """Reuse this notebook's mongod on reruns, or install/start it on a fresh Colab VM."""
    global mongo_process
    probe = _local_mongo_client(timeout_ms=1200)
    try:
        probe.admin.command("ping")
        print("Local MongoDB is already running at 127.0.0.1:27017.")
        probe.close()
        return
    except Exception:
        probe.close()

    mongod_binary = shutil.which("mongod")
    if not mongod_binary:
        mongod_binary = install_local_mongodb()
    if not mongod_binary or not Path(mongod_binary).is_file():
        raise RuntimeError("MongoDB installation completed, but the mongod executable was not found.")

    # Package post-install scripts may have attempted to start the default service.
    # Stop that service before launching our dedicated, Colab-temporary dbPath.
    subprocess.run(
        ["bash", "-lc", "(service mongod stop >/dev/null 2>&1 || true); (pkill -TERM -x mongod >/dev/null 2>&1 || true)"],
        check=False,
    )
    time.sleep(2)
    subprocess.run(["bash", "-lc", "pkill -KILL -x mongod >/dev/null 2>&1 || true"], check=False)

    MONGO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    mongo_process = subprocess.Popen(
        [
            mongod_binary,
            "--dbpath", str(MONGO_DATA_DIR),
            "--bind_ip", "127.0.0.1",
            "--port", "27017",
            "--logpath", str(MONGO_LOG_PATH),
            "--logappend",
            "--wiredTigerCacheSizeGB", "0.5",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    globals()["mongo_process"] = mongo_process

    for _ in range(45):
        try:
            ready_client = _local_mongo_client(timeout_ms=2000)
            ready_client.admin.command("ping")
            ready_client.close()
            print("Temporary local MongoDB started successfully at 127.0.0.1:27017.")
            print("MongoDB data directory:", MONGO_DATA_DIR, "| log:", MONGO_LOG_PATH)
            return
        except Exception:
            if mongo_process.poll() is not None:
                detail = MONGO_LOG_PATH.read_text(errors="ignore")[-5000:] if MONGO_LOG_PATH.exists() else "No MongoDB log was created."
                raise RuntimeError(f"mongod exited with code {mongo_process.returncode}.\n{detail}")
            time.sleep(2)
    detail = MONGO_LOG_PATH.read_text(errors="ignore")[-5000:] if MONGO_LOG_PATH.exists() else "No MongoDB log was created."
    raise RuntimeError(f"Local MongoDB did not become ready on port 27017.\n{detail}")


ensure_local_mongodb()
mongo_client_check = _local_mongo_client(timeout_ms=15000)
mongo_client_check.admin.command("ping")
# A clean database at every launch restores the exact synthetic sample data
# through backend/app/seed.py when FastAPI's lifespan starts.
mongo_client_check.drop_database(MONGO_DB_NAME)
print("Fresh local MongoDB database prepared:", MONGO_DB_NAME)
mongo_client_check.close()
subprocess.run([sys.executable, "-m", "compileall", "-q", "backend/app", "backend/train_vibration_model.py"],
               cwd=WORKDIR, check=True)
print("Backend Python files compiled successfully.")
if env["YOLO_MODEL_PATH"]:
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", "backend/requirements-vision.txt"], cwd=WORKDIR, check=True)
        print("Optional YOLO inference dependencies installed.")
    except Exception as exc:
        print("WARNING: YOLO dependencies could not be installed; disabling the detector:", exc)
        env["YOLO_MODEL_PATH"] = ""
try:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "osmnx>=2.0,<3.0"], check=True)
    print("OSMnx installed: real Karachi road-network import is available in System Settings.")
except Exception as exc:
    print("WARNING: OSMnx could not be installed; the demonstration graph still works:", exc)
FRONTEND_DIR = WORKDIR / "frontend"
if not (FRONTEND_DIR / "package.json").is_file():
    raise FileNotFoundError("frontend/package.json is missing. Check that the GitHub repository contains the full project at its root.")
# Retry transient registry/network problems in Colab; keep output visible for diagnosis.
subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--fetch-retries=3", "--fetch-timeout=300000"],
               cwd=FRONTEND_DIR, check=True)
if not (FRONTEND_DIR / "node_modules" / ".bin" / "vite").exists():
    raise RuntimeError("Frontend dependencies were not installed correctly: Vite was not found in node_modules/.bin.")

# Build the React app for a single-origin deployment. The UI calls relative /api
# and /demo-evidence paths, which the same FastAPI process serves through one tunnel.
frontend_build_env = os.environ.copy()
frontend_build_env["VITE_API_BASE"] = ""
subprocess.run(["npm", "run", "build"], cwd=FRONTEND_DIR, env=frontend_build_env, check=True)
frontend_dist = FRONTEND_DIR / "dist"
if not (frontend_dist / "index.html").is_file():
    raise RuntimeError("Vite completed without creating frontend/dist/index.html.")
if not list((frontend_dist / "assets").glob("*.js")):
    raise RuntimeError("Vite build did not create a JavaScript bundle in frontend/dist/assets.")
print("Frontend production build completed. It will be served by the backend on the same origin.")

# Start the FastAPI service.
backend_log = open("/content/sri-backend.log", "w")
backend = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"],
                           cwd=WORKDIR / "backend", env=env, stdout=backend_log, stderr=subprocess.STDOUT)
api_ready = False
for _ in range(60):
    try:
        requests.get("http://127.0.0.1:8000/api/health", timeout=3).raise_for_status()
        api_ready = True
        break
    except Exception:
        time.sleep(2)
if not api_ready:
    print(Path("/content/sri-backend.log").read_text(errors="ignore")[-5000:])
    raise RuntimeError("Backend did not start. See /content/sri-backend.log")
openapi_response = requests.get("http://127.0.0.1:8000/openapi.json", timeout=10)
openapi_response.raise_for_status()
openapi_paths = set(openapi_response.json().get("paths", {}))
required_api_paths = {"/api/health", "/api/auth/login", "/api/map-data", "/api/sensors/classify-window", "/api/sensors/window-events", "/api/vision/status", "/api/weather", "/api/infrastructure-layers", "/api/llm/status", "/api/llm/report", "/api/llm/area-report", "/api/llm/route-report", "/api/llm/test", "/api/llm/ask", "/api/llm/jobs/area-report", "/api/llm/jobs/route-report", "/api/llm/jobs/summary"}
missing_api_paths = required_api_paths - openapi_paths
if missing_api_paths:
    raise RuntimeError("Backend is missing required endpoints: " + ", ".join(sorted(missing_api_paths)))
print("Backend API contract check passed.")
# The database was intentionally dropped above; these counts prove the original
# synthetic sample records were recreated by backend/app/seed.py on this launch.
seed_check = _local_mongo_client(timeout_ms=10000)
seed_db = seed_check[MONGO_DB_NAME]
seed_counts = {name: seed_db[name].count_documents({}) for name in (
    "users", "road_segments", "defects", "sensor_observations",
    "sensor_window_events", "citizen_reports", "repairs", "devices", "infrastructure_layers"
)}
seed_check.close()
print("Fresh demo-data collection counts:", seed_counts)
if seed_counts.get("users", 0) < 1 or seed_counts.get("road_segments", 0) < 1:
    raise RuntimeError("MongoDB started, but the seeded demo dataset was not recreated. Check /content/sri-backend.log.")
# Verify the bundled utility sample is served by the same FastAPI origin.
utility_sample = requests.get("http://127.0.0.1:8000/demo-utility-layers/demo-water-lines.geojson", timeout=10)
utility_sample.raise_for_status()
if "FeatureCollection" not in utility_sample.text:
    raise RuntimeError("The sample water GeoJSON endpoint did not return a valid FeatureCollection.")
print("Sample utility-map download check passed.")
# Both evidence URL forms are supported to avoid stale /api-prefixed asset paths.
for evidence_path in ("/demo-evidence/pothole-01.svg", "/api/demo-evidence/pothole-01.svg"):
    evidence_response = requests.get("http://127.0.0.1:8000" + evidence_path, timeout=10)
    evidence_response.raise_for_status()
    if "<svg" not in evidence_response.text[:500].lower():
        raise RuntimeError(f"Demo evidence path did not return SVG content: {evidence_path}")
print("Synthetic demo evidence checks passed (both URL forms).")
ollama_backend_verified = False
ollama_question_verified = False
ollama_backend_model = ""
try:
    llm_check = requests.get("http://127.0.0.1:8000/api/llm/status", timeout=5).json()
    print("Ollama backend status:", "MODEL INSTALLED" if llm_check.get("configured") else "NOT READY",
          "| model:", llm_check.get("model") or "not configured")
    if llm_check.get("configured"):
        try:
            admin_login_check = requests.post("http://127.0.0.1:8000/api/auth/login",
                json={"email": "admin@smartroad.local", "password": admin_password}, timeout=15)
            admin_login_check.raise_for_status()
            admin_token = admin_login_check.json().get("access_token", "")
            if not admin_token:
                raise RuntimeError("Admin login did not return an access token")
            backend_ai_test = requests.post("http://127.0.0.1:8000/api/llm/test",
                headers={"Authorization": f"Bearer {admin_token}"}, timeout=120)
            backend_ai_test.raise_for_status()
            test_json = backend_ai_test.json()
            print("Backend-to-Ollama generation test passed:", test_json.get("reply", "")[:80])
            ollama_backend_verified = True
            ollama_backend_model = test_json.get("model", "unknown")
            print("Ollama model used by the application:", ollama_backend_model,
                  "| fallback:", bool(test_json.get("used_fallback")))
            # Exercise the actual free-form Q&A path with the seeded MongoDB context.
            ask_check = requests.post("http://127.0.0.1:8000/api/llm/ask",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"question": "In one short sentence, what kinds of records does this Smart Road Intelligence project store?"},
                timeout=360)
            ask_check.raise_for_status()
            ask_json = ask_check.json()
            ask_answer = str(ask_json.get("answer") or "").strip()
            if not ask_answer:
                raise RuntimeError("The app's free-form /api/llm/ask endpoint returned an empty answer")
            ollama_question_verified = True
            print("Free-form AI question test passed:", ask_answer[:160])
        except Exception as ai_exc:
            print("\nFATAL: The backend could not complete a real Ollama question.")
            print("Backend log: /content/sri-backend.log")
            print("Ollama server log: /content/ollama-server.log")
            raise RuntimeError(f"Backend-to-Ollama verification failed: {type(ai_exc).__name__}: {ai_exc}") from ai_exc
    else:
        raise RuntimeError("FastAPI reports Ollama as not configured, even though the Colab launcher installed a model.")
except Exception as exc:
    if isinstance(exc, RuntimeError) and str(exc).startswith(("Backend-to-Ollama verification failed", "FastAPI reports Ollama")):
        raise
    raise RuntimeError(f"Could not verify Ollama through FastAPI: {type(exc).__name__}: {exc}") from exc
if not ollama_backend_verified or not ollama_question_verified:
    raise RuntimeError("Ollama did not pass both required backend smoke tests; no public dashboard URL will be created.")

# One Cloudflare Quick Tunnel exposes both the React frontend and FastAPI backend.
# The backend serves /, /assets/*, /api/* and /demo-evidence/* from one origin.
cloudflared = shutil.which("cloudflared")
if not cloudflared:
    subprocess.run(["bash", "-lc", "wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared"], check=True)
    cloudflared = "/usr/local/bin/cloudflared"

def start_tunnel(port, log_path):
    log = open(log_path, "w")
    process = subprocess.Popen([cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                               stdout=log, stderr=subprocess.STDOUT)
    url = None
    for _ in range(90):
        time.sleep(2)
        content = Path(log_path).read_text(errors="ignore") if Path(log_path).exists() else ""
        match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", content)
        if match:
            url = match.group(0)
            break
        if process.poll() is not None:
            break
    if not url:
        detail = Path(log_path).read_text(errors="ignore")[-6000:] if Path(log_path).exists() else "No tunnel log was created."
        raise RuntimeError(f"Could not create Cloudflare tunnel for port {port}.\n{detail}")
    return process, url

app_tunnel, app_url = start_tunnel(8000, "/content/sri-app-tunnel.log")
# A generated trycloudflare URL alone does not prove that the browser can reach it.
# Verify the public route before printing a successful launch message.
public_ui_ready = False
public_ui_detail = "No response received yet."
for attempt in range(18):
    try:
        public_response = requests.get(app_url, timeout=12)
        html_ok = public_response.status_code == 200 and "RoadIntel" in public_response.text and "assets/" in public_response.text
        if html_ok:
            js_match = re.search(r'''(?:src)=['\"]([^'\"]+\.js(?:\?[^'\"]*)?)['\"]''', public_response.text)
            css_match = re.search(r'''(?:href)=['\"]([^'\"]+\.css(?:\?[^'\"]*)?)['\"]''', public_response.text)
            if not js_match:
                public_ui_detail = "Dashboard HTML loaded, but no JavaScript bundle reference was found."
            else:
                asset_paths = [js_match.group(1)] + ([css_match.group(1)] if css_match else [])
                asset_failures = []
                for asset_path in asset_paths:
                    asset_url = asset_path if asset_path.startswith("http") else app_url.rstrip("/") + "/" + asset_path.lstrip("/")
                    asset_response = requests.get(asset_url, timeout=15)
                    if asset_response.status_code != 200 or len(asset_response.content) < 1000 or "text/html" in asset_response.headers.get("content-type", ""):
                        asset_failures.append(f"{asset_path}: HTTP {asset_response.status_code}, {len(asset_response.content)} bytes, {asset_response.headers.get('content-type', 'unknown')}")
                if not asset_failures:
                    public_ui_ready = True
                    break
                public_ui_detail = "Dashboard HTML loaded, but bundled asset check failed: " + "; ".join(asset_failures)
        else:
            public_ui_detail = f"HTTP {public_response.status_code}; body starts: {public_response.text[:300]!r}"
    except Exception as exc:
        public_ui_detail = f"{type(exc).__name__}: {exc}"
    time.sleep(3)
if not public_ui_ready:
    tunnel_detail = Path("/content/sri-app-tunnel.log").read_text(errors="ignore")[-6000:]
    raise RuntimeError("The local frontend/backend work, but the public Cloudflare URL failed its browser-facing health check.\n"
                       f"URL: {app_url}\nHTTP check: {public_ui_detail}\nTunnel log:\n{tunnel_detail}")
print("Public frontend check passed: the Cloudflare URL returned the RoadIntel page and bundled assets.")
api_url = app_url
ui_url = app_url

print("\nPROJECT STARTED")
print("GPU:", gpu_info)
print("Ollama model:", model or "not available")
print("Backend-to-Ollama generation:", f"VERIFIED ({ollama_backend_model})" if ollama_backend_verified else "NOT VERIFIED — use AI Copilot > Test model and inspect the diagnostic logs")
print("Free-form AI Q&A route:", "VERIFIED" if ollama_question_verified else "NOT VERIFIED — see the backend and Ollama logs")
print("YOLO road-damage detector:", Path(env["YOLO_MODEL_PATH"]).name if env.get("YOLO_MODEL_PATH") else "not available")
print("Ollama reports and image review:", (ollama_backend_model or model) if ollama_backend_verified else "not confirmed (dashboard remains available)")
print("Database: temporary local MongoDB | database:", MONGO_DB_NAME, "| demo seed is recreated on every cell run")
print("Admin email: admin@smartroad.local")
print("Admin password: the password you entered above (hidden)")
print("Frontend:", ui_url)
print("Backend API:", api_url + "/api")
print("API docs:", api_url + "/docs")
print("Deployment mode: one origin (frontend + API + demo evidence)")
print("Keep this Colab runtime running while using the app. MongoDB data is temporary and is removed when the Colab runtime is deleted. Re-running this cell resets and reseeds the demo database. Quick Tunnel URLs change on each run.")
display(HTML(f'''<div style="font-family:Arial;padding:14px;border:1px solid #dbe8e4;border-radius:12px">
<h3 style="margin:0 0 12px;color:#176f60">Smart Road Intelligence is running</h3>
<p><a href="{ui_url}" target="_blank">Open RoadIntel dashboard</a></p>
<p><a href="{api_url}/docs" target="_blank">Open API documentation</a></p>
<p style="color:#63736e;font-size:13px">This demo uses a temporary MongoDB server inside Colab. Database changes are reset on each cell run and removed when the runtime is deleted. Do not share the public temporary link.</p></div>'''))
