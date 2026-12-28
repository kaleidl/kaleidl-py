"""The compiled-profile form (kaleidl/kaleidl-rs#86, kaleidl/kaleidl-rs#92):
profile_to_compiled writes the core's cache envelope and
load_profile_compiled restores the identical Profile — on the pure engine
and the native backend alike — refusing a foreign schema tag and anything
the loaders refuse."""

import json
from pathlib import Path

import pytest

from kaleidl import (
    COMPILED_PROFILE_SCHEMA,
    Instance,
    ParseError,
    Profile,
    ResolutionError,
    load_profile,
    load_profile_compiled,
    profile_to_compiled,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"


def yaml_profiles():
    return sorted((VECTORS / "profiles").glob("*.yaml"))


def test_every_vector_profile_round_trips_through_the_compiled_bytes():
    paths = yaml_profiles()
    assert len(paths) >= 10
    for path in paths:
        profile = load_profile(path)
        compiled = profile_to_compiled(profile)
        assert COMPILED_PROFILE_SCHEMA in compiled
        assert load_profile_compiled(compiled) == profile, path.name
        assert profile_to_compiled(load_profile_compiled(compiled)) == compiled
        assert profile.to_compiled() == compiled


def test_a_compiled_profile_labels_the_golden_tree_exactly():
    from kaleidl import Element, Engine

    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    compiled = load_profile_compiled(profile_to_compiled(profile))

    def build(node):
        return Element(
            type=node["type"], id=node["id"], context=node.get("context"),
            target=node.get("target"),
            children=[build(child) for child in node.get("children", [])],
        )

    doc = json.loads((VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8"))
    engine = Engine(compiled).label(build(doc["root"]))
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in engine.result.labels_by_element_id().items()
    }
    want = json.loads(
        (VECTORS / "expected" / "golden-tree-labels.json").read_text(encoding="utf-8")
    )
    assert got == want


def test_a_foreign_schema_tag_is_refused():
    compiled = json.loads(profile_to_compiled(load_profile(yaml_profiles()[0])))
    compiled["schema"] = "kaleidl-profile-compiled/2"
    with pytest.raises(ParseError, match="unsupported compiled profile schema"):
        load_profile_compiled(json.dumps(compiled))
    with pytest.raises(ParseError, match="unsupported compiled profile schema"):
        load_profile_compiled("{}")


def test_bytes_that_are_not_a_compiled_profile_are_refused():
    for source in ("not json", "", "[1, 2]"):
        with pytest.raises(ParseError):
            load_profile_compiled(source)


def test_the_loaders_validation_applies_to_a_hand_edited_cache():
    compiled = json.loads(profile_to_compiled(load_profile(yaml_profiles()[0])))
    labeller = next(i for i in compiled["instances"] if i["type"] == "Labeller")
    labeller["properties"]["sequence"] = {"ref": "NoSuchSequence"}
    with pytest.raises(ResolutionError):
        load_profile_compiled(json.dumps(compiled))
    duplicate = json.loads(profile_to_compiled(load_profile(yaml_profiles()[0])))
    duplicate["instances"].append(dict(duplicate["instances"][0]))
    with pytest.raises(ParseError, match="duplicate instance name"):
        load_profile_compiled(json.dumps(duplicate))
