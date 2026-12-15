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
    first, second = ":".join(["aa"] * 32), ":".join(["cc"] * 32)
    with client_for(tmp_path, ios_team_id="ABCDE12345", android_cert_sha256=f"{first} , {second}") as client:
        apple = client.get("/.well-known/apple-app-site-association").json()
        assert apple["applinks"]["details"][0]["appIDs"] == ["ABCDE12345.in.onbusiness.gemtendermatch"]
        assert apple["applinks"]["details"][0]["components"][0]["/"] == "/analysis/*"
        android = client.get("/.well-known/assetlinks.json").json()
        assert len(android) == 1
        assert android[0]["target"]["sha256_cert_fingerprints"] == [first.upper(), second.upper()]


def test_direct_links_do_not_delegate_a_signer_to_the_wrong_package(tmp_path: Path) -> None:
    main, direct = ":".join(["AB"] * 32), ":".join(["cd"] * 32)
    raw = f" {main} , direct={direct}, direct=xx, {main}, other={main}, direct={direct} "
    with client_for(tmp_path, android_cert_sha256=raw) as client:
        data = client.get("/.well-known/assetlinks.json").json()
        assert {
            item["target"]["package_name"]: item["target"]["sha256_cert_fingerprints"] for item in data
        } == {
            "in.onbusiness.gemtendermatch": [main],
            "in.onbusiness.gemtendermatch.direct": [direct.upper()],
        }
        landing = client.get("/analysis/abcd-12345").text
        assert 'href="onbusinessgemdirect://analysis/abcd-12345"' in landing
        assert 'href="onbusinessgem://analysis/abcd-12345"' in landing
        assert "<script>" not in client.get("/analysis/%3Cscript%3E").text


def test_direct_only_and_malformed_signers(tmp_path: Path) -> None:
    direct = ":".join(["21"] * 32)
    with client_for(tmp_path, android_cert_sha256=f"bad,direct={direct}") as client:
        statements = client.get("/.well-known/assetlinks.json").json()
        assert len(statements) == 1
        assert statements[0]["target"]["package_name"] == "in.onbusiness.gemtendermatch.direct"
    with client_for(tmp_path, android_cert_sha256="direct=00:11, invalid") as client:
        assert client.get("/.well-known/assetlinks.json").json() == []
        assert "onbusinessgemdirect:" not in client.get("/analysis/abcd-12345").text


def test_analysis_landing_reveals_nothing_and_escapes(tmp_path: Path) -> None:
    with client_for(tmp_path) as client:
        ok = client.get("/analysis/11111111-2222-4333-8444-555555555555")
        assert 'href="onbusinessgem://analysis/11111111-2222-4333-8444-555555555555"' in ok.text
        assert ok.headers["Cache-Control"] == "no-store"
        bad = client.get("/analysis/%22%3E%3Cscript%3Ealert(1)%3Cscript%3E")
        assert "<script>" not in bad.text and 'href="onbusinessgem://"' in bad.text
