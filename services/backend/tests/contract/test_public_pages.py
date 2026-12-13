from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tests.support import HashingEmbedder
from tests.support import test_settings as make_settings


def client_for(tmp_path: Path, **overrides: object) -> TestClient:
    return TestClient(
        create_app(make_settings(tmp_path, **overrides), run_worker=False, embedder=HashingEmbedder())
    )


def test_privacy_page_states_the_data_handling(tmp_path: Path) -> None:
    with client_for(tmp_path) as client:
        response = client.get("/privacy")
    assert response.status_code == 200
    text = response.text
    for phrase in (
        "not affiliated with GeM",
        "us-east-1",
        "at most 24 hours",
        "not saved or logged",
        "ap-south-1",
    ):
        assert phrase in text
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert "/privacy" not in client.app.openapi()["paths"]


def test_app_link_association_files(tmp_path: Path) -> None:
    with client_for(tmp_path) as client:
        assert client.get("/.well-known/apple-app-site-association").json() == {"applinks": {"details": []}}
        assert client.get("/.well-known/assetlinks.json").json() == []
    with client_for(tmp_path, ios_team_id="ABCDE12345", android_cert_sha256="aa:bb , cc:dd") as client:
        apple = client.get("/.well-known/apple-app-site-association").json()
        assert apple["applinks"]["details"][0]["appIDs"] == ["ABCDE12345.in.onbusiness.gemtendermatch"]
        assert apple["applinks"]["details"][0]["components"][0]["/"] == "/analysis/*"
        android = client.get("/.well-known/assetlinks.json").json()
        assert android[0]["target"]["sha256_cert_fingerprints"] == ["AA:BB", "CC:DD"]


def test_analysis_landing_reveals_nothing_and_escapes(tmp_path: Path) -> None:
    with client_for(tmp_path) as client:
        ok = client.get("/analysis/11111111-2222-4333-8444-555555555555")
        assert 'href="onbusinessgem://analysis/11111111-2222-4333-8444-555555555555"' in ok.text
        assert ok.headers["Cache-Control"] == "no-store"
        bad = client.get("/analysis/%22%3E%3Cscript%3Ealert(1)%3Cscript%3E")
        assert "<script>" not in bad.text and 'href="onbusinessgem://"' in bad.text
