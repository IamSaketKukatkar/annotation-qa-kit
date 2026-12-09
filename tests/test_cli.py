"""End to end: generate the sample data, run the CLI, check it finds the planted problems."""

import csv
import json

import pytest

from annotation_qa.cli import main
from annotation_qa.sample import DRIFTER, RUSHER, generate, write_csv


@pytest.fixture(scope="module")
def report_dir(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("run")
    data = write_csv(generate(n_items=900, seed=3), tmp / "labels.csv")
    out = tmp / "out"
    assert main(["report", str(data), "--out", str(out), "--db", str(tmp / "qa.sqlite")]) == 0
    return out


def test_writes_all_outputs(report_dir):
    for name in ("report.md", "report.html", "rereview_queue.csv"):
        assert (report_dir / name).stat().st_size > 0
    html = (report_dir / "report.html").read_text()
    assert html.startswith("<!DOCTYPE html>") and "<svg" in html


def test_finds_planted_problems(report_dir):
    md = (report_dir / "report.md").read_text()
    summary = md.split("## Data checks")[0]
    assert f"**{RUSHER}**" in summary
    assert f"**{DRIFTER}**" in summary
    assert "major_issue vs minor_issue" in summary or "minor_issue vs major_issue" in summary
    annotators = md.split("## Annotators")[1].split("###")[0]
    rows = [[c.strip() for c in line.strip().strip("|").split("|")]
            for line in annotators.splitlines() if line.startswith("| ann_")]
    flagged = [cells[0] for cells in rows if cells[-1]]
    assert set(flagged) == {RUSHER, DRIFTER}


def test_rereview_queue_is_sorted_and_explained(report_dir):
    with (report_dir / "rereview_queue.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    priorities = [int(r["priority"]) for r in rows]
    assert priorities == sorted(priorities)
    allowed = {"gold_disputed", "no_majority", "low_agreement", "flagged_majority"}
    assert all(set(r["reasons"].split(";")) <= allowed for r in rows)


def test_sample_is_deterministic():
    assert generate(n_items=50, seed=1) == generate(n_items=50, seed=1)


def test_jsonl_input_and_separate_gold_file(tmp_path, capsys):
    rows = generate(n_items=200, seed=5)
    gold = {r["item_id"]: r["gold_label"] for r in rows if r["gold_label"]}
    with (tmp_path / "labels.jsonl").open("w") as fh:
        for r in rows:
            fh.write(json.dumps({k: v for k, v in r.items() if k != "gold_label"}) + "\n")
    with (tmp_path / "gold.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "gold_label"])
        w.writerows(gold.items())
    code = main(["report", str(tmp_path / "labels.jsonl"), "--gold", str(tmp_path / "gold.csv"),
                 "--out", str(tmp_path / "out"), "--period", "day"])
    assert code == 0
    assert f"{len(gold)} gold items" in (tmp_path / "out" / "report.md").read_text()


def test_bad_input_exits_with_message(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("item_id,label\n1,x\n")
    assert main(["report", str(bad), "--out", str(tmp_path / "o")]) == 2
    assert "missing required column" in capsys.readouterr().err
