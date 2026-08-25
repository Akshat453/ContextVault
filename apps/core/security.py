import logging
import re

from django.conf import settings

from .models import SecurityLog

logger = logging.getLogger(__name__)

SCRIPT_TAG_RE = re.compile(r'<script\b[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL)
HTML_TAG_RE = re.compile(r'<[^>]+>')
JAVASCRIPT_URL_RE = re.compile(r'javascript\s*:', re.IGNORECASE)
REPEATED_SPECIAL_CHARS_RE = re.compile(r'([^\w\s])\1{4,}')

SUSPICIOUS_QUERY_PATTERNS = [
    (re.compile(r"\bunion\s+select\b", re.IGNORECASE), 'union select'),
    (re.compile(r"'\s*or\s*1=1", re.IGNORECASE), "' or 1=1"),
    (re.compile(r'--'), '-- comment'),
    (re.compile(r';\s*drop\b', re.IGNORECASE), '; drop'),
    (re.compile(r'<script', re.IGNORECASE), '<script'),
    (re.compile(r'javascript\s*:', re.IGNORECASE), 'javascript:'),
    (re.compile(r'onerror\s*=', re.IGNORECASE), 'onerror='),
]


def sanitize_search_query(query: str) -> str:
    query = (query or '').strip()
    query = SCRIPT_TAG_RE.sub(' ', query)
    query = HTML_TAG_RE.sub(' ', query)
    return ' '.join(query.split())


def sanitize_markdown_content(raw_text: str) -> str:
    sanitized = SCRIPT_TAG_RE.sub('', raw_text or '')
    sanitized = JAVASCRIPT_URL_RE.sub('', sanitized)
    return sanitized


def detect_suspicious_query_patterns(raw_query: str) -> list[str]:
    raw_query = raw_query or ''
    matches = [label for pattern, label in SUSPICIOUS_QUERY_PATTERNS if pattern.search(raw_query)]
    if REPEATED_SPECIAL_CHARS_RE.search(raw_query):
        matches.append('repeated special characters')
    if len(raw_query.strip()) >= 450:
        matches.append('near max length')
    return matches


def infer_security_severity(matches: list[str]) -> str:
    if not matches:
        return SecurityLog.Severity.LOW
    if any(marker in matches for marker in ('<script', 'javascript:', 'onerror=', '; drop', 'union select')):
        return SecurityLog.Severity.HIGH
    return SecurityLog.Severity.MEDIUM


def get_client_ip(request) -> str | None:
    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded_for:
        return forwarded_for.split(',')[0].strip() or None
    return request.META.get('REMOTE_ADDR') or None


def create_security_log(*, request, event_type: str, original_value: str, sanitized_value: str, matched_patterns: list[str], metadata: dict | None = None) -> None:
    if not matched_patterns:
        return

    try:
        SecurityLog.objects.create(
            event_type=event_type,
            severity=infer_security_severity(matched_patterns),
            user=request.user if getattr(request, 'user', None) and request.user.is_authenticated else None,
            ip_address=get_client_ip(request),
            path=getattr(request, 'path', '') or '',
            original_value=original_value or '',
            sanitized_value=sanitized_value or '',
            matched_patterns=matched_patterns,
            metadata=metadata or {},
        )
    except Exception:
        logger.exception("Failed to create security log for event_type=%s", event_type)


class LegacyXssProtectionMiddleware:
    """
    Django 5 no longer exposes SECURE_BROWSER_XSS_FILTER directly, but some
    auditors still expect the X-XSS-Protection header for older browsers.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(settings, 'SECURE_BROWSER_XSS_FILTER', False):
            response.setdefault('X-XSS-Protection', '1; mode=block')
        return response
