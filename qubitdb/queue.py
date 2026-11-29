"""Reading queue: papers to extract, imported from Zotero (BibTeX or CSL-JSON) or added by hand.

``data/queue.yaml`` is a list of entries::

    - id: "10.1038/s41467-021-22030-5"   # DOI or arXiv id
      title: ...
      year: 2021
      zotero_key: ABCD1234
      status: todo        # todo | done | skip
      record: place2021_tantalum   # set when done
      reason: ...                  # why skipped (theory, review, not SC qubits, ...)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from .build import REPO_ROOT

QUEUE_PATH = REPO_ROOT / "data" / "queue.yaml"
STATUSES = ("todo", "done", "skip")


def load_queue(path: Path = QUEUE_PATH) -> list[dict]:
    if not path.exists():
        return []
    return yaml.safe_load(path.read_text()) or []


def save_queue(entries: list[dict], path: Path = QUEUE_PATH) -> None:
    path.write_text(yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, width=100))


def _norm_id(entry: dict) -> str | None:
    if entry.get("doi"):
        doi = entry["doi"].strip().lower()
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
        m = re.match(r"10\.48550/arxiv\.(.+)", doi)
        return m.group(1) if m else doi
    if entry.get("arxiv"):
        return re.sub(r"v\d+$", "", entry["arxiv"].strip())
    return None


def _arxiv_from_text(*texts) -> str | None:
    for t in texts:
        if not t:
            continue
        m = re.search(r"arxiv[^0-9]{0,10}(\d{4}\.\d{4,5})", t, re.I)
        if m:
            return m.group(1)
    return None


def parse_csl_json(text: str) -> list[dict]:
    out = []
    for item in json.loads(text):
        year = None
        issued = item.get("issued", {}).get("date-parts")
        if issued and issued[0] and issued[0][0]:
            year = int(issued[0][0])
        out.append({
            "doi": item.get("DOI"),
            "arxiv": _arxiv_from_text(item.get("URL"), item.get("number"), item.get("note"),
                                      item.get("archive_location")),
            "title": item.get("title"),
            "year": year,
            "zotero_key": str(item.get("id", "")).rsplit("/", 1)[-1] or None,
            "type": item.get("type"),
        })
    return out


def parse_bibtex(text: str) -> list[dict]:
    """Minimal BibTeX reader: enough for Zotero/Better-BibTeX exports."""
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", text, re.S):
        kind, key, body = m.groups()
        if kind.lower() in ("comment", "string", "preamble"):
            continue
        fields = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|\d+)", body):
            fields[fm.group(1).lower()] = re.sub(r"[{}]", "", fm.group(2)).strip('"').strip()
        eprint = fields.get("eprint") if "arxiv" in fields.get("archiveprefix", "arxiv").lower() else None
        out.append({
            "doi": fields.get("doi"),
            "arxiv": eprint or _arxiv_from_text(fields.get("url"), fields.get("journal"), fields.get("note")),
            "title": re.sub(r"\s+", " ", fields.get("title", "")) or None,
            "year": int(fields["year"]) if fields.get("year", "").isdigit() else None,
            "zotero_key": key.strip(),
            "type": kind.lower(),
        })
    return out


def import_file(path: Path, queue_path: Path = QUEUE_PATH) -> tuple[int, int]:
    """Add entries from a Zotero export; returns (added, skipped_existing_or_unidentified)."""
    text = Path(path).read_text(encoding="utf-8")
    items = parse_csl_json(text) if text.lstrip().startswith("[") else parse_bibtex(text)
    queue = load_queue(queue_path)
    known = {e["id"] for e in queue}
    added = skipped = 0
    for item in items:
        ident = _norm_id(item)
        if not ident or ident in known:
            skipped += 1
            continue
        queue.append({
            "id": ident, "title": item["title"], "year": item["year"],
            "zotero_key": item["zotero_key"], "status": "todo",
        })
        known.add(ident)
        added += 1
    save_queue(queue, queue_path)
    return added, skipped
