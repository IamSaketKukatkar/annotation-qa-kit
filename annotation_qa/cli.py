"""Command line entry point.

    python -m annotation_qa report labels.csv            # report into ./qa_report/
    python -m annotation_qa report labels.jsonl --gold gold.csv --period day
    python -m annotation_qa sample data/sample_labels.csv # write the demo dataset
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .loader import DataError, load, open_db, read_gold_file, read_records
from .metrics import Thresholds, analyse
from .queries import PERIODS
from .report import build, to_html, to_markdown, write_queue
from .sample import generate, write_csv


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="annotation_qa",
        description="Quality checks for human annotation and LLM-evaluation labels.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("report", help="analyse a label export and write a quality report")
    r.add_argument("data", help="CSV or JSONL with item_id, annotator_id, label, timestamp")
    r.add_argument("--gold", help="optional CSV/JSONL with item_id, gold_label")
    r.add_argument("--out", default="qa_report", help="output folder (default: qa_report)")
    r.add_argument("--period", choices=sorted(PERIODS), default="week",
                   help="time bucket for drift (default: week)")
    r.add_argument("--db", help="also keep the SQLite database at this path for ad-hoc SQL")
    d = Thresholds()
    r.add_argument("--min-gold-accuracy", type=float, default=d.min_gold_accuracy,
                   help=f"flag annotators below this gold accuracy (default: {d.min_gold_accuracy})")
    r.add_argument("--fast-seconds", type=float, default=d.fast_seconds,
                   help=f"gap that counts as a rushed label (default: {d.fast_seconds:.0f})")
    r.add_argument("--low-agreement", type=float, default=d.low_agreement,
                   help=f"re-review items whose majority share is below this (default: {d.low_agreement})")

    s = sub.add_parser("sample", help="write the synthetic demo dataset")
    s.add_argument("path", nargs="?", default="data/sample_labels.csv")
    s.add_argument("--items", type=int, default=2000)
    s.add_argument("--seed", type=int, default=7)
    return p


def run_report(args: argparse.Namespace) -> int:
    records = read_records(args.data)
    gold = read_gold_file(args.gold) if args.gold else None
    conn = open_db(args.db or ":memory:")
    summary = load(records, conn, gold)

    notes = [f"{summary.rows_read:,} rows read, {summary.rows_loaded:,} labels kept."]
    if summary.duplicates_replaced:
        notes.append(
            f"{summary.duplicates_replaced} re-submission(s): the same annotator labelled the same "
            "item more than once; the latest label was kept."
        )
    notes += summary.warnings

    thresholds = Thresholds(
        min_gold_accuracy=args.min_gold_accuracy,
        fast_seconds=args.fast_seconds,
        low_agreement=args.low_agreement,
    )
    results = analyse(conn, thresholds, period=args.period, has_scores=summary.has_scores)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    queue_path = write_queue(results.rereview, out / "rereview_queue.csv")
    blocks = build(results, Path(args.data).name, notes, queue_path.name)
    (out / "report.md").write_text(to_markdown(blocks), encoding="utf-8")
    (out / "report.html").write_text(to_html(blocks), encoding="utf-8")
    conn.close()

    flagged = [a["annotator_id"] for a in results.annotators if a["flags"]]
    print(f"Analysed {results.overview['n_labels']:,} labels from {results.overview['n_annotators']} annotators.")
    print(f"Krippendorff's alpha (label): {results.agreement['krippendorff_nominal']:.3f}")
    print(f"Flagged annotators: {', '.join(flagged) or 'none'}")
    print(f"Items to re-review: {len(results.rereview)}")
    print(f"Wrote {out / 'report.md'}, {out / 'report.html'} and {queue_path}")
    if args.db:
        print(f"SQLite database kept at {args.db}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "report":
            return run_report(args)
        if args.command == "sample":
            path = write_csv(generate(args.items, args.seed), args.path)
            print(f"Wrote {path}")
            return 0
    except DataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 1
