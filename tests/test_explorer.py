import json

from qubitdb import build, explorer


def test_export_points_reference_devices(tmp_path):
    result = build.load_all()
    tables = build.build_tables(result.records)
    paths = explorer.write(tables, tmp_path)
    devices = json.loads(paths[0].read_text())
    points = json.loads(paths[1].read_text())
    assert devices and points
    assert all(0 <= p["d"] < len(devices) for p in points)
    assert all(p["v"] > 0 and p["m"] for p in points)
    assert {"T1", "err2q", "ro_err", "Qi_low"} <= {p["m"] for p in points}
    assert all("paper_key" in d for d in devices)
