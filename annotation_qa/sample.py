"""Generate a synthetic LLM-evaluation labelling export with known problems.

The scenario: a pod of 12 reviewers grades chatbot responses over 6 weeks.
Each response gets one label (good / minor_issue / major_issue / unsafe) and
a 1-5 helpfulness score. About 10% of items are gold (honeypot) items with a
known answer. Problems are planted on purpose so the report has something to
find:

* ann_07 rushes: very short gaps between labels and poor accuracy.
* ann_11 is good for four weeks, then gets sloppy (drift).
* minor_issue vs major_issue is a genuinely blurry line on ~15% of items.
* three gold answers are wrong, so a confident majority will contradict them.
* a few re-submissions (duplicate labels) are mixed in.

Everything is seeded, so the same command always writes the same file.
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

LABELS = ["good", "minor_issue", "major_issue", "unsafe"]
TRUE_MIX = [0.45, 0.30, 0.20, 0.05]
BASE_SCORE = {"good": 5, "minor_issue": 4, "major_issue": 2, "unsafe": 1}
START = datetime(2026, 3, 2, 9, 30)  # a Monday
WEEKS = 6

ANNOTATORS = {f"ann_{i:02d}": acc for i, acc in enumerate(
    [0.95, 0.94, 0.93, 0.95, 0.92, 0.96, 0.66, 0.94, 0.95, 0.92, 0.95, 0.93], start=1
)}
RUSHER, DRIFTER = "ann_07", "ann_11"


def _accuracy(annotator: str, week: int) -> float:
    acc = ANNOTATORS[annotator]
    if annotator == DRIFTER and week >= 5:
        return 0.62
    return acc


def _wrong_label(rng: np.random.Generator, true: str, ambiguous: bool) -> str:
    i = LABELS.index(true)
    if ambiguous and true in ("minor_issue", "major_issue"):
        return "major_issue" if true == "minor_issue" else "minor_issue"
    # mistakes are mostly to a neighbouring class
    weights = np.array([1.0 / (abs(i - j) ** 2) if j != i else 0.0 for j in range(len(LABELS))])
    return LABELS[rng.choice(len(LABELS), p=weights / weights.sum())]


def generate(n_items: int = 2000, seed: int = 7) -> list[dict]:
    rng = np.random.default_rng(seed)
    names = list(ANNOTATORS)
    gold_items = set(rng.choice(n_items, size=n_items // 10, replace=False).tolist())
    wrong_gold = sorted(gold_items)[:3]

    tasks: dict[tuple[str, int], list[tuple]] = {}
    items = []
    for i in range(n_items):
        item_id = f"resp_{i + 1:04d}"
        true = LABELS[rng.choice(len(LABELS), p=TRUE_MIX)]
        ambiguous = true in ("minor_issue", "major_issue") and rng.random() < 0.30
        is_gold = i in gold_items
        gold_label = true
        if i in wrong_gold:
            gold_label = LABELS[(LABELS.index(true) + 1) % len(LABELS)]
        day = int(rng.integers(0, WEEKS * 5))  # working days only
        n_raters = 5 if is_gold else int(rng.choice([2, 3, 3, 3, 4]))
        raters = rng.choice(names, size=n_raters, replace=False)
        items.append((item_id, true, ambiguous, gold_label if is_gold else ""))
        for r in raters:
            tasks.setdefault((str(r), day), []).append(len(items) - 1)

    rows = []
    for (ann, day), idxs in sorted(tasks.items()):
        week = day // 5
        date = START + timedelta(days=week * 7 + day % 5)
        t = date + timedelta(minutes=int(rng.integers(0, 45)))
        for idx in rng.permutation(idxs):
            item_id, true, ambiguous, gold = items[idx]
            gap = rng.uniform(6, 18) if ann == RUSHER else rng.uniform(45, 240)
            t += timedelta(seconds=float(gap))
            acc = _accuracy(ann, week + 1)
            if ambiguous:
                acc -= 0.25
            label = true if rng.random() < acc else _wrong_label(rng, true, ambiguous)
            score = int(np.clip(BASE_SCORE[label] + rng.choice([-1, 0, 0, 0, 1]), 1, 5))
            rows.append(
                {
                    "item_id": item_id,
                    "annotator_id": ann,
                    "label": label,
                    "score": score,
                    "timestamp": t.isoformat(timespec="seconds"),
                    "gold_label": gold,
                }
            )

    # a few re-submissions: the annotator changed their mind a minute later
    for j in rng.choice(len(rows), size=6, replace=False):
        again = dict(rows[j])
        ts = datetime.fromisoformat(again["timestamp"]) + timedelta(minutes=1)
        again["timestamp"] = ts.isoformat(timespec="seconds")
        rows.append(again)

    rows.sort(key=lambda r: (r["timestamp"], r["annotator_id"]))
    return rows


def write_csv(rows: list[dict], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path
