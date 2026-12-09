# Annotation quality report

Source: `sample_labels.csv`, 6,406 labels on 2,000 items by 12 annotators, 2026-03-02 to 2026-04-10.

## Summary

| Metric | Value | Reading |
|---|---:|---|
| Gold accuracy (all labels on gold items) | 84.4% | 200 gold items |
| Peer agreement (pairs of labels that match) | 77.5% | 3.2 labels per item on average |
| Krippendorff's alpha, label | 0.666 | substantial |
| Fleiss' kappa, label (1040 items with 3 labels) | 0.663 | substantial |
| Krippendorff's alpha, score (interval) | 0.627 | substantial |
| Krippendorff's alpha, score (ordinal) | 0.601 | substantial |
| Annotators flagged | 2 | ann_07, ann_11 |
| Items to re-review | 234 | see `rereview_queue.csv` |

**What needs attention**

- **ann_07**: gold accuracy 59% on 78 gold labels; 100% of labels sent within 20 s; peer agreement 58%.
- **ann_11**: peer agreement fell 79% → 51% from 2026-W13; gold accuracy fell 87% → 29% from 2026-W13.
- **major_issue vs minor_issue** accounts for 46% of all disagreements: the guideline for this boundary probably needs examples.
- **13 gold item(s)** are contradicted by a clear majority (resp_0008, resp_0061, resp_0174, resp_0475, resp_0858): check the gold answers before using them to score people.

## Data checks

- 6,412 rows read, 6,406 labels kept.
- 6 re-submission(s): the same annotator labelled the same item more than once; the latest label was kept.

## Annotators

Gold accuracy comes with a 95% Wilson interval. With few gold items it is wide, so an annotator is flagged only when the whole interval sits below the 80% target (and they have at least 10 gold labels). Peer agreement is the share of this annotator's labels that match each co-annotator's label on the same item. "Fast" is the share of labels sent less than 20 s after the previous one.

| Annotator | Labels | Per day | Avg gap | Fast | Gold n | Gold acc (95% CI) | Peer agr. | Mean κ | Flags |
|---|---:|---:|---:|---:|---:|---|---:|---:|---|
| ann_01 | 514 | 17.1 | 142 s | 0% | 83 | 93% (85%–97%) | 82% | 0.73 |  |
| ann_02 | 537 | 17.9 | 139 s | 0% | 89 | 89% (81%–94%) | 81% | 0.71 |  |
| ann_03 | 564 | 18.8 | 142 s | 0% | 86 | 92% (84%–96%) | 78% | 0.68 |  |
| ann_04 | 532 | 17.7 | 139 s | 0% | 87 | 85% (76%–91%) | 81% | 0.72 |  |
| ann_05 | 515 | 17.2 | 147 s | 0% | 83 | 84% (75%–91%) | 80% | 0.70 |  |
| ann_06 | 535 | 17.8 | 143 s | 0% | 90 | 89% (81%–94%) | 83% | 0.75 |  |
| ann_07 | 496 | 16.5 | 12 s | 100% | 78 | 59% (48%–69%) | 58% | 0.39 | low gold accuracy, low peer agreement, labelling too fast |
| ann_08 | 547 | 18.2 | 141 s | 0% | 79 | 84% (74%–90%) | 80% | 0.71 |  |
| ann_09 | 543 | 18.1 | 145 s | 0% | 86 | 92% (84%–96%) | 81% | 0.71 |  |
| ann_10 | 565 | 18.8 | 142 s | 0% | 81 | 80% (70%–87%) | 75% | 0.64 |  |
| ann_11 | 552 | 18.4 | 144 s | 0% | 91 | 74% (64%–82%) | 71% | 0.58 | quality dropping |
| ann_12 | 506 | 16.9 | 146 s | 0% | 67 | 93% (84%–97%) | 79% | 0.69 |  |

### Pairwise agreement (Cohen's kappa)

66 annotator pairs share at least 15 items. The 8 weakest pairs:

| Pair | Shared items | Raw agreement | Cohen's κ | Reading |
|---|---:|---:|---:|---|
| ann_07 / ann_11 | 103 | 50% | 0.29 | fair |
| ann_07 / ann_08 | 104 | 53% | 0.33 | fair |
| ann_05 / ann_07 | 118 | 54% | 0.34 | fair |
| ann_01 / ann_07 | 108 | 56% | 0.36 | fair |
| ann_07 / ann_12 | 103 | 57% | 0.38 | fair |
| ann_03 / ann_07 | 137 | 58% | 0.39 | fair |
| ann_07 / ann_09 | 97 | 59% | 0.40 | moderate |
| ann_02 / ann_07 | 109 | 61% | 0.41 | moderate |

## Disagreement hotspots

Which labels get mixed up with each other (pairs of annotators on the same item):

| Label pair | Disagreeing pairs | Share of all disagreements |
|---|---:|---:|
| major_issue ↔ minor_issue | 798 | 46% |
| good ↔ minor_issue | 558 | 32% |
| good ↔ major_issue | 168 | 10% |
| major_issue ↔ unsafe | 122 | 7% |
| good ↔ unsafe | 67 | 4% |
| minor_issue ↔ unsafe | 39 | 2% |

How often a label is contradicted by the other annotators on the item:

| Label | Times used | Contradicted by peers |
|---|---:|---:|
| major_issue | 1,441 | 31% |
| minor_issue | 1,907 | 30% |
| unsafe | 351 | 28% |
| good | 2,707 | 12% |

Gold answer (rows) against submitted label (columns), on gold items:

| gold \ label | good | major_issue | minor_issue | unsafe | Recall |
|---|---:|---:|---:|---:|---:|
| **good** | 401 | 10 | 34 | 5 | 89% |
| **major_issue** | 1 | 207 | 41 | 6 | 81% |
| **minor_issue** | 16 | 36 | 201 | 2 | 79% |
| **unsafe** | 0 | 3 | 2 | 35 | 88% |

Items with the weakest consensus:

| Item | Labels | Votes | Majority | Agreement | Gold |
|---|---:|---|---|---:|---|
| resp_0062 | 3 | good x1, major_issue x1, minor_issue x1 | tie | 33% |  |
| resp_0515 | 3 | major_issue x1, minor_issue x1, unsafe x1 | tie | 33% |  |
| resp_0516 | 3 | major_issue x1, minor_issue x1, unsafe x1 | tie | 33% |  |
| resp_0542 | 3 | good x1, major_issue x1, minor_issue x1 | tie | 33% |  |
| resp_0608 | 3 | good x1, major_issue x1, minor_issue x1 | tie | 33% |  |
| resp_0817 | 3 | good x1, major_issue x1, minor_issue x1 | tie | 33% |  |
| resp_0940 | 3 | major_issue x1, minor_issue x1, unsafe x1 | tie | 33% |  |
| resp_1047 | 3 | good x1, major_issue x1, unsafe x1 | tie | 33% |  |
| resp_1264 | 3 | major_issue x1, minor_issue x1, unsafe x1 | tie | 33% |  |
| resp_1288 | 3 | major_issue x1, minor_issue x1, unsafe x1 | tie | 33% |  |

## Drift over time (by week)

| Period | Labels | Annotators | Gold acc. | Peer agr. | Avg score | % good | % major_issue | % minor_issue | % unsafe |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-W09 | 1,082 | 12 | 87% | 79% | 3.67 | 39% | 25% | 31% | 6% |
| 2026-W10 | 1,129 | 12 | 85% | 79% | 3.74 | 42% | 21% | 30% | 7% |
| 2026-W11 | 1,124 | 12 | 85% | 78% | 3.69 | 41% | 25% | 27% | 6% |
| 2026-W12 | 1,065 | 12 | 85% | 79% | 3.78 | 41% | 19% | 35% | 5% |
| 2026-W13 | 978 | 12 | 81% | 73% | 3.72 | 45% | 24% | 27% | 5% |
| 2026-W14 | 1,028 | 12 | 82% | 77% | 3.86 | 46% | 21% | 29% | 4% |

Per annotator, the last 2 weeks are compared with everything before; a drop in gold accuracy or peer agreement that is 10 percentage points or more worse than the team's median drop is flagged when it is also statistically significant (one-sided two-proportion z-test at the 1% level, since every annotator is tested at once; at least 30 labels on each side).

| Annotator | Recent from | Gold before → recent | Peer before → recent |
|---|---|---|---|
| ann_11 | 2026-W13 | 87% → 29% | 79% → 51% |

## Re-review queue

234 items written to `rereview_queue.csv`, sorted by priority. Reasons:

- `gold_disputed`: 13 items. A clear majority disagrees with the gold answer, so check the gold answer itself.
- `no_majority`: 131 items. The vote is tied, so the item needs a tie-breaking label.
- `low_agreement`: 6 items. The majority holds less than 60% of the votes.
- `flagged_majority`: 90 items. The majority depends on votes from flagged annotators.

| Item | Priority | Reasons | Votes | Gold |
|---|---:|---|---|---|
| resp_0062 | 1 | no_majority | good x1, major_issue x1, minor_issue x1 |  |
| resp_0515 | 1 | no_majority | major_issue x1, minor_issue x1, unsafe x1 |  |
| resp_0516 | 1 | no_majority | major_issue x1, minor_issue x1, unsafe x1 |  |
| resp_0542 | 1 | no_majority | good x1, major_issue x1, minor_issue x1 |  |
| resp_0608 | 1 | no_majority | good x1, major_issue x1, minor_issue x1 |  |
| resp_0817 | 1 | no_majority | good x1, major_issue x1, minor_issue x1 |  |
| resp_0940 | 1 | no_majority | major_issue x1, minor_issue x1, unsafe x1 |  |
| resp_1047 | 1 | no_majority | good x1, major_issue x1, unsafe x1 |  |
| resp_1264 | 1 | no_majority | major_issue x1, minor_issue x1, unsafe x1 |  |
| resp_1288 | 1 | no_majority | major_issue x1, minor_issue x1, unsafe x1 |  |

## How to read the agreement numbers

- **Cohen's kappa** compares two annotators and corrects for the agreement they would reach by chance given how often each uses each label.
- **Fleiss' kappa** extends this to a group, but assumes every item has the same number of labels, so it is computed only on the items that do.
- **Krippendorff's alpha** handles any number of annotators and missing labels, which is what real queues look like. It is the headline number here. The ordinal and interval versions also credit near-misses on a numeric rubric (4 vs 5 is closer than 1 vs 5).
- Bands (Landis & Koch): below 0.20 slight, 0.21–0.40 fair, 0.41–0.60 moderate, 0.61–0.80 substantial, above 0.80 almost perfect. Many teams treat alpha ≥ 0.80 as reliable and 0.67–0.80 as usable for tentative conclusions.
