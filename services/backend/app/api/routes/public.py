"""Small public pages on the API domain: privacy policy, app-link association files
and a fallback page for https://{domain}/analysis/{job_id} when the app is not installed."""

from __future__ import annotations

import html
import re

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, JSONResponse

from app.api.deps import get_container
from app.container import Container

router = APIRouter(include_in_schema=False)

_JOB_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_ANDROID_CERT = re.compile(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}")
_PAGE_HEADERS = {
    "Cache-Control": "public, max-age=3600",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}
_STYLE = (
    "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:42rem;margin:2rem auto;"
    "padding:0 1rem;line-height:1.55;color:#102A50;background:#F3F6FB}h1,h2{color:#143A72}"
    "@media (prefers-color-scheme:dark){body{color:#ECEEF1;background:#0A1324}h1,h2{color:#A9C7F5}}"
)


def _page(title: str, body: str) -> HTMLResponse:
    document = (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>{body}</body></html>"
    )
    return HTMLResponse(document, headers=_PAGE_HEADERS)


PRIVACY_BODY = """
<h1>OnBusiness Tenders privacy</h1>
<p>OnBusiness Tenders helps sellers find open tenders on the Government e-Marketplace (GeM).
It is not affiliated with GeM or the Government of India. Sellers can use it without an account.</p>
<h2>What stays on your device</h2>
<p>The app saves recent searches, business preferences, a copy of the answers for each analysis
and private access keys in your phone's secure storage. The web app keeps these in
memory until the page reloads. Use “Delete my data” in Settings to clear this data and saved matches.</p>
<h2>Search and matching</h2>
<p>Your search words are sent to our server and are not saved or logged by the app server.
A personal analysis stores the matching public bid numbers, their order and progress for up to
24 hours. We use a keyed digest to recognise a repeat request without storing your query.
After expiry a marker is kept for seven days so we can tell you the analysis expired.</p>
<p>When you confirm your preferences for a shortlist, the server uses them in memory to compare bids.
With AI ranking enabled, the server sends your confirmed search, answers and short tender summaries to Amazon
Bedrock in the United States (us-east-1). A retry or another batch may need a further request.
We do not save your answers in our database or application logs. We can reuse a ranking in memory
for up to five minutes to handle retries. Please leave personal details out of the capabilities field.</p>
<h2>Tender documents</h2>
<p>We read public GeM documents and retain extracted text, tables, source references and bid facts
for other searches. We may send selected document text to the same AI service for extraction.
Tender publishers may include contact information in their documents.</p>
<h2>Notifications</h2>
<p>Android notifications are optional. After you allow them, Google Firebase Cloud Messaging
uses an installation identifier and issues a notification token. When you request analysis alerts,
we send that token to Amazon Simple Notification Service (SNS) to deliver alerts through Google.
We store a keyed digest and an endpoint reference. Each analysis link lasts at most 24 hours.
We also keep a one-way receipt until expiry to prevent duplicate alerts. The message contains a
generic update, analysis ID and app link. It excludes your answers, search and private access key.
You can turn alerts off in Settings. If removal fails or delivery is already in progress,
a notification may still arrive.</p>
<h2>Storage and service operation</h2>
<p>Our primary database and backups are in Amazon Web Services in Mumbai (ap-south-1).
We use network addresses in memory to limit requests. We do not use advertising or tracking
SDKs and we do not sell data.</p>
<h2>Contact</h2>
<p>Contact OnBusiness through the support details on the app store listing.</p>
"""


@router.get("/privacy", response_class=HTMLResponse)
def privacy() -> HTMLResponse:
    return _page("Privacy - OnBusiness Tenders", PRIVACY_BODY)


def _android_signers(raw: str) -> tuple[list[str], list[str]]:
    """Accept the original comma-separated list and isolate certificates for the Direct package."""
    standard: list[str] = []
    direct: list[str] = []
    for token in raw.split(","):
        value = token.strip().upper()
        destination = direct if value.startswith("DIRECT=") else standard
        cert = value.removeprefix("DIRECT=").strip()
        if _ANDROID_CERT.fullmatch(cert) and cert not in destination:
            destination.append(cert)
    return standard, direct


@router.get("/analysis/{job_id}", response_class=HTMLResponse)
def analysis_landing(job_id: str, container: Container = Depends(get_container)) -> HTMLResponse:
    """Opened only when the app is not installed. Reveals nothing about the job."""
    settings = container.settings
    suffix = f"analysis/{job_id}" if _JOB_ID.fullmatch(job_id) else ""
    link = f"{settings.mobile_deep_link_scheme}://{suffix}"
    body = (
        "<h1>Open in OnBusiness Tenders</h1>"
        "<p>This link opens an analysis in the OnBusiness Tenders app on the phone that started it.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Open the app</a></p>'
    )
    if _android_signers(settings.android_cert_sha256)[1]:
        body += f'<p><a href="onbusinessgemdirect://{suffix}">Open OnBusiness Tenders Direct</a></p>'
    response = _page("OnBusiness Tenders", body)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/.well-known/apple-app-site-association")
def apple_app_site_association(container: Container = Depends(get_container)) -> JSONResponse:
    s = container.settings
    details = []
    if s.ios_team_id:
        details.append(
            {
                "appIDs": [f"{s.ios_team_id}.{s.ios_bundle_identifier}"],
                "components": [{"/": "/analysis/*", "comment": "Analysis deep links"}],
            }
        )
    return JSONResponse({"applinks": {"details": details}}, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/.well-known/assetlinks.json")
def android_asset_links(container: Container = Depends(get_container)) -> JSONResponse:
    s = container.settings
    standard, direct = _android_signers(s.android_cert_sha256)
    statements = [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": package,
                "sha256_cert_fingerprints": fingerprints,
            },
        }
        for package, fingerprints in (
            (s.android_application_id, standard),
            (f"{s.android_application_id}.direct", direct),
        )
        if fingerprints
    ]
    return JSONResponse(statements, headers={"Cache-Control": "public, max-age=3600"})
