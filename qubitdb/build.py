"""Load and validate YAML records, then flatten them into pandas tables.

Tables (all carry paper + device + materials + environment context columns):

* ``coherence``  – one row per reported coherence number (long format). Entries reported only
                   as a range use the geometric mean of the range (``from_range`` = True)
* ``qubits_by_stat`` – one row per (qubit entry, statistic) with T1/T2/Tφ side by side
                   and derived Q, Tφ, T2/2T1, all computed from numbers sharing that statistic
* ``qubits``     – one "headline" row per qubit entry: each column takes the value from the
                   highest-priority statistic that reports it (best > single > typical > mean >
                   median > worst); ``<col>_stat`` records which statistic was used
* ``gates``      – one row per gate entry, with error, error per physical gate and the
                   coherence-limited error computed from the referenced qubits
* ``readout``    – one row per readout entry
* ``resonators`` – one row per resonator entry
* ``loss_tangents`` – one row per material / interface loss tangent
* ``papers``     – one row per paper
"""
from __future__ import annotations

import datetime as dt
import math
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml
from pydantic import ValidationError

from . import derive
from .schema import Device, Record

REPO_ROOT = Path(__file__).resolve().parent.parent
PAPERS_DIR = REPO_ROOT / "data" / "papers"
BUILD_DIR = REPO_ROOT / "build"

STAT_PRIORITY = ["best", "single", "typical", "mean", "median", "worst"]
T_QUANTITIES = ["T1", "T2_star", "T2_echo", "T2_CPMG", "Tphi"]


# --------------------------------------------------------------------------- loading
@dataclass
class LoadResult:
    records: dict[str, Record] = field(default_factory=dict)  # key -> record
    paths: dict[str, Path] = field(default_factory=dict)
    errors: dict[Path, str] = field(default_factory=dict)


def load_record(path: Path) -> Record:
    data = yaml.safe_load(path.read_text())
    record = Record.model_validate(data)
    if record.paper.key != path.stem:
        raise ValueError(f"paper.key {record.paper.key!r} must match filename {path.stem!r}")
    return record


def load_all(papers_dir: Path = PAPERS_DIR) -> LoadResult:
    result = LoadResult()
    seen_ids: dict[str, str] = {}
    for path in sorted(papers_dir.glob("*.yaml")):
        try:
            record = load_record(path)
        except (ValidationError, ValueError, yaml.YAMLError) as exc:
            result.errors[path] = str(exc)
            continue
        dup = None
        for ident in filter(None, [record.paper.doi and record.paper.doi.lower(), record.paper.arxiv]):
            if ident in seen_ids:
                dup = f"{ident} already used by {seen_ids[ident]}"
            seen_ids[ident] = record.paper.key
        if dup:
            result.errors[path] = f"duplicate paper: {dup}"
            continue
        result.records[record.paper.key] = record
        result.paths[record.paper.key] = path
    return result


# --------------------------------------------------------------------------- flattening
def _flat(prefix: str, model) -> dict:
    out = {}
    for name, value in model.model_dump().items():
        if isinstance(value, list):
            value = ";".join(map(str, value)) or None
        out[f"{prefix}{name}"] = value
    return out


def decimal_year(d) -> float | None:
    """2021-07-02 -> 2021.5"""
    if d is None:
        return None
    start = dt.date(d.year, 1, 1)
    return d.year + (d - start).days / ((dt.date(d.year + 1, 1, 1) - start).days)


PART_COLS = ["p_ms", "p_sa", "p_ma", "p_surface", "p_bulk", "p_junction",
             "p_interface_thickness_nm", "p_interface_permittivity", "p_definition", "p_method", "p_source"]


def _participation_cols(part) -> dict:
    """Flatten a Participation into p_* columns (all None when absent), plus p_surface_total."""
    out = {c: None for c in PART_COLS}
    out["p_surface_total"] = None
    if part is None:
        return out
    d = part.model_dump()
    src = d.pop("source") or {}
    for k in ("p_ms", "p_sa", "p_ma", "p_surface", "p_bulk", "p_junction"):
        out[k] = d[k]
    out["p_interface_thickness_nm"] = d["interface_thickness_nm"]
    out["p_interface_permittivity"] = d["interface_permittivity"]
    out["p_definition"] = d["definition"]
    out["p_method"] = d["method"]
    out["p_source"] = " · ".join(str(x) for x in (src.get("kind"), src.get("location")) if x) or None
    out["p_surface_total"] = part.surface_total
    return out


def _context(record: Record, device: Device) -> dict:
    p = record.paper
    first = p.authors[0].split(",")[0].split()[-1] if p.authors else "?"
    return {
        "paper_key": p.key,
        "year": p.year,
        "arxiv_year": p.arxiv_date.year if p.arxiv_date else None,
        # fractional-year dates for time axes (None when only the year is known)
        "date_published": decimal_year(p.publication_date),
        "date_arxiv": decimal_year(p.arxiv_date),
        "is_published": bool(p.journal or p.publication_date),
        "first_author": first,
        "label": f"{first} {p.year}",
        "title": p.title,
        "doi": p.doi,
        "arxiv": p.arxiv,
        "institutions": ";".join(p.institutions) or None,
        "purpose": ";".join(p.purpose) or None,
        "verified": p.extraction.verified,
        "device_id": device.id,
        "n_qubits_on_chip": device.n_qubits_on_chip,
        **_flat("", device.materials),
        **_flat("env_", device.environment),
    }


def _qubit_rows(record: Record, device: Device) -> list[dict]:
    ctx = _context(record, device)
    rows = []
    for q in device.qubits:
        base = {
            **ctx,
            "qubit_id": q.id,
            "qubit_type": q.type,
            "subtype": q.subtype,
            "tunable": q.tunable,
            "n_qubits": q.n_qubits,
            "frequency_GHz": q.frequency_GHz,
            "anharmonicity_MHz": q.anharmonicity_MHz,
            "EJ_GHz": q.EJ_GHz,
            "EC_GHz": q.EC_GHz,
            "EL_GHz": q.EL_GHz,
            "EJ_EC": q.EJ_GHz / q.EC_GHz if q.EJ_GHz and q.EC_GHz else None,
            "operating_point": q.operating_point,
            "excited_population": q.excited_population,
            **_participation_cols(q.participation),
        }
        by_stat: dict[str, dict] = {}
        tphi_rank = {"T2_echo": 3, "T2_CPMG": 2, "T2_star": 1}  # prefer echo-derived reported Tphi
        tphi_src: dict[str, int] = {}
        for c in q.coherence:
            slot = by_stat.setdefault(c.stat, {})
            col = f"{c.quantity}_us"
            if c.quantity == "Tphi" and col in slot and tphi_rank.get(c.tphi_from, 0) != tphi_src.get(c.stat, 0):
                if tphi_rank.get(c.tphi_from, 0) > tphi_src.get(c.stat, 0):
                    slot[col] = c.effective_value_us
                    tphi_src[c.stat] = tphi_rank.get(c.tphi_from, 0)
                continue
            if c.quantity == "Tphi":
                tphi_src.setdefault(c.stat, tphi_rank.get(c.tphi_from, 0))
            if col in slot:
                warnings.warn(f"{record.paper.key}/{device.id}/{q.id}: duplicate {c.quantity} "
                              f"({c.stat}); keeping the larger value")
                slot[col] = max(slot[col], c.effective_value_us)
            else:
                slot[col] = c.effective_value_us
        if not by_stat:
            by_stat = {None: {}}
        for stat, vals in by_stat.items():
            rows.append({**base, "stat": stat, **({f"{t}_us": None for t in T_QUANTITIES} | vals)})
    return rows


HEADLINE_COLS = ["T1_us", "T2_star_us", "T2_echo_us", "T2_CPMG_us", "Tphi_reported_us", "Q",
                 "Tphi_echo_us", "Tphi_ramsey_us", "T2_us", "T2_basis", "T2_over_2T1", "Q_T2"]
_QKEY = ["paper_key", "device_id", "qubit_id"]


def _headline_rows(by_stat: pd.DataFrame, priority=STAT_PRIORITY) -> pd.DataFrame:
    """Collapse per-statistic rows to one row per qubit entry (see module docstring)."""
    if by_stat.empty:
        return by_stat
    rank = {s: i for i, s in enumerate(priority)}
    df = by_stat.assign(_rank=by_stat.stat.map(rank).fillna(len(priority))).sort_values(_QKEY + ["_rank"])
    out = []
    for _, grp in df.groupby(_QKEY, sort=False):
        row = grp.iloc[0].drop(["_rank"]).to_dict()
        for col in HEADLINE_COLS:
            hit = grp[grp[col].notna()]
            row[col] = hit[col].iloc[0] if len(hit) else None
            row[f"{col}_stat"] = hit.stat.iloc[0] if len(hit) else None
        out.append(row)
    res = pd.DataFrame(out)
    res = res.drop(columns=[c for c in res.columns if c.endswith("_stat") and c.split("_stat")[0] not in
                            ("T1_us", "T2_us", "Tphi_echo_us", "Q")] + ["stat"])
    for col in HEADLINE_COLS:
        if col != "T2_basis":
            res[col] = pd.to_numeric(res[col], errors="coerce")
    return res


def _derive_qubit_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.rename(columns={"Tphi_us": "Tphi_reported_us"})

    def tphi(row, t2col):
        v = derive.pure_dephasing(row["T1_us"], row[t2col])
        return v

    df["Q"] = [derive.quality_factor(f, t) for f, t in zip(df.frequency_GHz, df.T1_us)]
    df["Tphi_echo_us"] = df.apply(tphi, axis=1, t2col="T2_echo_us")
    df["Tphi_ramsey_us"] = df.apply(tphi, axis=1, t2col="T2_star_us")
    # "T2" for headline plots: Hahn echo if reported, else Ramsey. CPMG kept separate.
    df["T2_us"] = df.T2_echo_us.fillna(df.T2_star_us)
    df["T2_basis"] = df.T2_echo_us.notna().map({True: "echo", False: None})
    df.loc[df.T2_echo_us.isna() & df.T2_star_us.notna(), "T2_basis"] = "ramsey"
    df["T2_over_2T1"] = df.T2_us / (2 * df.T1_us)
    df["Q_T2"] = [derive.quality_factor(f, t) for f, t in zip(df.frequency_GHz, df.T2_us)]
    for col in ["Q", "Tphi_echo_us", "Tphi_ramsey_us", "Q_T2", "T2_over_2T1"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _coherence_rows(record: Record, device: Device) -> list[dict]:
    ctx = _context(record, device)
    rows = []
    for q in device.qubits:
        for c in q.coherence:
            d = c.model_dump()
            src = d.pop("source") or {}
            rng = d.pop("range_us") or (None, None)
            d["from_range"] = c.value_us is None
            d["value_us"] = c.effective_value_us
            rows.append({
                **ctx, "qubit_id": q.id, "qubit_type": q.type, "subtype": q.subtype,
                "n_qubits": q.n_qubits, "frequency_GHz": q.frequency_GHz,
                **_participation_cols(q.participation),
                **d, "range_low_us": rng[0], "range_high_us": rng[1],
                "source_kind": src.get("kind"), "source_location": src.get("location"),
                "Q": derive.quality_factor(q.frequency_GHz, d["value_us"]) if c.quantity == "T1" else None,
            })
    return rows


def _pick_coherence(by_stat: pd.DataFrame, headline: pd.DataFrame, key, device_id, qubit_id, stat):
    """(T1, T2, basis) for one qubit: same statistic as the gate if available, else headline."""
    def sel(df):
        return df[(df.paper_key == key) & (df.device_id == device_id) & (df.qubit_id == qubit_id)]

    match = sel(by_stat)
    match = match[(match.stat == stat) & match.T1_us.notna()]
    rows = match if not match.empty else sel(headline)
    if rows.empty:
        return None
    row = rows.iloc[0]
    t1 = row.T1_us if pd.notna(row.T1_us) else None
    t2 = row.T2_us if pd.notna(row.T2_us) else None
    return t1, t2, row.T2_basis if t2 else "T1-only"


def _gate_rows(record: Record, device: Device, by_stat: pd.DataFrame, headline: pd.DataFrame) -> list[dict]:
    ctx = _context(record, device)
    rows = []
    for g in device.gates:
        d = g.model_dump()
        src = d.pop("source") or {}
        qubit_ids = list(g.qubits)
        if not qubit_ids and len(device.qubits) == 1:
            # Summary entry: use the device's only qubit entry for every qubit of the gate.
            qubit_ids = [device.qubits[0].id] * (1 if g.kind == "single" else 2)
        types = {q.id: q.type for q in device.qubits}
        coh = [_pick_coherence(by_stat, headline, record.paper.key, device.id, qid, g.stat)
               for qid in qubit_ids]
        limit, basis = None, None
        if coh and all(c and c[0] for c in coh):
            limit = derive.coherence_limited_error(g.duration_ns, [(c[0], c[1]) for c in coh])
            basis = "+".join(sorted({c[2] for c in coh}))
        error = 1 - g.fidelity
        epg = derive.error_per_gate(error, g.kind, g.per_clifford)
        rows.append({
            **ctx, **d,
            "qubits": ";".join(g.qubits) or None,
            # gates not tied to specific qubit entries inherit the device's qubit type if unambiguous
            "qubit_type": ";".join(sorted({types[q] for q in qubit_ids} or set(types.values()))) or None,
            "error": error,
            "error_per_gate": epg,
            "coherence_limit_error": limit,
            "coherence_limit_basis": basis,
            "error_over_limit": epg / limit if epg and limit else None,
            "source_kind": src.get("kind"), "source_location": src.get("location"),
        })
    return rows


def _readout_rows(record: Record, device: Device) -> list[dict]:
    ctx = _context(record, device)
    types = {q.id: q.type for q in device.qubits}
    rows = []
    for r in device.readout:
        d = r.model_dump()
        src = d.pop("source") or {}
        ids = r.qubits or [q.id for q in device.qubits]
        rows.append({
            **ctx, **d, "qubits": ";".join(r.qubits) or None,
            "qubit_type": ";".join(sorted({types[i] for i in ids})) or None,
            "error": 1 - r.fidelity,
            # common basis for comparison: assignment error [P(0|1) + P(1|0)]/2
            "assignment_error": {"assignment": 1 - r.fidelity, "total": (1 - r.fidelity) / 2}.get(r.definition),
            "source_kind": src.get("kind"), "source_location": src.get("location"),
        })
    return rows


def _resonator_rows(record: Record, device: Device) -> list[dict]:
    ctx = _context(record, device)
    rows = []
    for r in device.resonators:
        d = r.model_dump()
        src = d.pop("source") or {}
        d.pop("participation", None)
        rows.append({
            **ctx, **d, **_participation_cols(r.participation),
            "loss_low_power": 1 / r.Qi_low_power if r.Qi_low_power else None,
            "source_kind": src.get("kind"), "source_location": src.get("location"),
        })
    return rows


def _loss_tangent_rows(record: Record, device: Device) -> list[dict]:
    ctx = _context(record, device)
    rows = []
    for lt in device.loss_tangents:
        d = lt.model_dump()
        src = d.pop("source") or {}
        rows.append({**ctx, **d, "source_kind": src.get("kind"), "source_location": src.get("location")})
    return rows


def build_tables(records: dict[str, Record], priority=STAT_PRIORITY) -> dict[str, pd.DataFrame]:
    qrows, crows, rrows, resrows, ltrows, prow = [], [], [], [], [], []
    for rec in records.values():
        p = rec.paper
        prow.append({
            "paper_key": p.key, "year": p.year, "title": p.title,
            "authors": "; ".join(p.authors), "journal": p.journal, "doi": p.doi,
            "arxiv": p.arxiv, "purpose": ";".join(p.purpose) or None,
            "n_devices": len(rec.devices), "verified": p.extraction.verified,
            "extracted_by": p.extraction.by, "extraction_date": p.extraction.date,
        })
        for dev in rec.devices:
            qrows += _qubit_rows(rec, dev)
            crows += _coherence_rows(rec, dev)
            rrows += _readout_rows(rec, dev)
            resrows += _resonator_rows(rec, dev)
            ltrows += _loss_tangent_rows(rec, dev)
    by_stat = _derive_qubit_columns(pd.DataFrame(qrows))
    qubits = _headline_rows(by_stat, priority)
    grows = []
    for rec in records.values():
        for dev in rec.devices:
            grows += _gate_rows(rec, dev, by_stat, qubits)
    tables = {
        "papers": pd.DataFrame(prow),
        "qubits": qubits,
        "qubits_by_stat": by_stat,
        "coherence": pd.DataFrame(crows),
        "gates": pd.DataFrame(grows),
        "readout": pd.DataFrame(rrows),
        "resonators": pd.DataFrame(resrows),
        "loss_tangents": pd.DataFrame(ltrows),
    }
    for name, df in tables.items():
        tables[name] = df.replace({math.inf: float("nan")}) if not df.empty else df
    return tables


def load_tables(papers_dir: Path = PAPERS_DIR, strict: bool = True) -> dict[str, pd.DataFrame]:
    """Convenience: load every record and return the tables. Raises on invalid files if strict."""
    result = load_all(papers_dir)
    if result.errors and strict:
        msg = "\n\n".join(f"{p.name}:\n{e}" for p, e in result.errors.items())
        raise ValueError(f"{len(result.errors)} invalid record(s):\n\n{msg}")
    return build_tables(result.records)


def write_tables(tables: dict[str, pd.DataFrame], out_dir: Path = BUILD_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, df in tables.items():
        path = out_dir / f"{name}.csv"
        df.to_csv(path, index=False)
        written.append(path)
        try:
            pq = out_dir / f"{name}.parquet"
            df.to_parquet(pq, index=False)
            written.append(pq)
        except ImportError:
            pass
    return written
