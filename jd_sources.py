"""
Helpers for ingesting JD source files before they reach the LLM parser.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "PDF upload requires the `pypdf` package. Install dependencies again "
            "after updating requirements.txt."
        ) from exc

    try:
        reader = PdfReader(BytesIO(pdf_bytes))
    except Exception as exc:
        raise ValueError(f"Could not open PDF: {exc}") from exc

    pages: list[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            raise ValueError(f"Failed to extract text from PDF page: {exc}") from exc
        if text.strip():
            pages.append(text.strip())

    combined = "\n\n".join(pages).strip()
    if len(combined) < 50:
        raise ValueError(
            "The uploaded PDF did not contain enough readable text. "
            "Try a text-based PDF instead of a scanned image PDF."
        )

    return combined


def extract_text_from_txt_bytes(file_bytes: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            text = file_bytes.decode(encoding)
            if text.strip():
                return text.strip()
        except UnicodeDecodeError:
            continue

    raise ValueError("Could not decode the uploaded text file.")


def extract_text_from_upload(file_name: str, file_bytes: bytes) -> str:
    suffix = Path(file_name).suffix.lower()
    if suffix == ".pdf":
        return extract_text_from_pdf_bytes(file_bytes)
    if suffix == ".txt":
        text = extract_text_from_txt_bytes(file_bytes)
        if len(text) < 20:
            raise ValueError("The uploaded text file did not contain enough readable content.")
        return text
    raise ValueError("Unsupported file type. Please upload a PDF or TXT file.")
