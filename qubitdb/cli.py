"""Command-line interface: ``qubitdb <command>`` (or ``python -m qubitdb``)."""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import build


def cmd_validate(args) -> int:
    result = build.load_all()
    for path, err in result.errors.items():
        print(f"✗ {path.name}\n  " + err.replace("\n", "\n  "), file=sys.stderr)
    print(f"{len(result.records)} valid, {len(result.errors)} invalid")
    return 1 if result.errors else 0


def cmd_build(args) -> int:
    result = build.load_all()
    if result.errors:
        cmd_validate(args)
        return 1
    tables = build.build_tables(result.records)
    for path in build.write_tables(tables, Path(args.out)):
        print(f"wrote {path}")
    return 0


def cmd_stats(args) -> int:
    t = build.load_tables()
    print(f"papers: {len(t['papers'])}  (verified: {int(t['papers'].verified.sum()) if len(t['papers']) else 0})")
    for name in ("qubits", "qubits_by_stat", "coherence", "gates", "readout", "resonators"):
        print(f"{name:11s} rows: {len(t[name])}")
    if len(t["qubits"]):
        print("\nqubit entries by type:")
        print(t["qubits"].qubit_type.value_counts().to_string())
    return 0


def cmd_plot(args) -> int:
    import matplotlib

    matplotlib.use("Agg")
    from . import plots

    t = build.load_tables()
    names = list(plots.FIGURES) if args.name == "all" else [args.name]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        if name not in plots.FIGURES:
            print(f"unknown figure {name!r}; choose from {list(plots.FIGURES)}", file=sys.stderr)
            return 2
        try:
            fig = plots.FIGURES[name](t, args.time_basis)
        except (KeyError, ValueError, AttributeError) as exc:  # empty table etc.
            print(f"skip {name}: {exc}", file=sys.stderr)
            continue
        plots.declutter(fig)
        for ext in args.formats.split(","):
            path = out / f"{name}.{ext}"
            fig.savefig(path, dpi=args.dpi)
            print(f"wrote {path}")
        matplotlib.pyplot.close(fig)
    return 0


def cmd_plot_time(args) -> int:
    import matplotlib

    matplotlib.use("Agg")
    from . import plots

    t = build.load_tables()
    df = t[args.table]
    if args.query:
        df = df.query(args.query)
    if args.y not in df:
        print(f"no column {args.y!r} in {args.table}; columns: {', '.join(df.columns)}", file=sys.stderr)
        return 2
    fig = plots.vs_time(df, args.y, by=args.by, time_basis=args.time_basis, logy=not args.linear,
                        best="min" if args.lower_is_better else "max", title=args.query)
    plots.declutter(fig)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=args.dpi)
    print(f"wrote {out}")
    return 0


def cmd_explore(args) -> int:
    from . import explorer

    for path in explorer.write(build.load_tables(), Path(args.out)):
        print(f"wrote {path}")
    print(f"open {Path(args.out) / 'index.html'} through a local web server, e.g. "
          f"python -m http.server -d {args.out}")
    return 0


def cmd_new(args) -> int:
    from . import fetch

    meta = fetch.gather_metadata(args.identifier)
    record = fetch.draft_record(meta, extractor=args.by)
    path = fetch.write_draft(record, overwrite=args.force)
    print(f"drafted {path}")
    if meta.get("arxiv") and not args.no_source:
        src = fetch.download_source(meta["arxiv"])
        print(f"source in {src}")
    if meta.get("abstract"):
        print("\nabstract:\n" + meta["abstract"])
    return 0


def cmd_source(args) -> int:
    from . import fetch

    kind, ident = fetch.parse_identifier(args.identifier)
    if kind == "doi":
        ident = fetch.arxiv_find_by_doi(ident)
        if not ident:
            print("no arXiv version found for that DOI", file=sys.stderr)
            return 1
    print(fetch.download_source(ident))
    return 0


def cmd_digest(args) -> int:
    from . import digest, fetch

    kind, ident = fetch.parse_identifier(args.identifier)
    if kind == "doi":
        ident = fetch.arxiv_find_by_doi(ident)
        if not ident:
            print("no arXiv version found for that DOI", file=sys.stderr)
            return 1
    print(digest.digest(fetch.download_source(ident), max_chars=args.max_chars))
    return 0


def cmd_candidates(args) -> int:
    from . import fetch
    from .queue import load_queue

    result = build.load_all()
    known = {r.paper.arxiv for r in result.records.values() if r.paper.arxiv}
    known |= {r.paper.doi.lower() for r in result.records.values() if r.paper.doi}
    known |= {e["id"] for e in load_queue()}
    since = dt.date.fromisoformat(args.since) if args.since else dt.date.today() - dt.timedelta(days=7)
    found = fetch.find_candidates(since, known, max_results=args.max)
    for e in found:
        print(f"- [{e['arxiv']}] {e['arxiv_date']}  {e['title']}\n    {', '.join(e['authors'][:3])}"
              f"{' et al.' if len(e['authors']) > 3 else ''}")
    print(f"\n{len(found)} candidate(s) since {since}")
    return 0


def cmd_queue(args) -> int:
    from . import queue

    if args.action == "import":
        added, skipped = queue.import_file(Path(args.file))
        print(f"added {added}, skipped {skipped} (already queued or no DOI/arXiv id)")
    elif args.action == "triage":
        from . import triage

        print(triage.triage())
        return 0
    elif args.action == "next":
        entries = [e for e in queue.load_queue() if e.get("status") == "todo"
                   and (args.kind is None or e.get("kind") == args.kind)
                   and (not args.landmark or e.get("landmark"))]
        if args.landmark:  # historical order
            entries.sort(key=lambda e: (e.get("year") or 0))
        else:
            entries.sort(key=lambda e: (-(e.get("priority") or 0), -(e.get("year") or 0)))
        for e in entries[: args.n]:
            ax = e.get("arxiv") or ("" if not e["id"][:1].isdigit() or e["id"].startswith("10.") else e["id"])
            print(f"{e.get('priority', ''):>3} {e.get('kind', ''):10s} {e['id']:38s} arXiv:{ax or '-':11s} "
                  f"{e.get('year') or '':5} {(e.get('title') or '')[:80]}")
        return 0
    elif args.action == "skip":
        for ident in args.ids:
            e = queue.set_status(ident, "skip", args.reason)
            print(f"skipped {e['id']}: {args.reason}")
        return 0
    elif args.action == "zotero":
        added, existing, no_id = queue.import_zotero(collection=args.collection)
        print(f"added {added}, refreshed {existing} already queued; {no_id} have no DOI/arXiv id (queued as zotero:<key>)")
    if args.action in ("zotero", "import"):
        print(f"marked {queue.sync_status_with_records()} queue entries done (record exists)")
    else:
        entries = queue.load_queue()
        for e in entries:
            if args.status and e.get("status") != args.status:
                continue
            if args.relevance and e.get("relevance") != args.relevance:
                continue
            print(f"[{e.get('status'):4s}] {e.get('relevance', ''):8s} {e['id']:38s} {e.get('year') or '':5} "
                  f"{(e.get('title') or '')[:90]}")
        counts = {s: sum(e.get("status") == s for e in entries) for s in queue.STATUSES}
        print(counts)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="qubitdb", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate", help="validate every data/papers/*.yaml").set_defaults(fn=cmd_validate)

    b = sub.add_parser("build", help="validate and write flat tables (CSV + Parquet)")
    b.add_argument("--out", default=str(build.BUILD_DIR))
    b.set_defaults(fn=cmd_build)

    sub.add_parser("stats", help="summary counts").set_defaults(fn=cmd_stats)

    pl = sub.add_parser("plot", help="render figures")
    pl.add_argument("name", nargs="?", default="all")
    pl.add_argument("--out", default="figures")
    pl.add_argument("--formats", default="png")
    pl.add_argument("--dpi", type=int, default=200)
    pl.add_argument("--time-basis", choices=["published", "arxiv"], default="published",
                    help="date used on time axes")
    pl.set_defaults(fn=cmd_plot)

    pt = sub.add_parser("plot-time", help="plot any column of any table against time")
    pt.add_argument("table", choices=["qubits", "qubits_by_stat", "coherence", "gates", "readout", "resonators"])
    pt.add_argument("y", help="column to plot, e.g. T2_echo_us, error_per_gate, Qi_low_power")
    pt.add_argument("--by", default="qubit_type", help="colour by this column (default: qubit type)")
    pt.add_argument("--query", help="pandas query to filter rows, e.g. \"kind == 'two'\"")
    pt.add_argument("--time-basis", choices=["published", "arxiv"], default="published")
    pt.add_argument("--linear", action="store_true", help="linear y axis (default log)")
    pt.add_argument("--lower-is-better", action="store_true", help="label the lowest point per paper")
    pt.add_argument("--out", default="figures/custom_vs_time.png")
    pt.add_argument("--dpi", type=int, default=200)
    pt.set_defaults(fn=cmd_plot_time)

    ex = sub.add_parser("explore", help="export JSON for the interactive explorer (site/index.html)")
    ex.add_argument("--out", default="site")
    ex.set_defaults(fn=cmd_explore)

    n = sub.add_parser("new", help="draft a record from an arXiv id or DOI and fetch its source")
    n.add_argument("identifier")
    n.add_argument("--by", default="claude", help="who is extracting (recorded in the file)")
    n.add_argument("--force", action="store_true", help="overwrite an existing draft")
    n.add_argument("--no-source", action="store_true")
    n.set_defaults(fn=cmd_new)

    s = sub.add_parser("source", help="download the arXiv LaTeX source into cache/sources/")
    s.add_argument("identifier")
    s.set_defaults(fn=cmd_source)

    dg = sub.add_parser("digest", help="print the extraction-relevant parts of a paper's LaTeX source")
    dg.add_argument("identifier")
    dg.add_argument("--max-chars", type=int, default=40000)
    dg.set_defaults(fn=cmd_digest)

    c = sub.add_parser("candidates", help="list recent arXiv papers not yet in the database")
    c.add_argument("--since", help="YYYY-MM-DD (default: 7 days ago)")
    c.add_argument("--max", type=int, default=200)
    c.set_defaults(fn=cmd_candidates)

    q = sub.add_parser("queue", help="manage the reading queue (data/queue.yaml)")
    q.add_argument("action", choices=["zotero", "import", "list", "triage", "next", "skip"],
                   help="zotero: sync from the Zotero Web API; import: from a .bib/.json export; list; "
                        "triage: resolve arXiv ids + rank by abstract; next: highest-priority todo entries")
    q.add_argument("-n", type=int, default=20, help="next: how many")
    q.add_argument("--kind", help="next: only this kind (experiment, theory, review, ...)")
    q.add_argument("--landmark", action="store_true", help="next: only landmark papers, oldest first")
    q.add_argument("file", nargs="?", help="Zotero export (.bib or CSL .json) for import")
    q.add_argument("--ids", nargs="+", default=[], help="skip: queue ids or arXiv ids")
    q.add_argument("--reason", help="skip: why (no extractable numbers, theory, ...)")
    q.add_argument("--collection", help="zotero: only this collection (by name)")
    q.add_argument("--status", choices=["todo", "done", "skip"])
    q.add_argument("--relevance", choices=["likely", "unclear", "unlikely"])
    q.set_defaults(fn=cmd_queue)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
