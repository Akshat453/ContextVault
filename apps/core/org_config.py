"""
Organization context helpers.

`org_config.yaml` lets each company teach the system its local vocabulary,
team naming, and operating assumptions without hard-coding tenant-specific
behavior into the application.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from django.conf import settings


def _default_config_path() -> Path:
    configured = getattr(settings, 'ORG_CONFIG_PATH', '')
    if configured:
        return Path(configured)
    return Path(settings.BASE_DIR) / 'org_config.yaml'


@lru_cache(maxsize=8)
def load_org_config(config_path: str | None = None) -> dict:
    """
    Load and normalize the optional `org_config.yaml`.

    Normalized keys added by this function:
      - `alias_to_team`: lower-cased alias/name -> canonical team name
      - `prompt_terminology`: formatted terminology block for the system prompt
    """
    path = Path(config_path) if config_path else _default_config_path()
    if not path.exists():
        return {
            'organisation': {},
            'alias_to_team': {},
            'prompt_terminology': '',
        }

    raw = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    organisation = raw.get('organisation', {}) or {}
    teams = organisation.get('teams', []) or []
    terminology = organisation.get('terminology', {}) or {}

    alias_to_team: dict[str, str] = {}
    for team in teams:
        canonical_name = (team or {}).get('name', '').strip()
        if not canonical_name:
            continue
        alias_to_team[canonical_name.lower()] = canonical_name
        for alias in (team or {}).get('aliases', []) or []:
            normalized = str(alias).strip().lower()
            if normalized:
                alias_to_team[normalized] = canonical_name

    prompt_terminology = '\n'.join(
        f"- {term}: {definition}"
        for term, definition in terminology.items()
    )

    return {
        **raw,
        'organisation': organisation,
        'alias_to_team': alias_to_team,
        'prompt_terminology': prompt_terminology,
    }


def resolve_team_alias(team_name: str, config_path: str | None = None) -> str:
    config = load_org_config(config_path)
    if not team_name:
        return team_name
    return config.get('alias_to_team', {}).get(team_name.strip().lower(), team_name)


def expand_query_with_org_context(query: str, config_path: str | None = None) -> str:
    """
    Expand known team aliases inline so retrieval can match canonical team names.
    """
    if not query:
        return query

    config = load_org_config(config_path)
    alias_to_team = config.get('alias_to_team', {})
    expanded = query

    for alias, canonical in alias_to_team.items():
        if alias == canonical.lower():
            continue
        if re.search(rf"\b{re.escape(alias)}\b", expanded, flags=re.IGNORECASE):
            expanded = f"{expanded} {canonical}"

    return expanded


def build_org_prompt_addition(config_path: str | None = None) -> str:
    config = load_org_config(config_path)
    organisation = config.get('organisation', {})
    parts = []

    if organisation.get('name'):
        parts.append(f"Organization: {organisation['name']}")
    if organisation.get('domain'):
        parts.append(f"Domain: {organisation['domain']}")
    if config.get('prompt_terminology'):
        parts.append("Organization terminology:\n" + config['prompt_terminology'])
    if organisation.get('system_prompt_addition'):
        parts.append(str(organisation['system_prompt_addition']).strip())

    return '\n\n'.join(part for part in parts if part).strip()
