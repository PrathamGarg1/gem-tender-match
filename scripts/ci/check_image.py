"""Run inside the network-isolated release image with an empty data volume."""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from app.search.embedder import FastEmbedEmbedder

BASE = "http://127.0.0.1:8000"
assert os.getuid() == 10001
deadline = time.monotonic() + 90
while True:
    try:
        with urllib.request.urlopen(BASE + "/v1/health/live", timeout=5) as response:  # noqa: S310
            assert json.load(response)["status"] == "ok"
        break
    except (urllib.error.URLError, TimeoutError):
        if time.monotonic() >= deadline:
            raise
        time.sleep(1)

# Startup must not claim to be ready to serve search before publishing a catalog.
try:
    urllib.request.urlopen(BASE + "/v1/health/ready", timeout=5)  # noqa: S310
except urllib.error.HTTPError as error:
    assert error.code == 503
    assert json.load(error)["checks"] == {"migrations": True, "worker": True, "catalog_index": False}
else:
    raise AssertionError("Empty database reported ready")

with urllib.request.urlopen(BASE + "/admin/", timeout=5) as response:  # noqa: S310
    assert response.status == 200 and b"<script" in response.read()
languages = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()  # noqa: S607
assert {"eng", "hin"} <= set(languages)
model = FastEmbedEmbedder(Path(os.environ["EMBEDDING_MODEL_DIR"]), "BAAI/bge-small-en-v1.5", workers=1)
query = model.embed_query("reverse osmosis plant")
assert query.shape == (384,) and np.isclose(np.linalg.norm(query), 1.0)
model.close()
print("Non-root API, empty catalog, worker, admin, English and Hindi OCR, and offline query embedding passed")

for path in ("/", "/results", "/settings", "/tender/GEM%2F2026%2FB%2F123"):
    with urllib.request.urlopen(BASE + path, timeout=5) as response:  # noqa: S310
        body = response.read()
        assert response.status == 200 and b"<title>OnBusiness Tenders</title>" in body
        assert b"/_expo/static/" in body
        assert "no-store" in response.headers["Cache-Control"]
print("Production seller export and direct routes passed")
