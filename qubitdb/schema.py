"""Pydantic schema for one paper record (``data/papers/<key>.yaml``).

Hierarchy::

    Record
    ├── paper        bibliographic info + extraction provenance
    └── devices[]    one chip / sample / fabrication run
        ├── materials, environment       shared by everything on the device
        ├── qubits[]      Hamiltonian params + coherence measurements
        ├── gates[]       single- and two-qubit gate fidelities
        ├── readout[]     readout fidelities
        ├── resonators[]  resonator internal quality factors
        └── loss_tangents[]  material / interface dielectric loss tangents (tan δ)

Units are fixed by field-name suffix: ``_GHz``, ``_MHz``, ``_us``, ``_ns``, ``_mK``, ``_nm``.
Fidelities are dimensionless in [0, 1] (average gate fidelity, not error, not percent).

If two devices differ in materials, make them separate ``devices`` entries; materials
are never overridden at the qubit level.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from . import vocab


def _vocab(category: str):
    def check(v):
        if isinstance(v, (list, tuple)):
            return [vocab.normalize(category, x) for x in v]
        return vocab.normalize(category, v)

    return BeforeValidator(check)


QubitType = Annotated[str, _vocab("qubit_type")]
Stat = Annotated[str, _vocab("stat")]
Substrate = Annotated[str, _vocab("substrate")]
Metal = Annotated[str, _vocab("metal")]
Deposition = Annotated[str, _vocab("deposition")]
Etch = Annotated[str, _vocab("etch")]
JunctionMaterial = Annotated[str, _vocab("junction_material")]
JunctionStyle = Annotated[str, _vocab("junction_style")]
JunctionOxidation = Annotated[str, _vocab("junction_oxidation")]
Superinductor = Annotated[str, _vocab("superinductor")]
Treatment = Annotated[str, _vocab("treatment")]
Architecture = Annotated[str, _vocab("architecture")]
Purpose = Annotated[str, _vocab("purpose")]
GateName = Annotated[str, _vocab("gate_name")]
GateMechanism = Annotated[str, _vocab("gate_mechanism")]
BenchmarkMethod = Annotated[str, _vocab("benchmark_method")]
Amplifier = Annotated[str, _vocab("amplifier")]
ReadoutMethod = Annotated[str, _vocab("readout_method")]
ResonatorGeometry = Annotated[str, _vocab("resonator_geometry")]
LossInterface = Annotated[str, _vocab("loss_interface")]

Positive = Annotated[float, Field(gt=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]


class _Strict(BaseModel):
    # Reject unknown keys so typos in YAML ("T1_ms", "fidelty") fail loudly.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(_Strict):
    """Where in the paper a number came from."""

    kind: Literal["table", "text", "figure", "supplement", "abstract"]
    location: str | None = None  # e.g. "Table I", "Fig. 3b", "Supp. Sec. S4"
    note: str | None = None  # e.g. "read off histogram, ±10%"


# --------------------------------------------------------------------------- paper
class Extraction(_Strict):
    by: str  # "claude", a person's initials, ...
    date: dt.date
    verified: bool = False  # set true once a human has checked the numbers
    verified_by: str | None = None
    notes: str | None = None


class Paper(_Strict):
    key: str  # must equal the YAML filename stem, e.g. "place2021_tantalum"
    title: str
    authors: list[str]
    year: int = Field(ge=1985, le=2100)  # publication year (arXiv year if unpublished)
    journal: str | None = None
    publication_date: dt.date | None = None
    arxiv: str | None = None  # e.g. "2003.00024"
    arxiv_date: dt.date | None = None  # first arXiv version
    doi: str | None = None
    institutions: list[str] = []
    zotero_key: str | None = None
    purpose: list[Purpose] = []
    tags: list[str] = []
    extraction: Extraction
    notes: str | None = None


# --------------------------------------------------------------------------- device
class Materials(_Strict):
    substrate: Substrate | None = None
    substrate_detail: str | None = None  # "c-plane, HEMEX", "FZ (100) >10 kΩcm"
    substrate_treatment: list[Treatment] = []
    base_metal: Metal | None = None  # capacitor pads / ground plane / resonators
    base_metal_detail: str | None = None  # "α-phase, (110) textured"
    base_thickness_nm: Positive | None = None
    deposition: Deposition | None = None
    deposition_temperature_C: float | None = None
    etch: Etch | None = None
    junction_material: JunctionMaterial | None = None
    junction_style: JunctionStyle | None = None
    junction_oxidation: JunctionOxidation | None = None
    junction_detail: str | None = None
    superinductor: Superinductor | None = None
    airbridges: bool | None = None
    encapsulation: str | None = None  # capping layer, e.g. "Ta2O5-free / Au cap"
    surface_treatment: list[Treatment] = []  # post-fab treatments
    fab_notes: str | None = None


class Environment(_Strict):
    architecture: Architecture | None = None
    packaging: str | None = None  # "Al 3D cavity", "Cu sample box + PCB"
    purcell_filter: bool | None = None
    mxc_temperature_mK: Positive | None = None
    ir_shielding: bool | None = None
    magnetic_shielding: bool | None = None
    notes: str | None = None


class Coherence(_Strict):
    quantity: Literal["T1", "T2_star", "T2_echo", "T2_CPMG", "Tphi"]
    value_us: Positive | None = None  # may be omitted if only range_us is reported ("20–40 µs")
    uncertainty_us: Positive | None = None
    stat: Stat = "single"
    range_us: tuple[Positive, Positive] | None = None
    n_pulses: int | None = None  # for T2_CPMG
    tphi_from: Literal["T2_star", "T2_echo", "T2_CPMG", "spectroscopy", "other"] | None = None
    time_averaged: bool | None = None  # averaged over repeated measurements in time
    duration_h: Positive | None = None  # span of the repeated measurements
    source: Source | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.quantity == "Tphi" and self.tphi_from is None:
            raise ValueError("reported Tphi needs tphi_from (which T2 it was derived from)")
        if self.range_us and self.range_us[0] > self.range_us[1]:
            raise ValueError("range_us must be (low, high)")
        if self.value_us is None and self.range_us is None:
            raise ValueError("coherence entry needs value_us and/or range_us")
        return self

    @property
    def effective_value_us(self) -> float:
        """``value_us``, or the geometric mean of ``range_us`` when only a range is reported."""
        if self.value_us is not None:
            return self.value_us
        lo, hi = self.range_us
        return (lo * hi) ** 0.5


class Participation(_Strict):
    """Electric-field energy participation of lossy regions for one qubit or resonator mode.

    Record values the paper states (usually from finite-element simulation). Surface
    participations depend on the assumed layer thickness and permittivity, so record those too.
    Give per-interface values when stated; use p_surface when only a total is given.
    """
    p_ms: Fraction | None = None  # metal-substrate
    p_sa: Fraction | None = None  # substrate-air
    p_ma: Fraction | None = None  # metal-air
    p_surface: Fraction | None = None  # total surface participation (sum of interfaces), if given as one number
    p_bulk: Fraction | None = None  # substrate bulk
    p_junction: Fraction | None = None  # junction / junction-region dielectric
    interface_thickness_nm: Positive | None = None
    interface_permittivity: Positive | None = None
    definition: str | None = None  # e.g. "SPR = sum over SA, MS, MA" or "p_MS only (Crowley convention)"
    method: str | None = None  # "HFSS 3D", "COMSOL 2D cross-section", "analytical conformal mapping"
    source: Source | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if all(getattr(self, k) is None for k in ("p_ms", "p_sa", "p_ma", "p_surface", "p_bulk", "p_junction")):
            raise ValueError("participation needs at least one participation value")
        return self

    @property
    def surface_total(self) -> float | None:
        """p_surface if given, otherwise the sum of whichever interface values are given."""
        if self.p_surface is not None:
            return self.p_surface
        parts = [v for v in (self.p_ms, self.p_sa, self.p_ma) if v is not None]
        return sum(parts) if parts else None


class Qubit(_Strict):
    id: str  # unique within the device; e.g. "Q1", or "all" for a summary entry
    type: QubitType
    subtype: str | None = None  # "xmon", "3D", "heavy", "tunable SQUID", ...
    tunable: bool | None = None
    n_qubits: int = Field(1, ge=1)  # how many physical qubits this entry summarises
    frequency_GHz: Positive | None = None  # f01 at the operating point
    anharmonicity_MHz: float | None = None
    EJ_GHz: Positive | None = None
    EC_GHz: Positive | None = None
    EL_GHz: Positive | None = None
    operating_point: str | None = None  # "sweet spot", "half flux", "Φ=0.5Φ0"
    excited_population: Fraction | None = None
    effective_temperature_mK: Positive | None = None
    coherence: list[Coherence] = []
    participation: Participation | None = None
    source: Source | None = None  # for the Hamiltonian parameters
    notes: str | None = None


class Gate(_Strict):
    kind: Literal["single", "two"]
    name: GateName
    qubits: list[str] = []  # ids of Qubit entries in the same device
    fidelity: Fraction  # average gate fidelity
    uncertainty: Positive | None = None
    stat: Stat = "single"
    n_gates: int = Field(1, ge=1)  # number of qubits / pairs this entry summarises
    per_clifford: bool = False  # True if the number is per Clifford, not per physical gate
    method: BenchmarkMethod | None = None
    duration_ns: Positive | None = None
    mechanism: GateMechanism | None = None  # two-qubit gates
    coupler: str | None = None  # "transmon coupler", "fixed capacitive", ...
    leakage: Fraction | None = None  # leakage per gate
    simultaneous: bool | None = None  # benchmarked with neighbours active
    coherence_limit_reported: Fraction | None = None  # paper's own coherence-limited error
    source: Source | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "two" and self.qubits and len(self.qubits) != 2:
            raise ValueError("two-qubit gate must list exactly 2 qubits (or none)")
        if self.kind == "single" and self.qubits and len(self.qubits) != 1:
            raise ValueError("single-qubit gate must list exactly 1 qubit (or none)")
        return self


class Readout(_Strict):
    qubits: list[str] = []
    fidelity: Fraction  # as reported; see ``definition``
    # assignment: F = 1 - [P(0|1) + P(1|0)]/2      total: F = 1 - P(0|1) - P(1|0)
    # separation: Gaussian-overlap (SNR-limited) fidelity, excludes T1 during readout
    definition: Literal["assignment", "total", "separation", "other"] = "assignment"
    uncertainty: Positive | None = None
    stat: Stat = "single"
    n_qubits: int = Field(1, ge=1)
    duration_ns: Positive | None = None  # integration / pulse length
    method: ReadoutMethod | None = None
    amplifier: Amplifier | None = None
    multiplexed: bool | None = None
    qnd_fidelity: Fraction | None = None
    source: Source | None = None
    notes: str | None = None


class Resonator(_Strict):
    id: str | None = None
    geometry: ResonatorGeometry | None = None
    frequency_GHz: Positive | None = None
    Qi_low_power: Positive | None = None  # single-photon regime
    n_photon_low: Positive | None = None  # photon number where Qi_low_power was measured
    Qi_high_power: Positive | None = None
    Qc: Positive | None = None
    tls_loss: Positive | None = None  # F·tanδ_TLS (intrinsic TLS loss)
    center_width_um: Positive | None = None
    gap_um: Positive | None = None
    stat: Stat = "single"
    n_resonators: int = Field(1, ge=1)
    temperature_mK: Positive | None = None
    fit_method: str | None = None  # "DCM", "inverse S21", "ring-down"
    participation: Participation | None = None
    source: Source | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.Qi_low_power is None and self.Qi_high_power is None and self.tls_loss is None:
            raise ValueError("resonator needs Qi_low_power, Qi_high_power and/or tls_loss")
        return self


class LossTangent(_Strict):
    """An intrinsic dielectric loss tangent tan δ attributed to one material or interface.

    Unlike ``Resonator.tls_loss`` (the device-level product F·tan δ), this is the material
    property itself, usually extracted by fitting the loss of many devices against their
    participation ratio. Interface loss tangents depend on the thickness and permittivity
    assumed when computing participation ratios, so record them when stated.
    """
    interface: LossInterface  # metal_air, substrate_air, metal_substrate, surface_combined, bulk_substrate, ...
    value: Positive  # tan δ (dimensionless)
    uncertainty: Positive | None = None
    stat: Stat = "single"
    regime: Literal["low_power_limit", "single_photon", "high_power", "unspecified"] = "unspecified"
    material: str | None = None  # "TaOx", "sapphire (HEMEX)", "hydrocarbon contamination"
    condition: str | None = None  # surface treatment / process variant the value applies to
    interface_thickness_nm: Positive | None = None  # thickness assumed for participation ratios
    interface_permittivity: Positive | None = None  # relative permittivity assumed
    normalization: str | None = None  # e.g. "rescaled by p_MA/p_MS"
    method: str | None = None  # how it was extracted, e.g. "fit of Q_TLS,0 vs SPR over 105 resonators"
    n_devices: int | None = Field(None, ge=1)
    temperature_mK: Positive | None = None
    source: Source | None = None
    notes: str | None = None


class Device(_Strict):
    id: str
    description: str | None = None
    n_qubits_on_chip: int | None = None
    materials: Materials = Materials()
    environment: Environment = Environment()
    qubits: list[Qubit] = []
    gates: list[Gate] = []
    readout: list[Readout] = []
    resonators: list[Resonator] = []
    loss_tangents: list[LossTangent] = []

    @model_validator(mode="after")
    def _check_refs(self):
        ids = [q.id for q in self.qubits]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate qubit ids in device {self.id}: {ids}")
        for entry in [*self.gates, *self.readout]:
            missing = [q for q in entry.qubits if q not in ids]
            if missing:
                raise ValueError(f"device {self.id}: unknown qubit id(s) {missing}")
        return self


class Record(_Strict):
    paper: Paper
    devices: list[Device] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_ids(self):
        ids = [d.id for d in self.devices]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate device ids: {ids}")
        return self
