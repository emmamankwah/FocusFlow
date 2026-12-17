"""Extract text from PDF, Word, text, and image files."""

import io
import logging
import threading
from pathlib import Path

import pytesseract
from PIL import Image

from . import config, loaders

UnsupportedDocument = loaders.UnsupportedDocument
logger = logging.getLogger(__name__)
_IMAGE_LIMIT_LOCK = threading.Lock()

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_IMAGE_ALLOWED_MIMES = {"", "image/jpeg", "image/png", "application/octet-stream"}
_ALLOWED_PIL_FORMATS = {"JPEG", "PNG"}


def _is_valid_image_magic(data: bytes) -> bool:
    return data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")


def extract_image(data: bytes) -> str:
    """Extract text from a validated PNG/JPEG image using bounded OCR."""
    if not _is_valid_image_magic(data):
        raise UnsupportedDocument("File does not have a valid PNG or JPEG signature.")

    with _IMAGE_LIMIT_LOCK:
        previous_max = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = config.MAX_IMAGE_PIXELS
        try:
            with Image.open(io.BytesIO(data)) as image:
                if (image.format or "").upper() not in _ALLOWED_PIL_FORMATS:
                    raise UnsupportedDocument("Only PNG and JPEG images are supported.")
                width, height = image.size
                if width * height > config.MAX_IMAGE_PIXELS:
                    raise UnsupportedDocument("Image dimensions exceed the safety limit.")
                return pytesseract.image_to_string(
                    image,
                    timeout=config.OCR_TIMEOUT_SECONDS,
                )
        except UnsupportedDocument:
            raise
        except Image.DecompressionBombError as exc:
            raise UnsupportedDocument("Image exceeds maximum pixel safety limit.") from exc
        except pytesseract.TesseractNotFoundError as exc:
            logger.error("Tesseract OCR binary is unavailable: %s", exc)
            raise UnsupportedDocument("Image OCR is unavailable on this server.") from exc
        except RuntimeError as exc:
            raise UnsupportedDocument("Image OCR timed out or failed.") from exc
        except Exception as exc:
            raise UnsupportedDocument("Could not read image file.") from exc
        finally:
            Image.MAX_IMAGE_PIXELS = previous_max


def extract_text(filename, content_type, data):
    """Extract text based on validated file type."""
    extension = Path(filename or "").suffix.lower()
    mime = (content_type or "").split(";", 1)[0].strip().lower()

    if extension in _IMAGE_EXTENSIONS:
        if mime not in _IMAGE_ALLOWED_MIMES:
            raise UnsupportedDocument("Image file has an unexpected Content-Type.")
        return extract_image(data)

    if not extension and mime in {"image/jpeg", "image/png"}:
        return extract_image(data)

    return loaders.extract_text(filename, content_type, data)


def extract_path(path):
    """Extract text from a local file."""
    path = Path(path)
    return extract_text(path.name, None, path.read_bytes())
