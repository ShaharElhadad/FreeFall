"""Files the user attaches to a request: images, PDFs, text, Word documents.

Each file is read once and turned into what the model can take directly
(an image, a PDF document or text). Every attachment is also named with its
path, so the agent can open it on the computer or trace it with trace_shape.
"""

from __future__ import annotations

import base64
import io
import os
import re
import zipfile
from dataclasses import dataclass
from typing import Optional

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico"}
TEXT_EXT = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".css", ".js", ".ts", ".tsx", ".jsx",
    ".py", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".rb", ".php", ".sql", ".yaml", ".yml",
    ".ini", ".toml", ".log", ".bat", ".ps1", ".sh", ".svg",
}
MAX_IMAGE_EDGE = 1568
MAX_TEXT_CHARS = 150_000
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_FILE_BYTES = 50 * 1024 * 1024


@dataclass
class Attachment:
    path: str
    name: str
    kind: str  # image | pdf | text | file
    media_type: str = ""
    data: bytes = b""  # image (encoded) or PDF bytes
    text: str = ""  # text content
    detail: str = ""  # e.g. "image 512x512", "PDF, 3 MB"

    @property
    def b64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.b64}"


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def _image(path: str) -> Attachment:
    from PIL import Image

    with Image.open(path) as im:
        im.load()
        w, h = im.size
        img = im.copy()
    if getattr(img, "n_frames", 1) > 1:
        img.seek(0)
    if max(img.size) > MAX_IMAGE_EDGE:
        k = MAX_IMAGE_EDGE / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    has_alpha = img.mode in ("RGBA", "LA", "P")
    if has_alpha:  # logos often rely on transparency: keep it lossless
        img.convert("RGBA").save(buf, format="PNG", optimize=True)
        media = "image/png"
    else:
        img.convert("RGB").save(buf, format="JPEG", quality=90)
        media = "image/jpeg"
    return Attachment(path, os.path.basename(path), "image", media, buf.getvalue(), detail=f"image {w}x{h}")


def _docx_text(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    import html

    return html.unescape(text)


def load(path: str) -> Attachment:
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ValueError(f"file not found: {path}")
    size = os.path.getsize(path)
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    if size > MAX_FILE_BYTES:
        return Attachment(path, name, "file", detail=f"{_size(size)}, too large to read; available on disk")
    if ext in IMAGE_EXT:
        try:
            return _image(path)
        except Exception as e:
            return Attachment(path, name, "file", detail=f"image that could not be read ({e})")
    if ext == ".pdf" and size <= MAX_PDF_BYTES:
        with open(path, "rb") as f:
            return Attachment(path, name, "pdf", "application/pdf", f.read(), detail=f"PDF, {_size(size)}")
    if ext == ".docx":
        try:
            text = _docx_text(path)
            return Attachment(path, name, "text", text=text[:MAX_TEXT_CHARS], detail=f"Word document, {_size(size)}")
        except Exception:
            pass
    if ext in TEXT_EXT or size < 2_000_000:
        try:
            with open(path, "rb") as f:
                raw = f.read(MAX_TEXT_CHARS * 4)
            if b"\x00" not in raw[:4096]:
                text = raw.decode("utf-8", errors="replace")[:MAX_TEXT_CHARS]
                cut = " (truncated)" if len(text) >= MAX_TEXT_CHARS else ""
                return Attachment(path, name, "text", text=text, detail=f"text, {_size(size)}{cut}")
        except OSError:
            pass
    return Attachment(path, name, "file", detail=f"{ext or 'file'}, {_size(size)}; available on disk")


def load_all(paths: list[str]) -> list[Attachment]:
    out = []
    for p in paths:
        try:
            out.append(load(p))
        except Exception as e:
            out.append(Attachment(p, os.path.basename(p), "file", detail=f"could not be read: {e}"))
    return out


def summary(atts: list[Attachment], first_index: int = 1) -> str:
    """The note that names every attached file for the model."""
    if not atts:
        return ""
    lines = ["[The user attached files. They are also on disk: open them in apps, or trace an image with "
             "trace_shape file=\"attachment N\".]"]
    for i, a in enumerate(atts, first_index):
        lines.append(f"Attachment {i}: {a.path} ({a.detail})")
    return "\n".join(lines)


def text_block(a: Attachment) -> Optional[str]:
    if a.kind != "text":
        return None
    return f'<file name="{a.name}">\n{a.text}\n</file>'
