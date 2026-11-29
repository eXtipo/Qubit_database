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
