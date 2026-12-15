from __future__ import annotations

import ast
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.config.secrets import load_secrets
from app.main import create_app
from tests.support import HashingEmbedder
from tests.support import test_settings as make_settings

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parents[1]


def built_admin(tmp_path: Path) -> Path:
    dist = tmp_path / "admin-dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><script type="module" src="/admin/assets/index-abc.js"></script><div id="root"></div>'
    )
    (dist / "assets" / "index-abc.js").write_text("console.log('admin')")
    (dist / "assets" / "notes.txt").write_text("not served")
    (tmp_path / "secret.txt").write_text("outside")
    return dist


def client_for(tmp_path: Path, **overrides: object) -> TestClient:
    settings = make_settings(tmp_path, admin_static_dir=built_admin(tmp_path), **overrides)
    return TestClient(
        create_app(
            settings,
            run_worker=False,
            embedder=HashingEmbedder(),
            secrets=load_secrets(make_settings(tmp_path)),
        )
    )


def test_admin_pages_have_strict_security_headers(tmp_path: Path) -> None:
    with client_for(
        tmp_path, cognito_domain="auth.example.test", cognito_app_client_id="spa-client"
    ) as client:
        for path in ("/admin/", "/admin/callback"):
            response = client.get(path)
            assert response.status_code == 200
            assert '<div id="root">' in response.text
            csp = response.headers["Content-Security-Policy"]
            assert "script-src 'self';" in csp and "unsafe-inline" not in csp.split("style-src")[0]
            assert "connect-src 'self';" in csp
            assert "frame-ancestors 'none'" in csp
            assert response.headers["X-Frame-Options"] == "DENY"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.headers["Cache-Control"] == "no-store"
        assert client.get("/admin", follow_redirects=False).headers["location"] == "/admin/"
        config = client.get("/admin/config.json")
        assert config.json() == {
            "authRequired": False,
            "cognitoDomain": "auth.example.test",
            "clientId": "spa-client",
        }


def test_deployed_admin_uses_hosted_sign_in(tmp_path: Path) -> None:
    with client_for(
        tmp_path, app_env="development", cognito_domain="login.example.test", cognito_app_client_id="test-spa"
    ) as client:
        cfg = client.get("/admin/config.json")
        assert cfg.json()["authRequired"] is True
        assert "connect-src 'self' https://login.example.test;" in cfg.headers["Content-Security-Policy"]
        assert client.get("/v1/admin/me").status_code == 401


def test_admin_assets_are_confined_to_the_build(tmp_path: Path) -> None:
    with client_for(tmp_path) as client:
        asset = client.get("/admin/assets/index-abc.js")
        assert asset.status_code == 200
        assert asset.headers["content-type"].startswith("text/javascript")
        assert "immutable" in asset.headers["Cache-Control"]
        assert client.get("/admin/assets/notes.txt").status_code == 404
        assert client.get("/admin/assets/..%2F..%2Fsecret.txt").status_code == 404
        assert client.get("/admin/assets/missing.js").status_code == 404


def test_admin_config_without_cognito_is_empty_and_pages_absent_without_build(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings, run_worker=False, embedder=HashingEmbedder())) as client:
        assert client.get("/admin/config.json").json() == {
            "authRequired": False,
            "cognitoDomain": "",
            "clientId": "",
        }
        assert client.get("/admin/").status_code == 404


SCHEDULER_PATTERNS = re.compile(
    r"apscheduler|crontab|schedule\.every|aiocron|rocketry|celery|EventBridge|events\.Rule|"
    r"aws_events|\bscheduler\.\w+\(|ScheduleExpression|OnCalendar",
    re.IGNORECASE,
)


def test_no_second_catalog_scheduler_exists() -> None:
    """The durable worker owns daily refresh. There must be no competing external scheduler."""
    roots = [BACKEND / "app", REPO / "infra", REPO / "scripts"]
    # The only timer allowed is the daily backup restore test, which never touches the catalog.
    allowed = {"onbusiness-backup-verify.timer"}
    offenders: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix not in {".py", ".ts", ".service", ".timer", ".sh", ".json", ".yml", ".yaml"}:
                continue
            if "node_modules" in path.parts or "cdk.out" in path.parts or path.name.endswith(".test.ts"):
                continue
            if path.name in allowed:
                service = path.with_suffix(".service").read_text()
                assert "ExecStart=/opt/onbusiness-gem/instance/restore-test.sh" in service
                continue
            if path.suffix == ".timer":
                offenders.append(str(path))
                continue
            for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if SCHEDULER_PATTERNS.search(line):
                    offenders.append(f"{path}:{number}: {line.strip()}")
    assert offenders == []

    starters: list[str] = []
    for path in (BACKEND / "app").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"start", "resume"}
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "catalog"
            ):
                starters.append(f"{path.relative_to(BACKEND)}:{node.lineno}")
    assert starters and all(s.startswith("app/api/routes/admin.py") for s in starters), starters


def test_seller_export_and_public_overview_keep_admin_operations_protected(tmp_path: Path) -> None:
    dist = tmp_path / "seller"
    (dist / "_expo").mkdir(parents=True)
    (dist / "assets").mkdir()
    (dist / "index.html").write_text("<title>OnBusiness Tenders</title>")
    (dist / "_expo/app.js").write_text("window.appLoaded = true;")
    (dist / "assets/image.png").write_bytes(b"test")
    (dist / "favicon.ico").write_bytes(b"icon")
    (dist / "metadata.json").write_text("{}")
    with client_for(
        tmp_path,
        app_env="development",
        cognito_domain="login.example.test",
        cognito_app_client_id="test-spa",
        admin_public_overview=True,
        seller_static_dir=dist,
    ) as client:
        cfg = client.get("/admin/config.json").json()
        assert cfg["publicOverview"] and cfg["authRequired"]
        overview = client.get("/admin/overview.json")
        assert overview.status_code == 200 and overview.json()["runs"] == []
        assert overview.json()["status"]["current_run"] is None
        assert (
            overview.json()["status"]["catalog_version"]
            == client.get("/v1/tenders").json()["catalog_version"]
        )
        assert client.get("/v1/admin/catalog-runs").status_code == 401
        assert client.post("/v1/admin/catalog/refresh").status_code == 401
        assert client.post("/v1/admin/catalog/rebuild", json={"confirmation": "REBUILD"}).status_code == 401
        for path in ("/", "/preferences", "/settings", "/results", "/tender/GEM%2F2026%2FB%2F123"):
            response = client.get(path)
            assert response.status_code == 200 and "OnBusiness Tenders" in response.text
            assert response.headers["cache-control"] == "no-store"
            assert "script-src 'self'" in response.headers["content-security-policy"]
            assert client.head(path).status_code == 200
        for asset in ("/_expo/app.js", "/assets/image.png", "/favicon.ico"):
            assert client.get(asset).status_code == 200
        for path in ("/metadata.json", "/v1/missing", "/_expo/..%2Fmetadata.json"):
            assert client.get(path).status_code == 404


def test_public_overview_disabled_by_default(tmp_path: Path) -> None:
    with client_for(tmp_path, app_env="development") as client:
        assert client.get("/admin/overview.json").status_code == 404
        assert client.get("/").status_code == 404
