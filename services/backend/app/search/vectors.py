"""In-memory normalized vector matrix with atomic swap."""

from __future__ import annotations

import io
import threading
from dataclasses import dataclass, field

import numpy as np

from app.search.embedder import Matrix


class VectorIndexError(RuntimeError):
    pass


@dataclass(frozen=True)
class VectorSnapshot:
    catalog_version: int
    model_id: str
    model_revision: str
    bid_numbers: tuple[str, ...]
    matrix: Matrix
    positions: dict[str, int] = field(default_factory=dict)

    def top_k(self, query: Matrix, k: int) -> list[tuple[str, float]]:
        if not self.bid_numbers:
            return []
        scores = self.matrix @ query.astype(np.float32)
        k = min(k, len(self.bid_numbers))
        idx = np.argpartition(-scores, k - 1)[:k]
        idx = idx[np.argsort(-scores[idx], kind="stable")]
        return [(self.bid_numbers[i], float(scores[i])) for i in idx]


def validate_matrix(matrix: Matrix, bid_numbers: list[str], dimensions: int) -> None:
    if matrix.dtype != np.float32:
        raise VectorIndexError("matrix must be float32")
    if matrix.ndim != 2 or matrix.shape[1] != dimensions:
        raise VectorIndexError("matrix has wrong dimensions")
    if matrix.shape[0] != len(bid_numbers):
        raise VectorIndexError("matrix row count does not match bid mapping")
    if len(set(bid_numbers)) != len(bid_numbers):
        raise VectorIndexError("duplicate bid numbers in mapping")
    if matrix.shape[0] and not np.all(np.isfinite(matrix)):
        raise VectorIndexError("matrix contains non-finite values")
    if matrix.shape[0]:
        norms = np.linalg.norm(matrix, axis=1)
        if not np.allclose(norms, 1.0, atol=1e-3):
            raise VectorIndexError("matrix rows are not unit normalized")


def build_snapshot(
    catalog_version: int,
    model_id: str,
    model_revision: str,
    bid_numbers: list[str],
    matrix: Matrix,
    dimensions: int,
) -> VectorSnapshot:
    validate_matrix(matrix, bid_numbers, dimensions)
    matrix = np.ascontiguousarray(matrix)
    matrix.setflags(write=False)
    return VectorSnapshot(
        catalog_version=catalog_version,
        model_id=model_id,
        model_revision=model_revision,
        bid_numbers=tuple(bid_numbers),
        matrix=matrix,
        positions={b: i for i, b in enumerate(bid_numbers)},
    )


def snapshot_to_npz(snapshot: VectorSnapshot) -> bytes:
    buffer = io.BytesIO()
    np.savez_compressed(
        buffer,
        matrix=snapshot.matrix,
        bid_numbers=np.array(snapshot.bid_numbers, dtype=object).astype(str),
    )
    return buffer.getvalue()


class VectorIndex:
    """Holds the served snapshot. Readers grab one reference; swap is a single assignment."""

    def __init__(self) -> None:
        self._snapshot: VectorSnapshot | None = None
        self._lock = threading.Lock()

    @property
    def snapshot(self) -> VectorSnapshot | None:
        return self._snapshot

    def swap(self, snapshot: VectorSnapshot) -> None:
        with self._lock:
            current = self._snapshot
            if current is not None and snapshot.catalog_version < current.catalog_version:
                raise VectorIndexError("refusing to swap to an older catalog version")
            self._snapshot = snapshot
