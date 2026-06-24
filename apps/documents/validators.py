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

import os
import logging

from django.core.exceptions import ValidationError
from django.conf import settings

logger = logging.getLogger(__name__)

# Allowed file extensions and their corresponding source_type
ALLOWED_EXTENSIONS = {
    '.pdf': 'pdf',
    '.md': 'markdown',
    '.markdown': 'markdown',
    '.mdown': 'markdown',
    '.txt': 'markdown',
    '.rst': 'markdown',
}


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
    _, ext = os.path.splitext(file.name)
    ext = ext.lower()

    if ext not in ALLOWED_EXTENSIONS:
        allowed = ', '.join(ALLOWED_EXTENSIONS.keys())
        raise ValidationError(
            f"Unsupported file type: '{ext}'. "
            f"Allowed types: {allowed}"
        )

    source_type = ALLOWED_EXTENSIONS[ext]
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
