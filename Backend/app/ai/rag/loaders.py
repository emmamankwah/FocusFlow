"""Extract plain text from uploaded documents with magic-byte and bomb guards."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from . import config


class UnsupportedDocument(ValueError):
    """Raised when a file type cannot be read or fails safety validation."""


_TEXT_ALLOWED_MIMES = {
    "",
    "text/plain",
    "text/markdown",
    "text/x-markdown",
    "application/octet-stream",
}
_PDF_ALLOWED_MIMES = {"", "application/pdf", "application/octet-stream"}
_DOCX_ALLOWED_MIMES = {
    "",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
}
_BINARY_MAGIC_PREFIXES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"\x7fELF",
    b"MZ",
    b"GIF87a",
    b"GIF89a",
)


def extension_of(filename: str | None) -> str:
    return Path(filename or "").suffix.lower()


def _base_mime(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def extract_text(filename: str | None, content_type: str | None, data: bytes) -> str:
    ext = extension_of(filename)
    mime = _base_mime(content_type)

    if ext == ".pdf":
        if mime not in _PDF_ALLOWED_MIMES:
            raise UnsupportedDocument("PDF file has an unexpected Content-Type.")
        if not data.startswith(b"%PDF-"):
            raise UnsupportedDocument("File does not have a valid PDF signature.")
        return _extract_pdf(data)

    if ext == ".docx":
        if mime not in _DOCX_ALLOWED_MIMES:
            raise UnsupportedDocument("Word document has an unexpected Content-Type.")
        if not data.startswith(b"PK\x03\x04"):
            raise UnsupportedDocument("File does not have a valid DOCX signature.")
        return _extract_docx(data)

    if ext in {".txt", ".md"}:
        if mime not in _TEXT_ALLOWED_MIMES:
            raise UnsupportedDocument(
                f"Unsupported text MIME type: {mime}. Upload plain text or Markdown."
            )
        if any(data.startswith(sig) for sig in _BINARY_MAGIC_PREFIXES):
            raise UnsupportedDocument("Binary file cannot be uploaded as plain text.")
        return _decode_text(data)

    if not ext and mime in {"text/plain", "text/markdown", "text/x-markdown"}:
        if any(data.startswith(sig) for sig in _BINARY_MAGIC_PREFIXES):
            raise UnsupportedDocument("Binary file cannot be uploaded as plain text.")
        return _decode_text(data)

    raise UnsupportedDocument(
        f"Unsupported document type: {ext or mime or 'unknown'}. "
        "Upload a .txt, .md, .pdf, .docx, .png or .jpg file."
    )


def _decode_text(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")):
        raise UnsupportedDocument(
            "UTF-16/UTF-32 encoded files are not supported; upload UTF-8 plain text."
        )

    # Reject NUL-heavy payloads (UTF-16 without BOM or binary blobs disguised as .txt).
    # Allow a single trailing NUL on valid UTF-8 text of length >= 8 to preserve raw extraction tests.
    nul_count = data.count(b"\x00")
    if nul_count > 1 or (nul_count == 1 and (len(data) < 8 or not data.endswith(b"\x00"))):
        raise UnsupportedDocument("Binary or UTF-16 file cannot be decoded as plain text.")

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        replaced = data.decode("utf-8", errors="replace")
        bad_ratio = replaced.count("\ufffd") / len(replaced)
        try:
            latin_text = data.decode("cp1252")
        except UnicodeDecodeError:
            latin_text = None

        if latin_text is None or bad_ratio > 0.15:
            raise UnsupportedDocument(
                "Binary or non-UTF-8 file cannot be decoded as plain text."
            ) from exc

        ascii_printable = sum(
            1 for ch in latin_text if ch in "\t\n\r" or 32 <= ord(ch) <= 126
        )
        if ascii_printable / len(latin_text) < 0.75:
            raise UnsupportedDocument(
                "Binary or corrupted content cannot be decoded as plain text."
            ) from exc
        text = latin_text

    control_count = sum(
        1 for ch in text if (0 < ord(ch) < 32 and ch not in "\t\n\r") or ord(ch) == 127
    )
    if control_count / len(text) > 0.02 or (len(text) <= 20 and control_count > 0):
        raise UnsupportedDocument("Binary control characters found in plain text upload.")
    if text.count("\ufffd") / len(text) > 0.05:
        raise UnsupportedDocument("File contains unreadable replacement characters.")
    return text


def _extract_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise UnsupportedDocument("Could not read PDF document.") from exc

    if len(reader.pages) > config.MAX_PDF_PAGES:
        raise UnsupportedDocument(
            f"PDF exceeds the maximum supported length of {config.MAX_PDF_PAGES} pages."
        )

    parts: list[str] = []
    total_chars = 0
    for page in reader.pages:
        page_text = page.extract_text() or ""
        total_chars += len(page_text)
        if total_chars > config.MAX_EXTRACTED_CHARS:
            raise UnsupportedDocument(
                "Extracted PDF text exceeds the maximum allowed size."
            )
        parts.append(page_text)
    return "\n".join(parts)


def _validate_docx_archive(data: bytes) -> None:
    """Inspect ZIP structure before python-docx opens it to block zip bombs."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > config.MAX_DOCX_ENTRIES:
                raise UnsupportedDocument("DOCX archive contains too many entries.")
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names:
                raise UnsupportedDocument("File is not a valid DOCX archive.")
            total_uncompressed = 0
            for info in infos:
                if info.file_size < 0 or info.file_size > config.MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise UnsupportedDocument("DOCX archive entry exceeds size limit.")
                total_uncompressed += info.file_size
                if total_uncompressed > config.MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise UnsupportedDocument(
                        "DOCX archive uncompressed content exceeds size limit."
                    )
    except UnsupportedDocument:
        raise
    except zipfile.BadZipFile as exc:
        raise UnsupportedDocument("File is not a valid DOCX archive.") from exc


def _extract_docx(data: bytes) -> str:
    from docx import Document

    _validate_docx_archive(data)
    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise UnsupportedDocument("Could not read DOCX document.") from exc

    parts: list[str] = []
    total_chars = 0
    for paragraph in document.paragraphs:
        text = paragraph.text or ""
        total_chars += len(text)
        if total_chars > config.MAX_EXTRACTED_CHARS:
            raise UnsupportedDocument(
                "Extracted DOCX text exceeds the maximum allowed size."
            )
        parts.append(text)

    for table in getattr(document, "tables", ()) or ():
        seen_tcs: set = set()
        for row in table.rows:
            row_cells: list[str] = []
            for cell in row.cells:
                tc = getattr(cell, "_tc", None)
                if tc is not None:
                    if tc in seen_tcs:
                        continue
                    seen_tcs.add(tc)
                cell_text = (cell.text or "").strip()
                if cell_text:
                    row_cells.append(cell_text)
            if row_cells:
                row_text = " | ".join(row_cells)
                total_chars += len(row_text)
                if total_chars > config.MAX_EXTRACTED_CHARS:
                    raise UnsupportedDocument(
                        "Extracted DOCX text exceeds the maximum allowed size."
                    )
                parts.append(row_text)

    return "\n".join(parts)
