"""Every committed record must validate and build."""
from qubitdb.build import build_tables, load_all


def test_all_records_valid():
    result = load_all()
    assert not result.errors, "\n".join(f"{p.name}: {e}" for p, e in result.errors.items())
    tables = build_tables(result.records)
    assert len(tables["papers"]) == len(result.records)
