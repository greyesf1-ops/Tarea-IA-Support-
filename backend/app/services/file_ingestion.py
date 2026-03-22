from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import fitz
from fastapi import UploadFile
from PIL import Image

from backend.app.schemas import ToolTraceEntry


SUPPORTED_IMAGE_TYPES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/bmp",
    "image/gif",
}
SUPPORTED_FILE_TYPES = SUPPORTED_IMAGE_TYPES | {"application/pdf"}
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".jfif", ".bmp", ".gif"}


class InvalidUploadError(ValueError):
    """Raised when the uploaded file itself is invalid or unsupported."""


@dataclass(slots=True)
class IngestedDocument:
    file_name: str
    mime_type: str
    extension: str
    size_bytes: int
    sha256: str
    page_count: int
    extracted_text: str
    image_data_urls: list[str]

    def build_text_brief(self) -> str:
        snippet = self.extracted_text.strip()
        if len(snippet) > 7000:
            snippet = snippet[:7000] + "\n...[truncated]"
        if not snippet:
            snippet = "No local text could be extracted. Rely on visual inspection."
        return (
            f"File name: {self.file_name}\n"
            f"MIME type: {self.mime_type}\n"
            f"Extension: {self.extension}\n"
            f"Size bytes: {self.size_bytes}\n"
            f"SHA256: {self.sha256}\n"
            f"Page count: {self.page_count}\n"
            "Locally extracted text:\n"
            f"{snippet}"
        )


def _to_data_url(raw_bytes: bytes, mime_type: str) -> str:
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _image_to_png_data_url(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return _to_data_url(buffer.getvalue(), "image/png")


def _ingest_pdf(raw_bytes: bytes) -> tuple[str, int, list[str]]:
    document = fitz.open(stream=raw_bytes, filetype="pdf")
    extracted_pages: list[str] = []
    previews: list[str] = []

    for page_index, page in enumerate(document):
        extracted_pages.append(page.get_text("text"))
        if page_index < 2:
            pix = page.get_pixmap(dpi=144, alpha=False)
            previews.append(_to_data_url(pix.tobytes("png"), "image/png"))

    document.close()
    return "\n\n".join(extracted_pages).strip(), len(extracted_pages), previews


def _ingest_image(raw_bytes: bytes) -> tuple[str, int, list[str]]:
    image = Image.open(io.BytesIO(raw_bytes))
    if image.mode not in {"RGB", "RGBA"}:
        image = image.convert("RGB")
    return "", 1, [_image_to_png_data_url(image)]


def _detect_upload_kind(
    raw_bytes: bytes,
    file_name: str,
    reported_mime_type: str,
) -> tuple[str, str]:
    extension = Path(file_name).suffix.lower()

    if raw_bytes.startswith(b"%PDF-"):
        return ".pdf", "application/pdf"

    try:
        image = Image.open(io.BytesIO(raw_bytes))
        image_format = (image.format or "").upper()
        image.close()
    except Exception:
        image_format = ""

    format_map = {
        "PNG": (".png", "image/png"),
        "JPEG": (".jpg", "image/jpeg"),
        "WEBP": (".webp", "image/webp"),
        "BMP": (".bmp", "image/bmp"),
        "GIF": (".gif", "image/gif"),
    }
    if image_format in format_map:
        return format_map[image_format]

    if extension in SUPPORTED_EXTENSIONS and reported_mime_type in SUPPORTED_FILE_TYPES:
        return extension, reported_mime_type

    raise InvalidUploadError(
        "El archivo no parece ser un PDF o una imagen compatible. Pruebe con PDF, PNG, JPG, WEBP, BMP o GIF."
    )


async def ingest_upload(upload: UploadFile, max_file_mb: int) -> tuple[IngestedDocument, ToolTraceEntry]:
    raw_bytes = await upload.read()
    if not raw_bytes:
        raise InvalidUploadError("El archivo esta vacio.")

    size_bytes = len(raw_bytes)
    max_size = max_file_mb * 1024 * 1024
    if size_bytes > max_size:
        raise InvalidUploadError(f"El archivo excede el limite de {max_file_mb} MB.")

    file_name = upload.filename or "uploaded-file"
    reported_mime_type = upload.content_type or "application/octet-stream"
    extension, mime_type = _detect_upload_kind(raw_bytes, file_name, reported_mime_type)

    if mime_type == "application/pdf":
        extracted_text, page_count, images = _ingest_pdf(raw_bytes)
    else:
        extracted_text, page_count, images = _ingest_image(raw_bytes)

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ingested = IngestedDocument(
        file_name=file_name,
        mime_type=mime_type,
        extension=extension,
        size_bytes=size_bytes,
        sha256=sha256,
        page_count=page_count,
        extracted_text=extracted_text,
        image_data_urls=images,
    )
    trace = ToolTraceEntry(
        tool="extract_document_payload",
        reason="Extrae metadatos, texto local y vistas previas para alimentar el flujo agentic.",
        success=True,
    )
    return ingested, trace
