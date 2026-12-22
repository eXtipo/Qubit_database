# Extraction guide

Conventions for turning a paper into `data/papers/<key>.yaml`. The aim is that two people,
or a person and Claude, extracting the same paper produce the same record.

## Workflow

1. Run `qubitdb new <arxiv-id or DOI>`. It drafts the paper block and fetches the LaTeX source.
   * If the paper is published, check that `year`, `journal`, `doi` and `publication_date`
     are the published version's. The arXiv-only fallback sets `year` to the arXiv year.
   * Rename the key if the auto key is unhelpful. The file name must match `paper.key`.
2. Find the numbers.
   * **Look in tables first**, including supplementary ones, which are often images or PDFs in
     the source. Then the text, then figure legends.
   * **Read values off plots only as a last resort**, with `source.kind: figure` and a `note`
     on the precision.
3. Fill `devices`, then run `qubitdb validate`.
4. Write a short `extraction.notes`: what was transcribed, what was skipped, and any
   interpretation you made.
5. When a human has checked the numbers against the paper, set `extraction.verified: true`
   and `verified_by`.

## Rules

* **Never invent or interpolate.** If a value isn't stated, leave the field out. If a paper
  gives only a range ("T1 between 20 and 40 µs"), use `range_us` without `value_us`.
* **Units are fixed by field suffix:** µs, GHz, MHz, ns, mK, nm. Fidelities are fractions
  (0.9976), not percent and not error.
* **Use `stat` honestly:**
  * `single`: the only value for a single device or measurement
  * `best`: champion, or maximum over time (e.g. "peak T1")
  * `mean` / `median`: over qubits or over time (set `time_averaged: true` and
    `duration_h` for time series)
  * `typical`: "typically ~X" or an unspecified table value
* **One device = one materials/process recipe.** If two samples differ in substrate, metal,
  etch, treatment or junction process, make separate devices, even if there is one qubit
  each. Packaging differences that the paper flags per qubit go in qubit `notes`.
* **Qubit entries:**
  * One per physical qubit when per-qubit numbers are given.
  * For a processor that only gives statistics, use one summary entry (`id: all`) with
    `n_qubits: N` and `stat: median`, etc.
  * Repeated cool-downs of the same qubit, if the paper reports them separately, get
    separate entries (e.g. `11a`, `11b`).
  * Couplers are not qubits; mention them in the device description.
* **T2:**
  * `T2_star` is Ramsey, `T2_echo` is a single Hahn echo, `T2_CPMG` is multi-pulse
    (give `n_pulses` if stated).
  * Only enter `Tphi` if the paper reports it, and say which T2 it came from (`tphi_from`).
  * Our own Tφ is derived automatically.
* **Gates:**
  * `fidelity` is the average gate fidelity per physical gate.
  * If the paper quotes per-Clifford error, set `per_clifford: true`.
  * `name: average_1q` is the paper's average over its physical single-qubit gate set.
  * For two-qubit IRB "interaction fidelity" (with virtual-Z), say so in `notes`.
  * Record `duration_ns` whenever stated. It drives the coherence-limit comparison.
  * Put the paper's own coherence- or T1-limited error in `coherence_limit_reported`
    (as an error).
  * For simultaneous vs isolated RB, enter both, with `simultaneous` set.
* **Readout:**
  * Check the paper's fidelity definition: `assignment` = 1 − [P(0|1)+P(1|0)]/2;
    `total` = 1 − P(0|1) − P(1|0).
  * If only an assignment matrix is given, compute the assignment fidelity and say so in
    `notes`.
* **Resonators:**
  * `Qi_low_power` is at ~single-photon power; give `n_photon_low` if stated.
  * Give `center_width_um` / `gap_um` when stated.
  * `tls_loss` is the device-level product F·tan δ (e.g. from a fit of f_r(T)), not a
    material loss tangent.
* **Participation** (`qubits[].participation`, `resonators[].participation`): the electric-field
  energy participation the paper states for that mode (usually from simulation).
  * Give per-interface `p_ms` / `p_sa` / `p_ma` when stated; use `p_surface` only when the paper
    gives a single total. `p_bulk` is the substrate, `p_junction` the junction region.
  * Always record `interface_thickness_nm` and `interface_permittivity` when stated (surface
    participations scale with both), and say how it was obtained in `method`.
  * If several geometries share one fitted loss, enter each geometry as its own resonator or
    qubit entry so participation and loss stay paired. A resonator entry may carry only
    `tls_loss` (= 1/Q_TLS,0) when the paper gives Q_TLS,0 per geometry but no Qi.
  * Never compute participations yourself from widths and gaps; enter only stated values.
* **Loss tangents** (`devices[].loss_tangents`): intrinsic tan δ of a material or interface,
  usually fitted across devices with different participation ratios.
  * `interface`: `metal_air`, `substrate_air`, `metal_substrate`, `bulk_substrate`,
    `surface_combined` (one apparent surface loss tangent), `junction_barrier`,
    `deposited_dielectric`, `bulk_material` (a bulk specimen of a non-substrate material, e.g. an oxide powder in a
    cavity), `device_effective` (an effective tan δ of a whole qubit or
    capacitor inferred from T1, i.e. Q_cap⁻¹, not an interface property), or `other:<text>` for combinations (e.g.
    `other:metal_substrate + rescaled substrate_air`).
  * `material` names the lossy layer when the paper does (TaOx, hydrocarbons, sapphire).
  * `condition` is the surface treatment or process variant the value belongs to.
  * `regime`: `low_power_limit` for TLS loss extrapolated to zero power (Q_TLS,0, F·δ⁰);
    `single_photon` for values at ⟨n⟩ ≈ 1; `high_power`; otherwise `unspecified`.
  * Interface loss tangents only mean something with the assumed interface thickness and
    permittivity, so record `interface_thickness_nm` / `interface_permittivity` when stated.
    Put any rescaling (e.g. "× p_MA/p_MS") in `normalization`.
  * Enter bulk-substrate loss tangents from resonator or cavity measurements here too.
* **Frequencies:** `frequency_GHz` is f₀₁ at the operating point where the coherence was
  measured. If it's only inferable (e.g. from a reported Q), record it and say how in
  `source.note`.
* **Vocabulary misses:** if `validate` rejects a term, use the suggested canonical value, add
  an alias to `qubitdb/vocab.yaml`, or use `other:<text>`.

## Scope

**Include** experimental papers reporting measured coherence, gate, readout or resonator-Q
numbers for superconducting circuits.

**Skip** (mark `status: skip` in the queue with a reason):
* pure theory
* reviews (but mine their reference lists)
* papers whose numbers are only quoted from earlier work
