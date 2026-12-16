"""In-memory résumé extraction. Do not follow document links or extract archives."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from .config import UserError


def extract(name, raw):
    if not 0 < len(raw) <= 5 * 1024 * 1024:
        raise UserError("Upload a non-empty document up to 5 MiB.")
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".docx":
            from defusedxml.ElementTree import fromstring

            with ZipFile(BytesIO(raw)) as archive:
                if (
                    len(archive.infolist()) > 1000
                    or sum(i.file_size for i in archive.infolist()) > 20 * 1024 * 1024
                ):
                    raise ValueError()
                root = fromstring(archive.read("word/document.xml"), forbid_dtd=True)
                text = "\n".join(
                    "".join(t.text or "" for t in p.findall(".//{*}t"))
                    for p in root.findall(".//{*}p")
                )
        elif suffix == ".pdf" and raw.startswith(b"%PDF-"):
            from pypdf import PdfReader

            reader = PdfReader(BytesIO(raw), strict=True)
            if reader.is_encrypted or len(reader.pages) > 30:
                raise ValueError()
            text = "\n".join(page.extract_text() for page in reader.pages)
        elif suffix in (".txt", ".md"):
            text = raw.decode("utf-8-sig")
        else:
            raise ValueError()
        if not text.strip() or len(text) > 100000 or "\x00" in text:
            raise ValueError()
        return text
    except Exception:
        raise UserError(
            "Cannot read document. Use text PDF (≤30 pages), DOCX or paste text."
        ) from None
