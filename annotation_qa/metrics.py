"""Run the quality checks on a loaded database and collect the results."""

from __future__ import annotations

import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import queries as q
from .agreement import cohen_kappa, fleiss_kappa, krippendorff_alpha


@dataclass
class Thresholds:
    """Rules of thumb a pod lead would tune for their own project."""

    min_gold_accuracy: float = 0.80  # flag annotators clearly below this on gold items
    min_gold_items: int = 10  # ...but only once they have seen this many
    peer_gap: float = 0.15  # flag if peer agreement is this far below the team median
    fast_seconds: float = 20.0  # a label submitted this soon after the last one is "fast"
    max_fast_share: float = 0.25  # flag if more of an annotator's labels are fast
    session_seconds: float = 30 * 60  # longer gaps are breaks, not labelling time
    min_pair_overlap: int = 15  # shared items needed before Cohen's kappa is reported
    low_agreement: float = 0.60  # items whose majority share is below this go to re-review
    drift_drop: float = 0.10  # flag a fall this large in the recent window
    drift_window: int = 2  # how many of the latest periods count as "recent"
    drift_min_labels: int = 30  # labels needed in each window before drift is judged
    drift_z: float = 2.33  # one-sided z needed (1% level: many annotators are tested at once)


@dataclass
class Results:
    overview: dict
    annotators: list[dict]
    agreement: dict
    pairwise: list[dict]
    confused_pairs: list[dict]
    class_disagreement: list[dict]
    gold_confusion: dict
    hotspots: list[dict]
    drift: list[dict]
    label_mix: dict
    annotator_drift: list[dict]
    rereview: list[dict]
    period: str
    thresholds: Thresholds
    notes: list[str] = field(default_factory=list)


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion; honest for small n."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def two_proportion_z(x1: int, n1: int, x2: int, n2: int) -> float:
    """z statistic for "proportion 1 is higher than proportion 2" (pooled)."""
    if n1 == 0 or n2 == 0:
        return float("nan")
    p1, p2 = x1 / n1, x2 / n2
    pooled = (x1 + x2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0
    return (p1 - p2) / se


def _rows(conn: sqlite3.Connection, sql: str, params: dict | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params or {})]


def analyse(
    conn: sqlite3.Connection,
    thresholds: Thresholds | None = None,
    period: str = "week",
    has_scores: bool = False,
    hotspot_limit: int = 15,
) -> Results:
    t = thresholds or Thresholds()
    if period not in q.PERIODS:
        raise ValueError(f"period must be one of {sorted(q.PERIODS)}")
    period_sql = q.PERIODS[period]

    overview = _rows(conn, q.OVERVIEW)[0]
    annotators = _rows(
        conn,
        q.ANNOTATOR_STATS,
        {"fast_seconds": t.fast_seconds, "session_seconds": t.session_seconds},
    )
    agreement = _group_agreement(conn, has_scores)
    pairwise = _pairwise_kappa(conn, t.min_pair_overlap)
    annotator_drift = _annotator_drift(conn, period_sql, t)
    _flag_annotators(annotators, pairwise, annotator_drift, t)

    gold_confusion: dict[str, Counter] = defaultdict(Counter)
    for r in _rows(conn, q.GOLD_CONFUSION):
        gold_confusion[r["gold_label"]][r["label"]] = r["n"]

    label_mix: dict[str, Counter] = defaultdict(Counter)
    for r in _rows(conn, q.LABEL_MIX_BY_PERIOD.format(period=period_sql)):
        label_mix[r["period"]][r["label"]] = r["n"]

    flagged = {a["annotator_id"] for a in annotators if a["flags"]}
    return Results(
        overview=overview,
        annotators=annotators,
        agreement=agreement,
        pairwise=pairwise,
        confused_pairs=_rows(conn, q.CONFUSED_LABEL_PAIRS),
        class_disagreement=_rows(conn, q.CLASS_DISAGREEMENT),
        gold_confusion={k: dict(v) for k, v in gold_confusion.items()},
        hotspots=_rows(conn, q.HOTSPOT_ITEMS, {"limit": hotspot_limit}),
        drift=_rows(conn, q.DRIFT_BY_PERIOD.format(period=period_sql)),
        label_mix={k: dict(v) for k, v in label_mix.items()},
        annotator_drift=annotator_drift,
        rereview=rereview_queue(conn, flagged, t),
        period=period,
        thresholds=t,
    )


def _group_agreement(conn: sqlite3.Connection, has_scores: bool) -> dict:
    by_item: dict[str, list[str]] = defaultdict(list)
    scores: dict[str, list[float]] = defaultdict(list)
    for item_id, label, score in conn.execute(q.ITEM_LABELS):
        by_item[item_id].append(label)
        if score is not None:
            scores[item_id].append(score)

    out = {"krippendorff_nominal": krippendorff_alpha(by_item, "nominal")}

    # Fleiss needs a fixed number of annotators per item, which real queues
    # rarely have. Use the most common count and say how many items that covers.
    sizes = Counter(len(v) for v in by_item.values() if len(v) >= 2)
    if sizes:
        k, n_items = sizes.most_common(1)[0]
        cats = sorted({lab for v in by_item.values() for lab in v})
        matrix = [
            [v.count(c) for c in cats] for v in by_item.values() if len(v) == k
        ]
        out["fleiss"] = fleiss_kappa(matrix)
        out["fleiss_raters"] = k
        out["fleiss_items"] = n_items
    if has_scores and scores:
        out["krippendorff_score_ordinal"] = krippendorff_alpha(scores, "ordinal")
        out["krippendorff_score_interval"] = krippendorff_alpha(scores, "interval")
    return out


def _pairwise_kappa(conn: sqlite3.Connection, min_overlap: int) -> list[dict]:
    pairs: dict[tuple[str, str], tuple[list, list]] = defaultdict(lambda: ([], []))
    for a, b, la, lb in conn.execute(q.ANNOTATOR_PAIRS):
        pairs[(a, b)][0].append(la)
        pairs[(a, b)][1].append(lb)
    out = []
    for (a, b), (la, lb) in pairs.items():
        if len(la) < min_overlap:
            continue
        out.append(
            {
                "annotator_a": a,
                "annotator_b": b,
                "shared_items": len(la),
                "raw_agreement": sum(x == y for x, y in zip(la, lb)) / len(la),
                "kappa": cohen_kappa(la, lb),
            }
        )
    out.sort(key=lambda r: (r["kappa"] if not math.isnan(r["kappa"]) else 9, r["annotator_a"]))
    return out


def _annotator_drift(conn: sqlite3.Connection, period_sql: str, t: Thresholds) -> list[dict]:
    """Compare each annotator's latest periods with their own earlier work."""
    by_annotator: dict[str, list[dict]] = defaultdict(list)
    for r in _rows(conn, q.ANNOTATOR_BY_PERIOD.format(period=period_sql)):
        by_annotator[r["annotator_id"]].append(r)

    metrics = (("peer", "peer_agree", "peer_pairs"), ("gold", "n_gold_correct", "n_gold"))
    out = []
    for ann, periods in sorted(by_annotator.items()):
        if len(periods) <= t.drift_window:
            continue
        early, recent = periods[: -t.drift_window], periods[-t.drift_window :]

        def total(rows, key):
            return sum(r[key] or 0 for r in rows)

        row = {
            "annotator_id": ann,
            "recent_from": recent[0]["period"],
            "labels_before": total(early, "n_labels"),
            "labels_recent": total(recent, "n_labels"),
        }
        for name, num, den in metrics:
            x1, n1, x2, n2 = total(early, num), total(early, den), total(recent, num), total(recent, den)
            row[f"{name}_before"] = x1 / n1 if n1 else None
            row[f"{name}_recent"] = x2 / n2 if n2 else None
            row[f"{name}_drop"] = x1 / n1 - x2 / n2 if n1 and n2 else None
            row[f"{name}_z"] = two_proportion_z(x1, n1, x2, n2)
        out.append(row)

    # A change the whole team shares (new batch, harder items, one drifting
    # teammate dragging everyone's peer agreement down) is not one person's
    # drift, so each drop is measured against the team's median drop. The raw
    # drop must also be significant (one-sided z-test), so a
    # big swing on a handful of labels does not count.
    for name, _, _ in metrics:
        drops = [r[f"{name}_drop"] for r in out if r[f"{name}_drop"] is not None]
        team = statistics.median(drops) if drops else 0.0
        for r in out:
            r[f"{name}_team_drop"] = team
    for r in out:
        enough = min(r["labels_before"], r["labels_recent"]) >= t.drift_min_labels
        r["drift_on"] = [
            name
            for name, _, _ in metrics
            if enough
            and r[f"{name}_drop"] is not None
            and r[f"{name}_drop"] - r[f"{name}_team_drop"] >= t.drift_drop
            and r[f"{name}_z"] >= t.drift_z
        ]
        r["drifting"] = bool(r["drift_on"])
        drops = [r[f"{m}_drop"] for m, _, _ in metrics if r[f"{m}_drop"] is not None]
        r["max_drop"] = max(drops) if drops else None
    out.sort(key=lambda r: (not r["drifting"], -(r["max_drop"] or 0)))
    return out


def _flag_annotators(annotators, pairwise, drift, t: Thresholds) -> None:
    peer_values = [a["peer_agreement"] for a in annotators if a["peer_agreement"] is not None]
    team_median = statistics.median(peer_values) if peer_values else None
    drifting = {d["annotator_id"] for d in drift if d["drifting"]}

    for a in annotators:
        flags = []
        lo, hi = wilson_interval(a["n_gold_correct"], a["n_gold"])
        a["gold_ci_low"], a["gold_ci_high"] = lo, hi
        # Flag only when even the top of the 95% interval is under target, so
        # nobody is flagged for a few unlucky gold items.
        if a["n_gold"] >= t.min_gold_items and hi < t.min_gold_accuracy:
            flags.append("low gold accuracy")
        if (
            team_median is not None
            and a["peer_agreement"] is not None
            and a["peer_agreement"] < team_median - t.peer_gap
        ):
            flags.append("low peer agreement")
        if a["fast_share"] is not None and a["fast_share"] > t.max_fast_share:
            flags.append("labelling too fast")
        if a["annotator_id"] in drifting:
            flags.append("quality dropping")
        a["flags"] = flags
        kappas = [
            p["kappa"]
            for p in pairwise
            if a["annotator_id"] in (p["annotator_a"], p["annotator_b"]) and not math.isnan(p["kappa"])
        ]
        a["mean_pair_kappa"] = sum(kappas) / len(kappas) if kappas else None


def rereview_queue(conn: sqlite3.Connection, flagged: set[str], t: Thresholds) -> list[dict]:
    """Items a reviewer should look at again, with the reason and a priority.

    * gold_disputed     - a clear majority disagrees with the gold answer:
                          the gold answer itself may be wrong. (priority 1)
    * no_majority       - the vote is tied. (priority 1)
    * low_agreement     - a majority exists but is weak. (priority 2)
    * flagged_majority  - the majority only holds because of votes from
                          annotators flagged in this report. (priority 3)
    """
    votes: dict[str, dict[str, str]] = defaultdict(dict)
    for item_id, ann, label in conn.execute(q.ITEM_VOTES_BY_ANNOTATOR):
        votes[item_id][ann] = label

    queue = []
    for item in _rows(conn, q.ITEM_DETAIL):
        if item["n_labels"] < 2:
            continue
        reasons, priority = [], 9
        majority, gold = item["majority_label"], item["gold_label"]
        if majority is None:
            reasons.append("no_majority")
            priority = 1
        elif gold and majority != gold and item["agreement"] >= t.low_agreement:
            reasons.append("gold_disputed")
            priority = 1
        if majority is not None and item["agreement"] < t.low_agreement:
            reasons.append("low_agreement")
            priority = min(priority, 2)
        if majority is not None and flagged:
            trusted = [lab for ann, lab in votes[item["item_id"]].items() if ann not in flagged]
            top = Counter(trusted).most_common(2)
            trusted_majority = (
                top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None
            )
            # Without the flagged annotators' votes, would the item still end
            # up with the same majority label?
            if trusted_majority != majority:
                reasons.append("flagged_majority")
                priority = min(priority, 3)
        if not reasons:
            continue
        breakdown = Counter(votes[item["item_id"]].values())
        queue.append(
            {
                "item_id": item["item_id"],
                "priority": priority,
                "reasons": ";".join(reasons),
                "n_labels": item["n_labels"],
                "majority_label": majority or "",
                "agreement": round(item["agreement"], 3),
                "gold_label": gold or "",
                "votes": ", ".join(f"{k} x{v}" for k, v in sorted(breakdown.items(), key=lambda kv: (-kv[1], kv[0]))),
                "annotators": ", ".join(sorted(votes[item["item_id"]])),
            }
        )
    queue.sort(key=lambda r: (r["priority"], r["agreement"], r["item_id"]))
    return queue
