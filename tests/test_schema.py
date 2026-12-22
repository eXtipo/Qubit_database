import datetime as dt

import pytest
from pydantic import ValidationError

from qubitdb import vocab
from qubitdb.build import build_tables
from qubitdb.schema import Record


def minimal(**device):
    return {
        "paper": {"key": "doe2020_test", "title": "t", "authors": ["J. Doe"], "year": 2020,
                  "extraction": {"by": "test", "date": dt.date(2024, 1, 1)}},
        "devices": [{"id": "D1", **device}],
    }


def test_vocab_aliases_and_other():
    assert vocab.normalize("metal", "tantalum") == "Ta"
    assert vocab.normalize("qubit_type", "Xmon") == "transmon"
    assert vocab.normalize("substrate", "other: diamond") == "other:diamond"
    with pytest.raises(ValueError, match="Did you mean"):
        vocab.normalize("metal", "Tantalun")


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        Record.model_validate(minimal(materials={"substrat": "silicon"}))


def test_gate_must_reference_known_qubit():
    with pytest.raises(ValidationError, match="unknown qubit"):
        Record.model_validate(minimal(
            qubits=[{"id": "Q1", "type": "transmon"}],
            gates=[{"kind": "single", "name": "X90", "qubits": ["Q9"], "fidelity": 0.999}]))


def test_reported_tphi_needs_basis():
    with pytest.raises(ValidationError, match="tphi_from"):
        Record.model_validate(minimal(qubits=[{"id": "Q1", "type": "transmon",
                                               "coherence": [{"quantity": "Tphi", "value_us": 10}]}]))


def test_headline_mixes_stats_but_derives_consistently():
    rec = Record.model_validate(minimal(
        materials={"base_metal": "Ta"},
        qubits=[{"id": "Q1", "type": "transmon", "frequency_GHz": 4.0, "coherence": [
            {"quantity": "T1", "value_us": 300, "stat": "best"},
            {"quantity": "T1", "value_us": 200, "stat": "mean"},
            {"quantity": "T2_echo", "value_us": 200, "stat": "mean"}]}],
        gates=[{"kind": "single", "name": "X90", "qubits": ["Q1"], "fidelity": 0.9999, "duration_ns": 20,
                "stat": "mean"}]))
    t = build_tables({"doe2020_test": rec})
    q = t["qubits"].iloc[0]
    assert q.T1_us == 300 and q.T1_us_stat == "best"
    assert q.T2_us == 200 and q.T2_us_stat == "mean"
    # Tφ is derived only from the 'mean' row: 1/(1/200 - 1/400) = 400
    assert q.Tphi_echo_us == pytest.approx(400)
    assert q.base_metal == "Ta"
    g = t["gates"].iloc[0]
    assert g.coherence_limit_basis == "echo" and g.coherence_limit_error > 0


def test_range_only_coherence():
    rec = Record.model_validate(minimal(qubits=[{"id": "Q1", "type": "transmon", "coherence": [
        {"quantity": "T1", "range_us": [20, 80], "stat": "typical"}]}]))
    t = build_tables({"doe2020_test": rec})
    assert t["qubits"].iloc[0].T1_us == pytest.approx(40)
    assert bool(t["coherence"].iloc[0].from_range)


def test_template_is_valid():
    import pathlib

    import yaml

    path = pathlib.Path(__file__).resolve().parent.parent / "templates" / "paper_template.yaml"
    Record.model_validate(yaml.safe_load(path.read_text()))


def test_loss_tangents_table():
    rec = Record.model_validate(minimal(loss_tangents=[
        {"interface": "MA", "value": 5e-4, "uncertainty": 1e-4, "regime": "low_power_limit",
         "material": "TaOx", "interface_thickness_nm": 3, "interface_permittivity": 10},
        {"interface": "bulk", "value": 1.5e-7},
    ]))
    lts = rec.devices[0].loss_tangents
    assert [lt.interface for lt in lts] == ["metal_air", "bulk_substrate"]
    df = build_tables({"doe2020_test": rec})["loss_tangents"]
    assert len(df) == 2 and set(df["interface"]) == {"metal_air", "bulk_substrate"}
    with pytest.raises(ValidationError):
        Record.model_validate(minimal(loss_tangents=[{"interface": "metal_air", "value": -1}]))


def test_participation_flattened():
    rec = Record.model_validate(minimal(
        resonators=[{"id": "R1", "tls_loss": 1e-6,
                     "participation": {"p_ms": 2e-4, "p_sa": 1e-4, "interface_thickness_nm": 3,
                                       "interface_permittivity": 10}}],
        qubits=[{"id": "Q1", "type": "transmon", "participation": {"p_surface": 5e-4}}],
    ))
    t = build_tables({"doe2020_test": rec})
    r = t["resonators"].iloc[0]
    assert abs(r["p_surface_total"] - 3e-4) < 1e-12 and r["p_interface_thickness_nm"] == 3
    assert t["qubits"].iloc[0]["p_surface_total"] == 5e-4
    with pytest.raises(ValidationError):
        Record.model_validate(minimal(resonators=[{"id": "R", "Qi_low_power": 1e5, "participation": {}}]))
