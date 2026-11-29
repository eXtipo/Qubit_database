# Qubit_database

A curated, version-controlled database of superconducting-qubit performance from the
experimental literature: coherence (T1, T2*, T2 echo, T2 CPMG, Tφ), single- and
two-qubit gate fidelities, readout fidelities and resonator internal Q, tagged with
qubit type, materials, fabrication and packaging. It is in the spirit of the "state of play"
figure (Kjaergaard et al., *Annu. Rev. CMP* 2020), with many more data points and
the metadata needed to ask *why*.

## How it works

```
data/papers/<key>.yaml      ← source of truth: one hand-checked file per paper
data/queue.yaml             ← reading list (e.g. imported from Zotero)
        │  qubitdb validate / build
        ▼
build/*.csv, *.parquet      ← flat pandas tables (generated, not committed)
        │  qubitdb plot
        ▼
figures/*.png               ← matplotlib figures (generated)
```

* **YAML in git** is the store. Every number records *where it came from*
  (table / text / figure + location) and every paper records who extracted it and whether a
  human has verified it. Changes are reviewable diffs.
* **Schema validation** (`qubitdb/schema.py`, pydantic) rejects unknown fields, bad units and
  dangling references. Categorical fields use **controlled vocabularies**
  (`qubitdb/vocab.yaml`), with aliases: "tantalum", "alpha-Ta" → `Ta`; "Xmon" → `transmon`.
  Use `other:<text>` when nothing fits.
* **Derived quantities** are computed at build time, never typed in. See below.

## Quick start

```bash
pip install -e ".[parquet,dev]"
```

```bash
qubitdb validate
```

```bash
qubitdb stats
```

```bash
qubitdb plot all --out figures
```

In Python:

```python
from qubitdb import load_tables, plots

t = load_tables()                     # dict of DataFrames
q = t["qubits"]                       # one headline row per qubit entry
q.query("base_metal == 'Ta' and substrate == 'sapphire'")[["label", "T1_us", "Q"]]
fig = plots.compare(q, y="Q", by="junction_style")
fig.savefig("q_by_junction.pdf")
```

## Tables

| table | one row per | notable columns |
|---|---|---|
| `papers` | paper | year, journal, doi, arxiv, purpose, verified |
| `qubits` | qubit entry (headline) | T1_us, T2_star_us, T2_echo_us, T2_CPMG_us, T2_us, Tphi_echo_us, **Q**, T2_over_2T1, `*_stat`, frequency, materials…, env_… |
| `qubits_by_stat` | qubit entry × statistic | same, all from numbers sharing one statistic |
| `coherence` | reported coherence number | quantity, value_us, stat, uncertainty, source |
| `gates` | gate entry | kind, name, fidelity, error, **error_per_gate**, duration_ns, **coherence_limit_error**, error_over_limit |
| `readout` | readout entry | fidelity, definition, **assignment_error**, duration_ns, amplifier |
| `resonators` | resonator entry | Qi_low_power, Qi_high_power, geometry, w/gap, materials… |

Every table carries the paper/device context plus all `materials` and `env_*` columns, so
you can filter or group by substrate, metal, deposition, etch, junction style and so on.

### Statistics and "headline" values

Papers report best, median, mean or typical values, and often more than one of them.
Each number is stored with its `stat`. The `qubits` table picks, **per column**, the
highest-priority statistic available (best > single > typical > mean > median > worst),
and records the choice in `T1_us_stat`, `T2_us_stat` and so on. Derived quantities such as Tφ
are only computed from numbers that share a statistic (see `qubits_by_stat`). To favour
typical over champion values, use `build_tables(records, priority=[...])`.

### Derived quantities (`qubitdb/derive.py`)

* **Q = 2π f₀₁ T1.** This removes the trivial frequency scaling, so a 160 MHz fluxonium
  and a 5 GHz transmon can be compared.
* **Tφ:** 1/Tφ = 1/T2 − 1/(2T1), from echo (`Tphi_echo_us`) or Ramsey (`Tphi_ramsey_us`).
* **Error per physical gate:** single-qubit Clifford errors are divided by 1.875. Two-qubit
  per-Clifford numbers are not converted.
* **Coherence-limited gate error:** for each qubit, a Pauli-twirled T1/T2 channel over the
  gate duration, F_p = (1 + e^(−t/T1) + 2e^(−t/T2))/4; then
  ε = d/(d+1)·(1 − ΠF_p). This reduces to t/3·(1/T1 + 1/Tφ) for one qubit and
  4t/(5T1) for two T1-limited qubits. It uses the gate's qubits' T1 and T2, with Hahn echo
  preferred, then Ramsey, then T1-only. `error_over_limit` ≈ 1 means coherence-limited.
  This is an idle-noise estimate: it ignores frequency excursions during flux-pulsed gates.
* **Readout `assignment_error`** = [P(0|1)+P(1|0)]/2. Fidelities reported as
  1 − P(0|1) − P(1|0) (`definition: total`) are converted.

## Figures (`qubitdb plot <name>`)

| name | what |
|---|---|
| `state_of_play` | best-reported T1 and T2 vs year, by qubit type |
| `q_vs_year` | Q = 2πfT1 vs year |
| `t1_vs_frequency` | T1 vs f₀₁ (log–log) with constant-Q lines |
| `gate_error_vs_year` | single- and two-qubit error per gate vs year |
| `gate_vs_coherence_limit` | measured gate error vs coherence-limited error |
| `readout_vs_year` | readout assignment error vs year |
| `resonator_qi` | low-power resonator Qi vs year, by base metal |
| `q_by_metal`, `q_by_substrate` | strip plots of Q grouped by material |

`plots.compare(df, y=..., by=...)` makes the same strip plot for any column.

## Adding papers

```bash
qubitdb new 2003.00024
```

This accepts an arXiv id or DOI. It drafts `data/papers/<key>.yaml` from arXiv and Crossref
metadata and downloads the LaTeX source to `cache/sources/<id>/`. Fill in `devices`
following **[docs/extraction_guide.md](docs/extraction_guide.md)**, then run `qubitdb validate`.
`templates/paper_template.yaml` shows every field.

Zotero: export the collection as BibTeX or CSL-JSON, then:

```bash
qubitdb queue import my_library.bib
```

```bash
qubitdb queue list --status todo
```

Finding new papers (arXiv quant-ph / supr-con keyword search, skipping papers already in
the database or the queue):

```bash
qubitdb candidates --since 2026-01-01
```

## Tests

```bash
pytest
```
