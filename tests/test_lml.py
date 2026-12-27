"""LML loading: the textual MN 112 realization must land on the same
engine semantics as the YAML path. The golden expectation is the same
vector set the YAML profile passes (vectors/expected), so any drift
between the two loaders fails here, not downstream."""

import json
from pathlib import Path

import pytest

from kaleidl import (
    Engine,
    Element,
    LML_ARTIFACT_CHECKSUM,
    LmlError,
    load_lml,
    load_lml_file,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

LML_VECTORS = [
    ("iso_iec_label_style.lml", "golden-tree.json", "golden-tree-labels.json"),
    ("iso_iec_label_style.lml", "multi-annex-tree.json",
     "multi-annex-tree-labels.json"),
    ("iso_iec_label_style.lml", "directives-rules-tree.json",
     "directives-rules-tree-labels.json"),
    # The amended-numerals profile is the SSOT of its vector set; its
    # YAML realization passes the same expected map in the golden parity
    # suite, so the two realizations agree on the labels too.
    ("numerals_2_label_style.lml", "numerals-2-tree.json",
     "numerals-2-tree-labels.json"),
]


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        children=[build(child) for child in node.get("children", [])],
    )


def run_lml_vector(profile_name, document_name):
    profile = load_lml_file(VECTORS / "profiles" / profile_name)
    doc = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )
    tree = build(doc["root"])
    return Engine(profile).label(tree).labels


@pytest.mark.parametrize(
    "profile,document,expected",
    LML_VECTORS,
    ids=[expected for _, _, expected in LML_VECTORS],
)
def test_lml_vector_matches_the_yaml_vector(profile, document, expected):
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in run_lml_vector(profile, document).items()
    }
    want = json.loads(
        (VECTORS / "expected" / expected).read_text(encoding="utf-8")
    )
    assert got == want


def test_the_artifact_seal_matches_the_published_snapshot():
    assert LML_ARTIFACT_CHECKSUM == (
        "sha256:96883b51d784aafc914a7cc1cfe0e5635382946a8ad27c972eb4370e5cb1d479"
    )


def test_a_minimal_profile_maps_to_the_engine_model():
    source = """
        LabelContext "Doc" {
          name = "document"
        }
        Labeller "ClauseLabeller" {
          id = "clause_labeller"
          sequence = ref:(DecimalNumericSequence)
          context = ref:(Doc)
          type = "clause"
          template = ref:(T)
          definition "one line"
          count = 3
        }
        LabelTemplate "T" {
          pattern = "%n"
        }
    """
    profile = load_lml(source)
    assert len(profile.instances) == 3
    labeller = profile.instance("ClauseLabeller")
    assert labeller.type == "Labeller"
    assert labeller.ref("sequence") == "DecimalNumericSequence"
    assert labeller.ref("context") == "Doc"
    assert labeller.properties["type"] == "clause"
    assert labeller.ref("definition") == "one line"
    assert labeller.properties["count"] == 3


def test_single_element_repetition_sites_normalize():
    # A one-attribute block and a one-item explicit list both flatten
    # to the bare node in the shaped tree.
    source = """
        LabelTemplate "T" {
          pattern = "%n"
        }
        Labeller "L" {
          template = [ref:(T)]
        }
    """
    profile = load_lml(source)
    assert profile.instance("T").properties["pattern"] == "%n"
    assert profile.instance("L").refs("template") == ["T"]


def test_prose_blocks_trim_the_braces():
    source = '''LabelStyle "S" {
      definition {
        first line
        * bullet
      }
    }'''
    profile = load_lml(source)
    assert profile.instance("S").properties["definition"] == (
        "first line\n        * bullet"
    )


def test_an_empty_document_yields_an_empty_profile():
    assert load_lml("").instances == {}


def test_a_broken_document_raises_parse_failure():
    from parsanol import ParseFailed

    with pytest.raises(ParseFailed):
        load_lml("NotALmlDocument")


def test_isa_body_statements_map_to_the_same_instance_type_as_the_header_form():
    quoted = load_lml('instance "Doc" {\n  isa LabelContext;\n  name = "document"\n}')
    assert quoted.instance("Doc").type == "LabelContext"
    assert quoted.instance("Doc").properties == {"name": "document"}
    bare = load_lml('instance Doc {\n  isa LabelContext\n  name = "document"\n}')
    assert bare.instance("Doc").type == "LabelContext"
    with pytest.raises(LmlError, match="instance needs name and type"):
        load_lml('instance "Doc" {\n  name = "document"\n}')


def test_negative_integers_map_through_the_lml_loader():
    profile = load_lml(
        'instance S < NumericSequence {\n  definition = "descending"\n  increment = -1\n}'
    )
    assert profile.instance("S").properties["increment"] == -1
    threshold = load_lml(
        'instance A < Labeller {\n  condition = {\n    type = "element_count_gt"\n    threshold = -2\n  }\n}'
    )
    assert threshold.instance("A").properties["condition"]["threshold"] == -2


def test_definition_shorthand_and_assignment():
    from parsanol import ParseFailed

    with pytest.raises(ParseFailed):
        load_lml('instance A < LabelTemplate {\n  name "x"\n}')
    profile = load_lml('instance A < LabelTemplate {\n  definition = "ordinary"\n}')
    assert profile.instance("A").properties["definition"] == "ordinary"


def test_integer_array_items_map_through_the_lml_loader():
    profile = load_lml("instance A < LabelStyle {\n  values = [1, -2]\n}")
    assert profile.instance("A").properties["values"] == [1, -2]


def test_spaced_reference_tokens_map_through_the_lml_loader():
    profile = load_lml(
        "instance A < Labeller {\n  x = ref : (DecimalNumericSequence)\n}"
    )
    assert profile.instance("A").properties["x"] == {"ref": "DecimalNumericSequence"}


def test_a_document_of_blank_lines_is_the_empty_profile_and_round_trips():
    """A document of blank lines is the empty profile, as the reference
    reads it (the core's LML fuzz target found the mapper refusing the
    parse tree's bare whitespace span); the canonical LML of the empty
    profile reads back."""
    from kaleidl import load_lml, profile_to_lml

    for text in ("", "\n", "  \n\n"):
        assert len(load_lml(text).instances) == 0, repr(text)
    empty = load_lml("")
    assert profile_to_lml(empty) == "\n"
    assert len(load_lml(profile_to_lml(empty)).instances) == 0
