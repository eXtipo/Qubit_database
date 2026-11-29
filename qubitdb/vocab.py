"""Controlled vocabularies: normalise free-form strings to canonical values."""
from __future__ import annotations

import difflib
from functools import lru_cache
from pathlib import Path

import yaml

VOCAB_PATH = Path(__file__).with_name("vocab.yaml")
OTHER_PREFIX = "other:"


@lru_cache(maxsize=1)
def _load() -> dict[str, dict[str, str]]:
    """Return {category: {lowercased alias or canonical: canonical}}."""
    raw = yaml.safe_load(VOCAB_PATH.read_text())
    lookup: dict[str, dict[str, str]] = {}
    for category, entries in raw.items():
        table: dict[str, str] = {}
        for canonical, aliases in entries.items():
            canonical = str(canonical)
            table[canonical.lower()] = canonical
            for alias in aliases or []:
                table[str(alias).lower()] = canonical
        lookup[category] = table
    return lookup


def categories() -> list[str]:
    return list(_load())


def canonical_values(category: str) -> list[str]:
    return sorted(set(_load()[category].values()))


def normalize(category: str, value: str | None) -> str | None:
    """Map ``value`` to the canonical term of ``category``.

    ``None`` passes through; ``"other:..."`` passes through untouched; anything else
    must match a canonical term or alias (case-insensitive), else ``ValueError``.
    """
    if value is None:
        return None
    value = str(value).strip()
    if value.lower().startswith(OTHER_PREFIX):
        return OTHER_PREFIX + value[len(OTHER_PREFIX):].strip()
    table = _load()[category]
    hit = table.get(value.lower())
    if hit is not None:
        return hit
    close = difflib.get_close_matches(value.lower(), table.keys(), n=3, cutoff=0.6)
    hint = f" Did you mean: {', '.join(sorted({table[c] for c in close}))}?" if close else ""
    raise ValueError(
        f"{value!r} is not a known {category}.{hint} "
        f"Use one of {canonical_values(category)}, add it to vocab.yaml, "
        f"or write 'other:{value}'."
    )
