"""A reaction recorded with agents reaches the mapper in the shape it reads.

RXNMapper takes `reactants>>products` and raises on `reactants>agents>products`. The tests that
run without the optional models never reach it, so the stand-in below enforces the same contract.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from chemclaw_mcp_rxnlabel.engine import mapping, readiness

BUCHWALD = (
    "Brc1ccccc1.NC1CCCCC1"
    ">CC(C)(C)P(C(C)(C)C)C(C)(C)C.CC(C)(C)[O-].CC#N.CC(=O)O[Pd]OC(C)=O"
    ">c1ccc(NC2CCCCC2)cc1"
)
NO_AGENTS = "Brc1ccccc1.NC1CCCCC1>>c1ccc(NC2CCCCC2)cc1"


class _StrictMapper:
    """RXNMapper's input contract, with a canned map in place of the model."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def get_attention_guided_atom_maps(self, reactions: list[str], **kwargs: Any) -> Any:
        self.seen.extend(reactions)
        for reaction in reactions:
            if ">>" not in reaction:
                raise ValueError(
                    "rxn smiles is not a complete reaction. Can't find the '>>' to separate the "
                    "products"
                )
        return [{"mapped_rxn": "[CH3:1][Br:2]>>[CH3:1]"} for _ in reactions]


@pytest.fixture
def strict_mapper() -> Iterator[_StrictMapper]:
    """Fill `mapping`'s process-wide slot with the strict stand-in, and put it back after."""
    saved = (mapping._MAPPER, mapping._TRIED, mapping._FAILURE)
    stand_in = _StrictMapper()
    mapping._MAPPER = stand_in
    mapping._TRIED = True
    readiness.forget_verdict()
    try:
        yield stand_in
    finally:
        mapping._MAPPER, mapping._TRIED, mapping._FAILURE = saved
        readiness.forget_verdict()


def test_agents_move_to_the_reactant_side() -> None:
    reactants, agents, products = BUCHWALD.split(">")

    assert mapping.mapper_input(BUCHWALD) == f"{reactants}.{agents}>>{products}"


def test_an_empty_agent_slot_is_left_as_it_was() -> None:
    assert mapping.mapper_input(NO_AGENTS) == NO_AGENTS


@pytest.mark.parametrize("not_three_parts", ["", "CCO", "CCO>CC", "A>B>C>D"])
def test_a_string_that_is_not_a_three_part_reaction_is_passed_on_unchanged(
    not_three_parts: str,
) -> None:
    assert mapping.mapper_input(not_three_parts) == not_three_parts


def test_a_reaction_with_agents_is_mapped_rather_than_failed(strict_mapper: _StrictMapper) -> None:
    """The regression: every reaction recorded with an agent came back as a failed map."""
    attempt = mapping.map_reaction(BUCHWALD)

    assert attempt.failure is None, "the mapper was handed a shape it refuses"
    assert attempt.mapped is not None
    assert strict_mapper.seen == [mapping.mapper_input(BUCHWALD)]


def test_a_string_the_mapper_cannot_read_is_still_recorded_as_a_failure(
    strict_mapper: _StrictMapper,
) -> None:
    attempt = mapping.map_reaction("CCO")

    assert attempt.mapped is None
    assert attempt.failure is not None
