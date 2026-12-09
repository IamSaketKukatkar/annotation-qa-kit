"""Inter-annotator agreement statistics, written out in plain numpy.

Everything here is deliberately dependency-light and readable, so each formula
can be checked against the textbook definition:

* Cohen's kappa   - two annotators, nominal labels (Cohen, 1960).
* Fleiss' kappa   - a fixed number of annotators per item (Fleiss, 1971).
* Krippendorff's alpha - any number of annotators, missing labels allowed,
  nominal / ordinal / interval metrics (Krippendorff, 2011).

The tests in ``tests/test_agreement.py`` check these functions against the
worked examples published for each statistic.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping, Sequence

import numpy as np

__all__ = [
    "cohen_kappa",
    "fleiss_kappa",
    "krippendorff_alpha",
    "interpret_kappa",
]

METRICS = ("nominal", "ordinal", "interval")


def cohen_kappa(labels_a: Sequence[Hashable], labels_b: Sequence[Hashable]) -> float:
    """Cohen's kappa for two annotators who labelled the same items.

    ``labels_a[i]`` and ``labels_b[i]`` must refer to the same item.

    kappa = (p_o - p_e) / (1 - p_e), where p_o is observed agreement and p_e is
    the agreement expected by chance from each annotator's own label mix.
    Returns ``nan`` when it is undefined (no items, or both annotators always
    used one and the same label, so p_e == 1).
    """
    if len(labels_a) != len(labels_b):
        raise ValueError("both annotators must label the same items")
    n = len(labels_a)
    if n == 0:
        return float("nan")

    categories = sorted(set(labels_a) | set(labels_b), key=str)
    index = {c: i for i, c in enumerate(categories)}
    table = np.zeros((len(categories), len(categories)))
    for a, b in zip(labels_a, labels_b):
        table[index[a], index[b]] += 1

    p_o = np.trace(table) / n
    p_e = float(np.sum(table.sum(axis=1) * table.sum(axis=0))) / n**2
    if np.isclose(p_e, 1.0):
        return float("nan")
    return float((p_o - p_e) / (1 - p_e))


def fleiss_kappa(counts: np.ndarray | Sequence[Sequence[int]]) -> float:
    """Fleiss' kappa from an items x categories count matrix.

    ``counts[i][j]`` is how many annotators put item ``i`` in category ``j``.
    Every item must have the same number of annotators (Fleiss' assumption);
    use :func:`krippendorff_alpha` when that does not hold.
    """
    m = np.asarray(counts, dtype=float)
    if m.ndim != 2 or m.shape[0] == 0:
        raise ValueError("counts must be a non-empty 2-D items x categories matrix")
    raters = m.sum(axis=1)
    n = raters[0]
    if not np.allclose(raters, n):
        raise ValueError("Fleiss' kappa needs the same number of annotators on every item")
    if n < 2:
        raise ValueError("Fleiss' kappa needs at least two annotators per item")

    n_items = m.shape[0]
    p_j = m.sum(axis=0) / (n_items * n)  # share of all labels in each category
    p_i = (np.sum(m * m, axis=1) - n) / (n * (n - 1))  # agreement on each item
    p_bar = p_i.mean()
    p_e = np.sum(p_j * p_j)
    if np.isclose(p_e, 1.0):
        return float("nan")
    return float((p_bar - p_e) / (1 - p_e))


def krippendorff_alpha(
    units: Mapping[Hashable, Iterable[Hashable]] | Iterable[Iterable[Hashable]],
    metric: str = "nominal",
) -> float:
    """Krippendorff's alpha for any number of annotators, with missing data.

    ``units`` holds, for every item, the labels it received (one per annotator
    who labelled it). Items with fewer than two labels carry no information
    about agreement and are skipped, exactly as in Krippendorff's procedure.

    ``metric`` is ``"nominal"`` (categories), ``"ordinal"`` (ranked values,
    e.g. a 1-5 rubric where only the order matters) or ``"interval"``
    (numeric values where distances matter).

    alpha = 1 - D_o / D_e, computed from the coincidence matrix.
    """
    if metric not in METRICS:
        raise ValueError(f"metric must be one of {METRICS}")
    values_per_unit = units.values() if isinstance(units, Mapping) else units
    pairable = [list(v) for v in values_per_unit]
    pairable = [v for v in pairable if len(v) >= 2]
    if not pairable:
        return float("nan")

    if metric == "nominal":
        categories = sorted({x for v in pairable for x in v}, key=str)
    else:
        categories = sorted({float(x) for v in pairable for x in v})
        pairable = [[float(x) for x in v] for v in pairable]
    index = {c: i for i, c in enumerate(categories)}
    k = len(categories)

    # Coincidence matrix: every ordered pair of labels within an item,
    # weighted by 1 / (labels on that item - 1).
    coincidence = np.zeros((k, k))
    for values in pairable:
        counts = np.zeros(k)
        for x in values:
            counts[index[x]] += 1
        pairs = np.outer(counts, counts) - np.diag(counts)
        coincidence += pairs / (len(values) - 1)

    n_c = coincidence.sum(axis=1)
    n = n_c.sum()
    delta = _distance_matrix(categories, n_c, metric)

    d_observed = np.sum(coincidence * delta)
    d_expected = np.sum(np.outer(n_c, n_c) * delta) / (n - 1)
    if np.isclose(d_expected, 0.0):
        return float("nan")
    return float(1 - d_observed / d_expected)


def _distance_matrix(categories: list, n_c: np.ndarray, metric: str) -> np.ndarray:
    """Squared distance delta^2(c, k) between every pair of values."""
    k = len(categories)
    if metric == "nominal":
        return 1.0 - np.eye(k)
    if metric == "interval":
        v = np.asarray(categories, dtype=float)
        return (v[:, None] - v[None, :]) ** 2
    # ordinal: distance is the number of pairable values that lie between
    # c and k (inclusive), minus half of the two end categories.
    cumulative = np.concatenate([[0.0], np.cumsum(n_c)])
    delta = np.zeros((k, k))
    for i in range(k):
        for j in range(i, k):
            between = cumulative[j + 1] - cumulative[i] - (n_c[i] + n_c[j]) / 2
            delta[i, j] = delta[j, i] = between**2
    return delta


def interpret_kappa(value: float) -> str:
    """Landis & Koch (1977) bands. A rough guide, not a pass/fail rule."""
    if value is None or np.isnan(value):
        return "n/a"
    if value < 0:
        return "worse than chance"
    for upper, label in (
        (0.20, "slight"),
        (0.40, "fair"),
        (0.60, "moderate"),
        (0.80, "substantial"),
    ):
        if value <= upper:
            return label
    return "almost perfect"
