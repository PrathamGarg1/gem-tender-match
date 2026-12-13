"""Local bge-small-en-v1.5 embeddings through fastembed.

The model is loaded only from a verified local directory (EMBEDDING_MODEL_DIR).
Production startup never downloads a model.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

Matrix = npt.NDArray[np.float32]


class Embedder(Protocol):
    model_id: str
    model_revision: str
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> Matrix: ...

    def embed_query(self, text: str) -> Matrix: ...


class ModelArtifactError(RuntimeError):
    pass


def normalize_rows(matrix: npt.NDArray[Any]) -> Matrix:
    m = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    result: Matrix = (m / norms).astype(np.float32)
    return result


def verify_artifact(model_dir: Path) -> dict[str, Any]:
    manifest_path = model_dir / "onbusiness-model-manifest.json"
    if not manifest_path.exists():
        raise ModelArtifactError("embedding model manifest missing; run fetch_embedding_model.py")
    manifest: dict[str, Any] = json.loads(manifest_path.read_text())
    for name, expected in manifest["files"].items():
        path = model_dir / name
        if not path.exists():
            raise ModelArtifactError(f"embedding model file missing: {name}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected:
            raise ModelArtifactError(f"embedding model checksum mismatch: {name}")
    return manifest


_worker_model: Any = None


def _worker_init(model_dir: str, model_name: str) -> None:
    global _worker_model
    from fastembed import TextEmbedding

    _worker_model = TextEmbedding(model_name, specific_model_path=model_dir, local_files_only=True, threads=1)


def _worker_embed(texts: list[str]) -> bytes:
    assert _worker_model is not None
    # One ONNX run per call: the caller already sized the chunk.
    vectors = np.array(list(_worker_model.embed(texts, batch_size=len(texts))), dtype=np.float32)
    return normalize_rows(vectors).tobytes()


class FastEmbedEmbedder:
    def __init__(self, model_dir: Path, model_name: str, workers: int = 4, batch_size: int = 256) -> None:
        manifest = verify_artifact(model_dir)
        from fastembed import TextEmbedding

        self.model_id = str(manifest["model_id"])
        self.model_revision = str(manifest["revision"])
        self.dimensions = int(manifest["dimensions"])
        self._dir = model_dir
        self._name = model_name
        self._workers = workers
        self._batch_size = batch_size
        self._query_model = TextEmbedding(
            model_name, specific_model_path=str(model_dir), local_files_only=True, threads=1
        )
        self._pool: ProcessPoolExecutor | None = None

    def _get_pool(self) -> ProcessPoolExecutor:
        if self._pool is None:
            self._pool = ProcessPoolExecutor(
                max_workers=self._workers,
                initializer=_worker_init,
                initargs=(str(self._dir), self._name),
            )
        return self._pool

    def embed_documents(self, texts: Sequence[str]) -> Matrix:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        # Large batches amortise ONNX overhead; small inputs still spread over every worker.
        chunk = max(1, min(self._batch_size, math.ceil(len(texts) / self._workers)))
        chunks = [list(texts[i : i + chunk]) for i in range(0, len(texts), chunk)]
        results = list(self._get_pool().map(_worker_embed, chunks))
        return np.frombuffer(b"".join(results), dtype=np.float32).reshape(len(texts), self.dimensions)

    def embed_query(self, text: str) -> Matrix:
        vector = np.array(list(self._query_model.query_embed([text])), dtype=np.float32)
        row: Matrix = normalize_rows(vector)[0]
        return row

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(cancel_futures=True)
            self._pool = None
