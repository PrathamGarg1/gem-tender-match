"""Attachment discovery from main-PDF URI annotations. No AI is involved."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.documents.urls import UnsafeUrlError, UrlPolicy, is_skipped


@dataclass(frozen=True)
class DiscoveredLink:
    url: str
    page: int


@dataclass
class LinkDiscovery:
    candidates: list[DiscoveredLink] = field(default_factory=list)
    skipped_standard: list[DiscoveredLink] = field(default_factory=list)
    rejected: list[tuple[DiscoveredLink, str]] = field(default_factory=list)
    duplicates: int = 0


def raw_uri_links(pdf_bytes: bytes) -> list[DiscoveredLink]:
    """Every URI annotation from every page, in page order."""
    import pymupdf as fitz

    out: list[DiscoveredLink] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for index in range(doc.page_count):
            for link in doc.load_page(index).get_links():
                uri = link.get("uri")
                if uri:
                    out.append(DiscoveredLink(url=str(uri).strip(), page=index + 1))
    return out


def discover(pdf_bytes: bytes, policy: UrlPolicy) -> LinkDiscovery:
    result = LinkDiscovery()
    seen: set[str] = set()
    for link in raw_uri_links(pdf_bytes):
        if link.url in seen:  # exact URL dedupe, first occurrence wins
            result.duplicates += 1
            continue
        seen.add(link.url)
        if is_skipped(link.url):
            result.skipped_standard.append(link)
            continue
        try:
            policy.validate(link.url)
        except UnsafeUrlError as exc:
            result.rejected.append((link, exc.code))
            continue
        result.candidates.append(link)
    return result
