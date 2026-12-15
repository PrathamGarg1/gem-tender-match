"""Read one tender's documents: main PDF, URI-annotation attachments, native text and OCR.

Output is a list of SourceDocuments with numbered lines. Extracted text is
stored as compressed JSONL in object storage keyed by tender revision and file;
raw downloaded bytes are never persisted and temporary files are deleted.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import multiprocessing
import os
import re
import tempfile
from collections.abc import Awaitable, Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

from app.db.database import iso, parse_iso, utcnow
from app.documents.detect import UnsafeArchiveError, ZipLimits, detect_type
from app.documents.extract import (
    ExtractionError,
    extract_delimited,
    extract_docx,
    extract_pdf,
    extract_text,
    extract_xlsx,
)
from app.documents.links import discover
from app.documents.model import ExtractedFile, SourceDocument, SourceLine
from app.documents.ocr import PageOcr, ocr_pdf_page
from app.gem.client import GemListClient
from app.gem.http import FetchError, FetchResult
from app.gem.limiter import Priority
from app.gem.listing import normalize_bid_number
from app.jobs.states import ReadState
from app.storage.objects import decode_jsonl_gz, encode_jsonl_gz

if TYPE_CHECKING:
    from app.container import Container

log = logging.getLogger(__name__)

StageCallback = Callable[[ReadState], Awaitable[None]]


class ReadError(Exception):
    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass
class TenderRef:
    bid_number: str
    b_id: str | None
    parent_b_id: str | None


@dataclass
class DocumentBundle:
    main_pdf_url: str
    sources: list[SourceDocument] = field(default_factory=list)
    attachments_expected: int = 0
    attachments_read: int = 0
    ocr_incomplete: bool = False
    source_incomplete: bool = False
    warnings: list[str] = field(default_factory=list)
    used_cache: bool = False

    @property
    def main(self) -> SourceDocument:
        return self.sources[0]


def file_id_for(bid_number: str, revision: str, url: str) -> str:
    return hashlib.sha256(f"{bid_number}|{revision}|{url}".encode()).hexdigest()[:20]


_PARTIAL_OCR_SUFFIX = ".ocr-v2.jsonl.gz"


def text_key(bid_number: str, revision: str, file_id: str, *, partial_ocr: bool = False) -> str:
    safe_bid = re.sub(r"[^A-Za-z0-9_-]", "_", bid_number)
    suffix = _PARTIAL_OCR_SUFFIX if partial_ocr else ".jsonl.gz"
    return f"extracted-text/{safe_bid}/{revision}/{file_id}{suffix}"


def tables_key(text_object_key: str) -> str:
    return text_object_key.replace(".jsonl.gz", ".tables.jsonl.gz")


_FILENAME = re.compile(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", re.IGNORECASE)


def file_name_from(result: FetchResult) -> str | None:
    if result.content_disposition:
        match = _FILENAME.search(result.content_disposition)
        if match:
            return unquote(match.group(1)).strip()[:200] or None
    tail = unquote(urlsplit(result.url).path.rsplit("/", 1)[-1])
    return tail[:200] or None


class TenderReader:
    def __init__(self, container: Container) -> None:
        self.c = container
        s = container.settings
        self.zip_limits = ZipLimits(max_uncompressed=s.gem_max_unzipped_bytes, max_ratio=s.gem_max_zip_ratio)
        # All native PyMuPDF work in this process shares one thread. Downloads,
        # spreadsheet parsing, separate OCR processes and model calls can overlap.
        self._pdf_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="native-pdf")
        self._ocr_pool: ProcessPoolExecutor | None = None
        # Avoid multiplying memory pressure when all active bids have attachments.
        self._attachment_slots = asyncio.Semaphore(max(s.active_tender_read_ceiling, 1))

    def ocr_pool(self) -> ProcessPoolExecutor:
        if self._ocr_pool is None:
            self._ocr_pool = ProcessPoolExecutor(
                max_workers=self.c.settings.ocr_workers, mp_context=multiprocessing.get_context("spawn")
            )
        return self._ocr_pool

    def close(self) -> None:
        self._pdf_worker.shutdown(cancel_futures=True)
        if self._ocr_pool is not None:
            self._ocr_pool.shutdown(cancel_futures=True)
            self._ocr_pool = None

    # Main PDF -----------------------------------------------------------------

    def main_url(self, b_id: str) -> str:
        return f"{self.c.settings.gem_bidplus_base_url.rstrip('/')}/showbidDocument/{b_id}"

    async def _download(
        self, url: str, *, headers: dict[str, str], priority: Priority, max_bytes: int | None = None
    ) -> FetchResult:
        assert self.c.gem is not None
        try:
            async with asyncio.timeout(self.c.settings.gem_document_timeout_s):
                return await self.c.gem.fetch(url, headers=headers, priority=priority, max_bytes=max_bytes)
        except TimeoutError as exc:
            raise ReadError("document_timeout", retryable=True) from exc

    async def _try_pdf(self, b_id: str) -> FetchResult | None:
        base = self.c.settings.gem_bidplus_base_url.rstrip("/")
        try:
            result = await self._download(
                self.main_url(b_id),
                headers={"Accept": "application/pdf,*/*", "Referer": f"{base}/all-bids"},
                priority=Priority.INTERACTIVE,
            )
        except FetchError as exc:
            if exc.retryable:
                raise ReadError(exc.code, retryable=True) from exc
            if exc.code in ("html_response", "empty_response", "http_404", "login_page"):
                return None
            raise ReadError(exc.code, retryable=False) from exc
        # Content-Type alone is not proof: require PDF magic bytes.
        return result if result.body.startswith(b"%PDF") else None

    async def fetch_main_pdf(self, tender: TenderRef) -> tuple[str, FetchResult]:
        tried: list[str] = []
        for candidate in (tender.b_id, tender.parent_b_id):
            if candidate and candidate not in tried:
                tried.append(candidate)
                result = await self._try_pdf(candidate)
                if result is not None:
                    return candidate, result
        if not tender.parent_b_id:
            # Reverse-auction rows: find the parent through an exact bid lookup.
            try:
                doc = await GemListClient(self.c.gem).lookup_bid(tender.bid_number)  # type: ignore[arg-type]
            except FetchError as exc:
                raise ReadError(exc.code, retryable=exc.retryable) from exc
            parent = None
            if doc is not None:
                raw = doc.get("b_id_parent")
                parent = str(raw[0] if isinstance(raw, list) and raw else raw or "").strip() or None
            if parent and parent not in tried:
                result = await self._try_pdf(parent)
                if result is not None:
                    return parent, result
        raise ReadError("main_pdf_unavailable", retryable=True)

    # Extraction -----------------------------------------------------------------

    def _extract(self, data: bytes) -> ExtractedFile:
        kind = detect_type(data, self.zip_limits)
        s = self.c.settings
        if kind == "pdf":
            return extract_pdf(data, max_pages=s.gem_max_pdf_pages, min_text_chars=s.ocr_min_text_chars)
        if kind == "docx":
            return extract_docx(data, self.zip_limits)
        if kind == "xlsx":
            return extract_xlsx(data, self.zip_limits)
        if kind in ("csv", "tsv"):
            return extract_delimited(data, kind)
        if kind == "text":
            return extract_text(data)
        if kind == "zip_unsafe":
            raise ExtractionError("zip_unsafe")
        if kind == "html":
            raise ExtractionError("html_not_document")
        raise ExtractionError("unsupported_format" if kind != "empty" else "empty_file")

    async def _ocr(self, data: bytes, pages: list[int]) -> list[PageOcr]:
        if not pages:
            return []
        s = self.c.settings
        s.temp_dir.mkdir(parents=True, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix="ocr-", suffix=".pdf", dir=s.temp_dir)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            loop = asyncio.get_running_loop()
            pool = self.ocr_pool()
            futures = [
                loop.run_in_executor(pool, ocr_pdf_page, path, page, s.ocr_dpi, s.ocr_languages)
                for page in pages
            ]
            return list(await asyncio.gather(*futures))
        finally:
            with contextlib.suppress(FileNotFoundError):
                Path(path).unlink()

    async def extract_with_ocr(self, data: bytes, stage: StageCallback | None = None) -> ExtractedFile:
        if data.startswith(b"%PDF"):
            extracted = await asyncio.get_running_loop().run_in_executor(
                self._pdf_worker, self._extract, data
            )
        else:
            extracted = await asyncio.to_thread(self._extract, data)
        if extracted.file_type == "pdf" and extracted.textless_pages:
            if stage is not None:
                await stage(ReadState.OCR_TEXTLESS_PAGES)
            results = await self._ocr(data, extracted.textless_pages)
            by_page: dict[int, list[SourceLine]] = {}
            for line in extracted.lines:
                by_page.setdefault(line.page or 0, []).append(line)
            for page_result in results:
                if page_result.readable:
                    extracted.ocr_units += 1
                    extracted.has_partial_ocr |= page_result.partial
                    by_page[page_result.page] = [
                        SourceLine(
                            text=line.text, page=page_result.page, ocr=True, ocr_confidence=line.confidence
                        )
                        for line in page_result.lines
                        if line.text.strip()
                    ]
                else:
                    extracted.ocr_failed_units += 1
            extracted.lines = [line for page in sorted(by_page) for line in by_page[page]]
        return extracted

    # Cache ----------------------------------------------------------------------

    def _cached_files(self, bid: str, revision: str) -> dict[str, Any]:
        with self.c.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM tender_files WHERE bid_number = ? AND listing_revision = ?", (bid, revision)
            ).fetchall()
        return {r["exact_url"]: r for r in rows}

    def _load_lines(self, key: str | None) -> list[SourceLine] | None:
        if not key:
            return None
        data = self.c.objects.get_bytes(key)
        if data is None:
            return None
        return SourceDocument.lines_from_records(decode_jsonl_gz(data))

    def _fresh(self, row: Any) -> bool:
        checked = row["checked_at"] or row["fetched_at"]
        if not checked:
            return False
        age = utcnow() - parse_iso(checked)
        return age <= timedelta(hours=self.c.settings.deep_read_max_age_hours)

    def _save_file(
        self,
        bid: str,
        revision: str,
        doc: SourceDocument,
        meta: dict[str, Any],
        links: list[tuple[str, int | None]] | None = None,
    ) -> None:
        key = None
        if doc.lines:
            key = text_key(bid, revision, doc.file_id, partial_ocr=doc.ocr_incomplete)
            self.c.objects.put_bytes(key, encode_jsonl_gz(doc.records()), "application/gzip")
        if doc.table_rows and key:
            self.c.objects.put_bytes(tables_key(key), encode_jsonl_gz(doc.table_rows), "application/gzip")
        now = iso(utcnow())
        with self.c.db.write() as conn:
            conn.execute(
                "INSERT INTO tender_files (file_id, bid_number, listing_revision, role, position, original_url, "
                "exact_url, source_page, file_name, file_type, s3_text_key, page_or_sheet_count, native_text_units, "
                "ocr_units, ocr_failed_units, status, ocr_incomplete, error_code, fetched_at, checked_at, http_etag, "
                "last_modified, manifest_count, content_bytes, table_row_count) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(file_id) DO UPDATE SET role = excluded.role, position = excluded.position, "
                "source_page = excluded.source_page, file_name = excluded.file_name, file_type = excluded.file_type, "
                "s3_text_key = excluded.s3_text_key, page_or_sheet_count = excluded.page_or_sheet_count, "
                "native_text_units = excluded.native_text_units, ocr_units = excluded.ocr_units, "
                "ocr_failed_units = excluded.ocr_failed_units, status = excluded.status, "
                "ocr_incomplete = excluded.ocr_incomplete, error_code = excluded.error_code, "
                "fetched_at = COALESCE(excluded.fetched_at, tender_files.fetched_at), checked_at = excluded.checked_at, "
                "http_etag = excluded.http_etag, last_modified = excluded.last_modified, "
                "manifest_count = excluded.manifest_count, content_bytes = excluded.content_bytes, "
                "table_row_count = excluded.table_row_count",
                (
                    doc.file_id,
                    bid,
                    revision,
                    doc.role,
                    doc.position,
                    doc.source_url,
                    doc.source_url,
                    meta.get("source_page"),
                    doc.file_name,
                    doc.file_type,
                    key,
                    meta.get("units"),
                    meta.get("native_units"),
                    meta.get("ocr_units"),
                    meta.get("ocr_failed_units"),
                    doc.status,
                    int(doc.ocr_incomplete),
                    doc.error_code,
                    meta.get("fetched_at", now),
                    now,
                    meta.get("etag"),
                    meta.get("last_modified"),
                    len(links) if links is not None else None,
                    meta.get("content_bytes"),
                    len(doc.table_rows),
                ),
            )
            if links is not None:
                # Commit the complete ordered set with the main row. A retry can resume even
                # if the very first attachment timed out. Drop links removed in a revised PDF.
                keep = {doc.source_url, *(url for url, _ in links)}
                existing = conn.execute(
                    "SELECT file_id, exact_url, role FROM tender_files WHERE bid_number=? AND listing_revision=?",
                    (bid, revision),
                ).fetchall()
                conn.executemany(
                    "DELETE FROM tender_files WHERE file_id=?",
                    [
                        (r["file_id"],)
                        for r in existing
                        if r["exact_url"] not in keep
                        or (r["role"] == "main" and r["exact_url"] != doc.source_url)
                    ],
                )
                conn.executemany(
                    "INSERT INTO tender_files (file_id, bid_number, listing_revision, role, position, "
                    "original_url, exact_url, source_page, status) VALUES (?,?,?,'attachment',?,?,?,?,'pending') "
                    "ON CONFLICT(file_id) DO UPDATE SET position=excluded.position, source_page=excluded.source_page",
                    [
                        (file_id_for(bid, revision, url), bid, revision, pos, url, url, page)
                        for pos, (url, page) in enumerate(links, 1)
                    ],
                )

    def _from_cache(self, row: Any, role: str) -> SourceDocument | None:
        if row["status"] in ("extracted", "ocr_incomplete"):
            lines = self._load_lines(row["s3_text_key"])
            if lines is None:
                return None
        elif row["status"] in ("unsupported",):
            lines = []
        else:
            return None
        tables: list[dict[str, Any]] = []
        if row["s3_text_key"] and row["table_row_count"] != 0:
            raw_tables = self.c.objects.get_bytes(tables_key(row["s3_text_key"]))
            tables = decode_jsonl_gz(raw_tables) if raw_tables else []
            if row["table_row_count"] is not None and len(tables) != row["table_row_count"]:
                return None
        return SourceDocument(
            table_rows=tables,
            file_id=row["file_id"],
            role=role,  # type: ignore[arg-type]
            position=row["position"],
            source_url=row["original_url"],
            file_name=row["file_name"],
            file_type=row["file_type"],
            status=row["status"],
            lines=lines,
            ocr_incomplete=bool(row["ocr_incomplete"]),
            error_code=row["error_code"],
        )

    def _conditional_headers(self, row: Any) -> dict[str, str]:
        headers: dict[str, str] = {}
        if row is not None and row["http_etag"]:
            headers["If-None-Match"] = row["http_etag"]
        if row is not None and row["last_modified"]:
            headers["If-Modified-Since"] = row["last_modified"]
        return headers

    # Orchestration --------------------------------------------------------------

    async def read(self, tender: TenderRef, revision: str, stage: StageCallback) -> DocumentBundle:
        bid = normalize_bid_number(tender.bid_number) or tender.bid_number
        cache = self._cached_files(bid, revision)
        main_row = next((r for r in cache.values() if r["role"] == "main"), None)
        attachment_rows = sorted(
            (r for r in cache.values() if r["role"] == "attachment"), key=lambda r: r["position"]
        )
        if main_row is not None and main_row["manifest_count"] != len(attachment_rows):
            # Legacy or incomplete manifest. A conditional 304 cannot recover missing links.
            main_row = None

        await stage(ReadState.FETCH_MAIN_PDF)
        main_doc, changed = await self._reuse_file(main_row, "main")
        reused_main = main_doc is not None
        links: list[tuple[str, int | None]]
        if main_doc is not None:
            assert main_row is not None
            main_url = main_doc.source_url
            main_size = main_row["content_bytes"]
            await stage(ReadState.DISCOVER_LINKS)
            links = [(r["original_url"], r["source_page"]) for r in attachment_rows]
        else:
            if changed and changed.body.startswith(b"%PDF") and main_row is not None:
                result = changed
                main_url = main_row["original_url"]
            else:
                used_b_id, result = await self.fetch_main_pdf(tender)
                main_url = self.main_url(used_b_id)
            main_size = len(result.body)
            await stage(ReadState.EXTRACT_NATIVE_TEXT)
            try:
                extracted = await self.extract_with_ocr(result.body, stage)
            except ExtractionError as exc:
                raise ReadError(exc.code, retryable=False) from exc
            main_doc = self._to_source(bid, revision, "main", 0, main_url, "bid-document.pdf", extracted)
            await stage(ReadState.DISCOVER_LINKS)
            assert self.c.gem is not None
            discovery = await asyncio.get_running_loop().run_in_executor(
                self._pdf_worker, discover, result.body, self.c.gem.policy
            )
            links = [(link.url, link.page) for link in discovery.candidates if link.url != main_url]
            for link, code in discovery.rejected:
                log.info(
                    "attachment link rejected",
                    extra={"bid_number": bid, "error_code": code, "page": link.page},
                )
            await asyncio.to_thread(
                self._save_file, bid, revision, main_doc, self._meta(extracted, result, None), links
            )
            cache = self._cached_files(bid, revision)

        bundle = DocumentBundle(main_pdf_url=main_url, sources=[main_doc], used_cache=reused_main)
        bundle.ocr_incomplete = main_doc.ocr_incomplete
        bundle.attachments_expected = len(links)
        await stage(ReadState.FETCH_ATTACHMENTS)
        budget = self.c.settings.gem_max_tender_bytes - main_size

        async def attachment(position: int, available: int) -> tuple[SourceDocument, int, bool]:
            url, page = links[position - 1]
            async with self._attachment_slots:
                try:
                    row = cache.get(url)
                    cached, replacement = await self._reuse_file(row, "attachment", available, main_url)
                    if cached is not None:
                        assert row is not None
                        return cached, int(row["content_bytes"]), True
                    doc, used = await self._fetch_attachment(
                        bid, revision, position, url, page, main_url, available, stage, replacement
                    )
                    return doc, used, False
                except ReadError as exc:
                    if exc.code not in ("timeout", "document_timeout", "bot_page", "circuit_open"):
                        raise
                    # Keep the mandatory PDF when an optional download stalls or
                    # the host pauses traffic. The shared circuit stays open and
                    # incomplete evidence cannot qualify as a strong match.
                    fid = file_id_for(bid, revision, url)
                    doc = SourceDocument(
                        fid, "attachment", position, url, None, None, "failed", [], error_code=exc.code
                    )
                    await asyncio.to_thread(self._save_file, bid, revision, doc, {"source_page": page})
                    return doc, 0, False

        position = 1
        while position <= len(links):
            # Reserve an entire per-file allowance before starting a second request.
            # When space runs low, process in order using only the remaining bytes.
            per_file = self.c.settings.gem_max_file_bytes
            count = 2 if position < len(links) and 0 < 2 * per_file <= budget else 1
            available = max(0, min(budget, per_file))
            # Let both siblings checkpoint before propagating a retry. The order
            # of evidence and file positions must never depend on network latency.
            results = await asyncio.gather(
                *(attachment(i, available) for i in range(position, position + count)),
                return_exceptions=True,
            )
            for saved in results:
                if isinstance(saved, BaseException):
                    raise saved
                doc, used, reused = saved
                budget -= used
                bundle.used_cache |= reused
                bundle.sources.append(doc)
                if doc.status in ("extracted", "ocr_incomplete"):
                    bundle.attachments_read += 1
                else:
                    bundle.source_incomplete = True
                if doc.ocr_incomplete:
                    bundle.ocr_incomplete = True
            position += count

        failed = bundle.attachments_expected - bundle.attachments_read
        if failed:
            bundle.warnings.append(
                f"{failed} of {bundle.attachments_expected} attachments could not be read."
            )
        if bundle.ocr_incomplete:
            bundle.warnings.append("Some scanned pages could not be read by OCR.")
        return bundle

    def _meta(self, extracted: ExtractedFile, result: FetchResult | None, page: int | None) -> dict[str, Any]:
        return {
            "content_bytes": len(result.body) if result else None,
            "units": extracted.unit_count,
            "native_units": extracted.native_units,
            "ocr_units": extracted.ocr_units,
            "ocr_failed_units": extracted.ocr_failed_units,
            "etag": result.etag if result else None,
            "last_modified": result.last_modified if result else None,
            "source_page": page,
        }

    def _to_source(
        self,
        bid: str,
        revision: str,
        role: str,
        position: int,
        url: str,
        name: str | None,
        extracted: ExtractedFile,
    ) -> SourceDocument:
        return SourceDocument(
            file_id=file_id_for(bid, revision, url),
            role=role,  # type: ignore[arg-type]
            position=position,
            source_url=url,
            file_name=name,
            file_type=extracted.file_type,
            status="ocr_incomplete" if extracted.ocr_incomplete else "extracted",
            lines=extracted.lines,
            table_rows=extracted.table_rows,
            ocr_incomplete=extracted.ocr_incomplete,
            error_code=extracted.error_code,
        )

    async def _reuse_file(
        self, row: Any, role: str, budget: int | None = None, referer: str | None = None
    ) -> tuple[SourceDocument | None, FetchResult | None]:
        """Return cached text or a changed response, avoiding a second GET on a conditional 200."""
        if (
            row is None
            or row["content_bytes"] is None
            or row["status"] not in ("extracted", "ocr_incomplete", "unsupported")
        ):
            return None, None
        limit = self.c.settings.gem_max_file_bytes
        if budget is not None:
            limit = min(limit, budget)
        if row["content_bytes"] > limit:
            return None, None
        if self._fresh(row):
            return await asyncio.to_thread(self._from_cache, row, role), None
        # A 304 confirms the original bytes, not the quality of our prior OCR.
        # Re-read stale, old-format partial documents only on the next requested
        # analysis. A complete file or an updated partial can still use validators.
        if row["ocr_incomplete"] and not (row["s3_text_key"] or "").endswith(_PARTIAL_OCR_SUFFIX):
            return None, None
        headers = self._conditional_headers(row)
        if not headers:
            return None, None
        if referer:
            headers["Referer"] = referer
        try:
            result = await self._download(
                row["original_url"], headers=headers, priority=Priority.INTERACTIVE, max_bytes=limit
            )
        except FetchError as exc:
            if exc.retryable:
                raise ReadError(exc.code, retryable=True) from exc
            return None, None
        if result.status != 304:
            return None, result
        doc = await asyncio.to_thread(self._from_cache, row, role)
        if doc is not None:
            with self.c.db.write() as conn:
                conn.execute(
                    "UPDATE tender_files SET checked_at = ? WHERE file_id = ?",
                    (iso(utcnow()), row["file_id"]),
                )
        return doc, None

    async def _fetch_attachment(
        self,
        bid: str,
        revision: str,
        position: int,
        url: str,
        page: int | None,
        referer: str,
        budget: int,
        stage: StageCallback,
        changed: FetchResult | None = None,
    ) -> tuple[SourceDocument, int]:
        fid = file_id_for(bid, revision, url)

        def failed(code: str, status: str = "failed", name: str | None = None) -> SourceDocument:
            doc = SourceDocument(fid, "attachment", position, url, name, None, status, [], error_code=code)
            self._save_file(bid, revision, doc, {"source_page": page})
            return doc

        if budget <= 0:
            return failed("tender_byte_budget_exceeded"), 0
        try:
            result = changed or await self._download(
                url,
                headers={"Referer": referer},
                priority=Priority.INTERACTIVE,
                max_bytes=min(self.c.settings.gem_max_file_bytes, budget),
            )
        except FetchError as exc:
            if exc.retryable:
                raise ReadError(exc.code, retryable=True) from exc
            return failed(exc.code), 0
        name = file_name_from(result)
        await stage(ReadState.EXTRACT_NATIVE_TEXT)
        try:
            extracted = await self.extract_with_ocr(result.body, stage)
        except (ExtractionError, UnsafeArchiveError) as exc:
            status = "unsupported" if exc.code in ("unsupported_format",) else "failed"
            doc = SourceDocument(
                fid, "attachment", position, url, name, None, status, [], error_code=exc.code
            )
            self._save_file(
                bid,
                revision,
                doc,
                {"source_page": page, "etag": result.etag, "content_bytes": len(result.body)},
            )
            return doc, len(result.body)
        await stage(ReadState.FETCH_ATTACHMENTS)
        doc = self._to_source(bid, revision, "attachment", position, url, name, extracted)
        await asyncio.to_thread(self._save_file, bid, revision, doc, self._meta(extracted, result, page))
        return doc, len(result.body)
