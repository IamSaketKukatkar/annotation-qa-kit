# annotation-qa-kit

[![CI](https://github.com/IamSaketKukatkar/annotation-qa-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/IamSaketKukatkar/annotation-qa-kit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Quality control for human annotation and LLM-evaluation labels, in Python and SQL.

Point it at a label export (CSV or JSONL). It loads the labels into SQLite and writes a
quality report (Markdown and HTML) plus a CSV of the items a reviewer should look at again.

```bash
python -m annotation_qa report labels.csv
```

## The problem

When a team of reviewers labels data for RLHF, SFT or model evaluation, the lead has to
answer the same questions every day:

- **Who is accurate?** How does each reviewer score on gold (honeypot) items, and is that
  number solid or just a few unlucky items?
- **Do reviewers agree?** Is the data reliable enough to train or evaluate on, or is the
  guideline ambiguous?
- **Where is the confusion?** Which label boundaries and which items cause most of the
  disagreement, and do some gold answers look wrong?
- **Is anything changing?** Is someone rushing, or getting worse week over week?
- **What should be re-reviewed?** A short, ranked list, not "everything with a disagreement".

Spreadsheets answer these slowly and inconsistently. This kit answers them in one command
from the raw export, with the counting done in SQL and the statistics checked against
published values.

## What it checks

| Area | Metric | Where it is computed |
|---|---|---|
| Throughput | labels, active days, labels per day, average gap between labels | SQL (window functions) |
| Rushing | share of labels sent within N seconds of the previous one | SQL (`LAG`) |
| Accuracy | accuracy on gold items with a 95% Wilson interval | SQL + Python |
| Agreement, per reviewer | peer agreement: how often a reviewer's label matches each co-reviewer's | SQL view |
| Agreement, pairs | Cohen's kappa for every pair of reviewers who share enough items | Python / numpy |
| Agreement, team | Krippendorff's alpha (nominal; ordinal and interval for numeric scores) and Fleiss' kappa | Python / numpy |
| Hotspots | label pairs that get confused, labels most often contradicted, gold-vs-label confusion matrix, weakest-consensus items | SQL |
| Drift | gold accuracy, peer agreement, average score and label mix per day / week / month; per-reviewer drop in the latest periods | SQL + Python |
| Re-review queue | ties, weak majorities, gold answers a clear majority disputes, majorities that depend on flagged reviewers | SQL + Python |

## Quickstart

```bash
git clone https://github.com/IamSaketKukatkar/annotation-qa-kit.git
cd annotation-qa-kit
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python -m annotation_qa report data/sample_labels.csv     # writes qa_report/
python -m pytest                                          # 43 tests
```

Output, in `qa_report/` (or `--out DIR`):

| File | What it is |
|---|---|
| `report.md` | the full report, readable on GitHub or in any editor |
| `report.html` | the same report as one self-contained page, with a drift chart (no JavaScript) |
| `rereview_queue.csv` | items to look at again: `item_id, priority, reasons, votes, majority_label, gold_label, annotators` |

Useful options:

```bash
python -m annotation_qa report labels.jsonl --gold gold.csv   # gold answers in a separate file
python -m annotation_qa report labels.csv --period day        # drift by day instead of week
python -m annotation_qa report labels.csv --db qa.sqlite      # keep the SQLite DB for your own queries
python -m annotation_qa report labels.csv --min-gold-accuracy 0.85 --fast-seconds 15
python -m annotation_qa sample data/my_sample.csv --items 500 # generate synthetic data
```

## Input format

One row per label. CSV or JSONL; extra columns are ignored.

| Column | Required | Example | Notes |
|---|---|---|---|
| `item_id` | yes | `resp_0042` | the thing being judged |
| `annotator_id` | yes | `ann_07` | |
| `label` | yes | `minor_issue` | any categorical label |
| `timestamp` | yes | `2026-03-02T10:15:00` | ISO 8601 |
| `score` | no | `4` | numeric rubric score; enables ordinal and interval alpha |
| `gold_label` | no | `good` | filled only on gold items (or pass `--gold gold.csv`) |

Data checks are part of the report: missing columns, empty fields, bad timestamps and
non-numeric scores stop the run with the row number. If a reviewer labelled the same item
twice, the latest label (by timestamp) is kept and the report says how many were replaced.

## Sample report

`data/sample_labels.csv` is **synthetic**: 12 reviewers grading 2,000 chatbot responses over
six weeks as `good / minor_issue / major_issue / unsafe` with a 1–5 helpfulness score, about
6,400 labels in all. Problems were planted on purpose (see
[`annotation_qa/sample.py`](annotation_qa/sample.py)): one reviewer who rushes, one whose
quality drops in the last two weeks, a blurry minor/major boundary, three wrong gold answers
and a few re-submissions.

The full output is committed in [`examples/`](examples/): [report.md](examples/report.md),
[report.html](examples/report.html) and [rereview_queue.csv](examples/rereview_queue.csv).
CI rebuilds it on every push and fails if it changes, so it always matches the code.

![Summary of the sample report](docs/report-summary.jpg)

Excerpt from the reviewer table:

| Annotator | Labels | Avg gap | Fast | Gold n | Gold acc (95% CI) | Peer agr. | Mean κ | Flags |
|---|---:|---:|---:|---:|---|---:|---:|---|
| ann_01 | 514 | 142 s | 0% | 83 | 93% (85%–97%) | 82% | 0.73 | |
| ann_07 | 496 | 12 s | 100% | 78 | 59% (48%–69%) | 58% | 0.39 | low gold accuracy, low peer agreement, labelling too fast |
| ann_11 | 552 | 144 s | 0% | 91 | 74% (64%–82%) | 71% | 0.58 | quality dropping |

What it finds, and what a lead would do with it:

- **ann_07** answers every 12 seconds and is right on 59% of gold items: pull them off the
  queue and re-check their work.
- **ann_11** looks fine on overall averages, but their peer agreement fell from 79% to 51% and
  gold accuracy from 87% to 29% in the last two weeks. Averages hide this; the drift check
  does not.
- **minor_issue vs major_issue** causes 46% of all disagreements: the guideline needs
  examples at that boundary.
- **13 gold items** are contradicted by a clear majority. All three planted wrong gold answers
  are among them; the other ten sit on the same blurry minor/major boundary. Either way, fix
  the gold before using it to score people.
- 234 items go into the re-review queue, ranked: disputed gold and ties first, then weak
  majorities, then items whose majority depends on a flagged reviewer.

![Drift section of the sample report](docs/report-drift.jpg)

## The metrics, explained

**Gold accuracy with a Wilson interval.** 20 out of 25 is 80%, but the 95% interval is about
61%–91%. A reviewer is flagged only when the whole interval is below the target (80% by
default), so nobody gets flagged because of a few unlucky gold items.

**Peer agreement.** For each label, how many of the other reviewers on that item chose the
same label. It needs no gold data, so it covers every item, and it is computed with one SQL
view (`label_peer`).

**Cohen's kappa** (two reviewers). Raw agreement corrected for the agreement two reviewers
would reach by chance, given how often each one uses each label:
κ = (p_o − p_e) / (1 − p_e). Reported for every pair that shares at least 15 items.

**Fleiss' kappa** (a group). Extends the idea to many reviewers, but assumes every item has
the same number of labels. Real queues rarely do, so it is computed on the items that have
the most common count, and the report says how many that is.

**Krippendorff's alpha** (a group, the headline number). α = 1 − D_observed / D_expected,
from the coincidence matrix. It works with any number of reviewers and with missing labels.
The ordinal and interval versions give partial credit for near-misses on a numeric rubric
(4 vs 5 is closer than 1 vs 5).

Rough reading (Landis & Koch): < 0.20 slight, 0.21–0.40 fair, 0.41–0.60 moderate,
0.61–0.80 substantial, > 0.80 almost perfect. Krippendorff suggests α ≥ 0.80 for reliable
data and 0.67–0.80 for tentative conclusions.

**Drift.** For each reviewer, the latest two periods are compared with everything before. A
drop is flagged when it is (1) at least 10 points worse than the *team's* median drop, so a
change everyone shares (harder batch, one drifting teammate pulling down everyone's peer
agreement) is not blamed on one person, and (2) significant in a one-sided two-proportion
z-test at the 1% level, since every reviewer is tested at once.

**Re-review queue.** One row per item, with all the reasons that apply:

| Reason | Priority | Meaning |
|---|---:|---|
| `gold_disputed` | 1 | a clear majority disagrees with the gold answer: check the gold |
| `no_majority` | 1 | the vote is tied: needs a tie-breaking label |
| `low_agreement` | 2 | the majority holds less than 60% of the votes |
| `flagged_majority` | 3 | remove the flagged reviewers' votes and the majority changes |

## Tested against published values

The agreement statistics are written out in plain numpy
([`annotation_qa/agreement.py`](annotation_qa/agreement.py)) and checked against worked
examples from the literature:

| Statistic | Example | Published | This code |
|---|---|---:|---:|
| Cohen's kappa | 50 proposals, 2 readers (the standard 2×2 example) | 0.40 | 0.400 |
| Fleiss' kappa | 10 subjects, 14 raters, 5 categories (Fleiss 1971 / Wikipedia) | 0.210 | 0.210 |
| Krippendorff's alpha, nominal | 4 observers, 12 units, missing data (Krippendorff 2011) | 0.743 | 0.743 |
| Krippendorff's alpha, ordinal | same data | 0.815 | 0.815 |
| Krippendorff's alpha, interval | same data | 0.849 | 0.849 |

The SQL metrics are tested on a small hand-made dataset where every number can be worked
out on paper (`tests/test_sql_metrics.py`), and an end-to-end test checks that the report
flags exactly the two planted problem reviewers across different random samples.

## How it is built

```
annotation_qa/
  loader.py     read CSV/JSONL, validate, load into SQLite (latest re-submission wins)
  queries.py    all SQL: schema, views (item_votes, item_consensus, label_peer), metric queries
  agreement.py  Cohen's kappa, Fleiss' kappa, Krippendorff's alpha in numpy
  metrics.py    runs the queries, adds Wilson intervals, drift tests and the re-review queue
  report.py     builds the report once, renders it to Markdown and HTML (inline SVG chart)
  sample.py     seeded synthetic dataset with planted problems
  cli.py        `python -m annotation_qa report | sample`
tests/          43 pytest tests
examples/       the report built from data/sample_labels.csv
```

Dependencies: Python 3.10+, `numpy`, and the standard library (`sqlite3`, `csv`, `argparse`).
`pytest` for the tests.

SQL does the counting, joining and time-bucketing; Python does what SQL is bad at (kappa,
alpha, intervals, tests) and the formatting. Keep the database with `--db qa.sqlite` to ask
your own questions, for example:

```sql
-- reviewers whose labels most often end up in the minority
SELECT annotator_id, AVG(peers_agree * 1.0 / n_peers) AS agreement
FROM label_peer WHERE n_peers > 0
GROUP BY annotator_id ORDER BY agreement LIMIT 5;
```

## Limitations

- One categorical label per row plus an optional numeric score. Multi-label and span
  annotations would need their own agreement measures.
- Peer agreement and the majority vote assume reviewers are interchangeable; a senior
  reviewer's vote is not weighted more.
- Thresholds are starting points. Tune them per project with the CLI options or
  `metrics.Thresholds`.

## Related

[llm-eval-harness](https://github.com/IamSaketKukatkar/llm-eval-harness) runs LLM-as-judge
evaluations and compares judge scores with human ratings. This kit sits before that step:
it checks that the human labels themselves are good enough to trust.

## License

MIT
