"""Read label exports (CSV or JSONL), validate them and load them into SQLite.

Expected columns (extra columns are ignored):

    item_id       required  the thing being labelled (a prompt/response, an image, ...)
    annotator_id  required  who labelled it
    label         required  categorical judgement, e.g. good / minor_issue / major_issue
    timestamp     required  ISO 8601, e.g. 2026-03-02T10:15:00
    score         optional  numeric rubric score, e.g. 1-5 helpfulness
    gold_label    optional  the reference answer, filled in only on gold (honeypot) items

Gold answers can also come from a separate file with ``item_id,gold_label``.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .queries import SCHEMA

REQUIRED = ("item_id", "annotator_id", "label", "timestamp")


class DataError(ValueError):
    """The input file cannot be used as it is."""


@dataclass
class LoadSummary:
    rows_read: int = 0
    rows_loaded: int = 0
    duplicates_replaced: int = 0
    gold_conflicts: list[str] = field(default_factory=list)
    has_scores: bool = False
    warnings: list[str] = field(default_factory=list)


def read_records(path: str | Path) -> list[dict]:
    """Return the rows of a .csv or .jsonl/.json file as dictionaries."""
    path = Path(path)
    if not path.exists():
        raise DataError(f"file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as fh:
            return list(csv.DictReader(fh))
    if suffix in (".jsonl", ".ndjson"):
        rows = []
        with path.open(encoding="utf-8") as fh:
            for n, line in enumerate(fh, start=1):
                if line.strip():
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        raise DataError(f"{path.name} line {n}: not valid JSON ({exc.msg})") from exc
        return rows
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise DataError(f"{path.name}: expected a JSON list of label records")
        return data
    raise DataError(f"unsupported file type {suffix!r}; use .csv or .jsonl")


def _clean(value) -> str:
    return "" if value is None else str(value).strip()


def _parse_timestamp(raw: str, where: str) -> str:
    try:
        ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DataError(f"{where}: timestamp {raw!r} is not ISO 8601") from exc
    # Store as naive UTC-less ISO text so SQLite date functions work on it.
    return ts.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def load(
    records: list[dict],
    conn: sqlite3.Connection,
    gold: dict[str, str] | None = None,
) -> LoadSummary:
    """Validate ``records`` and write them into the ``labels``/``gold`` tables.

    If an annotator labelled the same item more than once, the latest label
    wins (that is what a re-submission means in most labelling tools) and the
    replacement is counted in the summary.
    """
    summary = LoadSummary(rows_read=len(records))
    if not records:
        raise DataError("the input has no rows")
    missing = [c for c in REQUIRED if c not in records[0]]
    if missing:
        raise DataError(f"missing required column(s): {', '.join(missing)}")

    conn.executescript(SCHEMA)
    latest: dict[tuple[str, str], tuple] = {}
    gold_from_rows: dict[str, str] = {}
    any_score = False

    for n, row in enumerate(records, start=2):  # row 1 is the CSV header
        where = f"row {n}"
        values = {c: _clean(row.get(c)) for c in REQUIRED}
        empty = [c for c, v in values.items() if not v]
        if empty:
            raise DataError(f"{where}: empty {', '.join(empty)}")
        ts = _parse_timestamp(values["timestamp"], where)

        score_raw = _clean(row.get("score"))
        score = None
        if score_raw:
            try:
                score = float(score_raw)
            except ValueError as exc:
                raise DataError(f"{where}: score {score_raw!r} is not a number") from exc
            any_score = True

        g = _clean(row.get("gold_label"))
        if g:
            prev = gold_from_rows.setdefault(values["item_id"], g)
            if prev != g and values["item_id"] not in summary.gold_conflicts:
                summary.gold_conflicts.append(values["item_id"])

        key = (values["item_id"], values["annotator_id"])
        record = (values["item_id"], values["annotator_id"], values["label"], score, ts)
        if key in latest:
            summary.duplicates_replaced += 1
            if ts < latest[key][4]:
                continue
        latest[key] = record

    conn.executemany(
        "INSERT INTO labels (item_id, annotator_id, label, score, ts) VALUES (?, ?, ?, ?, ?)",
        latest.values(),
    )
    gold_all = {**gold_from_rows, **(gold or {})}
    conn.executemany("INSERT INTO gold (item_id, gold_label) VALUES (?, ?)", gold_all.items())
    conn.commit()

    unknown_gold = conn.execute(
        "SELECT COUNT(*) FROM gold WHERE item_id NOT IN (SELECT item_id FROM labels)"
    ).fetchone()[0]
    if unknown_gold:
        summary.warnings.append(f"{unknown_gold} gold item(s) have no labels in the input")
    if summary.gold_conflicts:
        summary.warnings.append(
            f"{len(summary.gold_conflicts)} item(s) list more than one gold label; the first one was used"
        )

    summary.rows_loaded = len(latest)
    summary.has_scores = any_score
    return summary


def read_gold_file(path: str | Path) -> dict[str, str]:
    """Read an ``item_id,gold_label`` file into a dict."""
    rows = read_records(path)
    if rows and not {"item_id", "gold_label"} <= set(rows[0]):
        raise DataError(f"{Path(path).name}: gold file needs item_id and gold_label columns")
    return {_clean(r["item_id"]): _clean(r["gold_label"]) for r in rows if _clean(r.get("gold_label"))}


def open_db(path: str | Path = ":memory:") -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).unlink(missing_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn
