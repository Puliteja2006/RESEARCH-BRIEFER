"""Read text out of an uploaded document (PDF, DOCX, TXT, MD, CSV)."""

import io
import os
import re

MAX_FILE_BYTES = 5_000_000
MAX_CHARS = 40_000      # how much text is sent to the model
MAX_PDF_PAGES = 80
SUPPORTED = ("pdf", "docx", "txt", "md", "csv")


def clean_name(name):
    base = os.path.basename(name or "document")
    return re.sub(r"[^\w.\- ]", "_", base)[:80] or "document"


def _pdf(data):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ValueError("PDF support needs the 'pypdf' package. Run: pip install pypdf")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise ValueError("This PDF is password-protected.")
    pages = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n\n".join(pages)


def _docx(data):
    from docx import Document
    doc = Document(io.BytesIO(data))
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(lines)


def extract_text(filename, data):
    """Returns {"name", "text", "truncated", "chars"}. Raises ValueError with a friendly message."""
    name = clean_name(filename)
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("That file is too large (the limit is 5 MB).")
    if ext not in SUPPORTED:
        raise ValueError("Unsupported file type. Use PDF, DOCX, TXT, MD or CSV.")
    try:
        if ext == "pdf":
            text = _pdf(data)
        elif ext == "docx":
            text = _docx(data)
        else:
            text = data.decode("utf-8", errors="replace")
    except ValueError:
        raise
    except Exception:
        raise ValueError("Could not read that file. It may be damaged.")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ValueError("No readable text found. Scanned PDFs (images of pages) are not supported.")
    return {"name": name, "text": text[:MAX_CHARS], "truncated": len(text) > MAX_CHARS, "chars": min(len(text), MAX_CHARS)}