"""What a file says about itself, gathered once when it is read. Nothing here calls a model.

Missing details prove nothing: chat apps strip them. So each fact is only ever something found,
never something missing.
"""

import ctypes
import io
import json
import logging
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]
from PIL import Image

from app.domain.file_check import ai_made, editor_named, has_instructions, pdf_changed
from app.reading.prepare import PDF, _pdfium, sniff

log = logging.getLogger("spendpilot.reading")

# Text drawn so a person can't see it: invisible, white, see-through or too small to read.
_INVISIBLE_MODES = (3, 7)
_TINY_POINTS = 2.0
_WHITE = 245
_MAX_OBJECTS = 20_000


def gather(content: bytes, page_text: str | None) -> dict[str, Any]:
    kind = sniff(content)
    facts: dict[str, Any] = {
        "instructions": has_instructions(page_text),
        "hidden_text": False,
        "pdf_changed": False,
        "editor": None,
        "ai_made": False,
    }
    try:
        if kind == PDF:
            facts.update(_pdf(content))
        else:
            facts.update(_image(content))
        facts["ai_made"] = _content_credentials(content, kind)
    except Exception as error:  # A file we can't look into is just a file with no facts.
        log.warning("Couldn't look at a file's details: %s", type(error).__name__)
    return facts


def _pdf(content: bytes) -> dict[str, Any]:
    with _pdfium:  # PDFium may only be used by one thread at a time.
        return _pdf_facts(content)


def _pdf_facts(content: bytes) -> dict[str, Any]:
    pdf = pdfium.PdfDocument(content)
    try:
        meta = pdf.get_metadata_dict()
        hidden = False
        seen = 0
        for index in range(min(len(pdf), 10)):
            page = pdf[index]
            for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]):
                seen += 1
                if seen > _MAX_OBJECTS:
                    break
                if _hidden(item.raw):
                    hidden = True
                    break
            if hidden:
                break
        return {
            "hidden_text": hidden,
            "pdf_changed": pdf_changed(
                meta.get("CreationDate"), meta.get("ModDate"), content.count(b"%%EOF")
            ),
            "editor": editor_named(meta.get("Producer"), meta.get("Creator")),
        }
    finally:
        pdf.close()


def _hidden(raw: Any) -> bool:  # noqa: ANN401
    if pdfium_c.FPDFTextObj_GetTextRenderMode(raw) in _INVISIBLE_MODES:
        return True
    size = ctypes.c_float()
    if pdfium_c.FPDFTextObj_GetFontSize(raw, ctypes.byref(size)) and 0 < size.value < _TINY_POINTS:
        return True
    red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
    if pdfium_c.FPDFPageObj_GetFillColor(
        raw, *(ctypes.byref(value) for value in (red, green, blue, alpha))
    ):
        if alpha.value == 0:
            return True
        if min(red.value, green.value, blue.value) >= _WHITE:
            return True
    return False


def _image(content: bytes) -> dict[str, Any]:
    with Image.open(io.BytesIO(content)) as image:
        details: list[str | None] = []
        exif = image.getexif()
        details.append(str(exif.get(305)) if exif.get(305) else None)  # Software
        info = image.info or {}
        for key in ("Software", "software", "XML:com.adobe.xmp", "xmp"):
            value = info.get(key)
            if isinstance(value, bytes):
                value = value.decode("utf-8", "ignore")
            if isinstance(value, str):
                details.append(value[:2000])
        return {"editor": _short(editor_named(*details))}


def _short(detail: str | None) -> str | None:
    """An editor's name from a long detail such as XMP."""
    if detail is None:
        return None
    low = detail.lower()
    from app.domain.file_check import EDITORS

    for editor in EDITORS:
        if editor in low:
            return editor.title() if len(detail) > 80 else detail.strip()[:80]
    return detail[:80]


def _content_credentials(content: bytes, kind: str) -> bool:
    import c2pa  # type: ignore[import-untyped]  # Loaded only when a file is read: it brings a large native library.

    try:
        reader = c2pa.Reader.try_create(kind, io.BytesIO(content))
    except Exception:  # Damaged or unsigned credentials say nothing either way.
        return False
    if reader is None:
        return False
    try:
        return ai_made(json.loads(reader.json()))
    finally:
        reader.close()
