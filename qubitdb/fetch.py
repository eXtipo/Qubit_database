"""Fetch paper metadata/sources and draft new records.

* arXiv API (export.arxiv.org) for metadata and the LaTeX source (``/e-print``),
  which is far easier to extract tables from than a PDF.
* Crossref for DOI metadata (journal, publication date).
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import re
import tarfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
import yaml

from . import yamlio
from .build import PAPERS_DIR, REPO_ROOT

CACHE_DIR = REPO_ROOT / "cache"
SOURCES_DIR = CACHE_DIR / "sources"
HEADERS = {"User-Agent": "qubitdb/0.1 (research database; python-requests)"}
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_STOP = {"a", "an", "the", "of", "in", "on", "for", "with", "and", "to", "by", "from", "at",
         "towards", "toward", "using", "via", "new", "high", "superconducting", "qubit", "qubits"}

ARXIV_RE = re.compile(r"(?:arxiv[:/ ]*)?(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", re.I)
DOI_RE = re.compile(r"(10\.\d{4,9}/\S+)")


def parse_identifier(text: str) -> tuple[str, str]:
    """Return ("arxiv"|"doi", id) from an arXiv id/URL or DOI/URL."""
    text = text.strip()
    m = DOI_RE.search(text)
    if m:
        doi = m.group(1).rstrip(".")
        am = re.match(r"10\.48550/arxiv\.(.+)", doi, re.I)
        return ("arxiv", am.group(1)) if am else ("doi", doi)
    m = ARXIV_RE.search(text)
    if m:
        return "arxiv", m.group(1)
    raise ValueError(f"not an arXiv id or DOI: {text!r}")


def _get(url, **kw):
    for attempt in range(4):
        r = requests.get(url, headers=HEADERS, timeout=60, **kw)
        if r.status_code in (429, 503):
            time.sleep(3 * (attempt + 1))
            continue
        r.raise_for_status()
        return r
    r.raise_for_status()
    return r


# --------------------------------------------------------------------------- arXiv
def _parse_entry(e) -> dict:
    get = lambda tag: (e.findtext(f"a:{tag}", default="", namespaces=ATOM) or "").strip()
    arxiv_id = get("id").rsplit("/abs/", 1)[-1]
    arxiv_id = re.sub(r"v\d+$", "", arxiv_id)
    doi = e.findtext("arxiv:doi", default=None, namespaces=ATOM)
    journal = e.findtext("arxiv:journal_ref", default=None, namespaces=ATOM)
    cats = [c.get("term") for c in e.findall("a:category", ATOM)]
    return {
        "arxiv": arxiv_id,
        "title": re.sub(r"\s+", " ", get("title")),
        "authors": [a.findtext("a:name", namespaces=ATOM).strip() for a in e.findall("a:author", ATOM)],
        "arxiv_date": dt.date.fromisoformat(get("published")[:10]),
        "abstract": re.sub(r"\s+", " ", get("summary")),
        "doi": doi.strip() if doi else None,
        "journal_ref": journal.strip() if journal else None,
        "categories": cats,
    }


def arxiv_metadata(arxiv_id: str) -> dict:
    r = _get("https://export.arxiv.org/api/query", params={"id_list": arxiv_id})
    entries = ET.fromstring(r.text).findall("a:entry", ATOM)
    if not entries:
        raise LookupError(f"arXiv id {arxiv_id} not found")
    return _parse_entry(entries[0])


def arxiv_search(query: str, max_results=100, start=0) -> list[dict]:
    r = _get("https://export.arxiv.org/api/query", params={
        "search_query": query, "start": start, "max_results": max_results,
        "sortBy": "submittedDate", "sortOrder": "descending"})
    return [_parse_entry(e) for e in ET.fromstring(r.text).findall("a:entry", ATOM)]


def arxiv_find_by_doi(doi: str) -> str | None:
    """Best-effort reverse lookup of an arXiv id from a DOI (arXiv's doi field)."""
    try:
        r = _get("https://export.arxiv.org/api/query",
                 params={"search_query": f'doi:"{doi}"', "max_results": 1})
    except requests.HTTPError:
        return None
    entries = ET.fromstring(r.text).findall("a:entry", ATOM)
    return _parse_entry(entries[0])["arxiv"] if entries else None


def download_source(arxiv_id: str, dest: Path | None = None) -> Path:
    """Download and unpack the arXiv LaTeX source into ``cache/sources/<id>/``.

    Untrusted content: it is unpacked with path-traversal and link checks and never executed.
    """
    dest = dest or SOURCES_DIR / arxiv_id.replace("/", "_")
    if dest.exists() and any(dest.iterdir()):
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    data = _get(f"https://arxiv.org/e-print/{arxiv_id}").content
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            members = [m for m in tar.getmembers()
                       if m.isfile() and not m.name.startswith(("/", "..")) and ".." not in Path(m.name).parts]
            tar.extractall(dest, members=members, filter="data")
    except tarfile.ReadError:
        # Single-file submission: gzipped .tex or a PDF.
        try:
            text = gzip.decompress(data)
        except OSError:
            text = data
        name = "paper.pdf" if text[:4] == b"%PDF" else "main.tex"
        (dest / name).write_bytes(text)
    return dest


# --------------------------------------------------------------------------- Crossref
def crossref_metadata(doi: str) -> dict:
    msg = _get(f"https://api.crossref.org/works/{doi}").json()["message"]
    parts = (msg.get("published-online") or msg.get("published-print") or msg.get("issued") or {}).get("date-parts", [[None]])[0]
    pub = None
    if parts and parts[0]:
        pub = dt.date(parts[0], (parts[1] if len(parts) > 1 else 1), (parts[2] if len(parts) > 2 else 1))
    authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in msg.get("author", [])]
    return {
        "doi": msg.get("DOI"),
        "title": re.sub(r"\s+", " ", (msg.get("title") or [""])[0]),
        "authors": authors,
        "journal": (msg.get("container-title") or [None])[0],
        "publication_date": pub,
        "publication_date_precision": len(parts) if parts and parts[0] else 0,
    }


# --------------------------------------------------------------------------- drafting
def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def make_key(authors: list[str], year: int, title: str) -> str:
    first = next((a for a in authors if a and a.split(",")[0].split()), "")
    last = re.sub(r"[^a-z]", "", _ascii(first.split(",")[0].split()[-1] if first else "anon").lower()) or "anon"
    words = [w for w in re.findall(r"[a-z0-9]+", _ascii(title).lower()) if w not in _STOP]
    return f"{last}{year}_{words[0] if words else 'paper'}"


def gather_metadata(identifier: str) -> dict:
    kind, ident = parse_identifier(identifier)
    meta: dict = {}
    if kind == "arxiv":
        meta.update(arxiv_metadata(ident))
        if meta.get("doi"):
            try:
                meta.update({k: v for k, v in crossref_metadata(meta["doi"]).items() if v})
            except requests.HTTPError:
                pass
    else:
        meta.update(crossref_metadata(ident))
        from .queue import load_queue  # the triage may already have resolved the arXiv id

        queued = {e["id"]: e.get("arxiv") for e in load_queue()}
        ax = queued.get(ident.lower()) or queued.get(ident) or arxiv_find_by_doi(ident)
        if ax:
            am = arxiv_metadata(ax)
            meta["arxiv"] = ax
            meta["arxiv_date"] = am["arxiv_date"]
            meta["abstract"] = am["abstract"]
    return meta


def draft_record(meta: dict, extractor: str = "claude") -> dict:
    pub = meta.get("publication_date")
    year = pub.year if pub else meta["arxiv_date"].year
    pub_precise = pub if pub and meta.get("publication_date_precision", 3) == 3 else None
    paper = {
        "key": make_key(meta["authors"], year, meta["title"]),
        "title": meta["title"],
        "authors": meta["authors"],
        "year": year,
        "journal": meta.get("journal"),
        "publication_date": pub_precise,
        "arxiv": meta.get("arxiv"),
        "arxiv_date": meta.get("arxiv_date"),
        "doi": meta.get("doi"),
        "institutions": [],
        "purpose": [],
        "extraction": {"by": extractor, "date": dt.date.today(), "verified": False},
    }
    return {
        "paper": {k: v for k, v in paper.items() if v is not None},
        "devices": [{
            "id": "D1",
            "description": "TODO",
            "materials": {},
            "environment": {},
            "qubits": [],
            "gates": [],
            "readout": [],
            "resonators": [],
        }],
    }


def write_draft(record: dict, papers_dir: Path = PAPERS_DIR, overwrite=False) -> Path:
    path = papers_dir / f"{record['paper']['key']}.yaml"
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    path.write_text(yamlio.dump(record))
    return path


# --------------------------------------------------------------------------- candidates
CANDIDATE_QUERY = (
    "(cat:quant-ph OR cat:cond-mat.supr-con OR cat:cond-mat.mes-hall) AND "
    "(abs:transmon OR abs:fluxonium OR abs:\"superconducting qubit\" OR abs:\"superconducting qubits\") AND "
    "(abs:coherence OR abs:T1 OR abs:fidelity OR abs:\"quality factor\" OR abs:\"relaxation time\")"
)


def find_candidates(since: dt.date, known_ids: set[str], max_results=200) -> list[dict]:
    out, start = [], 0
    while start < max_results:
        batch = arxiv_search(CANDIDATE_QUERY, max_results=min(100, max_results - start), start=start)
        if not batch:
            break
        for e in batch:
            if e["arxiv_date"] < since:
                return out
            if e["arxiv"] not in known_ids and (e["doi"] or "").lower() not in known_ids:
                out.append(e)
        start += len(batch)
        time.sleep(3)  # arXiv API etiquette
    return out
