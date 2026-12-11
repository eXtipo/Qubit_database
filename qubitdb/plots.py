"""Matplotlib figures built from the tables in :mod:`qubitdb.build`.

Every function takes the ``tables`` dict (or a single DataFrame) and returns a
``matplotlib.figure.Figure``, so you can tweak or save it yourself::

    from qubitdb import load_tables, plots
    t = load_tables()
    fig = plots.state_of_play(t, time_basis="arxiv")
    fig.savefig("sop.pdf")

Time axes
---------
Every quantity can be plotted against time. ``time_basis`` selects the date used:

* ``"published"`` (default): journal publication date; arXiv date if unpublished
* ``"arxiv"``: first arXiv submission date, else the publication date

Dates are fractional years. Papers with only a year are spread randomly within that
year (seeded, so figures are reproducible). Figures that are not time series
themselves (T1 vs frequency, gate error vs coherence limit, materials strip plots)
either take ``color_by_time=True`` or have a ``*_vs_time`` companion. Use
:func:`vs_time` to plot any column of any table against time.

Colours and marker shapes are fixed per category, so a qubit type, or a metal, looks
the same in every figure. Marker shape is the second cue, so a figure doesn't depend on colour alone.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import matplotlib.patheffects as pe
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

# Reference categorical palette (fixed order, validated for CVD on adjacent pairs).
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "h"]
OTHER_COLOR = "#8c8c8c"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
# Sequential single-hue ramp (blue 250 -> 700) for colour-by-time; light = older.
TIME_CMAP = LinearSegmentedColormap.from_list(
    "qubitdb_time", ["#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96", "#0e3d7e"])

TIME_BASES = ("published", "arxiv")
TIME_LABEL = {"published": "Publication date", "arxiv": "arXiv submission date"}

# Fixed identity for the main qubit families; anything else folds into "other".
QUBIT_TYPE_ORDER = ["transmon", "fluxonium", "csfq", "flux", "cpb", "phase", "bosonic", "novel"]
QUBIT_TYPE_LABEL = {
    "transmon": "Transmon", "fluxonium": "Fluxonium", "csfq": "C-shunt flux",
    "flux": "Flux", "cpb": "Charge (CPB)", "phase": "Phase",
    "bosonic": "Bosonic encodings", "novel": "Protected / novel", "other": "Other",
}
_NOVEL = {"zero_pi", "bifluxon", "unimon", "kite", "quarton", "cos2phi", "gatemon"}

COLUMN_LABEL = {
    "T1_us": "$T_1$ (µs)", "T2_us": "$T_2$, echo else Ramsey (µs)", "T2_echo_us": "$T_{2,echo}$ (µs)",
    "T2_star_us": "$T_2^*$ (µs)", "T2_CPMG_us": "$T_{2,CPMG}$ (µs)", "Tphi_echo_us": r"$T_\phi$ from echo (µs)",
    "Tphi_ramsey_us": r"$T_\phi$ from Ramsey (µs)", "Q": r"$Q = 2\pi f\,T_1$", "Q_T2": r"$2\pi f\,T_2$",
    "T2_over_2T1": "$T_2 / 2T_1$", "frequency_GHz": "$f_{01}$ (GHz)", "anharmonicity_MHz": "Anharmonicity (MHz)",
    "error_per_gate": "Average error per gate", "error_over_limit": "Error / coherence limit",
    "coherence_limit_error": "Coherence-limited error", "assignment_error": "Readout assignment error",
    "duration_ns": "Duration (ns)", "Qi_low_power": "Low-power internal $Q_i$",
    "Qi_high_power": "High-power internal $Q_i$", "fidelity": "Fidelity",
}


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


# --------------------------------------------------------------------------- helpers
def time_values(df: pd.DataFrame, basis: str = "published", seed: int = 0) -> pd.Series:
    """Fractional-year time coordinate for each row (see module docstring)."""
    if basis not in TIME_BASES:
        raise ValueError(f"time_basis must be one of {TIME_BASES}")
    first, second = ("date_arxiv", "date_published") if basis == "arxiv" else ("date_published", "date_arxiv")
    t = df[first].astype(float)
    if basis == "published":
        # unpublished: arXiv date; published but exact date unknown: spread within the year
        t = t.fillna(df[second].astype(float).where(~df["is_published"].astype(bool)))
    else:
        t = t.fillna(df[second].astype(float))
    # Same date for many rows of one paper is fine; only spread year-only rows.
    missing = t.isna()
    if missing.any():
        rng = np.random.default_rng(seed)
        t[missing] = df.loc[missing, "year"].astype(float) + rng.uniform(0.05, 0.95, missing.sum())
    return t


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


def _time_axis(ax, min_span=4):
    lo, hi = ax.get_xlim()
    if hi - lo < min_span:
        mid = (lo + hi) / 2
        ax.set_xlim(mid - min_span / 2, mid + min_span / 2)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=7, integer=True, steps=[1, 2, 5, 10]))


def _categories(values: Iterable, order: list[str] | None = None) -> dict[str, tuple[str, str]]:
    """Assign (colour, marker) in fixed order. More than 8 categories fold into grey."""
    present = [v for v in pd.unique(pd.Series(list(values)).dropna())]
    if order:
        present = [v for v in order if v in present] + sorted(v for v in present if v not in order)
    else:
        present = sorted(present, key=lambda v: (v in ("unknown", "other"), str(v)))
    style = {}
    for i, v in enumerate(present):
        if v in ("other", "unknown") or i >= len(PALETTE):
            style[v] = (OTHER_COLOR, "o")
        else:
            style[v] = (PALETTE[i], MARKERS[i])
    return style


def _fixed_qubit_styles():
    return {fam: (PALETTE[i], MARKERS[i]) for i, fam in enumerate(QUBIT_TYPE_ORDER)} | {
        "other": (OTHER_COLOR, "o")
    }


def _hue(df: pd.DataFrame, by: str):
    """Return (category Series, styles, labels) for colouring by ``by``."""
    if by in ("qubit_type", "family"):
        cat = df.qubit_type.map(qubit_family)
        styles = {k: v for k, v in _fixed_qubit_styles().items() if k in set(cat)}
        return cat, styles, QUBIT_TYPE_LABEL
    cat = df[by].fillna("unknown").astype(str)
    return cat, _categories(cat), None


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


_LABEL_GID = "qubitdb-point-label"


def declutter(fig) -> int:
    """Final pass before saving: keep point labels readable.

    Layout can change after ``_annotate`` runs (legends, constrained layout), so call this
    right before ``savefig``. Labels are visited in priority order; each one tries a few
    placements around its point (right/left, above/below) and is dropped only if none fits
    inside its axes without overlapping a label already kept. Returns the number removed.
    """
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    pad = 2 * fig.dpi / 72
    removed = 0
    for ax in fig.axes:
        abox = ax.get_window_extent(renderer)
        placed: list[tuple[float, float, float, float]] = []
        for a in [t for t in ax.texts if t.get_gid() == _LABEL_GID]:
            dx, dy = a.xyann
            options = [(abs(dx), dy, "left"), (-abs(dx), dy, "right"),
                       (abs(dx), -9 if dy >= 0 else 3, "left"), (-abs(dx), -9 if dy >= 0 else 3, "right")]
            for ox, oy, ha in options:
                a.xyann = (ox, oy)
                a.set_ha(ha)
                bb = a.get_window_extent(renderer)
                box = (bb.x0 - pad, bb.y0 - pad, bb.x1 + pad, bb.y1 + pad)
                inside = (bb.x0 >= abox.x0 - 1 and bb.x1 <= abox.x1 + 1
                          and bb.y0 >= abox.y0 - 1 and bb.y1 <= abox.y1 + 1)
                if inside and all(box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]
                                  for b in placed):
                    placed.append(box)
                    break
            else:
                a.remove()
                removed += 1
    return removed


def _annotate(ax, df, x, y, max_labels=10, best="max", dy=3):
    """Label one point per paper (its best ``y``), best papers first, skipping overlapping labels.

    Labels are placed greedily in display coordinates; a label whose box would overlap one
    already placed is dropped, so dense regions stay readable.
    """
    df = df.dropna(subset=[y, x])
    if df.empty:
        return
    grp = df.groupby("paper_key")[y]
    pick = df.loc[grp.idxmax() if best == "max" else grp.idxmin()]
    pick = pick.sort_values(y, ascending=(best != "max"))
    fig = ax.figure
    fig.canvas.draw()  # finalise layout and limits so display coordinates are meaningful
    renderer = fig.canvas.get_renderer()
    pad = 4 * fig.dpi / 72
    placed: list[tuple[float, float, float, float]] = []
    seen: set[str] = set()
    n = 0
    for _, r in pick.iterrows():
        if n >= max_labels:
            break
        text = str(r["label"])
        if text in seen:
            continue
        a = ax.annotate(text, (r[x], r[y]), xytext=(4, dy), textcoords="offset points",
                        fontsize=7, color=TEXT, zorder=5, gid=_LABEL_GID,
                        path_effects=[pe.withStroke(linewidth=2.5, foreground="white", alpha=0.85)])
        a.set_in_layout(False)  # labels must not move the axes under constrained layout
        bb = a.get_window_extent(renderer)
        box = (bb.x0 - pad, bb.y0 - pad, bb.x1 + pad, bb.y1 + pad)
        if any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in placed):
            a.remove()
            continue
        placed.append(box)
        seen.add(text)
        n += 1


def _summary_mask(df):
    return ~df["stat"].isin(["best", "single"]) if "stat" in df else None


_SUMMARY_HANDLE = Line2D([], [], linestyle="", marker="o", markerfacecolor="none",
                         markeredgecolor=TEXT_2, label="median / mean / typical")


def _time_panel(ax, df, y, cat, styles, labels=None, time_basis="published", hollow=None,
                label_points=True, best="max", logy=True, ylabel=None):
    """Scatter ``y`` vs time on ``ax``. ``cat`` is a Series of category keys for ``styles``."""
    d = df.assign(_t=time_values(df, time_basis), _cat=cat).dropna(subset=[y])
    _scatter(ax, d, "_t", y, "_cat", styles, labels,
             hollow=None if hollow is None else hollow.reindex(d.index))
    _style(ax, TIME_LABEL[time_basis], ylabel if ylabel is not None else COLUMN_LABEL.get(y, y), logy=logy)
    _time_axis(ax)
    if label_points:
        _annotate(ax, d, "_t", y, best=best, dy=3 if best == "max" else -9)
    return d


# --------------------------------------------------------------------------- generic
def vs_time(df: pd.DataFrame, y: str, by: str = "qubit_type", time_basis="published", logy=True,
            ylabel=None, title=None, label_points=True, best="max", hollow_summaries=True, ax=None):
    """Plot any column ``y`` of any table against time, coloured by ``by``.

    Examples::

        vs_time(t["qubits"], "T2_echo_us", by="junction_style")
        vs_time(t["gates"].query("kind == 'two'"), "error_per_gate", by="mechanism", best="min")
        vs_time(t["resonators"], "Qi_low_power", by="substrate")
    """
    d = df.dropna(subset=[y])
    cat, styles, labels = _hue(d, by)
    fig = None
    if ax is None:
        fig, ax = plt.subplots(figsize=(6.6, 4.2), constrained_layout=True)
    hollow = _summary_mask(d) if hollow_summaries else None
    _time_panel(ax, d, y, cat, styles, labels, time_basis, hollow, label_points, best, logy, ylabel)
    if title:
        ax.set_title(title, color=TEXT, loc="left")
    extra = [_SUMMARY_HANDLE] if hollow is not None and hollow.any() else []
    _legend(fig or ax.figure, styles, labels, title=None if by in ("qubit_type", "family") else by.replace("_", " "),
            extra=extra, loc="outside right upper")
    return fig or ax.figure


# --------------------------------------------------------------------------- figures
def state_of_play(tables, quantities=("T1_us", "T2_us"), time_basis="published", label_points=True):
    """Best-reported coherence times vs time, one panel per quantity (log scale)."""
    q = tables["qubits"]
    cat, styles, labels = _hue(q, "qubit_type")
    fig, axes = plt.subplots(1, len(quantities), figsize=(5.2 * len(quantities), 4.2),
                             sharex=True, sharey=True, squeeze=False, constrained_layout=True)
    for ax, col in zip(axes[0], quantities):
        _time_panel(ax, q, col, cat, styles, labels, time_basis, label_points=label_points,
                    ylabel="Time (µs)" if ax is axes[0][0] else "")
        ax.set_title(COLUMN_LABEL.get(col, col).replace(" (µs)", ""), color=TEXT, loc="left")
    _legend(fig, styles, labels, loc="outside right upper")
    return fig


def quality_factor_vs_time(tables, time_basis="published", label_points=True):
    """Q = 2π f T1 vs time: removes the trivial frequency dependence of T1."""
    return vs_time(tables["qubits"], "Q", time_basis=time_basis, label_points=label_points)


def t1_vs_frequency(tables, q_lines=(1e5, 1e6, 1e7, 1e8), label_points=True,
                    color_by_time=False, time_basis="published"):
    """T1 vs qubit frequency (log–log) with lines of constant Q.

    ``color_by_time=True`` colours points by date (marker shape still encodes qubit type).
    """
    q = tables["qubits"].dropna(subset=["T1_us", "frequency_GHz"]).copy()
    cat, styles, labels = _hue(q, "qubit_type")
    q["_cat"] = cat
    fig, ax = plt.subplots(figsize=(6.8 if color_by_time else 6.4, 4.6), constrained_layout=True)
    f = np.logspace(np.log10(max(q.frequency_GHz.min() / 2, 1e-2)), np.log10(q.frequency_GHz.max() * 2), 50)
    for Q in q_lines:
        t1 = Q / (2 * np.pi * f * 1e9) * 1e6
        ax.plot(f, t1, color=TEXT_2, lw=0.8, ls="--", zorder=1)
        ax.annotate(f"Q = 10$^{{{int(np.log10(Q))}}}$", (f[-1], t1[-1]), fontsize=7,
                    color=TEXT_2, xytext=(2, 0), textcoords="offset points", va="center")
    if color_by_time:
        q["_t"] = time_values(q, time_basis)
        norm = Normalize(q._t.min() - 0.5, q._t.max() + 0.5)
        for c, (_, marker) in styles.items():
            sub = q[q._cat == c]
            sc = ax.scatter(sub.frequency_GHz, sub.T1_us, c=sub._t, cmap=TIME_CMAP, norm=norm, marker=marker,
                            s=42, edgecolor="white", linewidth=0.8, zorder=3)
        cb = fig.colorbar(sc, ax=ax, pad=0.02)
        cb.set_label(TIME_LABEL[time_basis], color=TEXT)
        cb.outline.set_visible(False)
        cb.ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        shape_styles = {k: (TEXT_2, m) for k, (_, m) in styles.items()}
        _legend(fig, shape_styles, labels, loc="outside right lower")
    else:
        _scatter(ax, q, "frequency_GHz", "T1_us", "_cat", styles)
        _legend(fig, styles, labels, loc="outside right upper")
    ax.set_ylim(q.T1_us.min() / 3, q.T1_us.max() * 3)
    _style(ax, "Qubit frequency $f_{01}$ (GHz)", "$T_1$ (µs)", logx=True)
    if label_points:
        _annotate(ax, q, "frequency_GHz", "T1_us")
    return fig


def gate_error_vs_time(tables, time_basis="published", label_points=True):
    """Error per physical gate vs time; single- and two-qubit gates side by side."""
    g = tables["gates"].dropna(subset=["error_per_gate"])
    cat, styles, labels = _hue(g, "qubit_type")
    hollow = _summary_mask(g)
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.2), sharex=True, sharey=True, constrained_layout=True)
    for ax, kind, title in zip(axes, ["single", "two"], ["Single-qubit gates", "Two-qubit gates"]):
        sub = g[g.kind == kind]
        _time_panel(ax, sub, "error_per_gate", cat.loc[sub.index], styles, labels, time_basis, hollow,
                    label_points, best="min", ylabel=None if kind == "single" else "")
        ax.set_title(title, color=TEXT, loc="left")
    _legend(fig, styles, labels, extra=[_SUMMARY_HANDLE] if hollow.any() else [], loc="outside right upper")
    return fig


def gate_error_vs_coherence_limit(tables, color_by_time=False, time_basis="published"):
    """Measured error vs the error coherence alone would allow (y = x is coherence-limited)."""
    g = tables["gates"].dropna(subset=["error_per_gate", "coherence_limit_error"]).copy()
    cat, styles, labels = _hue(g, "qubit_type")
    g["_cat"] = cat
    g["_t"] = time_values(g, time_basis)
    norm = Normalize(g._t.min() - 0.5, g._t.max() + 0.5) if len(g) else None
    fig, axes = plt.subplots(1, 2, figsize=(10.8, 4.6), constrained_layout=True)
    sc = None
    for ax, kind, title in zip(axes, ["single", "two"], ["Single-qubit gates", "Two-qubit gates"]):
        sub = g[g.kind == kind]
        if not sub.empty:
            lo = min(sub.error_per_gate.min(), sub.coherence_limit_error.min()) / 3
            hi = max(sub.error_per_gate.max(), sub.coherence_limit_error.max()) * 3
            ax.plot([lo, hi], [lo, hi], color=TEXT_2, lw=0.8, ls="--", zorder=1)
            ax.annotate("coherence-limited", (hi, hi), fontsize=7, color=TEXT_2, ha="right", va="bottom",
                        xytext=(-4, 4), textcoords="offset points", rotation=45, rotation_mode="anchor")
            ax.set_xlim(lo, hi)
            ax.set_ylim(lo, hi)
            if color_by_time:
                for c, (_, marker) in styles.items():
                    s = sub[sub._cat == c]
                    if len(s):
                        sc = ax.scatter(s.coherence_limit_error, s.error_per_gate, c=s._t, cmap=TIME_CMAP,
                                        norm=norm, marker=marker, s=42, edgecolor="white", linewidth=0.8, zorder=3)
            else:
                _scatter(ax, sub, "coherence_limit_error", "error_per_gate", "_cat", styles)
        _style(ax, "Coherence-limited error", "Measured error per gate", logx=True)
        if len(sub):
            _annotate(ax, sub, "coherence_limit_error", "error_per_gate", best="min")
        ax.set_title(title, color=TEXT, loc="left")
    if color_by_time and sc is not None:
        cb = fig.colorbar(sc, ax=axes, pad=0.02)
        cb.set_label(TIME_LABEL[time_basis], color=TEXT)
        cb.outline.set_visible(False)
        cb.ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        _legend(fig, {k: (TEXT_2, m) for k, (_, m) in styles.items()}, labels, loc="outside right lower")
    else:
        _legend(fig, styles, labels, loc="outside right upper")
    return fig


def gate_limit_ratio_vs_time(tables, time_basis="published", label_points=True):
    """Measured error ÷ coherence-limited error vs time (1 = coherence-limited)."""
    g = tables["gates"].dropna(subset=["error_over_limit"])
    cat, styles, labels = _hue(g, "qubit_type")
    fig, axes = plt.subplots(1, 2, figsize=(10.4, 4.2), sharex=True, sharey=True, constrained_layout=True)
    for ax, kind, title in zip(axes, ["single", "two"], ["Single-qubit gates", "Two-qubit gates"]):
        sub = g[g.kind == kind]
        _time_panel(ax, sub, "error_over_limit", cat.loc[sub.index], styles, labels, time_basis,
                    label_points=label_points, best="min", ylabel=None if kind == "single" else "")
        ax.axhline(1, color=TEXT_2, lw=0.8, ls="--", zorder=1)
        ax.set_title(title, color=TEXT, loc="left")
    _legend(fig, styles, labels, loc="outside right upper")
    return fig


def readout_error_vs_time(tables, time_basis="published", label_points=True):
    return vs_time(tables["readout"], "assignment_error", time_basis=time_basis, best="min",
                   label_points=label_points, ylabel="Readout assignment error  [P(0|1)+P(1|0)]/2")


def resonator_qi(tables, by="base_metal", time_basis="published", label_points=True):
    """Low-power (≈single-photon) internal Q of resonators vs time, coloured by ``by``."""
    return vs_time(tables["resonators"], "Qi_low_power", by=by, time_basis=time_basis,
                   label_points=label_points)


def compare(df: pd.DataFrame, y="Q", by="base_metal", hue="qubit_type", logy=True,
            min_count=1, title=None):
    """Strip plot of ``y`` grouped by a materials/fab column, e.g. Q by base metal.

    For the same comparison over time use ``vs_time(df, y, by=by)``.
    """
    d = df.dropna(subset=[y]).copy()
    d[by] = d[by].fillna("unknown")
    counts = d[by].value_counts()
    groups = [g for g in counts.index if counts[g] >= min_count]
    d = d[d[by].isin(groups)]
    groups = sorted(groups, key=lambda g: -d.loc[d[by] == g, y].median())
    d["_hue"], styles, labels = _hue(d, hue)
    pos = {g: i for i, g in enumerate(groups)}
    rng = np.random.default_rng(1)
    d["_x"] = d[by].map(pos) + rng.uniform(-0.18, 0.18, len(d))
    fig, ax = plt.subplots(figsize=(max(4.5, 1.1 * len(groups) + 2.5), 4.2), constrained_layout=True)
    for g, i in pos.items():
        med = d.loc[d[by] == g, y].median()
        ax.plot([i - 0.3, i + 0.3], [med, med], color=TEXT, lw=2, solid_capstyle="round", zorder=2)
    _scatter(ax, d, "_x", y, "_hue", styles, labels=labels)
    ax.set_xticks(range(len(groups)), [f"{g}\n(n={counts[g]})" for g in groups])
    _style(ax, by.replace("_", " "), COLUMN_LABEL.get(y, y), logy=logy)
    ax.grid(False, axis="x")
    if title:
        ax.set_title(title, color=TEXT, loc="left")
    median = Line2D([], [], color=TEXT, lw=2, label="median")
    _legend(fig, styles, labels, extra=[median], loc="outside right upper")
    return fig


# Backwards-compatible names
quality_factor_vs_year = quality_factor_vs_time
gate_error_vs_year = gate_error_vs_time
readout_error_vs_year = readout_error_vs_time

# name -> callable(tables, time_basis). Figures whose x-axis isn't time either colour by
# time or come with a *_vs_time / *_by_time companion.
FIGURES = {
    "state_of_play": lambda t, tb: state_of_play(t, time_basis=tb),
    "q_vs_time": lambda t, tb: quality_factor_vs_time(t, time_basis=tb),
    "t1_vs_frequency": lambda t, tb: t1_vs_frequency(t),
    "t1_vs_frequency_by_time": lambda t, tb: t1_vs_frequency(t, color_by_time=True, time_basis=tb),
    "gate_error_vs_time": lambda t, tb: gate_error_vs_time(t, time_basis=tb),
    "gate_vs_coherence_limit": lambda t, tb: gate_error_vs_coherence_limit(t),
    "gate_vs_coherence_limit_by_time": lambda t, tb: gate_error_vs_coherence_limit(
        t, color_by_time=True, time_basis=tb),
    "gate_limit_ratio_vs_time": lambda t, tb: gate_limit_ratio_vs_time(t, time_basis=tb),
    "readout_vs_time": lambda t, tb: readout_error_vs_time(t, time_basis=tb),
    "resonator_qi_vs_time": lambda t, tb: resonator_qi(t, time_basis=tb),
    "q_by_metal": lambda t, tb: compare(t["qubits"], y="Q", by="base_metal",
                                        title=r"$Q = 2\pi f T_1$ by base metal"),
    "q_by_metal_vs_time": lambda t, tb: vs_time(t["qubits"], "Q", by="base_metal", time_basis=tb,
                                                title=r"$Q = 2\pi f T_1$ by base metal"),
    "q_by_substrate": lambda t, tb: compare(t["qubits"], y="Q", by="substrate",
                                            title=r"$Q = 2\pi f T_1$ by substrate"),
    "q_by_substrate_vs_time": lambda t, tb: vs_time(t["qubits"], "Q", by="substrate", time_basis=tb,
                                                    title=r"$Q = 2\pi f T_1$ by substrate"),
}
