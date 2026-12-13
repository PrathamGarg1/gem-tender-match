"""Magic-byte file identification and ZIP safety. Filenames and Content-Type are not trusted."""

from __future__ import annotations

import codecs
import io
import posixpath
import zipfile
from dataclasses import dataclass

from app.gem.http import looks_like_html


class UnsafeArchiveError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ZipLimits:
    max_uncompressed: int = 100_000_000
    max_ratio: int = 100
    max_entries: int = 10_000


def check_zip(data: bytes, limits: ZipLimits) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError("zip_invalid") from exc
    infos = archive.infolist()
    if len(infos) > limits.max_entries:
        raise UnsafeArchiveError("zip_too_many_entries")
    total = 0
    for info in infos:
        name = info.filename
        normalized = posixpath.normpath(name)
        if name.startswith(("/", "\\")) or normalized.startswith("..") or ":" in name.split("/")[0]:
            raise UnsafeArchiveError("zip_path_traversal")
        total += info.file_size
        if info.compress_size and info.file_size / max(info.compress_size, 1) > limits.max_ratio:
            raise UnsafeArchiveError("zip_ratio_exceeded")
    if total > limits.max_uncompressed:
        raise UnsafeArchiveError("zip_too_large")
    compressed = max(len(data), 1)
    if total / compressed > limits.max_ratio:
        raise UnsafeArchiveError("zip_ratio_exceeded")
    return archive


def decode_text(data: bytes) -> str | None:
    """BOM-aware UTF-8 first, then a conservative fallback. Binary content returns None."""
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8) :]
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    sample = data[:8192]
    if b"\x00" in sample:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    text = data.decode("cp1252", errors="replace")
    # Too many replacement or control characters means this is not text.
    bad = sum(1 for ch in text[:8192] if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\r\n\t"))
    return None if bad > len(text[:8192]) * 0.02 else text


def detect_type(data: bytes, limits: ZipLimits) -> str:
    """Return pdf, docx, xlsx, csv, tsv, text, html, zip_unsafe or unsupported."""
    if not data:
        return "empty"
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            archive = check_zip(data, limits)
        except UnsafeArchiveError:
            return "zip_unsafe"
        names = set(archive.namelist())
        if "word/document.xml" in names:
            return "docx"
        if "xl/workbook.xml" in names:
            return "xlsx"
        return "unsupported"
    if looks_like_html("", data):
        return "html"
    text = decode_text(data[:65536])
    if text is None:
        return "unsupported"
    lines = [line for line in text.splitlines()[:20] if line.strip()]
    if lines and sum(line.count("\t") for line in lines) >= len(lines):
        return "tsv"
    if lines and sum(1 for line in lines if line.count(",") >= 1 or line.count(";") >= 1) >= max(
        1, len(lines) // 2
    ):
        return "csv"
    return "text"
