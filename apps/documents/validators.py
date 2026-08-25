"""
Document Validators — File validation for document uploads.

==========================================================================
HOW DJANGO FILE VALIDATION WORKS
==========================================================================
When a user uploads a file via multipart/form-data, Django creates an
UploadedFile object (either InMemoryUploadedFile or TemporaryUploadedFile
depending on size). This object has:

  file.name           → "k8s-runbook.pdf" (original filename)
  file.size           → 1048576 (size in bytes)
  file.content_type   → "application/pdf" (MIME type from browser)
  file.read()         → raw bytes of the file

IMPORTANT: file.content_type comes from the BROWSER, not from actually
inspecting the file. A malicious user could rename "virus.exe" to
"virus.pdf" and the browser would send content_type="application/pdf".

That's why we validate by FILE EXTENSION (which the user can see and
verify) rather than trusting content_type. For production systems, you'd
also use python-magic to inspect the actual file bytes (magic numbers).

==========================================================================
WHY SEPARATE VALIDATOR FILE?
==========================================================================
Validators are reused across views and serializers. Keeping them in a
separate file follows Django's convention (like Django's built-in
validators in django.core.validators) and makes them testable in isolation.
"""

import logging
import os

from django.core.exceptions import ValidationError
from django.conf import settings

from apps.core.security import sanitize_markdown_content

logger = logging.getLogger(__name__)

try:
    import magic
except ImportError:  # pragma: no cover - depends on host libmagic availability
    magic = None

# Allowed file extensions and their corresponding source_type
ALLOWED_EXTENSIONS = {
    '.pdf': 'pdf',
    '.md': 'markdown',
    '.markdown': 'markdown',
    '.mdown': 'markdown',
    '.txt': 'markdown',
    '.rst': 'markdown',
}

ALLOWED_MIME_TYPES = {
    'application/pdf': 'pdf',
    'text/markdown': 'markdown',
    'text/x-markdown': 'markdown',
    'text/plain': 'markdown',
}

EXTENSION_ALLOWED_MIME_TYPES = {
    '.pdf': {'application/pdf'},
    '.md': {'text/markdown', 'text/x-markdown', 'text/plain'},
    '.markdown': {'text/markdown', 'text/x-markdown', 'text/plain'},
    '.mdown': {'text/markdown', 'text/x-markdown', 'text/plain'},
    '.txt': {'text/plain'},
    '.rst': {'text/plain'},
}


def detect_file_extension(file) -> str:
    _, ext = os.path.splitext(file.name)
    return ext.lower()


def detect_file_mime_type(file) -> str:
    current_position = file.tell() if hasattr(file, 'tell') else None
    sample = file.read(4096)
    if current_position is not None and hasattr(file, 'seek'):
        file.seek(current_position)
    sample = sample or b''

    if magic is not None:
        try:
            mime_type = magic.from_buffer(sample, mime=True)
            return (mime_type or '').lower()
        except Exception:  # pragma: no cover - defensive around native lib errors
            logger.warning("python-magic failed to inspect %s; using fallback signature detection", file.name)

    if sample.startswith(b'%PDF-'):
        return 'application/pdf'

    try:
        sample.decode('utf-8')
    except UnicodeDecodeError:
        return 'application/octet-stream'

    return 'text/plain'


def validate_file_type(file) -> str:
    """
    Validate that the uploaded file has an allowed extension.

    Args:
        file: Django UploadedFile object (from request.FILES).

    Returns:
        The detected source_type string ('pdf' or 'markdown').

    Raises:
        ValidationError: If the file extension is not in ALLOWED_EXTENSIONS.

    WHY extension-based validation?
      - The user can see and verify the extension
      - MIME type from the browser can be spoofed
      - For an internal engineering tool, this is sufficient
      - We could add python-magic file header inspection later
    """
    # os.path.splitext splits "report.final.pdf" → ("report.final", ".pdf")
    # We want the LAST extension only.
    ext = detect_file_extension(file)

    if ext not in ALLOWED_EXTENSIONS:
        allowed = ', '.join(ALLOWED_EXTENSIONS.keys())
        raise ValidationError(
            f"Unsupported file type: '{ext}'. "
            f"Allowed types: {allowed}"
        )

    mime_type = detect_file_mime_type(file)
    allowed_mime_types = EXTENSION_ALLOWED_MIME_TYPES.get(ext, set())
    if mime_type not in allowed_mime_types or mime_type not in ALLOWED_MIME_TYPES:
        raise ValidationError(
            f"Uploaded file content does not match '{ext}'. "
            f"Detected MIME type: '{mime_type or 'unknown'}'."
        )

    source_type = ALLOWED_MIME_TYPES[mime_type]
    logger.debug(f"File '{file.name}' validated as {source_type}")
    return source_type


def validate_file_size(file, max_mb: int | None = None) -> None:
    """
    Validate that the uploaded file is within the size limit.

    Args:
        file: Django UploadedFile object.
        max_mb: Maximum allowed size in megabytes.
                Defaults to settings.MAX_UPLOAD_SIZE_MB (50 MB).

    Raises:
        ValidationError: If the file exceeds the size limit.

    HOW file.size WORKS:
      - For InMemoryUploadedFile (< 2.5MB default): size is known immediately
      - For TemporaryUploadedFile (≥ 2.5MB): Django writes to a temp file
        and tracks the size as it streams in
      - In both cases, file.size returns the total size in bytes
    """
    if max_mb is None:
        max_mb = getattr(settings, 'MAX_UPLOAD_SIZE_MB', 50)

    max_bytes = max_mb * 1024 * 1024  # Convert MB to bytes
    file_size_mb = file.size / (1024 * 1024)

    if file.size > max_bytes:
        raise ValidationError(
            f"File too large: {file_size_mb:.1f} MB. "
            f"Maximum allowed: {max_mb} MB."
        )

    logger.debug(f"File '{file.name}' size validated: {file_size_mb:.1f} MB")


def get_sanitized_markdown_bytes(file) -> bytes:
    current_position = file.tell() if hasattr(file, 'tell') else None
    raw_bytes = file.read()
    if current_position is not None and hasattr(file, 'seek'):
        file.seek(current_position)

    raw_text = raw_bytes.decode('utf-8', errors='replace')
    sanitized_text = sanitize_markdown_content(raw_text)
    return sanitized_text.encode('utf-8')
