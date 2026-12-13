#!/usr/bin/env python3
"""Create or update the Amazon SNS platform applications for analysis-ready notifications.

Owner-run only, with deployment credentials. The EC2 runtime role cannot read the
credential secrets this script reads.

Before running, store the provider credentials in AWS Secrets Manager (ap-south-1):

  {prefix}/push/fcm-service-account   SecretString: the Firebase service-account JSON file
  {prefix}/push/apns-token-key        SecretString: JSON
                                      {"key_id": "ABC123DEFG", "team_id": "ABCDE12345",
                                       "bundle_id": "in.onbusiness.gemtendermatch",
                                       "p8": "-----BEGIN PRIVATE KEY-----..."}

where {prefix} is /onbusiness/gem-tender-match/{env}.

The script then creates or updates three platform applications:

  GCM           onbusiness-gem-{env}-android       (SNS still calls FCM HTTP v1 "GCM")
  APNS_SANDBOX  onbusiness-gem-{env}-ios-sandbox   (development builds)
  APNS          onbusiness-gem-{env}-ios           (TestFlight and App Store builds)

and writes only their ARNs to SSM String parameters:

  {prefix}/sns/android-platform-application-arn
  {prefix}/sns/ios-sandbox-platform-application-arn
  {prefix}/sns/ios-platform-application-arn

Dry run by default: reads and validates the secrets, lists existing applications and
prints the plan. Nothing is created or changed without --apply. Credential values are
never printed.

    cd services/backend
    uv run python ../../scripts/deploy/configure_sns_platform_apps.py --env prod
    uv run python ../../scripts/deploy/configure_sns_platform_apps.py --env prod --apply

Skip a platform whose credentials are not ready with --only android or --only ios.

Credentials from `aws login` need `botocore[crt]` (a backend dev dependency).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import Any

DEFAULT_REGION = "ap-south-1"
NAME_PATTERN = re.compile(r"^[a-z0-9-]{1,32}$")


@dataclass(frozen=True)
class PlatformApp:
    key: str
    platform: str
    name: str
    parameter: str
    attributes: dict[str, str]


class ConfigError(Exception):
    pass


def prefix_for(env: str) -> str:
    return f"/onbusiness/gem-tender-match/{env}"


def read_secret(secrets: Any, secret_id: str) -> str:
    try:
        value = secrets.get_secret_value(SecretId=secret_id)
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
        raise ConfigError(f"cannot read secret {secret_id} ({code})") from None
    text = value.get("SecretString")
    if not isinstance(text, str) or not text.strip():
        raise ConfigError(f"secret {secret_id} has no SecretString")
    return text


def fcm_attributes(raw: str, secret_id: str) -> dict[str, str]:
    try:
        account = json.loads(raw)
    except json.JSONDecodeError:
        raise ConfigError(f"secret {secret_id} is not JSON") from None
    missing = [k for k in ("type", "project_id", "private_key", "client_email") if not account.get(k)]
    if account.get("type") != "service_account" or missing:
        raise ConfigError(
            f"secret {secret_id} is not a Firebase service-account key (missing {missing or ['type']})"
        )
    return {"PlatformCredential": raw}


def apns_attributes(raw: str, secret_id: str) -> dict[str, str]:
    try:
        meta = json.loads(raw)
    except json.JSONDecodeError:
        raise ConfigError(f"secret {secret_id} is not JSON") from None
    missing = [k for k in ("key_id", "team_id", "bundle_id", "p8") if not meta.get(k)]
    if missing:
        raise ConfigError(f"secret {secret_id} is missing {missing}")
    if "BEGIN PRIVATE KEY" not in meta["p8"]:
        raise ConfigError(f"secret {secret_id} p8 is not a PEM private key")
    return {
        "PlatformPrincipal": meta["key_id"],
        "PlatformCredential": meta["p8"],
        "ApplePlatformTeamID": meta["team_id"],
        "ApplePlatformBundleID": meta["bundle_id"],
    }


def plan(secrets: Any, env: str, only: str | None) -> list[PlatformApp]:
    prefix = prefix_for(env)
    apps: list[PlatformApp] = []
    if only in (None, "android"):
        sid = f"{prefix}/push/fcm-service-account"
        attrs = fcm_attributes(read_secret(secrets, sid), sid)
        apps.append(
            PlatformApp(
                "android",
                "GCM",
                f"onbusiness-gem-{env}-android",
                f"{prefix}/sns/android-platform-application-arn",
                attrs,
            )
        )
    if only in (None, "ios"):
        sid = f"{prefix}/push/apns-token-key"
        attrs = apns_attributes(read_secret(secrets, sid), sid)
        for key, platform, suffix in (("ios-sandbox", "APNS_SANDBOX", "ios-sandbox"), ("ios", "APNS", "ios")):
            apps.append(
                PlatformApp(
                    key,
                    platform,
                    f"onbusiness-gem-{env}-{suffix}",
                    f"{prefix}/sns/{key}-platform-application-arn",
                    attrs,
                )
            )
    return apps


def existing_applications(sns: Any) -> dict[tuple[str, str], str]:
    """Map (platform, name) to ARN. ARNs look like arn:aws:sns:region:acct:app/PLATFORM/name."""
    found: dict[tuple[str, str], str] = {}
    token: str | None = None
    while True:
        page = sns.list_platform_applications(**({"NextToken": token} if token else {}))
        for app in page.get("PlatformApplications", []):
            arn = app["PlatformApplicationArn"]
            parts = arn.split(":", 5)[-1].split("/")
            if len(parts) == 3 and parts[0] == "app":
                found[(parts[1], parts[2])] = arn
        token = page.get("NextToken")
        if not token:
            return found


def apply(
    sns: Any, ssm: Any, apps: list[PlatformApp], existing: dict[tuple[str, str], str]
) -> dict[str, str]:
    arns: dict[str, str] = {}
    for app in apps:
        arn = existing.get((app.platform, app.name))
        if arn:
            sns.set_platform_application_attributes(PlatformApplicationArn=arn, Attributes=app.attributes)
            print(f"updated  {app.platform:<13} {arn}")
        else:
            arn = sns.create_platform_application(
                Name=app.name, Platform=app.platform, Attributes=app.attributes
            )["PlatformApplicationArn"]
            print(f"created  {app.platform:<13} {arn}")
        ssm.put_parameter(
            Name=app.parameter,
            Value=arn,
            Type="String",
            Overwrite=True,
            Description=f"SNS {app.platform} platform application ARN for OnBusiness Tender Match",
        )
        print(f"wrote    {app.parameter}")
        arns[app.key] = arn
    return arns


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--env", default="prod", help="deployment environment name (default prod)")
    parser.add_argument("--region", default=DEFAULT_REGION)
    parser.add_argument("--profile", default=None)
    parser.add_argument("--only", choices=("android", "ios"), default=None)
    parser.add_argument("--apply", action="store_true", help="create or update; without it this is a dry run")
    args = parser.parse_args(argv)
    if not NAME_PATTERN.match(args.env):
        parser.error("--env must be lowercase letters, digits or hyphens")

    import boto3

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    identity = session.client("sts").get_caller_identity()
    print(f"account {identity['Account']} region {args.region} env {args.env}")
    try:
        apps = plan(session.client("secretsmanager"), args.env, args.only)
    except ConfigError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    sns = session.client("sns")
    existing = existing_applications(sns)
    for app in apps:
        action = "update" if (app.platform, app.name) in existing else "create"
        print(f"plan     {action:<6} {app.platform:<13} {app.name} -> {app.parameter}")
    if not args.apply:
        print("dry run: nothing changed. Re-run with --apply.")
        return 0
    apply(sns, session.client("ssm"), apps, existing)
    print("done. Restart the API service so it reads the new parameters.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
