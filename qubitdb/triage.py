"""Triage the reading queue: resolve DOIs to arXiv ids, fetch abstracts, and rank entries.

Abstracts are cached in ``cache/abstracts.json`` (not committed); the queue gets only the
resolved ``arxiv`` id, a ``kind`` guess and a ``priority`` score.

Heuristic, not authoritative: ``kind`` is one of
  experiment  – abstract describes measurements on superconducting devices
  theory      – proposal / modelling / simulation without a reported experiment
  review      – review, tutorial, perspective
  other       – not obviously about superconducting circuits
  unknown     – no abstract available
"""
from __future__ import annotations

import json
import re
import time

import requests

from .build import REPO_ROOT
from .fetch import HEADERS
from .queue import QUEUE_PATH, load_queue, save_queue

ABSTRACTS_PATH = REPO_ROOT / "cache" / "abstracts.json"
S2_BATCH = "https://api.semanticscholar.org/graph/v1/paper/batch"

_SC = re.compile(r"superconduct|transmon|fluxonium|josephson|xmon|cooper[- ]pair|flux qubit|"
                 r"circuit qed|cqed|bosonic|cat qubit|resonator", re.I)
_EXP = re.compile(r"\bwe (experimentally |also )?(demonstrate|measure|report|observe|fabricat|realiz|implement|"
                  r"achieve|characteriz|present|perform|show experimentally|investigate)|experimental(ly)?|"
                  r"\bmeasured\b|\bdevices?\b|\bchip\b|fabricated|benchmark", re.I)
_NUM = re.compile(r"\d+(\.\d+)?\s*(\\mu ?s|μs|µs|\bus\b|ms\b|microsecond|millisecond)|"
                  r"99\.\d+\s*\\?%|fidelit(y|ies) (of|above|exceeding|up to|reaching|greater)|"
                  r"quality factors?|\bT_?\{?[12]\b|T2\*|relaxation times?|coherence times?|"
                  r"\d+(\.\d+)?\s*\\?%\s*(fidelity|readout)", re.I)
_THEORY = re.compile(r"\bwe (propose|theoretically|derive|develop a (theory|model|framework)|analy[sz]e|"
                     r"introduce a (scheme|protocol|method|framework))|theoretical(ly)?|numerical(ly)? "
                     r"simulat|\bsimulations? (show|indicate|predict)", re.I)
_REVIEW = re.compile(r"\b(review|tutorial|perspective|overview|lecture notes|roadmap)\b", re.I)


def classify(title: str | None, abstract: str | None) -> tuple[str, int]:
    text = f"{title or ''}. {abstract or ''}"
    if not abstract:
        return "unknown", 1 if _SC.search(title or "") else 0
    sc, exp, num = bool(_SC.search(text)), bool(_EXP.search(text)), bool(_NUM.search(text))
    theory, review = bool(_THEORY.search(text)), bool(_REVIEW.search(title or ""))
    if review:
        kind = "review"
    elif not sc:
        kind = "other"
    elif exp and (num or not theory):
        kind = "experiment"
    elif theory:
        kind = "theory"
    else:
        kind = "experiment" if num else "theory"
    score = 3 * num + 2 * exp + 2 * sc - 2 * theory - 3 * review
    return kind, score


def _load_cache() -> dict:
    return json.loads(ABSTRACTS_PATH.read_text()) if ABSTRACTS_PATH.exists() else {}


def _s2_batch(ids: list[str], attempts: int = 4) -> list[dict | None]:
    for attempt in range(attempts):
        r = requests.post(S2_BATCH, params={"fields": "title,abstract,externalIds,year,publicationTypes"},
                          json={"ids": ids}, headers=HEADERS, timeout=120)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(10 * 2 ** attempt, 120))  # shared anonymous pool: back off hard
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
    return []


def fetch_abstracts(entries: list[dict], batch=100) -> dict:
    """Fill the abstract cache for queue entries (keyed by queue id)."""
    cache = _load_cache()
    todo = [e for e in entries if e["id"] not in cache and not e["id"].startswith("zotero:")]
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        ids = [f"ARXIV:{e['id']}" if re.match(r"^\d{4}\.\d{4,5}$", e["id"]) else f"DOI:{e['id']}" for e in chunk]
        try:
            results = _s2_batch(ids)
        except requests.HTTPError as exc:  # rate-limited: keep what we have, classify the rest as unknown
            print(f"stopping abstract fetch ({exc}); {len(todo) - i} entries left for a later run", flush=True)
            break
        for e, res in zip(chunk, results):
            ext = (res or {}).get("externalIds") or {}
            cache[e["id"]] = {"abstract": (res or {}).get("abstract"), "arxiv": ext.get("ArXiv"),
                              "types": (res or {}).get("publicationTypes"), "found": res is not None}
        ABSTRACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        ABSTRACTS_PATH.write_text(json.dumps(cache, indent=0))  # save progress per batch
        print(f"abstracts: {min(i + batch, len(todo))}/{len(todo)}", flush=True)
        time.sleep(3)
    return cache


def triage(queue_path=QUEUE_PATH) -> dict:
    queue = load_queue(queue_path)
    cache = fetch_abstracts(queue)
    counts: dict[str, int] = {}
    for e in queue:
        info = cache.get(e["id"], {})
        if info.get("arxiv") and not e.get("arxiv") and not re.match(r"^\d{4}\.\d{4,5}$", e["id"]):
            e["arxiv"] = info["arxiv"]
        kind, score = classify(e.get("title"), info.get("abstract"))
        if e.get("type") == "thesis":
            kind, score = "thesis", score - 2
        e["kind"], e["priority"] = kind, score
        counts[kind] = counts.get(kind, 0) + 1
    # The same paper imported twice (journal DOI + arXiv preprint): keep the DOI entry.
    by_id = {e["id"]: e for e in queue}
    for e in queue:
        twin = by_id.get(e.get("arxiv") or "")
        if twin is not None and twin is not e and twin.get("status") == "todo":
            twin.update(status="skip", reason=f"duplicate of {e['id']}")
            counts["duplicate"] = counts.get("duplicate", 0) + 1
    save_queue(queue, queue_path)
    return counts


def abstract(queue_id: str) -> str | None:
    return _load_cache().get(queue_id, {}).get("abstract")
