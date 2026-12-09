"""Check the agreement statistics against published worked examples."""

import math

import numpy as np
import pytest

from annotation_qa.agreement import cohen_kappa, fleiss_kappa, interpret_kappa, krippendorff_alpha


# --- Cohen's kappa -----------------------------------------------------------
# Textbook 2x2 example (also on Wikipedia's "Cohen's kappa" page): 50 grant
# proposals, reader A says yes to 25, reader B says yes to 30; they agree on
# 20 yes and 15 no. p_o = 0.70, p_e = 0.50, kappa = 0.40.
def _grant_example():
    a = ["yes"] * 20 + ["yes"] * 5 + ["no"] * 10 + ["no"] * 15
    b = ["yes"] * 20 + ["no"] * 5 + ["yes"] * 10 + ["no"] * 15
    return a, b


def test_cohen_textbook_value():
    a, b = _grant_example()
    assert cohen_kappa(a, b) == pytest.approx(0.40)


def test_cohen_is_symmetric():
    a, b = _grant_example()
    assert cohen_kappa(a, b) == pytest.approx(cohen_kappa(b, a))


def test_cohen_perfect_and_chance():
    labels = ["x", "y", "z", "x", "y"]
    assert cohen_kappa(labels, labels) == pytest.approx(1.0)
    # Independent coin flips: kappa should sit near zero.
    rng = np.random.default_rng(0)
    a = rng.choice(["h", "t"], size=20_000).tolist()
    b = rng.choice(["h", "t"], size=20_000).tolist()
    assert abs(cohen_kappa(a, b)) < 0.03


def test_cohen_undefined_when_no_variation():
    assert math.isnan(cohen_kappa(["a", "a"], ["a", "a"]))
    assert math.isnan(cohen_kappa([], []))


def test_cohen_rejects_unequal_lengths():
    with pytest.raises(ValueError):
        cohen_kappa(["a"], ["a", "b"])


# --- Fleiss' kappa -----------------------------------------------------------
# Fleiss (1971) style worked example used on Wikipedia's "Fleiss' kappa" page:
# 10 subjects, 14 raters each, 5 categories. kappa = 0.210.
FLEISS_TABLE = [
    [0, 0, 0, 0, 14],
    [0, 2, 6, 4, 2],
    [0, 0, 3, 5, 6],
    [0, 3, 9, 2, 0],
    [2, 2, 8, 1, 1],
    [7, 7, 0, 0, 0],
    [3, 2, 6, 3, 0],
    [2, 5, 3, 2, 2],
    [6, 5, 2, 1, 0],
    [0, 2, 2, 3, 7],
]


def test_fleiss_textbook_value():
    assert fleiss_kappa(FLEISS_TABLE) == pytest.approx(0.210, abs=5e-4)


def test_fleiss_perfect_agreement():
    assert fleiss_kappa([[3, 0], [0, 3], [3, 0]]) == pytest.approx(1.0)


def test_fleiss_requires_equal_raters():
    with pytest.raises(ValueError):
        fleiss_kappa([[2, 1], [1, 1]])


def test_fleiss_two_raters_matches_scotts_pi():
    # With two raters, Fleiss' kappa reduces to Scott's pi, which uses the
    # pooled label mix for chance agreement.
    a, b = _grant_example()
    counts = [[(x == "yes") + (y == "yes"), (x == "no") + (y == "no")] for x, y in zip(a, b)]
    pooled_yes = (a.count("yes") + b.count("yes")) / 100
    p_e = pooled_yes**2 + (1 - pooled_yes) ** 2
    scotts_pi = (0.70 - p_e) / (1 - p_e)
    assert fleiss_kappa(counts) == pytest.approx(scotts_pi)


# --- Krippendorff's alpha ----------------------------------------------------
# Reliability data from Krippendorff (2011), "Computing Krippendorff's
# Alpha-Reliability": 4 observers, 12 units, values 1-5, with missing data.
# Published results: nominal 0.743, ordinal 0.815, interval 0.849.
N = None
KRIPP_OBSERVERS = [
    [1, 2, 3, 3, 2, 1, 4, 1, 2, N, N, N],
    [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, N, 3],
    [N, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, N],
    [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, N],
]
KRIPP_UNITS = [[v for v in unit if v is not None] for unit in zip(*KRIPP_OBSERVERS)]


@pytest.mark.parametrize(
    "metric, expected",
    [("nominal", 0.743), ("ordinal", 0.815), ("interval", 0.849)],
)
def test_krippendorff_textbook_values(metric, expected):
    assert krippendorff_alpha(KRIPP_UNITS, metric) == pytest.approx(expected, abs=5e-4)


def test_krippendorff_accepts_mapping_and_skips_single_labels():
    units = {f"u{i}": v for i, v in enumerate(KRIPP_UNITS)}
    units["lonely"] = [5]  # one label: not pairable, must not change alpha
    assert krippendorff_alpha(units) == pytest.approx(0.743, abs=5e-4)


def test_krippendorff_perfect_agreement():
    assert krippendorff_alpha([["a", "a"], ["b", "b", "b"], ["a", "a"]]) == pytest.approx(1.0)


def test_krippendorff_nominal_close_to_fleiss_on_complete_data():
    # On complete data they differ only by a small-sample correction.
    units = []
    for row in FLEISS_TABLE:
        units.append([c for c, n in enumerate(row) for _ in range(n)])
    assert krippendorff_alpha(units) == pytest.approx(fleiss_kappa(FLEISS_TABLE), abs=0.01)


def test_krippendorff_no_pairable_units_is_nan():
    assert math.isnan(krippendorff_alpha([["a"], ["b"]]))


def test_krippendorff_unknown_metric():
    with pytest.raises(ValueError):
        krippendorff_alpha(KRIPP_UNITS, "ratio-ish")


def test_interpretation_bands():
    assert interpret_kappa(-0.1) == "worse than chance"
    assert interpret_kappa(0.15) == "slight"
    assert interpret_kappa(0.40) == "fair"
    assert interpret_kappa(0.743) == "substantial"
    assert interpret_kappa(0.9) == "almost perfect"
    assert interpret_kappa(float("nan")) == "n/a"
