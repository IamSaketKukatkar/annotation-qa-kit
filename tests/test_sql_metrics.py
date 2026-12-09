"""SQL metrics on a tiny hand-made dataset where every number can be worked out by hand."""

import json

import pytest

from annotation_qa.loader import DataError, load, open_db, read_records
from annotation_qa.metrics import Thresholds, analyse, rereview_queue, wilson_interval


def row(item, ann, label, ts, gold="", score=""):
    return {"item_id": item, "annotator_id": ann, "label": label, "timestamp": ts,
            "gold_label": gold, "score": score}


# i1: A good, B good, C bad   gold good -> majority good (2/3)
# i2: A bad,  B bad,  C bad   gold bad  -> unanimous
# i3: A good, B bad                      -> tie
# i4: A good                             -> single label
ROWS = [
    row("i1", "A", "good", "2026-01-05T10:00:00", gold="good", score=5),
    row("i2", "A", "bad", "2026-01-05T10:00:10", gold="bad", score=1),  # 10 s gap: fast
    row("i3", "A", "good", "2026-01-05T10:05:00", score=4),
    row("i4", "A", "good", "2026-01-05T10:10:00", score=5),
    row("i1", "B", "good", "2026-01-05T10:00:00", gold="good", score=4),
    row("i2", "B", "bad", "2026-01-05T10:02:00", gold="bad", score=2),
    row("i3", "B", "bad", "2026-01-05T10:04:00", score=2),
    # B first said "good" on i2; listed after the newer label on purpose:
    # the newest timestamp must win, not the last line in the file.
    row("i2", "B", "good", "2026-01-05T09:59:00", gold="bad", score=4),
    row("i1", "C", "bad", "2026-01-12T09:00:00", gold="good", score=2),
    row("i2", "C", "bad", "2026-01-12T09:01:00", gold="bad", score=1),
]


@pytest.fixture
def conn():
    c = open_db()
    summary = load(ROWS, c)
    assert summary.rows_read == 10
    assert summary.rows_loaded == 9
    assert summary.duplicates_replaced == 1
    assert summary.has_scores
    yield c
    c.close()


@pytest.fixture
def results(conn):
    return analyse(conn, Thresholds(min_gold_items=1, min_pair_overlap=1), period="day", has_scores=True)


def by_id(rows, key="annotator_id"):
    return {r[key]: r for r in rows}


def test_latest_resubmission_wins(conn):
    label = conn.execute("SELECT label FROM labels WHERE item_id='i2' AND annotator_id='B'").fetchone()[0]
    assert label == "bad"


def test_overview(results):
    o = results.overview
    assert (o["n_labels"], o["n_items"], o["n_annotators"], o["n_gold_items"]) == (9, 4, 3, 2)
    assert o["gold_accuracy"] == pytest.approx(5 / 6)
    assert o["single_labelled_items"] == 1


def test_throughput_and_speed(results):
    a = by_id(results.annotators)
    assert a["A"]["n_labels"] == 4
    assert a["A"]["active_days"] == 1
    assert a["A"]["fast_share"] == pytest.approx(1 / 3)  # gaps: 10 s, 290 s, 300 s
    assert a["A"]["avg_gap_s"] == pytest.approx(200)
    assert a["C"]["fast_share"] == pytest.approx(0)


def test_gold_accuracy(results):
    a = by_id(results.annotators)
    assert a["A"]["gold_accuracy"] == pytest.approx(1.0)
    assert a["B"]["gold_accuracy"] == pytest.approx(1.0)
    assert a["C"]["gold_accuracy"] == pytest.approx(0.5)
    assert a["C"]["n_gold"] == 2


def test_peer_agreement(results):
    a = by_id(results.annotators)
    # A: i1 agrees with B not C (1/2), i2 agrees with both (2/2), i3 disagrees (0/1)
    assert a["A"]["peer_agreement"] == pytest.approx(3 / 5)
    assert a["B"]["peer_agreement"] == pytest.approx(3 / 5)
    assert a["C"]["peer_agreement"] == pytest.approx(2 / 4)


def test_consensus_and_hotspots(results):
    hot = results.hotspots
    assert [h["item_id"] for h in hot] == ["i3", "i1", "i2"]  # single-label i4 excluded
    i3, i1 = hot[0], hot[1]
    assert i3["majority_label"] is None  # tie
    assert i1["majority_label"] == "good"
    assert i1["agreement"] == pytest.approx(2 / 3)
    assert i1["breakdown"] == "good x2, bad x1"


def test_confused_pairs_and_class_disagreement(results):
    pairs = results.confused_pairs
    assert len(pairs) == 1
    assert (pairs[0]["label_1"], pairs[0]["label_2"], pairs[0]["n_pairs"]) == ("bad", "good", 3)
    cls = by_id(results.class_disagreement, "label")
    # "good" used 3 times with peers: i1 A (1 of 2 peers disagree), i1 B (1/2), i3 A (1/1)
    assert cls["good"]["disagreement"] == pytest.approx(3 / 5)


def test_gold_confusion(results):
    assert results.gold_confusion == {"good": {"good": 2, "bad": 1}, "bad": {"bad": 3}}


def test_drift_by_day(results):
    days = by_id(results.drift, "period")
    assert set(days) == {"2026-01-05", "2026-01-12"}
    assert days["2026-01-05"]["gold_accuracy"] == pytest.approx(1.0)
    assert days["2026-01-12"]["gold_accuracy"] == pytest.approx(0.5)
    assert results.label_mix["2026-01-12"] == {"bad": 2}


def test_pairwise_kappa_present(results):
    pairs = {(p["annotator_a"], p["annotator_b"]): p for p in results.pairwise}
    assert pairs[("A", "B")]["shared_items"] == 3
    assert pairs[("A", "B")]["raw_agreement"] == pytest.approx(2 / 3)


def test_rereview_reasons():
    rows = [
        # unanimous but against gold -> the gold answer is suspect
        row("g1", "A", "bad", "2026-01-05T10:00:00", gold="good"),
        row("g1", "B", "bad", "2026-01-05T10:01:00", gold="good"),
        row("g1", "C", "bad", "2026-01-05T10:02:00", gold="good"),
        # tie
        row("t1", "A", "good", "2026-01-05T10:03:00"),
        row("t1", "B", "bad", "2026-01-05T10:04:00"),
        # weak majority: 2 of 4 with the other two split
        row("w1", "A", "good", "2026-01-05T10:05:00"),
        row("w1", "B", "good", "2026-01-05T10:06:00"),
        row("w1", "C", "bad", "2026-01-05T10:07:00"),
        row("w1", "D", "meh", "2026-01-05T10:08:00"),
        # majority only exists thanks to flagged annotator D
        row("f1", "A", "good", "2026-01-05T10:09:00"),
        row("f1", "B", "bad", "2026-01-05T10:10:00"),
        row("f1", "D", "good", "2026-01-05T10:11:00"),
    ]
    c = open_db()
    load(rows, c)
    queue = {r["item_id"]: r for r in rereview_queue(c, {"D"}, Thresholds())}
    assert queue["g1"]["reasons"] == "gold_disputed" and queue["g1"]["priority"] == 1
    assert queue["t1"]["reasons"] == "no_majority"
    assert "low_agreement" in queue["w1"]["reasons"] and queue["w1"]["priority"] == 2
    assert queue["f1"]["reasons"] == "flagged_majority" and queue["f1"]["priority"] == 3
    # without anyone flagged, f1 is a clean 2-1 majority
    assert "f1" not in {r["item_id"] for r in rereview_queue(c, set(), Thresholds())}


def test_wilson_interval():
    lo, hi = wilson_interval(8, 10)
    assert lo == pytest.approx(0.4902, abs=1e-3)
    assert hi == pytest.approx(0.9433, abs=1e-3)


@pytest.mark.parametrize(
    "bad_rows, message",
    [
        ([{"item_id": "1", "label": "x", "timestamp": "2026-01-01"}], "annotator_id"),
        ([row("1", "A", "x", "yesterday")], "ISO 8601"),
        ([row("1", "A", "", "2026-01-01")], "empty label"),
        ([row("1", "A", "x", "2026-01-01", score="five")], "not a number"),
        ([], "no rows"),
    ],
)
def test_validation_errors(bad_rows, message):
    with pytest.raises(DataError, match=message):
        load(bad_rows, open_db())


def test_reads_jsonl(tmp_path):
    path = tmp_path / "labels.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in ROWS[:3]) + "\n\n")
    assert [r["item_id"] for r in read_records(path)] == ["i1", "i2", "i3"]


def test_rejects_unknown_format(tmp_path):
    path = tmp_path / "labels.xlsx"
    path.write_text("")
    with pytest.raises(DataError, match="unsupported"):
        read_records(path)
