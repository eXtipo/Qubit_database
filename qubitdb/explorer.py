"""Export the built tables as compact JSON for the interactive explorer page (``site/index.html``).

Two files are written next to the page:

* ``devices.json`` — one object per (paper, device): bibliographic data plus the device's
  materials and measurement environment, i.e. everything shared by the points of that device.
* ``points.json`` — one object per plotted value: metric, value, dates, stat, qubit/gate/resonator
  details and the source location, with ``d`` indexing into ``devices.json``.

Both are arrays with one record per line, so diffs and partial loads stay readable.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

DEVICE_COLS = [
    "paper_key", "year", "date_published", "date_arxiv", "is_published", "first_author", "label",
    "title", "doi", "arxiv", "institutions", "purpose", "verified", "device_id", "n_qubits_on_chip",
    "substrate", "substrate_detail", "substrate_treatment", "base_metal", "base_metal_detail",
    "base_thickness_nm", "deposition", "deposition_temperature_C", "etch", "junction_material",
    "junction_style", "junction_oxidation", "junction_detail", "superinductor", "airbridges",
    "encapsulation", "surface_treatment", "fab_notes", "env_architecture", "env_packaging",
    "env_purcell_filter", "env_mxc_temperature_mK", "env_ir_shielding", "env_magnetic_shielding",
    "env_notes",
]

# Metric ids written to points.json (labels live in site/index.html):
# T1, T2_star, T2_echo, T2_CPMG, Tphi (µs); Q (2πf·T1); err1q, err2q (error per gate);
# ro_err (1 − readout fidelity); Qi_low, Qi_high, tls_loss (resonators);
# tan_delta (material / interface loss tangents).


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float):
        if math.isnan(v):
            return None
        if v.is_integer() and abs(v) < 1e15:
            return int(v)
        return float(f"{v:.6g}")
    if hasattr(v, "item"):  # numpy scalar
        return _clean(v.item())
    if isinstance(v, str) and not v.strip():
        return None
    return v


def _row(r, cols):
    out = {}
    for c in cols:
        if c in r:
            v = _clean(r[c])
            if v is not None and v is not False:
                out[c] = v
    return out


def export(tables: dict[str, pd.DataFrame]) -> tuple[list[dict], list[dict]]:
    devices: list[dict] = []
    index: dict[tuple, int] = {}

    def dev(r) -> int:
        key = (r["paper_key"], r["device_id"])
        if key not in index:
            index[key] = len(devices)
            devices.append(_row(r, DEVICE_COLS))
        return index[key]

    points: list[dict] = []

    def add(r, metric, value, extra_cols=(), **extra):
        v = _clean(value)
        if v is None or (isinstance(v, (int, float)) and v <= 0):
            return
        p = {"d": dev(r), "m": metric, "v": v, "st": _clean(r.get("stat")),
             "qt": _clean(r.get("qubit_type")), "ta": _clean(r.get("date_arxiv")),
             "tp": _clean(r.get("date_published")),
             "src": " · ".join(str(x) for x in (_clean(r.get("source_kind")), _clean(r.get("source_location"))) if x)}
        p.update({k: v for k, v in _row(r, extra_cols).items()})
        p.update({k: v for k, v in extra.items() if _clean(v) is not None})
        points.append({k: v for k, v in p.items() if v is not None and v != ""})

    coh_extra = ["qubit_id", "subtype", "frequency_GHz", "uncertainty_us", "n_qubits", "n_pulses", "tphi_from",
                 "time_averaged", "duration_h", "from_range", "range_low_us", "range_high_us", "notes",
                 "p_ms", "p_sa", "p_ma", "p_surface", "p_surface_total", "p_bulk", "p_junction", "p_interface_thickness_nm", "p_interface_permittivity", "p_definition", "p_method", "p_source"]
    for _, r in tables["coherence"].iterrows():
        add(r, r["quantity"], r["value_us"], coh_extra, f=_clean(r.get("frequency_GHz")))
        if r["quantity"] == "T1":
            add(r, "Q", r.get("Q"), coh_extra, f=_clean(r.get("frequency_GHz")), T1_us=_clean(r["value_us"]))

    gate_extra = ["name", "qubits", "fidelity", "uncertainty", "n_gates", "per_clifford", "method", "duration_ns",
                  "mechanism", "coupler", "leakage", "simultaneous", "coherence_limit_reported",
                  "coherence_limit_error", "coherence_limit_basis", "error_over_limit", "notes"]
    for _, r in tables["gates"].iterrows():
        add(r, "err1q" if r["kind"] == "single" else "err2q", r["error_per_gate"], gate_extra)

    ro_extra = ["qubits", "fidelity", "definition", "uncertainty", "n_qubits", "duration_ns", "method", "amplifier",
                "multiplexed", "qnd_fidelity", "notes"]
    for _, r in tables["readout"].iterrows():
        add(r, "ro_err", r["error"], ro_extra)

    res_extra = ["id", "geometry", "frequency_GHz", "Qi_low_power", "n_photon_low", "Qi_high_power", "Qc",
                 "tls_loss", "center_width_um", "gap_um", "n_resonators", "temperature_mK", "fit_method", "notes",
                 "p_ms", "p_sa", "p_ma", "p_surface", "p_surface_total", "p_bulk", "p_junction", "p_interface_thickness_nm", "p_interface_permittivity", "p_definition", "p_method", "p_source"]
    for _, r in tables["resonators"].iterrows():
        f = _clean(r.get("frequency_GHz"))
        add(r, "Qi_low", r["Qi_low_power"], res_extra, f=f)
        add(r, "Qi_high", r["Qi_high_power"], res_extra, f=f)
        add(r, "tls_loss", r["tls_loss"], res_extra, f=f)

    lt_extra = ["interface", "material", "condition", "regime", "uncertainty", "interface_thickness_nm",
                "interface_permittivity", "normalization", "method", "n_devices", "temperature_mK", "notes"]
    for _, r in tables.get("loss_tangents", pd.DataFrame()).iterrows():
        add(r, "tan_delta", r["value"], lt_extra)
    return devices, points


def _dump_lines(items: list[dict], path: Path) -> None:
    with path.open("w") as fh:
        fh.write("[\n")
        fh.write(",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in items))
        fh.write("\n]\n")


def write(tables: dict[str, pd.DataFrame], out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    devices, points = export(tables)
    paths = [out / "devices.json", out / "points.json"]
    _dump_lines(devices, paths[0])
    _dump_lines(points, paths[1])
    return paths
