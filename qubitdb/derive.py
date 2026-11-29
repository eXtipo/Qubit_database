"""Derived physical quantities. Pure functions, no I/O.

Conventions
-----------
* Times in µs, frequencies in GHz, gate durations in ns.
* Quality factor  Q = 2π f T1  (dimensionless).
* Pure dephasing  1/Tφ = 1/T2 − 1/(2 T1).
* Coherence-limited gate error uses the Pauli-twirled amplitude-damping + dephasing
  channel on each qubit for the gate duration t:

      F_process,i = (1 + e^{-t/T1} + 2 e^{-t/T2}) / 4
      F_process   = Π_i F_process,i
      ε_coh       = d/(d+1) · (1 − F_process),   d = 2^n

  For t ≪ T1, T2 this reduces to ε ≈ t/3·(1/T1 + 1/Tφ) for one qubit, and to the
  familiar 4t/(5T1) for two T1-limited qubits.
"""
from __future__ import annotations

import math

# Average number of physical gates per single-qubit Clifford for the common generator
# set {I, ±X, ±Y, ±X/2, ±Y/2} (Barends et al. 2014; Epstein et al. 2014).
GATES_PER_1Q_CLIFFORD = 1.875


def quality_factor(frequency_GHz: float | None, T1_us: float | None) -> float | None:
    if not frequency_GHz or not T1_us:
        return None
    return 2 * math.pi * frequency_GHz * 1e9 * T1_us * 1e-6


def pure_dephasing(T1_us: float | None, T2_us: float | None) -> float | None:
    """Tφ from T1 and T2 (µs). Returns ``math.inf`` if T2 ≥ 2T1 (T1-limited)."""
    if not T1_us or not T2_us:
        return None
    rate = 1 / T2_us - 1 / (2 * T1_us)
    return math.inf if rate <= 0 else 1 / rate


def single_qubit_process_fidelity(t_ns: float, T1_us: float, T2_us: float | None) -> float:
    """Process fidelity of idling for ``t_ns``. ``T2_us=None`` means T1-limited (T2 = 2T1)."""
    t = t_ns * 1e-3
    T2 = 2 * T1_us if T2_us is None else min(T2_us, 2 * T1_us)
    return (1 + math.exp(-t / T1_us) + 2 * math.exp(-t / T2)) / 4


def coherence_limited_error(
    t_ns: float | None, qubits: list[tuple[float | None, float | None]]
) -> float | None:
    """Coherence-limited average gate error for a gate of ``t_ns`` on ``qubits``.

    ``qubits`` is a list of ``(T1_us, T2_us)``; T2 may be ``None`` (assumed 2T1).
    Returns ``None`` if the duration or any T1 is missing.
    """
    if not t_ns or not qubits or any(not T1 for T1, _ in qubits):
        return None
    fp = 1.0
    for T1, T2 in qubits:
        fp *= single_qubit_process_fidelity(t_ns, T1, T2)
    d = 2 ** len(qubits)
    return d / (d + 1) * (1 - fp)


def error_per_gate(error: float, kind: str, per_clifford: bool) -> float | None:
    """Convert a reported error to error per physical gate where well defined."""
    if not per_clifford:
        return error
    if kind == "single":
        return error / GATES_PER_1Q_CLIFFORD
    return None  # two-qubit Clifford -> per-gate conversion depends on the compilation
