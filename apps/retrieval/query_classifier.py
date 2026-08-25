"""
Query classification for code-vs-document retrieval biasing.
"""

from __future__ import annotations

import re


CODE_KEYWORDS = [
    'function', 'class', 'method', 'where is', 'find', 'show me', 'file',
    'module', 'service', 'endpoint', 'serializer', 'middleware', 'script',
]
DOCS_KEYWORDS = [
    'what is', 'explain', 'how does', 'why', 'define', 'policy', 'runbook',
    'postmortem', 'guide', 'documentation',
]
FILE_EXTENSION_PATTERN = re.compile(r'\.(py|js|ts|jsx|tsx|java|go|rb|sh)\b', re.IGNORECASE)
CAMEL_CASE_PATTERN = re.compile(r'\b[a-z]+[A-Z][A-Za-z0-9]+\b')
SNAKE_CASE_PATTERN = re.compile(r'\b[a-z]+_[a-z0-9_]+\b')


def classify_query(query: str) -> dict:
    text = (query or '').strip()
    lowered = text.lower()
    code_hints = []
    code_score = 0
    docs_score = 0

    for keyword in CODE_KEYWORDS:
        if keyword in lowered:
            code_score += 1
            code_hints.append(f"keyword: {keyword}")

    for keyword in DOCS_KEYWORDS:
        if keyword in lowered:
            docs_score += 1

    if FILE_EXTENSION_PATTERN.search(text):
        code_score += 2
        code_hints.append("file extension detected")

    symbol_match = CAMEL_CASE_PATTERN.search(text) or SNAKE_CASE_PATTERN.search(text)
    if symbol_match:
        code_score += 2
        code_hints.append(f"symbol detected: {symbol_match.group(0)}")

    if code_score >= docs_score + 2:
        return {
            'type': 'code',
            'confidence': min(0.98, 0.55 + 0.1 * code_score),
            'code_hints': code_hints,
            'suggested_filters': {'source_type': 'github', 'file_type': 'code'},
        }
    if docs_score >= code_score + 2:
        return {
            'type': 'docs',
            'confidence': min(0.95, 0.55 + 0.08 * docs_score),
            'code_hints': code_hints,
            'suggested_filters': {},
        }
    return {
        'type': 'mixed',
        'confidence': 0.5,
        'code_hints': code_hints,
        'suggested_filters': {},
    }
