from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "deploy" / "configure_sns_platform_apps.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("configure_sns_platform_apps", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


FCM = json.dumps(
    {
        "type": "service_account",
        "project_id": "onbusiness-test",
        "private_key": "-----BEGIN PRIVATE KEY-----\nfake\n-----END PRIVATE KEY-----\n",
        "client_email": "push@onbusiness-test.iam.gserviceaccount.com",
    }
)
APNS = json.dumps(
    {
        "key_id": "ABC123DEFG",
        "team_id": "ABCDE12345",
        "bundle_id": "in.onbusiness.gemtendermatch",
        "p8": "-----BEGIN PRIVATE KEY-----\nfake\n-----END PRIVATE KEY-----",
    }
)


class FakeSecrets:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def get_secret_value(self, SecretId: str) -> dict[str, str]:
        if SecretId not in self.values:
            error = Exception("nope")
            error.response = {"Error": {"Code": "ResourceNotFoundException"}}  # type: ignore[attr-defined]
            raise error
        return {"SecretString": self.values[SecretId]}


class FakeSns:
    def __init__(self, existing: list[str]) -> None:
        self.existing = existing
        self.created: list[tuple[str, str, dict[str, str]]] = []
        self.updated: list[tuple[str, dict[str, str]]] = []

    def list_platform_applications(self, **kwargs: Any) -> dict[str, Any]:
        if "NextToken" not in kwargs:
            return {
                "PlatformApplications": [{"PlatformApplicationArn": a} for a in self.existing[:1]],
                "NextToken": "p2",
            }
        return {"PlatformApplications": [{"PlatformApplicationArn": a} for a in self.existing[1:]]}

    def create_platform_application(
        self, Name: str, Platform: str, Attributes: dict[str, str]
    ) -> dict[str, str]:
        self.created.append((Name, Platform, Attributes))
        return {"PlatformApplicationArn": f"arn:aws:sns:ap-south-1:111122223333:app/{Platform}/{Name}"}

    def set_platform_application_attributes(
        self, PlatformApplicationArn: str, Attributes: dict[str, str]
    ) -> None:
        self.updated.append((PlatformApplicationArn, Attributes))


class FakeSsm:
    def __init__(self) -> None:
        self.parameters: dict[str, dict[str, Any]] = {}

    def put_parameter(self, **kwargs: Any) -> None:
        self.parameters[kwargs["Name"]] = kwargs


PREFIX = "/onbusiness/gem-tender-match/prod"
SECRETS = {f"{PREFIX}/push/fcm-service-account": FCM, f"{PREFIX}/push/apns-token-key": APNS}


def test_creates_and_updates_apps_and_writes_only_arns(capsys: pytest.CaptureFixture[str]) -> None:
    script = load()
    apps = script.plan(FakeSecrets(SECRETS), "prod", None)
    assert [(a.platform, a.name) for a in apps] == [
        ("GCM", "onbusiness-gem-prod-android"),
        ("APNS_SANDBOX", "onbusiness-gem-prod-ios-sandbox"),
        ("APNS", "onbusiness-gem-prod-ios"),
    ]
    sns = FakeSns(
        [
            "arn:aws:sns:ap-south-1:111122223333:app/GCM/other-app",
            "arn:aws:sns:ap-south-1:111122223333:app/APNS/onbusiness-gem-prod-ios",
        ]
    )
    ssm = FakeSsm()
    existing = script.existing_applications(sns)
    arns = script.apply(sns, ssm, apps, existing)

    assert [c[:2] for c in sns.created] == [
        ("onbusiness-gem-prod-android", "GCM"),
        ("onbusiness-gem-prod-ios-sandbox", "APNS_SANDBOX"),
    ]
    assert sns.created[0][2] == {"PlatformCredential": FCM}
    assert sns.created[1][2]["PlatformPrincipal"] == "ABC123DEFG"
    assert sns.created[1][2]["ApplePlatformTeamID"] == "ABCDE12345"
    assert sns.updated == [
        ("arn:aws:sns:ap-south-1:111122223333:app/APNS/onbusiness-gem-prod-ios", sns.created[1][2])
    ]
    assert arns["ios"].endswith("app/APNS/onbusiness-gem-prod-ios")

    assert set(ssm.parameters) == {
        f"{PREFIX}/sns/android-platform-application-arn",
        f"{PREFIX}/sns/ios-sandbox-platform-application-arn",
        f"{PREFIX}/sns/ios-platform-application-arn",
    }
    for parameter in ssm.parameters.values():
        assert parameter["Type"] == "String"
        assert parameter["Value"].startswith("arn:aws:sns:")
        assert "\u2014" not in parameter["Description"]

    printed = capsys.readouterr().out
    assert "PRIVATE KEY" not in printed and "client_email" not in printed and "ABC123DEFG" not in printed


def test_rejects_missing_or_malformed_secrets() -> None:
    script = load()
    with pytest.raises(script.ConfigError, match="ResourceNotFoundException"):
        script.plan(FakeSecrets({}), "prod", "android")
    with pytest.raises(script.ConfigError, match="service-account"):
        script.plan(FakeSecrets({f"{PREFIX}/push/fcm-service-account": '{"type":"user"}'}), "prod", "android")
    bad_apns = json.dumps({"key_id": "K", "team_id": "T", "bundle_id": "B", "p8": "not a key"})
    with pytest.raises(script.ConfigError, match="PEM"):
        script.plan(FakeSecrets({f"{PREFIX}/push/apns-token-key": bad_apns}), "prod", "ios")
    assert [a.platform for a in script.plan(FakeSecrets(SECRETS), "prod", "ios")] == ["APNS_SANDBOX", "APNS"]
