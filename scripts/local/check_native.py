"""Check the generated production projects before signing on device build hosts."""

from __future__ import annotations

import os
import plistlib
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

MOBILE = Path(__file__).resolve().parents[2] / "apps" / "mobile"
HOST = os.environ.get("API_DOMAIN_NAME", "api.mobile.onbusiness.in")
BUNDLE = "in.onbusiness.gemtendermatch"
SCHEME = "onbusinessgem"
ANDROID = "{http://schemas.android.com/apk/res/android}"
TOOLS = "{http://schemas.android.com/tools}"


def check(ok: bool, message: str) -> None:
    if not ok:
        sys.exit(message)


def android() -> None:
    app = MOBILE / "android/app"
    # The manifest is produced by the local Expo prebuild.
    root = ElementTree.parse(app / "src/main/AndroidManifest.xml").getroot()  # noqa: S314
    application = root.find("application")
    if application is None:
        sys.exit("Android manifest has no application")
    check(application.get(ANDROID + "allowBackup") == "false", "Android backup is enabled")
    for key in ("debuggable", "usesCleartextTraffic"):
        check(application.get(ANDROID + key) != "true", "Unexpected Android " + key)
    permissions = {
        element.get(ANDROID + "name")
        for element in root.findall("uses-permission")
        if element.get(TOOLS + "node") != "remove"
    }
    for key in ("RECORD_AUDIO", "READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE", "SYSTEM_ALERT_WINDOW"):
        check("android.permission." + key not in permissions, "Unexpected Android permission " + key)
    check("android.permission.POST_NOTIFICATIONS" in permissions, "Missing notification permission")
    filters = application.findall("activity/intent-filter")
    check(
        any(
            entry.get(ANDROID + "autoVerify") == "true"
            and any(
                data.get(ANDROID + "host") == HOST
                and data.get(ANDROID + "scheme") == "https"
                and data.get(ANDROID + "pathPrefix") == "/analysis/"
                for data in entry.findall("data")
            )
            for entry in filters
        ),
        "Missing Android analysis app link",
    )
    check(
        any(d.get(ANDROID + "scheme") == SCHEME for f in filters for d in f.findall("data")),
        "Android URL scheme mismatch",
    )
    gradle = (app / "build.gradle").read_text()
    check(f"applicationId '{BUNDLE}'" in gradle, "Android package mismatch")
    release = re.search(r"buildTypes\s*\{.*?release\s*\{(.*?)\n        \}", gradle, re.DOTALL)
    if not release:
        sys.exit("No release build type")
    check("signingConfigs.debug" not in release[1], "Release must never use debug signing")
    check("signingConfig signingConfigs.release" in release[1], "Release signing hook is missing")
    print("Android manifest, release signing configuration and links passed")


def ios() -> None:
    project = MOBILE / "ios/OnBusinessTenders"
    info = plistlib.loads((project / "Info.plist").read_bytes())
    entitlements = plistlib.loads((project / "OnBusinessTenders.entitlements").read_bytes())
    privacy = plistlib.loads((project / "PrivacyInfo.xcprivacy").read_bytes())
    check(privacy.get("NSPrivacyTracking") is False, "iOS privacy declaration mismatch")
    check(
        info.get("NSAppTransportSecurity", {}).get("NSAllowsArbitraryLoads") is False,
        "iOS transport setting mismatch",
    )
    check(
        "NSBonjourServices" not in info and "NSLocalNetworkUsageDescription" not in info,
        "Development services in release",
    )
    check(
        any(SCHEME in entry["CFBundleURLSchemes"] for entry in info["CFBundleURLTypes"]),
        "iOS scheme mismatch",
    )
    check(entitlements.get("aps-environment") == "production", "Expected production APNs environment")
    check(
        "applinks:" + HOST in entitlements.get("com.apple.developer.associated-domains", []),
        "iOS associated domain mismatch",
    )
    pbx = (MOBILE / "ios/OnBusinessTenders.xcodeproj/project.pbxproj").read_text()
    check(f'PRODUCT_BUNDLE_IDENTIFIER = "{BUNDLE}"' in pbx, "iOS bundle identifier mismatch")
    print("iOS entitlements, privacy declaration, app identity and transport settings passed")


if __name__ == "__main__":
    android()
    ios()
