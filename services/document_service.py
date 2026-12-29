"""Service for storing, validating, reading, and managing study materials.

All file and metadata paths are resolved from PROJECT_ROOT so the app works
reliably regardless of the current working directory.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import uuid

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
METADATA_FILE = DATA_DIR / "materials_metadata.json"

SUPPORTED_FILE_TYPES = ["pdf", "txt", "md", "docx", "pptx"]


def list_supported_formats() -> list[str]:
    """Return file extensions supported by the uploader UI."""
    return SUPPORTED_FILE_TYPES.copy()


def _ensure_storage_dirs() -> None:
    """Ensure the data and uploads directories exist."""
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def _sanitize_filename(filename: str) -> str:
    """Strip directory parts and keep only filesystem-safe characters."""
    base_name = Path(filename).name
    stem = Path(base_name).stem
    suffix = Path(base_name).suffix.lower()

    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    if not clean_stem:
        clean_stem = "document"
    return f"{clean_stem}{suffix}"


def _build_stored_filename(material_id: str, original_name: str) -> str:
    """Create a unique internal filename so uploads can never overwrite each other."""
    safe_name = _sanitize_filename(original_name)
    return f"{material_id}_{safe_name}"


def _resolve_upload_path(relative_path: str) -> Path | None:
    """Resolve a stored relative path and verify it stays inside data/uploads/."""
    if not relative_path:
        return None
    uploads_root = UPLOADS_DIR.resolve()
    candidate = (PROJECT_ROOT / relative_path).resolve()
    try:
        candidate.relative_to(uploads_root)
    except ValueError:
        return None
    if candidate == uploads_root:
        return None
    return candidate


def _compute_sha256(file_bytes: bytes) -> str:
    """Return the SHA-256 hex digest of file bytes for duplicate detection."""
    return hashlib.sha256(file_bytes).hexdigest()


def load_materials() -> list[dict]:
    """Load saved study material metadata from data/materials_metadata.json."""
    if not METADATA_FILE.exists():
        return []
    try:
        raw_data = METADATA_FILE.read_text(encoding="utf-8").strip()
        if not raw_data:
            return []
        data = json.loads(raw_data)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_materials(materials: list[dict]) -> None:
    """Save study material metadata list to data/materials_metadata.json."""
    _ensure_storage_dirs()
    METADATA_FILE.write_text(
        json.dumps(materials, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _extract_txt_md_text(file_bytes: bytes) -> str:
    """Decode plain text or Markdown bytes into a string."""
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return file_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return file_bytes.decode("utf-8", errors="replace")


def _extract_pdf_text(file_bytes: bytes) -> str:
    """Extract text from a PDF file using pypdf."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "Missing package 'pypdf'. Install updated dependencies with: "
            "pip install -r requirements.txt"
        ) from exc

    reader = PdfReader(io.BytesIO(file_bytes))
    pages_text = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        if page_text.strip():
            pages_text.append(page_text.strip())
    return "\n\n".join(pages_text)


def _extract_docx_text(file_bytes: bytes) -> str:
    """Extract text from paragraphs and tables in a DOCX file using python-docx."""
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "Missing package 'python-docx'. Install updated dependencies with: "
            "pip install -r requirements.txt"
        ) from exc

    document = Document(io.BytesIO(file_bytes))
    parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]

    for table in document.tables:
        for row in table.rows:
            row_values = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_values:
                parts.append(" | ".join(row_values))

    return "\n\n".join(parts)


def _extract_shape_text(shape, skip_shape_id: int | None = None) -> list[str]:
    """Extract text from a PowerPoint shape (text box, table, or group)."""
    if skip_shape_id is not None and shape.shape_id == skip_shape_id:
        return []

    parts: list[str] = []

    if shape.has_text_frame:
        paragraphs = [p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()]
        if paragraphs:
            parts.append("\n".join(paragraphs))

    if shape.has_table:
        for row in shape.table.rows:
            row_values = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_values:
                parts.append(" | ".join(row_values))

    if hasattr(shape, "shapes"):
        for child_shape in shape.shapes:
            parts.extend(_extract_shape_text(child_shape))

    return parts


def _extract_pptx_text(file_bytes: bytes) -> str:
    """Extract text from slides (titles, text boxes, and tables) in slide order."""
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "Missing package 'python-pptx'. Install updated dependencies with: "
            "pip install -r requirements.txt"
        ) from exc

    presentation = Presentation(io.BytesIO(file_bytes))
    slides_text = []

    for slide_number, slide in enumerate(presentation.slides, start=1):
        slide_parts: list[str] = []
        title_shape_id = None

        title_shape = slide.shapes.title
        if title_shape is not None:
            title_shape_id = title_shape.shape_id
            title_text = title_shape.text.strip()
            if title_text:
                slide_parts.append(title_text)

        for shape in slide.shapes:
            slide_parts.extend(_extract_shape_text(shape, skip_shape_id=title_shape_id))

        if slide_parts:
            slides_text.append(f"--- Slide {slide_number} ---\n" + "\n\n".join(slide_parts))

    return "\n\n".join(slides_text)


def extract_text_from_bytes(filename: str, file_bytes: bytes) -> str:
    """Extract readable text from supported document bytes."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in ("txt", "md"):
        return _extract_txt_md_text(file_bytes)
    if ext == "pdf":
        return _extract_pdf_text(file_bytes)
    if ext == "docx":
        return _extract_docx_text(file_bytes)
    if ext == "pptx":
        return _extract_pptx_text(file_bytes)
    if ext == "ppt":
        raise ValueError(
            "Legacy '.ppt' files are not supported yet. "
            "Please convert the presentation to '.pptx' and try again."
        )
    raise ValueError(f"Unsupported file format: '.{ext or 'unknown'}'.")


def extract_text(relative_path: str) -> str:
    """Read a stored study material from disk and extract its text."""
    file_path = _resolve_upload_path(relative_path)
    if file_path is None:
        raise ValueError("Invalid file path outside data/uploads/.")
    if not file_path.exists():
        raise FileNotFoundError(f"Stored file not found: {relative_path}")

    return extract_text_from_bytes(file_path.name, file_path.read_bytes())


def save_uploaded_material(
    filename: str, file_bytes: bytes, subject: str
) -> tuple[str, str, dict | None]:
    """Validate, extract text, save file to data/uploads/, and record metadata.

    Returns a tuple of (status, message, entry) where status is
    'success', 'warning', or 'error'.
    """
    original_name = Path(filename).name.strip()
    ext = Path(original_name).suffix.lower().lstrip(".")

    # 1. Validate file type.
    if ext == "ppt":
        return (
            "error",
            "Legacy '.ppt' files are not supported yet. "
            "Please convert your presentation to '.pptx' and upload it again.",
            None,
        )
    if ext not in SUPPORTED_FILE_TYPES:
        allowed = ", ".join(fmt.upper() for fmt in SUPPORTED_FILE_TYPES)
        return (
            "error",
            f"Unsupported file type '.{ext or 'unknown'}'. Please upload: {allowed}.",
            None,
        )

    # 2. Reject 0-byte empty files.
    if not file_bytes:
        return ("warning", f"'{original_name}' is empty (0 bytes) and was not saved.", None)

    # 3. Prevent duplicate uploads by filename or content hash.
    materials = load_materials()
    content_hash = _compute_sha256(file_bytes)

    for existing in materials:
        if existing.get("name", "").lower() == original_name.lower():
            return (
                "warning",
                f"A file named '{original_name}' is already in your Study Materials.",
                None,
            )
        if existing.get("content_hash") == content_hash:
            return (
                "warning",
                f"Duplicate content detected: '{original_name}' matches already uploaded "
                f"'{existing.get('name', 'another file')}'.",
                None,
            )

    # 4. Extract and validate text before saving permanently.
    try:
        extracted_text = extract_text_from_bytes(original_name, file_bytes)
    except RuntimeError as exc:
        return ("error", str(exc), None)
    except Exception as exc:
        return (
            "error",
            f"Could not read '{original_name}'. The file may be corrupted or encrypted. ({exc})",
            None,
        )

    if not extracted_text.strip():
        if ext == "pdf":
            return (
                "warning",
                f"'{original_name}' appears to be a scanned or image-only PDF with no readable text. "
                "Scanned PDFs are rejected for now — OCR support will be added later.",
                None,
            )
        return (
            "warning",
            f"'{original_name}' does not contain any readable text and was not saved.",
            None,
        )

    # 5. Write file permanently with a unique internal filename.
    _ensure_storage_dirs()
    material_id = uuid.uuid4().hex[:12]
    stored_filename = _build_stored_filename(material_id, original_name)
    stored_path = UPLOADS_DIR / stored_filename
    relative_path = stored_path.relative_to(PROJECT_ROOT).as_posix()

    try:
        stored_path.write_bytes(file_bytes)
    except OSError as exc:
        return ("error", f"Failed to save '{original_name}' to disk: {exc}", None)

    # 6. Persist metadata JSON (clean up stored file if metadata write fails).
    entry = {
        "id": material_id,
        "name": original_name,
        "stored_name": stored_filename,
        "subject": subject,
        "file_type": ext.upper(),
        "size_kb": max(1, round(len(file_bytes) / 1024)),
        "upload_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "file_path": relative_path,
        "content_hash": content_hash,
        "char_count": len(extracted_text),
        "word_count": len(extracted_text.split()),
        "is_sample": False,
    }

    materials.insert(0, entry)
    try:
        save_materials(materials)
    except OSError as exc:
        if stored_path.exists():
            stored_path.unlink(missing_ok=True)
        return ("error", f"Failed to save metadata for '{original_name}': {exc}", None)

    return (
        "success",
        f"Saved '{original_name}' ({entry['word_count']:,} words extracted).",
        entry,
    )


def delete_material(material_id: str) -> tuple[str, str]:
    """Safely delete an uploaded material's file and metadata entry.

    Returns a tuple of (status, message) where status is 'success', 'warning', or 'error'.
    """
    materials = load_materials()
    target = next((item for item in materials if item.get("id") == material_id), None)
    if target is None:
        return ("warning", "That study material could not be found in metadata.")

    file_missing = False
    file_path = _resolve_upload_path(target.get("file_path", ""))
    if file_path is None:
        return ("error", "Refused to delete: stored file path is outside data/uploads/.")

    if file_path.exists():
        try:
            file_path.unlink()
        except OSError as exc:
            return ("error", f"Could not delete stored file for '{target.get('name')}': {exc}")
    else:
        file_missing = True

    updated_materials = [item for item in materials if item.get("id") != material_id]
    try:
        save_materials(updated_materials)
    except OSError as exc:
        return ("error", f"Could not update metadata file: {exc}")

    # Clean up any cached RAG embeddings for this document.
    try:
        from services.rag_service import delete_material_index

        delete_material_index(material_id)
    except Exception:
        pass

    if file_missing:
        return (
            "warning",
            f"Removed '{target.get('name')}' from metadata (stored file was already missing).",
        )
    return ("success", f"Deleted '{target.get('name')}' and its stored file.")
