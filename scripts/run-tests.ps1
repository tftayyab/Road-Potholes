$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "../backend")
python -m pip install -r requirements.txt pytest httpx
$env:PYTHONPATH = "."
python -m pytest -q tests
if ($LASTEXITCODE -ne 0) { throw "Backend tests failed" }
