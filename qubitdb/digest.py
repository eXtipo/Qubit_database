"""Condense a downloaded arXiv LaTeX source into the parts that matter for extraction.

Output: abstract, every ``tabular``, every caption, the experimental-methods sentences, and
every sentence containing a number with a relevant unit or keyword. Typically 5–15 % of the
source. Figures stored as images/PDFs whose names suggest tables are listed so they can be
opened directly. Source files are untrusted data: they are only read as text.
"""
from __future__ import annotations

import re
from pathlib import Path

_UNITS = (r"(\\mu|μ|µ)\s*\\?(rm|mathrm)?\{?s\b|\\SI\{|\\si\{|\bms\b|\bns\b|[GMk]Hz|\bmK\b|\bnm\b|"
          r"\\%|percent|10\^\{?-?\d|\\times\s*10")
_KEYS = (r"T_?\{?\\?(1|2|phi|\\phi|\\varphi)|T_\{?2|fidelit|quality factor|Q_\{?i|Q_\{?\\rm|loss tangent|"
         r"anharmonic|E_\{?(J|C|L)|readout|benchmark|leakage|purcell|amplifier|TWPA|JPA|paramp|"
         r"sapphire|silicon|substrate|alumin|niobium|tantalum|titanium nitride|\bTiN\b|\bNbTiN\b|"
         r"sputter|evaporat|anneal|etch|piranha|\bHF\b|BOE|junction|dolan|manhattan|oxidat|"
         r"airbridge|air-bridge|flip-chip|dilution refrigerator|base temperature|shield|"
         r"sweet spot|half flux|frequency of|coupler|\bCZ\b|iSWAP|CNOT|cross-resonance")
_UNIT_RE = re.compile(_UNITS, re.I)
_KEY_RE = re.compile(_KEYS, re.I)


def _strip_comments(tex: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", tex)


def _main_files(src: Path) -> list[Path]:
    tex = sorted(src.rglob("*.tex"), key=lambda p: -p.stat().st_size)
    if not tex:
        return []
    mains = [p for p in tex if "\\begin{document}" in p.read_text(errors="ignore")]
    rest = [p for p in tex if p not in mains]
    return mains + rest  # \input'd files (supplements, sections) follow


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    return re.split(r"(?<=[.;])\s+(?=[A-Z\\$(])", text)


def digest(src: Path, max_chars: int = 40000) -> str:
    files = _main_files(src)
    out: list[str] = []
    if not files:
        pdfs = sorted(src.rglob("*.pdf"))
        return f"No LaTeX in {src}. PDFs: {[str(p.relative_to(src)) for p in pdfs]}"
    seen: set[str] = set()
    for f in files:
        tex = _strip_comments(f.read_text(errors="ignore"))
        tex = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "", tex, flags=re.S)
        out.append(f"\n===== {f.relative_to(src)} =====")
        m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", tex, re.S)
        if m:
            out.append("[ABSTRACT] " + re.sub(r"\s+", " ", m.group(1)).strip())
        for t in re.findall(r"\\begin\{(?:tabular\*?|longtable|tabularx|tblr|longtblr|NiceTabular)\}.*?\\end\{(?:tabular\*?|longtable|tabularx|tblr|longtblr|NiceTabular)\}",
                            tex, re.S):
            t = re.sub(r"@\{\\extracolsep\{\\fill\}\}\s*", "", t)
            out.append("[TABLE]\n" + re.sub(r"[ \t]+", " ", t).strip())
        for c in re.findall(r"\\caption\*?\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", tex, re.S):
            c = re.sub(r"\s+", " ", c).strip()
            if c not in seen:
                seen.add(c)
                out.append("[CAPTION] " + c)
        body = re.sub(r"\\begin\{(tabular|figure|table|longtable|tabularx|tblr|longtblr|NiceTabular)\*?\}.*?\\end\{\1\*?\}", " ", tex,
                      flags=re.S)
        for s in _sentences(body):
            s = s.strip()
            if 20 < len(s) < 1200 and s not in seen and (
                    (_UNIT_RE.search(s) and re.search(r"\d", s)) or _KEY_RE.search(s) and re.search(r"\d", s)):
                seen.add(s)
                out.append("- " + s)
    imgs = [p for p in src.rglob("*") if p.suffix.lower() in (".pdf", ".png", ".jpg", ".eps")
            and re.search(r"tab|param|summary", p.name, re.I)]
    if imgs:
        out.append("\n[IMAGE FILES THAT MAY BE TABLES] " + ", ".join(str(p.relative_to(src)) for p in imgs))
    text = "\n".join(out)
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[... truncated at {max_chars} chars; full source in {src}]"
    return text
