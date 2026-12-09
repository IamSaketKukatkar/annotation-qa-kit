"""Turn analysis results into a Markdown report, an HTML report and a CSV queue.

The report is built once as a list of simple blocks (heading, paragraph,
table, list, chart) and then rendered twice, so the Markdown and HTML always
say the same thing.
"""

from __future__ import annotations

import csv
import html
import math
from dataclasses import dataclass
from pathlib import Path

from .agreement import interpret_kappa
from .metrics import Results

# --------------------------------------------------------------------- blocks


@dataclass
class Heading:
    text: str
    level: int = 2


@dataclass
class Para:
    text: str


@dataclass
class Bullets:
    items: list[str]


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]
    numeric: tuple[int, ...] = ()  # columns to right-align


@dataclass
class LineChart:
    title: str
    x: list[str]
    series: dict[str, list[float | None]]  # values between 0 and 1


def pct(x, digits: int = 0) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{100 * x:.{digits}f}%"


def num(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{x:.{digits}f}"


# --------------------------------------------------------------- the content


def build(res: Results, source: str, data_notes: list[str], queue_file: str) -> list:
    o, t = res.overview, res.thresholds
    ag = res.agreement
    flagged = [a for a in res.annotators if a["flags"]]
    blocks: list = [Heading("Annotation quality report", 1)]
    blocks.append(
        Para(
            f"Source: `{source}`, {o['n_labels']:,} labels on {o['n_items']:,} items by "
            f"{o['n_annotators']} annotators, {o['first_ts'][:10]} to {o['last_ts'][:10]}."
        )
    )

    # ---- headline
    blocks.append(Heading("Summary"))
    alpha = ag["krippendorff_nominal"]
    summary = Table(
        ["Metric", "Value", "Reading"],
        [
            ["Gold accuracy (all labels on gold items)", pct(o["gold_accuracy"], 1),
             f"{o['n_gold_items']} gold items"],
            ["Peer agreement (pairs of labels that match)", pct(o["peer_agreement"], 1),
             f"{num(o['labels_per_item'], 1)} labels per item on average"],
            ["Krippendorff's alpha, label", num(alpha, 3), interpret_kappa(alpha)],
        ],
        numeric=(1,),
    )
    if "fleiss" in ag:
        summary.rows.append(
            [f"Fleiss' kappa, label ({ag['fleiss_items']} items with {ag['fleiss_raters']} labels)",
             num(ag["fleiss"], 3), interpret_kappa(ag["fleiss"])]
        )
    if "krippendorff_score_interval" in ag:
        summary.rows.append(
            ["Krippendorff's alpha, score (interval)", num(ag["krippendorff_score_interval"], 3),
             interpret_kappa(ag["krippendorff_score_interval"])]
        )
        summary.rows.append(
            ["Krippendorff's alpha, score (ordinal)", num(ag["krippendorff_score_ordinal"], 3),
             interpret_kappa(ag["krippendorff_score_ordinal"])]
        )
    summary.rows.append(
        ["Annotators flagged", str(len(flagged)),
         ", ".join(a["annotator_id"] for a in flagged) or "none"]
    )
    summary.rows.append(["Items to re-review", str(len(res.rereview)), f"see `{queue_file}`"])
    blocks.append(summary)

    findings = _key_findings(res)
    if findings:
        blocks.append(Para("**What needs attention**"))
        blocks.append(Bullets(findings))

    if data_notes:
        blocks.append(Heading("Data checks"))
        blocks.append(Bullets(data_notes))

    # ---- annotators
    blocks.append(Heading("Annotators"))
    blocks.append(
        Para(
            f"Gold accuracy comes with a 95% Wilson interval. With few gold items it is wide, "
            f"so an annotator is flagged only when the whole interval sits below the "
            f"{pct(t.min_gold_accuracy)} target (and they have at least {t.min_gold_items} gold labels). Peer agreement is the share of this annotator's labels "
            f"that match each co-annotator's label on the same item. \"Fast\" is the share of "
            f"labels sent less than {t.fast_seconds:.0f} s after the previous one."
        )
    )
    blocks.append(
        Table(
            ["Annotator", "Labels", "Per day", "Avg gap", "Fast", "Gold n", "Gold acc (95% CI)",
             "Peer agr.", "Mean κ", "Flags"],
            [
                [
                    a["annotator_id"],
                    f"{a['n_labels']:,}",
                    num(a["labels_per_day"], 1),
                    f"{a['avg_gap_s']:.0f} s" if a["avg_gap_s"] is not None else "–",
                    pct(a["fast_share"]),
                    str(a["n_gold"]),
                    f"{pct(a['gold_accuracy'])} ({pct(a['gold_ci_low'])}–{pct(a['gold_ci_high'])})"
                    if a["n_gold"] else "–",
                    pct(a["peer_agreement"]),
                    num(a["mean_pair_kappa"]),
                    ", ".join(a["flags"]) or "",
                ]
                for a in res.annotators
            ],
            numeric=(1, 2, 3, 4, 5, 7, 8),
        )
    )

    if res.pairwise:
        blocks.append(Heading("Pairwise agreement (Cohen's kappa)", 3))
        shown = res.pairwise[:8]
        blocks.append(
            Para(
                f"{len(res.pairwise)} annotator pairs share at least {t.min_pair_overlap} items. "
                f"The {len(shown)} weakest pairs:"
            )
        )
        blocks.append(
            Table(
                ["Pair", "Shared items", "Raw agreement", "Cohen's κ", "Reading"],
                [
                    [f"{p['annotator_a']} / {p['annotator_b']}", str(p["shared_items"]),
                     pct(p["raw_agreement"]), num(p["kappa"]), interpret_kappa(p["kappa"])]
                    for p in shown
                ],
                numeric=(1, 2, 3),
            )
        )

    # ---- hotspots
    blocks.append(Heading("Disagreement hotspots"))
    if res.confused_pairs:
        blocks.append(Para("Which labels get mixed up with each other (pairs of annotators on the same item):"))
        blocks.append(
            Table(
                ["Label pair", "Disagreeing pairs", "Share of all disagreements"],
                [[f"{r['label_1']} ↔ {r['label_2']}", str(r["n_pairs"]), pct(r["share_of_disagreements"])]
                 for r in res.confused_pairs[:6]],
                numeric=(1, 2),
            )
        )
    if res.class_disagreement:
        blocks.append(Para("How often a label is contradicted by the other annotators on the item:"))
        blocks.append(
            Table(
                ["Label", "Times used", "Contradicted by peers"],
                [[r["label"], f"{r['n_labels']:,}", pct(r["disagreement"])] for r in res.class_disagreement],
                numeric=(1, 2),
            )
        )
    if res.gold_confusion:
        cats = sorted({c for row in res.gold_confusion.values() for c in row} | set(res.gold_confusion))
        blocks.append(Para("Gold answer (rows) against submitted label (columns), on gold items:"))
        rows = []
        for g in cats:
            if g not in res.gold_confusion:
                continue
            row = res.gold_confusion[g]
            total = sum(row.values())
            rows.append([f"**{g}**"] + [str(row.get(c, 0)) for c in cats] + [pct(row.get(g, 0) / total)])
        blocks.append(Table(["gold \\ label"] + cats + ["Recall"], rows, numeric=tuple(range(1, len(cats) + 2))))
    if res.hotspots:
        blocks.append(Para("Items with the weakest consensus:"))
        blocks.append(
            Table(
                ["Item", "Labels", "Votes", "Majority", "Agreement", "Gold"],
                [[h["item_id"], str(h["n_labels"]), h["breakdown"], h["majority_label"] or "tie",
                  pct(h["agreement"]), h["gold_label"] or ""] for h in res.hotspots[:10]],
                numeric=(1, 4),
            )
        )

    # ---- drift
    blocks.append(Heading(f"Drift over time (by {res.period})"))
    if len(res.drift) >= 2:
        blocks.append(
            LineChart(
                "Team quality by " + res.period,
                [d["period"] for d in res.drift],
                {
                    "Gold accuracy": [d["gold_accuracy"] for d in res.drift],
                    "Peer agreement": [d["peer_agreement"] for d in res.drift],
                },
            )
        )
    labels = sorted({lab for mix in res.label_mix.values() for lab in mix})
    rows = []
    for d in res.drift:
        mix = res.label_mix.get(d["period"], {})
        total = sum(mix.values()) or 1
        rows.append(
            [d["period"], f"{d['n_labels']:,}", str(d["n_annotators"]), pct(d["gold_accuracy"]),
             pct(d["peer_agreement"])]
            + ([num(d["avg_score"])] if "krippendorff_score_interval" in ag else [])
            + [pct(mix.get(lab, 0) / total) for lab in labels]
        )
    headers = ["Period", "Labels", "Annotators", "Gold acc.", "Peer agr."]
    headers += ["Avg score"] if "krippendorff_score_interval" in ag else []
    headers += [f"% {lab}" for lab in labels]
    blocks.append(Table(headers, rows, numeric=tuple(range(1, len(headers)))))

    moving = [d for d in res.annotator_drift if d["drifting"]]
    blocks.append(
        Para(
            f"Per annotator, the last {t.drift_window} {res.period}s are compared with everything "
            f"before; a drop in gold accuracy or peer agreement that is "
            f"{t.drift_drop * 100:.0f} percentage points or more worse than the team's median drop is flagged when it is also statistically significant (one-sided two-proportion z-test at the 1% level, since every annotator is tested at once; at least {t.drift_min_labels} labels on each side)."
        )
    )
    if moving:
        blocks.append(
            Table(
                ["Annotator", "Recent from", "Gold before → recent", "Peer before → recent"],
                [[d["annotator_id"], d["recent_from"],
                  f"{pct(d['gold_before'])} → {pct(d['gold_recent'])}",
                  f"{pct(d['peer_before'])} → {pct(d['peer_recent'])}"] for d in moving],
            )
        )
    else:
        blocks.append(Para("No annotator crossed the drift threshold."))

    # ---- re-review
    blocks.append(Heading("Re-review queue"))
    counts: dict[str, int] = {}
    for r in res.rereview:
        for reason in r["reasons"].split(";"):
            counts[reason] = counts.get(reason, 0) + 1
    explain = {
        "gold_disputed": "a clear majority disagrees with the gold answer, so check the gold answer itself",
        "no_majority": "the vote is tied, so the item needs a tie-breaking label",
        "low_agreement": f"the majority holds less than {pct(t.low_agreement)} of the votes",
        "flagged_majority": "the majority depends on votes from flagged annotators",
    }
    blocks.append(
        Para(f"{len(res.rereview)} items written to `{queue_file}`, sorted by priority. Reasons:")
    )
    blocks.append(Bullets([f"`{k}`: {counts[k]} items. {explain[k].capitalize()}." for k in explain if k in counts]))
    if res.rereview:
        blocks.append(
            Table(
                ["Item", "Priority", "Reasons", "Votes", "Gold"],
                [[r["item_id"], str(r["priority"]), r["reasons"], r["votes"], r["gold_label"]]
                 for r in res.rereview[:10]],
                numeric=(1,),
            )
        )

    blocks.append(Heading("How to read the agreement numbers"))
    blocks.append(
        Bullets(
            [
                "**Cohen's kappa** compares two annotators and corrects for the agreement they would "
                "reach by chance given how often each uses each label.",
                "**Fleiss' kappa** extends this to a group, but assumes every item has the same number "
                "of labels, so it is computed only on the items that do.",
                "**Krippendorff's alpha** handles any number of annotators and missing labels, which "
                "is what real queues look like. It is the headline number here. The ordinal and "
                "interval versions also credit near-misses on a numeric rubric (4 vs 5 is closer than 1 vs 5).",
                "Bands (Landis & Koch): below 0.20 slight, 0.21–0.40 fair, 0.41–0.60 moderate, "
                "0.61–0.80 substantial, above 0.80 almost perfect. Many teams treat alpha ≥ 0.80 as "
                "reliable and 0.67–0.80 as usable for tentative conclusions.",
            ]
        )
    )
    return blocks


def _key_findings(res: Results) -> list[str]:
    out = []
    for a in res.annotators:
        if a["flags"]:
            bits = []
            if "low gold accuracy" in a["flags"]:
                bits.append(f"gold accuracy {pct(a['gold_accuracy'])} on {a['n_gold']} gold labels")
            if "labelling too fast" in a["flags"]:
                bits.append(f"{pct(a['fast_share'])} of labels sent within {res.thresholds.fast_seconds:.0f} s")
            if "low peer agreement" in a["flags"]:
                bits.append(f"peer agreement {pct(a['peer_agreement'])}")
            if "quality dropping" in a["flags"]:
                d = next(d for d in res.annotator_drift if d["annotator_id"] == a["annotator_id"])
                names = {"gold": "gold accuracy", "peer": "peer agreement"}
                for m in d["drift_on"]:
                    bits.append(
                        f"{names[m]} fell {pct(d[m + '_before'])} → {pct(d[m + '_recent'])} "
                        f"from {d['recent_from']}"
                    )
            out.append(f"**{a['annotator_id']}**: {'; '.join(bits)}.")
    if res.confused_pairs:
        top = res.confused_pairs[0]
        out.append(
            f"**{top['label_1']} vs {top['label_2']}** accounts for {pct(top['share_of_disagreements'])} "
            "of all disagreements: the guideline for this boundary probably needs examples."
        )
    disputed = [r for r in res.rereview if "gold_disputed" in r["reasons"]]
    if disputed:
        out.append(
            f"**{len(disputed)} gold item(s)** are contradicted by a clear majority "
            f"({', '.join(r['item_id'] for r in disputed[:5])}): check the gold answers before "
            "using them to score people."
        )
    return out


# ------------------------------------------------------------------ renderers


def _md_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def to_markdown(blocks: list) -> str:
    out = []
    for b in blocks:
        if isinstance(b, Heading):
            out.append("#" * b.level + " " + b.text)
        elif isinstance(b, Para):
            out.append(b.text)
        elif isinstance(b, Bullets):
            out.append("\n".join(f"- {i}" for i in b.items))
        elif isinstance(b, Table):
            head = "| " + " | ".join(_md_cell(h) for h in b.headers) + " |"
            sep = "|" + "|".join("---:" if i in b.numeric else "---" for i in range(len(b.headers))) + "|"
            body = ["| " + " | ".join(_md_cell(c) for c in row) + " |" for row in b.rows]
            out.append("\n".join([head, sep, *body]))
        elif isinstance(b, LineChart):
            continue  # the table under it carries the same numbers
    return "\n\n".join(out) + "\n"


def _inline(text: str) -> str:
    """Escape text and turn **bold** and `code` into HTML."""
    s = html.escape(str(text))
    parts = s.split("**")
    s = "".join(f"<strong>{p}</strong>" if i % 2 else p for i, p in enumerate(parts))
    parts = s.split("`")
    return "".join(f"<code>{p}</code>" if i % 2 else p for i, p in enumerate(parts))


def _svg_chart(chart: LineChart) -> str:
    w, h, pad_l, pad_r, pad_t, pad_b = 720, 260, 44, 40, 16, 40
    n = len(chart.x)
    values = [v for s in chart.series.values() for v in s if v is not None]
    lo = max(0.0, math.floor((min(values) - 0.05) * 10) / 10) if values else 0.0
    hi = 1.0

    def px(i):
        return pad_l + (w - pad_l - pad_r) * (i / max(n - 1, 1))

    def py(v):
        return pad_t + (h - pad_t - pad_b) * (1 - (v - lo) / (hi - lo))

    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(chart.title)}">']
    tick = lo
    while tick <= hi + 1e-9:
        y = py(tick)
        parts.append(f'<line class="grid" x1="{pad_l}" x2="{w - pad_r}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="axis" x="{pad_l - 6}" y="{y + 4:.1f}" text-anchor="end">{tick * 100:.0f}%</text>')
        tick = round(tick + 0.1, 10)
    for i, label in enumerate(chart.x):
        parts.append(f'<text class="axis" x="{px(i):.1f}" y="{h - pad_b + 18}" text-anchor="middle">{html.escape(label)}</text>')
    for k, (name, series) in enumerate(chart.series.items()):
        pts = [(px(i), py(v)) for i, v in enumerate(series) if v is not None]
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        parts.append(f'<polyline class="s{k}" fill="none" stroke-width="2.5" points="{path}"/>')
        for x, y in pts:
            parts.append(f'<circle class="s{k}" cx="{x:.1f}" cy="{y:.1f}" r="3.5"/>')
    parts.append("</svg>")
    legend = " ".join(
        f'<span class="key"><span class="swatch s{k}"></span>{html.escape(name)}</span>'
        for k, name in enumerate(chart.series)
    )
    return f'<figure class="chart">{"".join(parts)}<figcaption>{legend}</figcaption></figure>'


CSS = """
:root { --bg:#fbfbfa; --fg:#1d1f21; --muted:#5f6368; --line:#e3e3e0; --head:#f1f1ee;
        --a:#2f6fdf; --b:#d9822b; --flag:#b3261e; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#17181a; --fg:#e8e8e6; --muted:#a0a3a7; --line:#2e3033; --head:#222326;
          --a:#7aa7ff; --b:#f0a65a; --flag:#ff8a80; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
       font:15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
main { max-width:1080px; margin:0 auto; padding:32px 16px 64px; }
h1 { font-size:28px; margin:0 0 4px; } h2 { margin-top:40px; border-bottom:1px solid var(--line); padding-bottom:6px; }
h3 { margin-top:28px; }
p, li { color:var(--fg); } code { background:var(--head); padding:1px 5px; border-radius:4px; font-size:13px; }
.table-wrap { overflow-x:auto; margin:12px 0 20px; }
table { border-collapse:collapse; width:100%; font-size:13.5px; font-variant-numeric:tabular-nums; }
th, td { padding:6px 10px; border-bottom:1px solid var(--line); text-align:left; white-space:nowrap; }
th { background:var(--head); font-weight:600; } td.num, th.num { text-align:right; }
td.flags { color:var(--flag); font-weight:600; }
.chart svg { width:100%; height:auto; } .grid { stroke:var(--line); } .axis { fill:var(--muted); font-size:11px; }
polyline.s0 { stroke:var(--a); } circle.s0, .swatch.s0 { fill:var(--a); background:var(--a); }
polyline.s1 { stroke:var(--b); } circle.s1, .swatch.s1 { fill:var(--b); background:var(--b); }
figcaption { color:var(--muted); font-size:13px; } .key { margin-right:16px; }
.swatch { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; }
"""


def to_html(blocks: list) -> str:
    body = []
    for b in blocks:
        if isinstance(b, Heading):
            body.append(f"<h{b.level}>{_inline(b.text)}</h{b.level}>")
        elif isinstance(b, Para):
            body.append(f"<p>{_inline(b.text)}</p>")
        elif isinstance(b, Bullets):
            body.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in b.items) + "</ul>")
        elif isinstance(b, Table):
            def cls(i, row_header=False):
                c = []
                if i in b.numeric:
                    c.append("num")
                if not row_header and b.headers[i] == "Flags":
                    c.append("flags")
                return f' class="{" ".join(c)}"' if c else ""

            head = "".join(f"<th{cls(i, True)}>{_inline(h)}</th>" for i, h in enumerate(b.headers))
            rows = "".join(
                "<tr>" + "".join(f"<td{cls(i)}>{_inline(c)}</td>" for i, c in enumerate(r)) + "</tr>"
                for r in b.rows
            )
            body.append(f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')
        elif isinstance(b, LineChart):
            body.append(_svg_chart(b))
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>Annotation quality report</title><style>{CSS}</style></head>"
        f"<body><main>{''.join(body)}</main></body></html>\n"
    )


def write_queue(rows: list[dict], path: str | Path) -> Path:
    path = Path(path)
    fields = ["item_id", "priority", "reasons", "n_labels", "majority_label", "agreement",
              "gold_label", "votes", "annotators"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path
