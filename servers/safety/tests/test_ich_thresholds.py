"""ICH M7(R2), Q3A(R2) and the FDA nitrosamine figures: the rows carry what the guidelines print.

The values were read out of the guideline texts (M7(R2) Tables 2 and 3, Q3A(R2) Attachment 1, FDA
nitrosamine guidance Revision 2). A live run asked for exactly these and the tool had no row, so the
model either refused or recited a number with no citation.
"""

from __future__ import annotations

import pytest
from chemclaw_mcp_safety.engine import ich, screen


def _limits(query: str) -> dict[str, tuple[float, str]]:
    found = ich.impurity_limit(query)
    assert found.limit is not None, found.verdict
    return {limit.basis: (limit.value, limit.unit) for limit in found.limit.limits}


@pytest.mark.parametrize("query", ["ICH M7", "M7", "TTC", "threshold of toxicological concern"])
def test_the_m7_acceptable_intakes_are_the_guidelines_tables(query: str) -> None:
    limits = _limits(query)

    assert limits["individual impurity, treatment duration < 1 month"] == (120, "µg/day")
    assert limits["individual impurity, treatment duration > 1 to 12 months"] == (20, "µg/day")
    assert limits["individual impurity, treatment duration > 1 to 10 years"] == (10, "µg/day")
    assert limits["individual impurity, treatment duration > 10 years to lifetime"] == (
        1.5,
        "µg/day",
    )
    totals = [v for basis, (v, _) in limits.items() if basis.startswith("total of three or more")]
    assert totals == [120, 60, 30, 5]


def test_the_m7_total_never_exceeds_what_the_individual_limits_allow_per_band() -> None:
    """Table 3 is a total over three or more impurities: each band is at least its Table 2 limit."""
    limits = _limits("M7")
    individual = [v for basis, (v, _) in limits.items() if basis.startswith("individual")]
    total = [v for basis, (v, _) in limits.items() if basis.startswith("total")]
    assert all(t >= i for t, i in zip(total, individual, strict=True))
    assert individual == sorted(individual, reverse=True), "longer treatment never allows more"


def test_the_q3a_thresholds_are_attachment_1() -> None:
    limits = _limits("Q3A")

    assert limits["reporting threshold, maximum daily dose <= 2 g/day"] == (0.05, "%")
    assert limits["reporting threshold, maximum daily dose > 2 g/day"] == (0.03, "%")
    assert limits["identification threshold, maximum daily dose > 2 g/day"] == (0.05, "%")
    assert limits["qualification threshold, maximum daily dose > 2 g/day"] == (0.05, "%")
    identification = {b: v for b, v in limits.items() if b.startswith("identification threshold")}
    assert (0.10, "%") in identification.values()
    assert (1.0, "mg/day") in identification.values()
    qualification = {b: v for b, v in limits.items() if b.startswith("qualification threshold")}
    assert (0.15, "%") in qualification.values()
    assert (1.0, "mg/day") in qualification.values()


def test_the_q3a_row_says_whichever_is_lower_where_the_guideline_does() -> None:
    row = ich.impurity_limit("ICH Q3A").limit
    assert row is not None
    assert "whichever is lower" in row.class_meaning
    assert any("whichever is lower" in limit.basis for limit in row.limits)


def test_ndma_and_the_default_nitrosamine_intake() -> None:
    limits = _limits("NDMA")
    assert (96, "ng/day") in limits.values()
    assert (26.5, "ng/day") in limits.values()
    found = ich.impurity_limit("nitrosamine").limit
    assert found is not None
    assert "ppm = AI (ng/day) / MDD (mg)" in found.class_meaning


def test_another_nitrosamine_is_an_honest_miss_not_a_recalled_number() -> None:
    """NDEA's limit is on FDA's web page, not in the guidance text this table was read from."""
    found = ich.impurity_limit("NDEA")

    assert found.limit is None
    assert "does not carry the number" in found.verdict


def test_the_existing_rows_still_resolve() -> None:
    assert _limits("Pd")["oral PDE"] == (100, "µg/day")
    assert ich.impurity_limit("dichloromethane").limit is not None


def test_the_new_table_is_checksummed_like_the_others() -> None:
    table = screen.read_table(ich.THRESHOLDS_DIR, ich.THRESHOLDS_FILE, ich.ThresholdTable)
    assert {row.name.split()[0] for row in table.rows} == {"ICH", "N-Nitrosamine"}
    assert len(table.rows) == 3
