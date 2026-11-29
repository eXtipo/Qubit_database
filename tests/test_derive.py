import math

import pytest

from qubitdb import derive


def test_quality_factor():
    # 5 GHz, 100 µs -> 2π·5e9·1e-4 ≈ 3.14e6
    assert derive.quality_factor(5, 100) == pytest.approx(2 * math.pi * 5e5)
    assert derive.quality_factor(None, 100) is None


def test_pure_dephasing():
    assert derive.pure_dephasing(100, 100) == pytest.approx(200)  # 1/100 - 1/200 = 1/200
    assert derive.pure_dephasing(100, 200) == math.inf  # T1-limited
    assert derive.pure_dephasing(100, None) is None


def test_coherence_limit_small_t_limits():
    t, T1 = 20, 100  # ns, µs
    # single qubit, T1-limited: ε ≈ t/(3 T1)
    eps = derive.coherence_limited_error(t, [(T1, None)])
    assert eps == pytest.approx(t * 1e-3 / (3 * T1), rel=1e-3)
    # two T1-limited qubits: ε ≈ 4t/(5 T1)
    eps2 = derive.coherence_limited_error(t, [(T1, None), (T1, None)])
    assert eps2 == pytest.approx(4 * t * 1e-3 / (5 * T1), rel=1e-3)
    # pure dephasing adds t/(3 Tφ) for one qubit
    T2 = 1 / (1 / (2 * T1) + 1 / 50)  # Tφ = 50 µs
    eps3 = derive.coherence_limited_error(t, [(T1, T2)])
    assert eps3 == pytest.approx(t * 1e-3 / 3 * (1 / T1 + 1 / 50), rel=1e-3)


def test_coherence_limit_missing():
    assert derive.coherence_limited_error(None, [(100, None)]) is None
    assert derive.coherence_limited_error(20, [(None, None)]) is None


def test_error_per_gate():
    assert derive.error_per_gate(1.875e-3, "single", True) == pytest.approx(1e-3)
    assert derive.error_per_gate(1e-3, "single", False) == 1e-3
    assert derive.error_per_gate(1e-2, "two", True) is None
