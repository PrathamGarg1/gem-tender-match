#!/usr/bin/env python3
"""Download and verify the pinned bge-small-en-v1.5 ONNX artifact.

Used at image build time (and for local development). Production startup never
downloads a model; it loads the verified directory from EMBEDDING_MODEL_DIR.

Usage: fetch_embedding_model.py <output_dir> [--print-checksums]
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
MODEL_ID = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384

# SHA-256 of each file at REVISION, verified when this pin was created.
FILES: dict[str, str] = {
    "config.json": "13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd",
    "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    "special_tokens_map.json": "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "tokenizer_config.json": "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest() -> dict[str, object]:
    return {
        "model_id": MODEL_ID,
        "source_repo": REPO,
        "revision": REVISION,
        "dimensions": DIMENSIONS,
        "files": FILES,
    }


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    out = Path(argv[0])
    print_only = "--print-checksums" in argv
    out.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = out / name
        if not target.exists() or (not print_only and sha256(target) != expected):
            url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
            with urllib.request.urlopen(url, timeout=120) as response:
                target.write_bytes(response.read())
        actual = sha256(target)
        if print_only:
            print(f'    "{name}": "{actual}",')
        elif actual != expected:
            target.unlink(missing_ok=True)
            print(f"checksum mismatch for {name}", file=sys.stderr)
            return 1
    if not print_only:
        (out / "onbusiness-model-manifest.json").write_text(json.dumps(manifest(), indent=2))
        print(f"verified {MODEL_ID} at {REVISION} in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
