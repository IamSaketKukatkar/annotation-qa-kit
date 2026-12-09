"""All SQL used by the toolkit, in one place.

The aggregation work (counts, joins, majority votes, time buckets) lives in
SQLite. Python only does the statistics that SQL is bad at (kappa, alpha,
confidence intervals) and the formatting.
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS labels (
    item_id      TEXT NOT NULL,
    annotator_id TEXT NOT NULL,
    label        TEXT NOT NULL,
    score        REAL,
    ts           TEXT NOT NULL,           -- 'YYYY-MM-DD HH:MM:SS'
    PRIMARY KEY (item_id, annotator_id)
);
CREATE INDEX IF NOT EXISTS idx_labels_annotator_ts ON labels (annotator_id, ts);

CREATE TABLE IF NOT EXISTS gold (
    item_id    TEXT PRIMARY KEY,
    gold_label TEXT NOT NULL
);

-- How many votes each label got on each item.
CREATE VIEW IF NOT EXISTS item_votes AS
SELECT item_id,
       label,
       COUNT(*)                                     AS votes,
       SUM(COUNT(*)) OVER (PARTITION BY item_id)    AS n_labels
FROM labels
GROUP BY item_id, label;

-- One row per item: majority label (NULL on a tie) and how strong it is.
CREATE VIEW IF NOT EXISTS item_consensus AS
WITH ranked AS (
    SELECT *,
           RANK()   OVER (PARTITION BY item_id ORDER BY votes DESC) AS rnk,
           COUNT(*) OVER (PARTITION BY item_id)                     AS n_distinct
    FROM item_votes
)
SELECT item_id,
       n_labels,
       n_distinct,
       MAX(votes)                                              AS top_votes,
       CASE WHEN SUM(rnk = 1) = 1
            THEN MAX(CASE WHEN rnk = 1 THEN label END) END     AS majority_label,
       1.0 * MAX(votes) / n_labels                             AS agreement
FROM ranked
GROUP BY item_id;

-- Every label next to its peers on the same item: how many other annotators
-- labelled the item and how many of them chose the same label.
CREATE VIEW IF NOT EXISTS label_peer AS
SELECT l.item_id,
       l.annotator_id,
       l.label,
       l.score,
       l.ts,
       v.n_labels - 1 AS n_peers,
       v.votes - 1    AS peers_agree
FROM labels l
JOIN item_votes v ON v.item_id = l.item_id AND v.label = l.label;
"""

# Per-annotator throughput, speed, gold accuracy and agreement with peers.
#   :fast_seconds    a gap shorter than this counts as a "fast" label
#   :session_seconds gaps longer than this are breaks, not labelling time
ANNOTATOR_STATS = """
WITH gaps AS (
    SELECT annotator_id,
           ts,
           (julianday(ts) - julianday(LAG(ts) OVER (PARTITION BY annotator_id ORDER BY ts)))
               * 86400.0 AS gap_s
    FROM labels
),
activity AS (
    SELECT annotator_id,
           COUNT(*)                                            AS n_labels,
           COUNT(DISTINCT date(ts))                            AS active_days,
           MIN(ts)                                             AS first_ts,
           MAX(ts)                                             AS last_ts,
           SUM(gap_s < :session_seconds)                       AS n_session_gaps,
           SUM(gap_s < :fast_seconds)                          AS n_fast,
           AVG(CASE WHEN gap_s < :session_seconds THEN gap_s END) AS avg_gap_s
    FROM gaps
    GROUP BY annotator_id
),
gold_acc AS (
    SELECT l.annotator_id,
           COUNT(*)                    AS n_gold,
           SUM(l.label = g.gold_label) AS n_gold_correct
    FROM labels l
    JOIN gold g ON g.item_id = l.item_id
    GROUP BY l.annotator_id
),
peer AS (
    SELECT annotator_id,
           SUM(n_peers)     AS peer_pairs,
           SUM(peers_agree) AS peer_agree
    FROM label_peer
    GROUP BY annotator_id
)
SELECT a.annotator_id,
       a.n_labels,
       a.active_days,
       1.0 * a.n_labels / a.active_days                   AS labels_per_day,
       a.avg_gap_s,
       1.0 * a.n_fast / NULLIF(a.n_session_gaps, 0)       AS fast_share,
       COALESCE(g.n_gold, 0)                              AS n_gold,
       COALESCE(g.n_gold_correct, 0)                      AS n_gold_correct,
       1.0 * g.n_gold_correct / g.n_gold                  AS gold_accuracy,
       p.peer_pairs,
       1.0 * p.peer_agree / NULLIF(p.peer_pairs, 0)       AS peer_agreement,
       a.first_ts,
       a.last_ts
FROM activity a
LEFT JOIN gold_acc g ON g.annotator_id = a.annotator_id
LEFT JOIN peer p     ON p.annotator_id = a.annotator_id
ORDER BY a.annotator_id;
"""

OVERVIEW = """
SELECT (SELECT COUNT(*) FROM labels)                         AS n_labels,
       (SELECT COUNT(DISTINCT item_id) FROM labels)          AS n_items,
       (SELECT COUNT(DISTINCT annotator_id) FROM labels)     AS n_annotators,
       (SELECT COUNT(*) FROM gold
         WHERE item_id IN (SELECT item_id FROM labels))      AS n_gold_items,
       (SELECT 1.0 * SUM(l.label = g.gold_label) / COUNT(*)
          FROM labels l JOIN gold g ON g.item_id = l.item_id) AS gold_accuracy,
       (SELECT 1.0 * SUM(peers_agree) / NULLIF(SUM(n_peers), 0)
          FROM label_peer)                                   AS peer_agreement,
       (SELECT MIN(ts) FROM labels)                          AS first_ts,
       (SELECT MAX(ts) FROM labels)                          AS last_ts,
       (SELECT AVG(n_labels) FROM item_consensus)            AS labels_per_item,
       (SELECT SUM(n_labels < 2) FROM item_consensus)        AS single_labelled_items;
"""

# Labels per item, for Krippendorff's alpha and Fleiss' kappa.
ITEM_LABELS = "SELECT item_id, label, score FROM labels ORDER BY item_id, annotator_id;"

# Every pair of annotators on every shared item, for pairwise Cohen's kappa.
ANNOTATOR_PAIRS = """
SELECT a.annotator_id AS annotator_a,
       b.annotator_id AS annotator_b,
       a.label        AS label_a,
       b.label        AS label_b
FROM labels a
JOIN labels b ON b.item_id = a.item_id AND a.annotator_id < b.annotator_id
ORDER BY annotator_a, annotator_b, a.item_id;
"""

# Which pairs of labels get confused with each other most often.
CONFUSED_LABEL_PAIRS = """
WITH pairs AS (
    SELECT MIN(a.label, b.label) AS label_1,
           MAX(a.label, b.label) AS label_2
    FROM labels a
    JOIN labels b ON b.item_id = a.item_id AND a.annotator_id < b.annotator_id
    WHERE a.label <> b.label
)
SELECT label_1,
       label_2,
       COUNT(*)                                         AS n_pairs,
       1.0 * COUNT(*) / SUM(COUNT(*)) OVER ()           AS share_of_disagreements
FROM pairs
GROUP BY label_1, label_2
ORDER BY n_pairs DESC, label_1, label_2;
"""

# For each label class: how often do peers contradict it?
CLASS_DISAGREEMENT = """
SELECT label,
       COUNT(*)                                           AS n_labels,
       1.0 - 1.0 * SUM(peers_agree) / NULLIF(SUM(n_peers), 0) AS disagreement
FROM label_peer
WHERE n_peers > 0
GROUP BY label
ORDER BY disagreement DESC, label;
"""

# Gold label vs submitted label, for a confusion matrix.
GOLD_CONFUSION = """
SELECT g.gold_label, l.label, COUNT(*) AS n
FROM labels l
JOIN gold g ON g.item_id = l.item_id
GROUP BY g.gold_label, l.label;
"""

# Items with the weakest consensus.
HOTSPOT_ITEMS = """
SELECT c.item_id,
       c.n_labels,
       c.n_distinct,
       c.majority_label,
       c.agreement,
       g.gold_label,
       (SELECT group_concat(label || ' x' || votes, ', ')
          FROM (SELECT label, votes FROM item_votes v
                 WHERE v.item_id = c.item_id
                 ORDER BY votes DESC, label)) AS breakdown
FROM item_consensus c
LEFT JOIN gold g ON g.item_id = c.item_id
WHERE c.n_labels >= 2
ORDER BY c.agreement ASC, c.n_labels DESC, c.item_id
LIMIT :limit;
"""

ITEM_DETAIL = """
SELECT c.item_id, c.n_labels, c.n_distinct, c.majority_label, c.agreement, g.gold_label
FROM item_consensus c
LEFT JOIN gold g ON g.item_id = c.item_id
ORDER BY c.item_id;
"""

ITEM_VOTES_BY_ANNOTATOR = "SELECT item_id, annotator_id, label FROM labels ORDER BY item_id;"

# Time buckets. The bucket expression is picked from this whitelist and
# formatted into the queries below; it is never taken from user input.
PERIODS = {
    "day": "date(ts)",
    "week": "strftime('%Y-W%W', ts)",
    "month": "strftime('%Y-%m', ts)",
}

DRIFT_BY_PERIOD = """
SELECT {period}                                                    AS period,
       COUNT(*)                                                    AS n_labels,
       COUNT(DISTINCT p.annotator_id)                              AS n_annotators,
       SUM(g.item_id IS NOT NULL)                                  AS n_gold,
       1.0 * SUM(p.label = g.gold_label) / NULLIF(SUM(g.item_id IS NOT NULL), 0) AS gold_accuracy,
       1.0 * SUM(p.peers_agree) / NULLIF(SUM(p.n_peers), 0)        AS peer_agreement,
       AVG(p.score)                                                AS avg_score
FROM label_peer p
LEFT JOIN gold g ON g.item_id = p.item_id
GROUP BY 1
ORDER BY 1;
"""

LABEL_MIX_BY_PERIOD = """
SELECT {period} AS period, label, COUNT(*) AS n
FROM labels
GROUP BY 1, 2
ORDER BY 1, 2;
"""

ANNOTATOR_BY_PERIOD = """
SELECT p.annotator_id,
       {period}                       AS period,
       COUNT(*)                       AS n_labels,
       SUM(p.n_peers)                 AS peer_pairs,
       SUM(p.peers_agree)             AS peer_agree,
       SUM(g.item_id IS NOT NULL)     AS n_gold,
       SUM(p.label = g.gold_label)    AS n_gold_correct
FROM label_peer p
LEFT JOIN gold g ON g.item_id = p.item_id
GROUP BY 1, 2
ORDER BY 1, 2;
"""
