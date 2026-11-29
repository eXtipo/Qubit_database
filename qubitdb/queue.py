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

import requests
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
        m = re.search(r"(?:arxiv|alphaxiv)[^0-9]{0,15}(\d{4}\.\d{4,5})", t, re.I)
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


# --------------------------------------------------------------------------- Zotero Web API
ZOTERO_API = "https://api.zotero.org"
ZOTERO_TYPES = {"journalArticle", "preprint", "conferencePaper", "report", "manuscript", "thesis"}
_LIKELY = re.compile(r"superconduct|transmon|fluxonium|xmon|josephson|qubit|resonator|quasiparticle|"
                     r"two-level|tls|coheren|cavity|flux noise|tantalum|niobium|parametric", re.I)
_UNLIKELY = re.compile(r"\b(trapped[- ]ion|ion trap|spin qubit|quantum dot|nv cent|neutral atom|photonic|"
                       r"rydberg|silicon spin|majorana)\b", re.I)


def _zotero_headers() -> dict:
    """Auth is injected by the cloud-session proxy; elsewhere set ZOTERO_API_KEY."""
    import os

    headers = {"Zotero-API-Version": "3"}
    if os.environ.get("ZOTERO_API_KEY"):
        headers["Zotero-API-Key"] = os.environ["ZOTERO_API_KEY"]
    return headers


def _zotero_get(path: str, **params) -> list[dict]:
    """GET all pages of a Zotero list endpoint."""
    headers = _zotero_headers()
    out, start = [], 0
    while True:
        r = requests.get(f"{ZOTERO_API}{path}", headers=headers, timeout=60,
                         params={"format": "json", "limit": 100, "start": start, **params})
        r.raise_for_status()
        batch = r.json()
        out += batch
        total = int(r.headers.get("Total-Results", len(out)))
        start += len(batch)
        if not batch or start >= total:
            return out


def zotero_user_id() -> int:
    r = requests.get(f"{ZOTERO_API}/keys/current", headers=_zotero_headers(), timeout=30)
    r.raise_for_status()
    return r.json()["userID"]


def relevance(title: str | None, abstract: str | None = None) -> str:
    """Rough triage from title/abstract: likely | unlikely | unclear."""
    text = f"{title or ''} {abstract or ''}"
    if _UNLIKELY.search(title or "") and not re.search(r"superconduct|transmon|fluxonium", title or "", re.I):
        return "unlikely"
    return "likely" if _LIKELY.search(text) else "unclear"


def parse_zotero_items(items: list[dict], collections: dict[str, str]) -> list[dict]:
    out = []
    for it in items:
        d = it["data"]
        if d.get("itemType") not in ZOTERO_TYPES:
            continue
        year = re.search(r"(19|20)\d\d", d.get("date") or "")
        arxiv = d.get("archiveID", "").replace("arXiv:", "") or _arxiv_from_text(
            d.get("url"), d.get("extra"), d.get("DOI"))
        out.append({
            "doi": d.get("DOI") or None,
            "arxiv": arxiv or None,
            "title": d.get("title"),
            "year": int(year.group(0)) if year else None,
            "zotero_key": d["key"],
            "type": d["itemType"],
            "collections": [collections.get(c, c) for c in d.get("collections", [])],
            "relevance": relevance(d.get("title"), d.get("abstractNote")),
        })
    return out


def import_zotero(collection: str | None = None, queue_path: Path = QUEUE_PATH) -> tuple[int, int, int]:
    """Import (or re-sync) the user's Zotero library into the queue.

    Returns (added, already_queued, without_identifier). Items without a DOI/arXiv id are
    still queued under ``zotero:<key>`` so nothing is silently dropped.
    """
    uid = zotero_user_id()
    cols = {c["key"]: c["data"]["name"] for c in _zotero_get(f"/users/{uid}/collections")}
    if collection:
        keys = [k for k, n in cols.items() if n.lower() == collection.lower()]
        if not keys:
            raise ValueError(f"no collection {collection!r}; have {sorted(cols.values())}")
        items = _zotero_get(f"/users/{uid}/collections/{keys[0]}/items/top")
    else:
        items = _zotero_get(f"/users/{uid}/items/top")
    parsed = parse_zotero_items(items, cols)
    queue = load_queue(queue_path)
    by_id = {e["id"]: e for e in queue}
    by_zkey = {e.get("zotero_key"): e for e in queue if e.get("zotero_key")}
    added = existing = no_id = 0
    for item in parsed:
        ident = _norm_id(item)
        if not ident:
            ident, no_id = f"zotero:{item['zotero_key']}", no_id + 1
        entry = by_id.get(ident) or by_zkey.get(item["zotero_key"])
        if entry:  # re-sync: refresh metadata, never touch status/record/reason
            entry.update({k: item[k] for k in ("title", "year", "zotero_key", "collections")})
            if entry["id"].startswith("zotero:") and not ident.startswith("zotero:"):
                entry["id"] = ident  # identifier found since last sync
            existing += 1
            continue
        entry = {"id": ident, "title": item["title"], "year": item["year"], "zotero_key": item["zotero_key"],
                 "type": item["type"], "collections": item["collections"], "relevance": item["relevance"],
                 "status": "todo"}
        queue.append(entry)
        by_id[ident] = entry
        added += 1
    save_queue(queue, queue_path)
    return added, existing, no_id


def sync_status_with_records(queue_path: Path = QUEUE_PATH) -> int:
    """Mark queue entries whose paper already has a record as done. Returns how many changed."""
    from .build import load_all

    ids = {}
    for key, rec in load_all().records.items():
        for ident in filter(None, [rec.paper.doi and rec.paper.doi.lower(), rec.paper.arxiv]):
            ids[ident] = key
    queue = load_queue(queue_path)
    changed = 0
    for e in queue:
        key = ids.get(e["id"].lower()) or ids.get(e["id"]) or ids.get(e.get("arxiv") or "")
        if key and (e.get("status") != "done" or e.get("record") != key):
            e.update(status="done", record=key)
            changed += 1
    save_queue(queue, queue_path)
    return changed


def set_status(ident: str, status: str, reason: str | None = None, queue_path: Path = QUEUE_PATH) -> dict:
    """Set the status of one queue entry, matched by id or resolved arXiv id."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    queue = load_queue(queue_path)
    hits = [e for e in queue if ident in (e["id"], e.get("arxiv"))]
    if not hits:
        raise KeyError(f"{ident} not in queue")
    for e in hits:
        e["status"] = status
        if reason:
            e["reason"] = reason
    save_queue(queue, queue_path)
    return hits[0]
