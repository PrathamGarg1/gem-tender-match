"""Run inside the network-isolated release image with an empty data volume."""

import json
import os
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytesseract
from PIL import Image, ImageDraw, ImageFont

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
    assert json.load(error)["checks"] == {
        "migrations": True,
        "worker": True,
        "catalog_index": False,
    }
else:
    raise AssertionError("Empty database reported ready")

with urllib.request.urlopen(BASE + "/admin/", timeout=5) as response:  # noqa: S310
    assert response.status == 200 and b"<script" in response.read()
languages = subprocess.check_output(["/usr/bin/tesseract", "--list-langs"], text=True).splitlines()
assert {"eng", "hin", "osd"} <= set(languages)
assert str(pytesseract.get_tesseract_version()) == "5.5.5"
for library in ("libcurl", "libarchive", "libkrb5", "libgssapi_krb5", "libopenjp2"):
    assert not list(Path("/usr/lib").glob(f"**/{library}.so*")), library
links = subprocess.check_output(["/usr/bin/ldd", "/usr/bin/tesseract"], text=True)
assert "not found" not in links, links
assert "libleptonica.so.6" in links and "libopenjp2" not in links, links
ocr_build = subprocess.check_output(["/usr/bin/tesseract", "--version"], text=True)
assert "leptonica-1.87.0" in ocr_build and "libopenjp2" not in ocr_build.lower(), ocr_build
page = Image.new("RGB", (860, 140), "white")
ImageDraw.Draw(page).text((40, 30), "Tender 2754", fill="black", font=ImageFont.load_default(size=64))
text = pytesseract.image_to_string(page, lang="eng+hin", config="--psm 7", timeout=15)
assert "2754" in text, text
with tempfile.TemporaryDirectory() as image_dir:
    for extension in ("png", "tiff", "jpg"):
        source = Path(image_dir) / f"scan.{extension}"
        page.convert("L").save(source)
        result = pytesseract.image_to_string(str(source), lang="eng+hin", config="--psm 7", timeout=15)
        assert "2754" in result, (extension, result)

# Exercise Python and the CLI against the same WAL database. Keep this separate
# from the service under test, which has a single writer.
assert sqlite3.sqlite_version == "3.55.0"
with tempfile.TemporaryDirectory() as scratch:
    probe = Path(scratch) / "probe.db"
    connection = sqlite3.connect(probe)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("CREATE VIRTUAL TABLE bids USING fts5(title)")
        connection.execute("INSERT INTO bids VALUES (?)", ("RO plant",))
        connection.commit()
        output = subprocess.check_output(  # noqa: S603 - fixed CLI and a private temporary database
            [
                "/usr/bin/sqlite3",
                "-readonly",
                str(probe),
                "SELECT sqlite_version(); SELECT title FROM bids WHERE bids MATCH 'plant'; PRAGMA integrity_check;",
            ],
            text=True,
        )
        assert output.splitlines() == ["3.55.0", "RO plant", "ok"]
    finally:
        connection.close()
print("Offline OCR, Hindi and English models, SQLite WAL and FTS5 passed")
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
