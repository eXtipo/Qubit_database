"""Matplotlib figures built from the tables in :mod:`qubitdb.build`.

Every function takes the ``tables`` dict (or a single DataFrame) and returns a
``matplotlib.figure.Figure``, so you can tweak or save it yourself::

    from qubitdb import load_tables, plots
    t = load_tables()
    fig = plots.state_of_play(t)
    fig.savefig("sop.pdf")

Colours and marker shapes are fixed per category, so a qubit type, or a metal, looks
the same in every figure. Marker shape is the second cue, so a figure doesn't depend on colour alone.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

# Reference categorical palette (fixed order, validated for CVD on adjacent pairs).
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "h"]
OTHER_COLOR = "#8c8c8c"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"

# Fixed identity for the main qubit families; anything else folds into "other".
QUBIT_TYPE_ORDER = ["transmon", "fluxonium", "csfq", "flux", "cpb", "phase", "bosonic", "novel"]
QUBIT_TYPE_LABEL = {
    "transmon": "Transmon", "fluxonium": "Fluxonium", "csfq": "C-shunt flux",
    "flux": "Flux", "cpb": "Charge (CPB)", "phase": "Phase",
    "bosonic": "Bosonic encodings", "novel": "Protected / novel", "other": "Other",
}
_NOVEL = {"zero_pi", "bifluxon", "unimon", "kite", "quarton", "cos2phi", "gatemon"}


def qubit_family(t: str | None) -> str:
    if t is None or (isinstance(t, float) and math.isnan(t)):
        return "other"
    if ";" in t:  # gates between different qubit types
        return "other"
    if t.startswith("bosonic") or t == "dual_rail":
        return "bosonic"
    if t in _NOVEL:
        return "novel"
    return t if t in QUBIT_TYPE_ORDER else "other"


def _style(ax, xlabel=None, ylabel=None, logy=True, logx=False):
    if logy:
        ax.set_yscale("log")
    if logx:
        ax.set_xscale("log")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT_2)
        ax.spines[side].set_linewidth(0.8)
    ax.tick_params(colors=TEXT_2, labelcolor=TEXT, which="both", width=0.8)
    ax.grid(True, which="major", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if xlabel:
        ax.set_xlabel(xlabel, color=TEXT)
    if ylabel:
        ax.set_ylabel(ylabel, color=TEXT)


def _categories(values: Iterable, order: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """Assign (colour, marker) in fixed order. More than 8 categories fold into 'other'."""
    present = [v for v in pd.unique(pd.Series(list(values)).dropna())]
    if order:
        present = [v for v in order if v in present] + sorted(v for v in present if v not in order)
    style = {}
    for i, v in enumerate(present):
        if v == "other" or i >= len(PALETTE):
            style[v] = (OTHER_COLOR, "o")
        else:
            style[v] = (PALETTE[i], MARKERS[i])
    return style


def _fixed_qubit_styles():
    return {fam: (PALETTE[i], MARKERS[i]) for i, fam in enumerate(QUBIT_TYPE_ORDER)} | {
        "other": (OTHER_COLOR, "o")
    }


def _scatter(ax, df, x, y, cat_col, styles, labels=None, hollow=None, size=42):
    for cat, (color, marker) in styles.items():
        sub = df[df[cat_col] == cat]
        if sub.empty:
            continue
        filled = sub if hollow is None else sub[~hollow.loc[sub.index]]
        empty = None if hollow is None else sub[hollow.loc[sub.index]]
        ax.scatter(filled[x], filled[y], s=size, marker=marker, color=color,
                   edgecolor="white", linewidth=0.8, zorder=3,
                   label=(labels or {}).get(cat, cat))
        if empty is not None and not empty.empty:
            ax.scatter(empty[x], empty[y], s=size, marker=marker, facecolor="none",
                       edgecolor=color, linewidth=1.2, zorder=3)


def _legend(fig_or_ax, styles, labels=None, title=None, extra=None, **kw):
    handles = [
        Line2D([], [], linestyle="", marker=m, color=c, markeredgecolor="white",
               markersize=7, label=(labels or {}).get(k, k))
        for k, (c, m) in styles.items()
    ] + (extra or [])
    leg = fig_or_ax.legend(handles=handles, title=title, frameon=False,
                           labelcolor=TEXT, **kw)
    if title:
        leg.get_title().set_color(TEXT_2)
    return leg


def _jitter_year(years: pd.Series, width=0.25, seed=0) -> pd.Series:
    rng = np.random.default_rng(seed)
    return years + rng.uniform(-width, width, len(years))


def _annotate(ax, df, x, y, max_labels=12, best="max", dy=3):
    """Label one point per paper (its best ``y``), for at most ``max_labels`` papers."""
    if df.empty:
        return
    pick = df.loc[df.groupby("paper_key")[y].idxmax() if best == "max" else df.groupby("paper_key")[y].idxmin()]
    pick = pick.nlargest(max_labels, y) if best == "max" else pick.nsmallest(max_labels, y)
    for _, r in pick.iterrows():
        ax.annotate(r["label"], (r[x], r[y]), xytext=(4, dy), textcoords="offset points",
                    fontsize=7, color=TEXT_2)


def _year_axis(ax, min_span=4):
    lo, hi = ax.get_xlim()
    if hi - lo < min_span:
        mid = (lo + hi) / 2
        ax.set_xlim(mid - min_span / 2, mid + min_span / 2)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))


def _headline(qubits: pd.DataFrame) -> pd.DataFrame:
    return qubits.copy()  # the ``qubits`` table already holds one headline row per qubit entry


# --------------------------------------------------------------------------- figures
def state_of_play(tables, quantities=("T1_us", "T2_us"), label_points=True, year_col="year"):
    """Best-reported coherence times vs year, one panel per quantity (log scale)."""
    q = _headline(tables["qubits"])
    q["family"] = q.qubit_type.map(qubit_family)
    q["x"] = _jitter_year(q[year_col].astype(float))
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(q.family)}
    names = {"T1_us": "$T_1$", "T2_us": "$T_2$ (echo, else Ramsey)", "T2_echo_us": "$T_{2,echo}$",
             "T2_star_us": "$T_2^*$", "T2_CPMG_us": "$T_{2,CPMG}$", "Tphi_echo_us": r"$T_\phi$ (echo)"}
    fig, axes = plt.subplots(1, len(quantities), figsize=(5.2 * len(quantities), 4.2),
                             sharex=True, sharey=True, squeeze=False, constrained_layout=True)
    for ax, col in zip(axes[0], quantities):
        sub = q.dropna(subset=[col])
        _scatter(ax, sub, "x", col, "family", styles)
        if label_points:
            _annotate(ax, sub, "x", col)
        _style(ax, "Year", "Time (µs)" if ax is axes[0][0] else None)
        _year_axis(ax)
        ax.set_title(names.get(col, col), color=TEXT, loc="left")
    _legend(fig, styles, QUBIT_TYPE_LABEL, loc="outside right upper")
    return fig


def quality_factor_vs_year(tables, label_points=True):
    """Q = 2π f T1 vs year: removes the trivial frequency dependence of T1."""
    q = _headline(tables["qubits"]).dropna(subset=["Q"])
    q["family"] = q.qubit_type.map(qubit_family)
    q["x"] = _jitter_year(q.year.astype(float))
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(q.family)}
    fig, ax = plt.subplots(figsize=(6.4, 4.2), constrained_layout=True)
    _scatter(ax, q, "x", "Q", "family", styles)
    if label_points:
        _annotate(ax, q, "x", "Q")
    _style(ax, "Year", r"$Q = 2\pi f\,T_1$")
    _year_axis(ax)
    _legend(fig, styles, QUBIT_TYPE_LABEL, loc="outside right upper")
    return fig


def t1_vs_frequency(tables, q_lines=(1e5, 1e6, 1e7, 1e8), label_points=True):
    """T1 vs qubit frequency on log–log axes with lines of constant Q."""
    q = _headline(tables["qubits"]).dropna(subset=["T1_us", "frequency_GHz"])
    q["family"] = q.qubit_type.map(qubit_family)
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(q.family)}
    fig, ax = plt.subplots(figsize=(6.4, 4.6), constrained_layout=True)
    f = np.logspace(np.log10(max(q.frequency_GHz.min() / 2, 1e-2)),
                    np.log10(q.frequency_GHz.max() * 2), 50)
    for Q in q_lines:
        t1 = Q / (2 * np.pi * f * 1e9) * 1e6
        ax.plot(f, t1, color=TEXT_2, lw=0.8, ls="--", zorder=1)
        ax.annotate(f"Q = 10$^{{{int(np.log10(Q))}}}$", (f[-1], t1[-1]), fontsize=7,
                    color=TEXT_2, xytext=(2, 0), textcoords="offset points", va="center")
    _scatter(ax, q, "frequency_GHz", "T1_us", "family", styles)
    if label_points:
        _annotate(ax, q, "frequency_GHz", "T1_us")
    ymin, ymax = q.T1_us.min(), q.T1_us.max()
    ax.set_ylim(ymin / 3, ymax * 3)
    _style(ax, "Qubit frequency $f_{01}$ (GHz)", "$T_1$ (µs)", logx=True)
    _legend(fig, styles, QUBIT_TYPE_LABEL, loc="outside right upper")
    return fig


def gate_error_vs_year(tables, label_points=True):
    """Error per physical gate vs year; single- and two-qubit gates side by side."""
    g = tables["gates"].dropna(subset=["error_per_gate"]).copy()
    g["family"] = g.qubit_type.map(qubit_family)
    g["x"] = _jitter_year(g.year.astype(float))
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(g.family)}
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.2), sharex=True, sharey=True, constrained_layout=True)
    summary = ~g.stat.isin(["best", "single"])
    for ax, kind, title in zip(axes, ["single", "two"], ["Single-qubit gates", "Two-qubit gates"]):
        sub = g[g.kind == kind]
        _scatter(ax, sub, "x", "error_per_gate", "family", styles, hollow=summary)
        if label_points:
            _annotate(ax, sub, "x", "error_per_gate", best="min", dy=-9)
        _style(ax, "Year", "Average error per gate" if kind == "single" else None)
        _year_axis(ax)
        ax.set_title(title, color=TEXT, loc="left")
    extra = [Line2D([], [], linestyle="", marker="o", markerfacecolor="none", markeredgecolor=TEXT_2,
                    label="median / mean / typical")] if summary.any() else []
    _legend(fig, styles, QUBIT_TYPE_LABEL, extra=extra, loc="outside right upper")
    return fig


def gate_error_vs_coherence_limit(tables):
    """Measured error vs the error coherence alone would allow (y = x is coherence-limited)."""
    g = tables["gates"].dropna(subset=["error_per_gate", "coherence_limit_error"]).copy()
    g["family"] = g.qubit_type.map(qubit_family)
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(g.family)}
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.6), constrained_layout=True)
    for ax, kind, title in zip(axes, ["single", "two"], ["Single-qubit gates", "Two-qubit gates"]):
        sub = g[g.kind == kind]
        if not sub.empty:
            lo = min(sub.error_per_gate.min(), sub.coherence_limit_error.min()) / 3
            hi = max(sub.error_per_gate.max(), sub.coherence_limit_error.max()) * 3
            ref = np.array([lo, hi])
            ax.plot(ref, ref, color=TEXT_2, lw=0.8, ls="--", zorder=1)
            ax.annotate("coherence-limited", (ref[1], ref[1]), fontsize=7, color=TEXT_2,
                        ha="right", va="bottom", xytext=(-4, 4), textcoords="offset points",
                        rotation=45, rotation_mode="anchor")
            ax.set_xlim(lo, hi)
            ax.set_ylim(lo, hi)
            _scatter(ax, sub, "coherence_limit_error", "error_per_gate", "family", styles)
            _annotate(ax, sub, "coherence_limit_error", "error_per_gate", best="min")
        _style(ax, "Coherence-limited error", "Measured error per gate", logx=True)
        ax.set_title(title, color=TEXT, loc="left")
    _legend(fig, styles, QUBIT_TYPE_LABEL, loc="outside right upper")
    return fig


def readout_error_vs_year(tables, label_points=True):
    r = tables["readout"].dropna(subset=["assignment_error"]).copy()
    r["family"] = r.qubit_type.map(qubit_family)
    r["x"] = _jitter_year(r.year.astype(float))
    styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(r.family)}
    fig, ax = plt.subplots(figsize=(6.4, 4.2), constrained_layout=True)
    _scatter(ax, r, "x", "assignment_error", "family", styles)
    if label_points:
        _annotate(ax, r, "x", "assignment_error", best="min")
    _style(ax, "Year", "Readout assignment error  [P(0|1)+P(1|0)]/2")
    _year_axis(ax)
    _legend(fig, styles, QUBIT_TYPE_LABEL, loc="outside right upper")
    return fig


def resonator_qi(tables, by="base_metal", x="year", label_points=True):
    """Low-power (≈single-photon) internal Q of resonators, coloured by ``by``."""
    r = tables["resonators"].dropna(subset=["Qi_low_power"]).copy()
    r[by] = r[by].fillna("unknown")
    styles = _categories(r[by])
    if x == "year":
        r["x"] = _jitter_year(r.year.astype(float))
    else:
        r["x"] = r[x]
    fig, ax = plt.subplots(figsize=(6.4, 4.2), constrained_layout=True)
    _scatter(ax, r, "x", "Qi_low_power", by, styles)
    if label_points:
        _annotate(ax, r, "x", "Qi_low_power")
    _style(ax, "Year" if x == "year" else x, "Low-power internal $Q_i$")
    if x == "year":
        _year_axis(ax)
    _legend(fig, styles, title=by.replace("_", " "), loc="outside right upper")
    return fig


def compare(df: pd.DataFrame, y="Q", by="base_metal", hue="qubit_type", logy=True,
            min_count=1, title=None):
    """Strip plot of ``y`` grouped by a materials/fab column, e.g. Q by base metal.

    ``df`` is usually ``tables["qubits"]``, e.g. ``compare(t["qubits"], y="T1_us", by="substrate")``.
    """
    d = df.dropna(subset=[y]).copy()
    d[by] = d[by].fillna("unknown")
    counts = d[by].value_counts()
    groups = [g for g in counts.index if counts[g] >= min_count]
    d = d[d[by].isin(groups)]
    groups = sorted(groups, key=lambda g: -d.loc[d[by] == g, y].median())
    if hue == "qubit_type":
        d["_hue"] = d.qubit_type.map(qubit_family)
        styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(d._hue)}
        labels = QUBIT_TYPE_LABEL
    else:
        d["_hue"] = d[hue].fillna("unknown")
        styles, labels = _categories(d._hue), None
    pos = {g: i for i, g in enumerate(groups)}
    rng = np.random.default_rng(1)
    d["_x"] = d[by].map(pos) + rng.uniform(-0.18, 0.18, len(d))
    fig, ax = plt.subplots(figsize=(max(4.5, 1.1 * len(groups) + 2.5), 4.2), constrained_layout=True)
    for g, i in pos.items():
        med = d.loc[d[by] == g, y].median()
        ax.plot([i - 0.3, i + 0.3], [med, med], color=TEXT, lw=2, solid_capstyle="round", zorder=2)
    _scatter(ax, d, "_x", y, "_hue", styles, labels=labels)
    ax.set_xticks(range(len(groups)), [f"{g}\n(n={counts[g]})" for g in groups])
    _style(ax, by.replace("_", " "), y, logy=logy)
    ax.grid(False, axis="x")
    if title:
        ax.set_title(title, color=TEXT, loc="left")
    median = Line2D([], [], color=TEXT, lw=2, label="median")
    _legend(fig, styles, labels, extra=[median], loc="outside right upper")
    return fig


FIGURES = {
    "state_of_play": state_of_play,
    "q_vs_year": quality_factor_vs_year,
    "t1_vs_frequency": t1_vs_frequency,
    "gate_error_vs_year": gate_error_vs_year,
    "gate_vs_coherence_limit": gate_error_vs_coherence_limit,
    "readout_vs_year": readout_error_vs_year,
    "resonator_qi": resonator_qi,
    "q_by_metal": lambda t: compare(t["qubits"], y="Q", by="base_metal",
                                    title=r"$Q = 2\pi f T_1$ by base metal"),
    "q_by_substrate": lambda t: compare(t["qubits"], y="Q", by="substrate",
                                        title=r"$Q = 2\pi f T_1$ by substrate"),
}
