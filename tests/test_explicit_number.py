"""An element's explicit `number` (an author's `number="3bis"` or
`number="0"`): the engine uses it verbatim as the element's sequence
value and as `%n`, chains it into the descendants' hierarchical labels
(a subclause of `3bis` is `3bis.1`), and an all-digit number moves the
element's own counter so the next sibling follows on from it ("0" then
1, "10" then 11) — any other value leaves the counter where it was.
The explicit element still counts toward the element_count conditions
and takes no sequence position; elements without a number label exactly
as before.

The tree and expected labels mirror the core's semantic oracle
(kaleidl-rs tests/explicit_number.rs) exactly; both backends — the pure
walk and the delegated native run — must match the core's outputs and
each other.
"""

from pathlib import Path

import pytest

import kaleidl
from kaleidl import Engine, Element, ProfileLoader

VECTORS = Path(__file__).resolve().parent.parent / "vectors"
PROFILE = VECTORS / "profiles" / "iso_iec_label_style.yaml"

# The core oracle's expected sequence values, verbatim.
EXPECTED_SEQUENCE_VALUES = {
    "c0": "0",
    "c1": "1",
    "c2": "2",
    "c3": "3",
    "c3bis": "3bis",
    "c4": "4",
    "c10": "10",
    "c11": "11",
}


def oracle_tree() -> Element:
    """The rs oracle's tree: a document of clauses, three of them
    explicitly numbered, the 3bis one carrying a subclause."""

    def clause(element_id, number=None):
        return Element(
            type="clause", id=element_id, context="ClauseContext",
            number=number,
        )

    bis = clause("c3bis", "3bis")
    bis.add_child(Element(
        type="subclause", id="c3bis_1", context="ClauseContext",
    ))
    root = Element(type="document", id="doc", context="DocumentContext")
    root.add_child(clause("c0", "0"))
    root.add_child(clause("c1"))
    root.add_child(clause("c2"))
    root.add_child(clause("c3"))
    root.add_child(bis)
    root.add_child(clause("c4"))
    root.add_child(clause("c10", "10"))
    root.add_child(clause("c11"))
    return root


def run(engine_class=Engine):
    profile = ProfileLoader.load_yaml(PROFILE.read_text(encoding="utf-8"))
    return engine_class(profile).label(oracle_tree()).labels


def run_pure():
    """The pure walk even in native mode: the delegation is opt-out
    through the NATIVE flag, so flip it off for the reference run."""
    restored = kaleidl.NATIVE
    kaleidl.NATIVE = False
    try:
        return run()
    finally:
        kaleidl.NATIVE = restored


def test_an_explicit_number_replaces_the_value_and_digits_move_the_counter():
    labels = run()
    for element_id, expected in EXPECTED_SEQUENCE_VALUES.items():
        assert labels[element_id].sequence_value == expected


def test_an_explicit_number_chains_into_the_descendants_hierarchies():
    labels = run()
    assert labels["c3bis_1"].hierarchical == "3bis.1"


def test_an_explicit_number_takes_no_sequence_position():
    labels = run()
    # The explicitly numbered elements took no sequence position; the
    # numbered siblings around them did, at the moved counter's value.
    assert labels["c0"].position is None
    assert labels["c3bis"].position is None
    assert labels["c10"].position is None
    assert labels["c1"].position == 1
    assert labels["c4"].position == 4
    assert labels["c11"].position == 11


def test_elements_without_a_number_label_exactly_as_before():
    """The baseline: the plain-numbered siblings of the oracle tree
    carry the labels the unmodified engine derives (and the delegated
    surface keeps every field the pure Label carries)."""
    labels = run()
    pure = run_pure()
    for element_id in ("c1", "c2", "c3", "c4", "c11", "c3bis_1"):
        assert labels[element_id] == pure[element_id]
    assert labels["c1"].value == "1"
    assert labels["c4"].sequence_value == "4"


@pytest.mark.skipif(
    not kaleidl.NATIVE,
    reason="the engine serves pure (KALEIDL_PURE=1): no native run to "
           "cross-check",
)
def test_the_native_map_equals_the_pure_map():
    pure = {
        element_id: label
        for element_id, label in run_pure().items()
    }
    delegated = run()
    assert delegated == pure
