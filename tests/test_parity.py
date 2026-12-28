"""Parity fixes against the Ruby reference (kaleidl#28 item 3):

* an unknown label-context condition type raises KaleidlError (the
  gem's Kaleidl::Error) instead of silently returning false;
* the element_count_* condition family is complete (gt/eq/lt with the
  threshold semantics);
* `load_profile` dispatches on the file extension (.lml / .yaml / .yml)
  like Kaleidl.load_profile;
* every engine error shares the KaleidlError base.

All tests run real profiles and real content trees through the engine —
no mocks.
"""

import json
from pathlib import Path

import pytest

from kaleidl import (
    Element,
    Engine,
    KaleidlError,
    LmlError,
    ParseError,
    ProfileLoader,
    ResolutionError,
    SequenceExhaustedError,
    load_profile,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

NOTE_PROFILE_TEMPLATE = """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties:
    name: document
- name: T_eq
  type: LabelTemplate
  properties:
    pattern: "NOTE %n only"
    condition:
      type: __COND_TYPE__
      threshold: __THRESHOLD__
- name: T_many
  type: LabelTemplate
  properties:
    pattern: "NOTE %n of many"
- name: NoteLabeller
  type: Labeller
  properties:
    id: "note_labeller"
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: "note"
    template:
    - ref: T_eq
    - ref: T_many
"""


def note_profile(condition_type, threshold):
    return ProfileLoader.load_yaml(
        NOTE_PROFILE_TEMPLATE.replace("__COND_TYPE__", json.dumps(condition_type))
        .replace("__THRESHOLD__", json.dumps(threshold))
    )


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


# --- unknown condition types raise (the gem raises Kaleidl::Error) ---


def test_an_unknown_condition_type_raises_through_the_engine():
    profile = note_profile("element_count_gte", 1)
    tree = Element(type="note", id="n1", context="Doc")
    with pytest.raises(
        KaleidlError,
        # The pure engine reprs the type ('element_count_gte'); the
        # native backend debug-formats it ("element_count_gte").
        match="unknown label context condition type: ['\"]element_count_gte['\"]",
    ):
        Engine(profile).label(tree)


def test_a_condition_without_a_type_raises_through_the_engine():
    profile = note_profile(None, 1)
    tree = Element(type="note", id="n1", context="Doc")
    with pytest.raises(
        KaleidlError,
        # The pure engine reprs the missing type as None; the native
        # backend reads the JSON null as the empty string ('' vs "").
        match="unknown label context condition type: (None|['\"]{2})",
    ):
        Engine(profile).label(tree)


# --- the element_count_* family: gt / eq / lt threshold semantics ---


def test_eq_selects_the_conditional_template_at_the_threshold():
    profile = note_profile("element_count_eq", 1)
    tree = Element(type="note", id="n1", context="Doc")
    labels = Engine(profile).label(tree).labels
    assert labels["n1"].value == "NOTE 1 only"


def test_eq_misses_above_the_threshold_and_falls_through():
    profile = note_profile("element_count_eq", 1)
    tree = Element(
        type="clause",
        id="c1",
        context="Doc",
        children=[
            Element(type="note", id="n1"),
            Element(type="note", id="n2"),
        ],
    )
    labels = Engine(profile).label(tree).labels
    # The condition sees the total count of similar elements in the
    # context, so both notes render through the unconditional template.
    assert labels["n1"].value == "NOTE 1 of many"
    assert labels["n2"].value == "NOTE 2 of many"


def test_eq_matches_at_a_higher_threshold():
    profile = note_profile("element_count_eq", 2)
    tree = Element(
        type="clause",
        id="c1",
        context="Doc",
        children=[
            Element(type="note", id="n1"),
            Element(type="note", id="n2"),
        ],
    )
    labels = Engine(profile).label(tree).labels
    assert labels["n1"].value == "NOTE 1 only"
    assert labels["n2"].value == "NOTE 2 only"


# --- load_profile dispatches on the file extension ---


def test_load_profile_dispatches_the_yaml_and_lml_realizations():
    yaml_profile = load_profile(
        VECTORS / "profiles" / "iso_iec_label_style.yaml"
    )
    lml_profile = load_profile(
        VECTORS / "profiles" / "iso_iec_label_style.lml"
    )
    # Equivalent realizations derive the same instance data
    # (MN 112 "Label style realizations").
    assert set(lml_profile.instances) == set(yaml_profile.instances)
    assert (
        lml_profile.instance("NoteLabeller").ref("sequence")
        == yaml_profile.instance("NoteLabeller").ref("sequence")
        == "DecimalNumericSequence"
    )


def test_load_profile_routes_by_extension(tmp_path):
    yaml_source = NOTE_PROFILE_TEMPLATE.replace(
        "__COND_TYPE__", '"element_count_eq"'
    ).replace("__THRESHOLD__", "1")
    lml_source = (
        'LabelContext "Doc" {\n'
        '  name = "document"\n'
        "}\n"
        'LabelTemplate "T" {\n'
        '  pattern = "%n"\n'
        "}\n"
        'Labeller "L" {\n'
        '  id = "l"\n'
        "  sequence = ref:(DecimalNumericSequence)\n"
        "  context = ref:(Doc)\n"
        '  type = "note"\n'
        "  template = ref:(T)\n"
        "}\n"
    )
    (tmp_path / "style.yml").write_text(yaml_source, encoding="utf-8")
    (tmp_path / "style.lml").write_text(lml_source, encoding="utf-8")
    (tmp_path / "STYLE.YML").write_text(yaml_source, encoding="utf-8")

    yaml_profile = load_profile(tmp_path / "style.yml")
    assert yaml_profile.instance("NoteLabeller").refs("template") == [
        "T_eq",
        "T_many",
    ]

    # The extension is matched case-insensitively (File.extname downcase).
    upper_profile = load_profile(tmp_path / "STYLE.YML")
    assert "NoteLabeller" in upper_profile.instances

    lml_profile = load_profile(tmp_path / "style.lml")
    assert lml_profile.instance("L").refs("template") == ["T"]


# --- the error taxonomy floor: one common LADL base ---


def test_all_engine_errors_share_the_ladl_base():
    assert issubclass(KaleidlError, Exception)
    for error in (
        ParseError,
        ResolutionError,
        SequenceExhaustedError,
        LmlError,
    ):
        assert issubclass(error, KaleidlError)
