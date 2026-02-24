"""
Document ingestion layer: converts uploaded DOCX or PDF files into clean text
that the AI pipeline can analyze.

Deliberately kept simple for the MVP — production would add OCR (for scanned PDFs),
table extraction (for rate cards embedded as tables), and header/footer stripping.
The hard constraint is: any parsing failure must surface as a human-readable error,
never a raw Python traceback in the Streamlit UI.
"""

import io
import logging
from pathlib import Path

import fitz  # PyMuPDF — handles PDF extraction
from docx import Document

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Upper bound on contract text we will send to the LLM in one shot.
# ~150K chars ≈ ~37K tokens. Beyond this, extraction quality degrades and
# we risk hitting the model's context window. For longer contracts, production
# would implement a chunking strategy with overlap and merge results.
MAX_CONTRACT_CHARS = 150_000

# Minimum useful document size. A 10-character file is almost certainly an
# upload error or an empty template with a header but no body.
MIN_CONTRACT_CHARS = 100

# DOCX magic bytes — DOCX is a ZIP archive
_DOCX_MAGIC = b"PK\x03\x04"

# PDF magic bytes
_PDF_MAGIC = b"%PDF-"


# ---------------------------------------------------------------------------
# Public exception
# ---------------------------------------------------------------------------

class DocumentParseError(Exception):
    """
    Raised when document parsing fails for any reason — corrupt file, wrong format,
    password protection, etc. The message is written to be displayed directly in
    the Streamlit UI without wrapping. Always include actionable guidance in the message.
    """
    pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_text(file_bytes: bytes, file_type: str) -> str:
    """
    Convert raw file bytes to a single string of contract text.

    Takes bytes (not a file path) because in the Streamlit context the uploaded
    file name is a display string, not a valid filesystem path. Passing a display
    name to open() or Document() would silently produce a FileNotFoundError.

    Args:
        file_bytes: Raw bytes from st.file_uploader.read()
        file_type:  "docx" or "pdf" — determined by file extension in the caller

    Returns:
        Extracted text as a single string, paragraphs separated by double newlines.
        The string is always stripped of leading/trailing whitespace.

    Raises:
        DocumentParseError: For any parse failure — corrupt bytes, password-protected
            PDFs, empty documents, files that are too large, or wrong format.
    """
    if not file_bytes:
        raise DocumentParseError(
            "The uploaded file is empty (0 bytes). "
            "Please upload a valid DOCX or PDF contract."
        )

    _validate_magic_bytes(file_bytes, file_type)

    try:
        if file_type == "docx":
            text = _extract_docx(file_bytes)
        elif file_type == "pdf":
            text = _extract_pdf(file_bytes)
        else:
            raise DocumentParseError(
                f"Unsupported file type: '{file_type}'. "
                "Please upload a DOCX or PDF file."
            )
    except DocumentParseError:
        # Re-raise our own errors unchanged so the message stays clean
        raise
    except Exception as exc:
        raise DocumentParseError(
            f"Failed to parse {file_type.upper()} file: {exc}\n\n"
            "If this is a scanned PDF, native PDF parsing will not work — "
            "a text-layer PDF is required for this MVP."
        ) from exc

    text = text.strip()

    if len(text) < MIN_CONTRACT_CHARS:
        raise DocumentParseError(
            f"The document appears to be empty or contains only whitespace "
            f"({len(text)} characters extracted). "
            "For PDFs, ensure the file contains a text layer (not a scanned image). "
            "For DOCX, ensure the file is not a blank template."
        )

    if len(text) > MAX_CONTRACT_CHARS:
        raise DocumentParseError(
            f"The document is too large for single-shot analysis "
            f"({len(text):,} characters; limit is {MAX_CONTRACT_CHARS:,}). "
            "For the MVP, please use a contract under ~150,000 characters (~50 pages). "
            "Production chunking support is on the roadmap."
        )

    logger.info(
        "Document parsed successfully: %d characters, file_type=%s",
        len(text), file_type
    )
    return text


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _validate_magic_bytes(file_bytes: bytes, file_type: str) -> None:
    """
    Validate that the file's actual format matches the declared file_type.
    Extension spoofing (e.g., renaming an Excel file to .docx) is caught here
    before we waste an API call or produce garbage output.

    Raises DocumentParseError if the magic bytes do not match the expected format.
    """
    if file_type == "pdf":
        if not file_bytes[:5] == _PDF_MAGIC:
            raise DocumentParseError(
                "The file does not appear to be a valid PDF "
                "(expected PDF magic bytes %PDF-). "
                "Ensure the file is a native PDF, not a renamed document."
            )
    elif file_type == "docx":
        if not file_bytes[:4] == _DOCX_MAGIC:
            raise DocumentParseError(
                "The file does not appear to be a valid DOCX file "
                "(expected ZIP/DOCX magic bytes PK\\x03\\x04). "
                "Ensure the file is a .docx file, not an older .doc or a renamed file."
            )


def _extract_docx(file_bytes: bytes) -> str:
    """
    Extract text from a DOCX file, preserving paragraph structure.

    Paragraph structure matters because the LLM uses paragraph boundaries as
    heuristic clause boundaries — a flat blob of text without breaks causes
    the model to under-segment (merging two clauses into one).

    Table content is also extracted because contracts often embed payment schedules
    or service level tables that contain material obligations.
    """
    doc = Document(io.BytesIO(file_bytes))

    parts: list[str] = []

    # Main body paragraphs
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)

    # Table cell content — some contracts embed key terms in tables
    for table in doc.tables:
        for row in table.rows:
            row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_cells:
                parts.append(" | ".join(row_cells))

    if not parts:
        raise DocumentParseError(
            "The DOCX file contains no readable text. "
            "The document may be empty, use only images/drawing objects, "
            "or be password-protected."
        )

    return "\n\n".join(parts)


def _extract_pdf(file_bytes: bytes) -> str:
    """
    Extract text from a PDF using PyMuPDF (fitz).

    PyMuPDF handles: multi-page documents, multiple text blocks per page, and basic
    column layouts. It does NOT handle: scanned/image-only PDFs, complex multi-column
    contracts where text blocks appear out of reading order. For those cases, the
    caller will receive a DocumentParseError from the empty-content check.

    Password-protected PDFs: PyMuPDF raises an exception on open if encrypted.
    We catch it here and convert to a human-readable DocumentParseError.
    """
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        # fitz raises RuntimeError or similar when the PDF is corrupted or encrypted
        err_str = str(exc).lower()
        if "encrypt" in err_str or "password" in err_str or "decrypt" in err_str:
            raise DocumentParseError(
                "This PDF is password-protected. "
                "Please remove the password before uploading, "
                "or export the document as an unprotected PDF."
            ) from exc
        raise DocumentParseError(
            f"Could not open the PDF file: {exc}. "
            "The file may be corrupted or in an unsupported PDF variant."
        ) from exc

    pages: list[str] = []
    for page_num, page in enumerate(doc, start=1):
        page_text = page.get_text("text")  # type: ignore[attr-defined]
        if page_text.strip():
            pages.append(page_text.strip())
        else:
            logger.debug("Page %d produced no text — may be image-only.", page_num)

    doc.close()

    if not pages:
        raise DocumentParseError(
            "No text could be extracted from the PDF. "
            "The PDF may consist entirely of scanned images with no text layer. "
            "Please use a PDF with a native text layer, or convert using OCR first."
        )

    return "\n\n".join(pages)
