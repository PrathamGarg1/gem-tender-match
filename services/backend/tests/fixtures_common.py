"""Shared pytest fixtures for backend, integration and e2e tests."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "tests"))

from fakes.fake_gem import FakeGemState, create_fake_gem  # noqa: E402
from support import HashingEmbedder, admin_settings, admin_verifier, test_settings  # noqa: E402

from app.main import create_app  # noqa: E402

FAKE_BASE = "http://127.0.0.1"


@pytest.fixture
def settings(tmp_path: Path) -> Any:
    return test_settings(tmp_path)


@pytest.fixture
def embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture
def gem_state() -> FakeGemState:
    return FakeGemState()


def fake_gem_overrides(**extra: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "gem_bidplus_base_url": FAKE_BASE,
        "gem_allow_insecure_test_hosts": True,
        "gem_bidplus_rps": 1000.0,
        "gem_host_rps": 1000.0,
        "gem_list_rps": 1000.0,
        "retry_delays_s": "0,0,0",
    }
    values.update(extra)
    return values


def make_gem_http(settings: Any, state: FakeGemState) -> Any:
    import httpx

    from app.gem.http import GemHttp

    transport = httpx.ASGITransport(app=create_fake_gem(state))
    return GemHttp(settings, transport=transport, inline_retry_delays=(0.0, 0.0))


@pytest.fixture
def app_factory(tmp_path: Path, gem_state: FakeGemState) -> Any:
    def make(run_worker: bool = False, settings: Any = None, **overrides: Any) -> Any:
        settings = settings or admin_settings(tmp_path, **fake_gem_overrides())
        overrides.setdefault("embedder", HashingEmbedder())
        overrides.setdefault("gem", make_gem_http(settings, gem_state))
        overrides.setdefault("admin_auth", admin_verifier(settings))
        return create_app(settings, run_worker=run_worker, **overrides)

    return make


@pytest.fixture
def client(app_factory: Any) -> Iterator[TestClient]:
    with TestClient(app_factory()) as c:
        yield c
