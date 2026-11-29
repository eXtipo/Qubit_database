from qubitdb import queue

BIB = """@article{place2021,
  title = {New material platform},
  doi = {10.1038/s41467-021-22030-5},
  year = {2021},
}
@misc{somoroff2021,
  title = {{Millisecond} coherence},
  eprint = {2103.08578},
  archivePrefix = {arXiv},
  year = {2021},
}
@book{nothing,
  title = {No identifiers},
}
"""


def test_bibtex_import(tmp_path):
    bib = tmp_path / "lib.bib"
    bib.write_text(BIB)
    qpath = tmp_path / "queue.yaml"
    added, skipped = queue.import_file(bib, qpath)
    assert (added, skipped) == (2, 1)
    ids = {e["id"] for e in queue.load_queue(qpath)}
    assert ids == {"10.1038/s41467-021-22030-5", "2103.08578"}
    assert queue.import_file(bib, qpath) == (0, 3)  # idempotent


def test_parse_zotero_items():
    items = [
        {"data": {"key": "A1", "itemType": "preprint", "title": "Millisecond transmon coherence",
                  "DOI": "10.48550/arXiv.2401.00001", "date": "2024-01-02", "collections": ["C1"]}},
        {"data": {"key": "B2", "itemType": "journalArticle", "title": "Fluxonium gates",
                  "url": "https://www.alphaxiv.org/abs/2611.14358", "date": "Nov 2026", "collections": []}},
        {"data": {"key": "C3", "itemType": "attachment", "title": "PDF"}},
        {"data": {"key": "D4", "itemType": "journalArticle", "title": "Trapped-ion clocks", "DOI": "10.1/x"}},
    ]
    out = queue.parse_zotero_items(items, {"C1": "Papers"})
    assert [o["zotero_key"] for o in out] == ["A1", "B2", "D4"]
    assert queue._norm_id(out[0]) == "2401.00001" and out[0]["collections"] == ["Papers"]
    assert out[1]["arxiv"] == "2611.14358" and out[1]["year"] == 2026
    assert [o["relevance"] for o in out] == ["likely", "likely", "unlikely"]
