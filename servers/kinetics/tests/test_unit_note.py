"""A conversion pinned at 1 or 0 says so: the unit slip of the 2026-10-30 live run, surfaced.

The tools take k per second and times in seconds. A model that passed a per-minute rate got
conversion 1.0 and reported a slow reaction as complete, with nothing in the result to say the
answer carried no information. `unit_note` is that sentence, set only when the answer is pinned.
"""

from chemclaw_mcp_kinetics.tools import batch_conversion_after, continuous_reactor_conversion


def test_a_rate_that_finishes_the_reaction_outright_carries_the_note() -> None:
    """k = 0.5/s for an hour is complete to many places; so is a 60x slip on a slow reaction."""
    result = batch_conversion_after(rate_constant=0.5, initial_concentration=1.0, time_seconds=3600)

    assert result.conversion >= 0.9999
    assert result.unit_note is not None
    assert "SECOND" in result.unit_note


def test_a_reaction_that_has_not_moved_carries_the_other_note() -> None:
    """A time given in the wrong unit makes a live reaction look inert."""
    result = batch_conversion_after(rate_constant=1e-7, initial_concentration=1.0, time_seconds=10)

    assert result.conversion <= 1e-4
    assert result.unit_note is not None
    assert "inert" in result.unit_note


def test_an_ordinary_answer_carries_no_note() -> None:
    """90 percent in a first-order batch is information, not a slip."""
    import math

    rate = -math.log(1 - 0.9) / 600  # first order, 90 % in ten minutes
    result = batch_conversion_after(
        rate_constant=rate, initial_concentration=1.0, time_seconds=600, order=1.0
    )

    assert abs(result.conversion - 0.9) < 1e-9
    assert result.unit_note is None


def test_zero_time_is_zero_conversion_on_purpose_and_carries_no_note() -> None:
    """Nothing happened because no time passed, which is not a unit slip."""
    result = batch_conversion_after(rate_constant=1.0, initial_concentration=1.0, time_seconds=0)

    assert result.conversion == 0.0
    assert result.unit_note is None


def test_a_continuous_reactor_pinned_at_full_conversion_carries_the_note() -> None:
    """Both reactors at 1 to four places is the same slip in a flow reactor."""
    result = continuous_reactor_conversion(
        rate_constant=50.0, inlet_concentration=1.0, residence_time_seconds=3600
    )

    assert result.plug_flow_conversion >= 0.9999
    assert result.unit_note is not None


def test_a_continuous_reactor_with_a_real_gap_between_the_two_carries_no_note() -> None:
    """The PFR/CSTR contrast at a moderate residence time is the intended answer."""
    result = continuous_reactor_conversion(
        rate_constant=0.01, inlet_concentration=1.0, residence_time_seconds=100
    )

    assert 0.0 < result.stirred_tank_conversion < result.plug_flow_conversion < 0.9999
    assert result.unit_note is None
