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
_PAGE_HEADERS = {
    "Cache-Control": "public, max-age=3600",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}
_STYLE = (
    "body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:42rem;margin:2rem auto;"
    "padding:0 1rem;line-height:1.55;color:#1A1C20;background:#F7F6F2}h1,h2{color:#143A72}"
    "@media (prefers-color-scheme:dark){body{color:#ECEEF1;background:#121417}h1,h2{color:#A9C7F5}}"
)


def _page(title: str, body: str) -> HTMLResponse:
    document = (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body>{body}</body></html>"
    )
    return HTMLResponse(document, headers=_PAGE_HEADERS)


PRIVACY_BODY = """
<h1>OnBusiness Tender Match: privacy</h1>
<p>OnBusiness Tender Match helps sellers find open tenders on the Government e-Marketplace (GeM).
It is not affiliated with GeM or the Government of India. You do not need an account.</p>
<h2>What stays on your phone</h2>
<p>Your recent searches, your seller preferences and the private keys for your analyses are stored only on
your phone, in the operating system's secure storage. "Delete my data" in Settings removes them.</p>
<h2>What we process and do not keep</h2>
<ul>
<li><strong>Search text</strong> is sent to our server to find matching tenders. It is not saved or logged.
If you start an analysis, we keep the list of matching tender numbers for 24 hours, not your words.</li>
<li><strong>Seller preferences</strong> (states, capabilities, EMD limit, Startup and MSE status, turnover,
experience) are sent only when you ask for best matches. They are processed once, in memory, by Amazon
Bedrock in the United States (us-east-1) to rank tenders, and are not saved or logged by us. Amazon Bedrock
model-invocation logging is turned off. Please do not enter personal information in the capabilities field.</li>
<li><strong>Network address.</strong> Your IP address is used in memory for abuse limits and is not stored.</li>
</ul>
<h2>Notifications</h2>
<p>If you allow notifications, your phone's notification address is registered with Amazon Simple
Notification Service so we can tell you an analysis is ready. We keep only a keyed digest of it and the
notification endpoint, for at most 24 hours. Notifications contain no tender or business details.
"Turn off notifications" in Settings deletes the registration immediately.</p>
<h2>Analyses</h2>
<p>An analysis and its results expire 24 hours after you start it. After that only a marker remains for
seven days so the app can tell you it expired.</p>
<h2>Public tender documents</h2>
<p>We download public tender documents from GeM to read them. We keep the extracted text of public tender
documents to avoid reading them again. This contains no information about you.</p>
<h2>No tracking</h2>
<p>There are no ads, no analytics, no tracking and no data sales. Data is stored in Amazon Web Services in
Mumbai (ap-south-1), except the transient ranking step described above.</p>
<h2>Contact</h2>
<p>Contact OnBusiness through the support details on the app store listing.</p>
"""


@router.get("/privacy", response_class=HTMLResponse)
def privacy() -> HTMLResponse:
    return _page("Privacy - OnBusiness Tender Match", PRIVACY_BODY)


@router.get("/analysis/{job_id}", response_class=HTMLResponse)
def analysis_landing(job_id: str, container: Container = Depends(get_container)) -> HTMLResponse:
    """Opened only when the app is not installed. Reveals nothing about the job."""
    scheme = container.settings.mobile_deep_link_scheme
    link = f"{scheme}://analysis/{job_id}" if _JOB_ID.match(job_id) else f"{scheme}://"
    body = (
        "<h1>Open in OnBusiness Tender Match</h1>"
        "<p>This link opens an analysis in the OnBusiness Tender Match app on the phone that started it.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Open the app</a></p>'
    )
    response = _page("OnBusiness Tender Match", body)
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
    fingerprints = [f.strip().upper() for f in s.android_cert_sha256.split(",") if f.strip()]
    statements = (
        [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": s.android_application_id,
                    "sha256_cert_fingerprints": fingerprints,
                },
            }
        ]
        if fingerprints
        else []
    )
    return JSONResponse(statements, headers={"Cache-Control": "public, max-age=3600"})
