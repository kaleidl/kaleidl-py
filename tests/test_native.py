"""Native backend parity: when this distribution's own PyO3 extension
(`kaleidl._native` — the Rust kaleidl engine built into the kaleidl
wheel) is present, the file-level loaders and the engine delegate to
it, rebuilding this port's own Label/Result surface from the module's
plain-data maps. This suite pins the delegation to the pure-Python
engine and the testsuite vectors:

* both native realization loaders return the same instance data as the
  pure loaders, across every vendored profile;
* on the ISO/IEC golden tree and the sequence-zoo tree, the native
  label map equals the pure label map AND the golden expected map;
* the delegated Engine surface resolves by element identity exactly
  like the pure walk.

The whole module skips when the extension is absent (an unbuilt source
checkout: the rest of the suite already covers the pure engine) — the
delegation must never be a hard dependency.
"""

import json
from pathlib import Path

import pytest

native = pytest.importorskip("kaleidl._native")

import kaleidl  # noqa: E402
from kaleidl import (  # noqa: E402
    NATIVE,
    Engine,
    Element,
    ProfileLoader,
    ResolutionError,
)

if not kaleidl.NATIVE:
    pytest.skip(
        "the engine serves pure (KALEIDL_PURE=1): the delegation suite "
        "is moot — the pure engine is covered by the rest of the suite",
        allow_module_level=True,
    )

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

# The ISO/IEC golden set plus one of the v0.1.1 sets: the native map
# must equal the pure map and the published vector on both.
PARITY_SETS = [
    ("iso_iec_label_style.yaml", "golden-tree.json",
     "golden-tree-labels.json"),
    ("sequence_zoo_label_style.yaml", "zoo-tree.json",
     "zoo-tree-labels.json"),
]


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


def plain(label):
    """The port's Label as the module's plain-data entry shape."""
    return {
        "value": label.value,
        "reference": label.reference,
        "hierarchical": label.hierarchical,
        "sequence_value": label.sequence_value,
        "position": label.position,
        "labeller_id": label.labeller_id,
        "anchor": label.anchor,
    }


def run_pure(profile, tree):
    """The pure walk even in native mode: the delegation is opt-out
    through the NATIVE flag, so flip it off for the reference run."""
    restored = kaleidl.NATIVE
    kaleidl.NATIVE = False
    try:
        return Engine(profile).label(tree)
    finally:
        kaleidl.NATIVE = restored


def native_instances(data):
    return {
        entry.get("name") or "": {
            "name": entry.get("name") or "",
            "type": entry["type"],
            "properties": entry.get("properties") or {},
        }
        for entry in data["instances"]
    }


def pure_instances(profile):
    return {
        name: {"name": inst.name, "type": inst.type,
               "properties": inst.properties}
        for name, inst in profile.instances.items()
    }


def test_the_native_flag_is_set_when_the_module_imports():
    assert NATIVE is True


@pytest.mark.parametrize(
    "profile_path",
    sorted((VECTORS / "profiles").glob("*.yaml")),
    ids=lambda path: path.name,
)
def test_native_load_yaml_returns_the_pure_instance_data(profile_path):
    source = profile_path.read_text(encoding="utf-8")
    assert native_instances(native.load_yaml(source)) == (
        pure_instances(ProfileLoader.load_yaml(source))
    )


@pytest.mark.parametrize(
    "profile_path",
    sorted((VECTORS / "profiles").glob("*.lml")),
    ids=lambda path: path.name,
)
def test_native_load_lml_returns_the_pure_instance_data(profile_path):
    source = profile_path.read_text(encoding="utf-8")
    assert native_instances(native.load_lml(source)) == (
        pure_instances(ProfileLoader.load_lml(source))
    )


@pytest.mark.parametrize(
    "profile_name,document_name,expected_name",
    PARITY_SETS,
    ids=[expected for _, _, expected in PARITY_SETS],
)
def test_the_native_label_map_matches_the_pure_map_and_the_vector(
    profile_name, document_name, expected_name
):
    source = (VECTORS / "profiles" / profile_name).read_text(
        encoding="utf-8"
    )
    doc = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )
    tree = build(doc["root"])
    profile = ProfileLoader.load_yaml(source)

    pure_map = {
        element_id: plain(label)
        for element_id, label in run_pure(profile, tree).labels.items()
    }
    native_map = native.label(
        native.load_yaml(source), doc["root"]
    )
    delegated_map = {
        element_id: plain(label)
        for element_id, label in Engine(profile).label(tree).labels.items()
    }

    assert native_map == pure_map
    assert delegated_map == pure_map
    # The JSON-LD projection of the manifest is identical on both
    # backends too (kaleidl/kaleidl-py#130).
    assert (
        Engine(profile).label(tree).result.manifest_jsonld_json()
        == run_pure(profile, tree).result.manifest_jsonld_json()
    )

    want = json.loads(
        (VECTORS / "expected" / expected_name).read_text(encoding="utf-8")
    )
    assert {
        element_id: {"assignment": entry["value"],
                     "reference": entry["reference"]}
        for element_id, entry in native_map.items()
    } == want


def test_the_delegated_result_resolves_by_element_identity():
    doc = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(
            encoding="utf-8"
        )
    )
    index = {}

    def build_and_index(node):
        element = Element(
            type=node["type"],
            id=node["id"],
            context=node.get("context"),
            target=node.get("target"),
            children=[build_and_index(child) for child in
                      node.get("children", [])],
        )
        index[element.id] = element
        return element

    tree = build_and_index(doc["root"])
    profile = kaleidl.load_profile(
        VECTORS / "profiles" / "iso_iec_label_style.yaml"
    )
    engine = Engine(profile).label(tree)

    # Document-order enumeration with identity lookup, mirroring the
    # module's own py_parity spot checks.
    assert engine.result.local_for(index["scope"]) == "1"
    assert engine.result.global_for(index["scope"]) == "Clause 1"
    scope = engine.result.label_for(index["scope"])
    assert scope.hierarchical == "1"
    assert scope.sequence_value == "1"
    assert scope.position == 1
    assert scope.labeller_id == "clause_labeller"
    impostor = Element(type="clause", id="scope", context="ClauseContext")
    assert engine.result.label_for(impostor) is None
    labeled_ids = [
        element.id for element in tree.each()
        if engine.result.label_for(element) is not None
    ]
    assert [label.content_element for label in engine.result] == labeled_ids
    assert set(engine.result.labels_by_element_id()) == set(labeled_ids)


ANCHOR_PROFILE = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: ClauseTemplate
  type: LabelTemplate
  properties: { pattern: "Clause %n" }
- name: ClauseLabeller
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: clause
    template: [ref: ClauseTemplate]
"""


def test_the_native_core_serves_anchor_profiles():
    profile = ProfileLoader.load_yaml(
        ANCHOR_PROFILE.replace(
            "    template: [ref: ClauseTemplate]\n",
            "    template: [ref: ClauseTemplate]\n    anchor: clause-%n\n",
        )
    )
    tree = Element(type="document", id="doc", context="DocContext", children=[
        Element(type="clause", id="a"),
        Element(type="clause", id="b"),
    ])
    engine = Engine(profile).label(tree)
    assert engine._native_session is not None
    assert engine.result.anchors_by_element_id() == {
        "a": "clause-1", "b": "clause-2",
    }
    pure = run_pure(profile, tree)
    assert engine.result.manifest() == pure.result.manifest()
    assert engine.result.manifest_jsonld() == pure.result.manifest_jsonld()


ANCHOR_TARGET_PROFILE = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: ClauseTemplate
  type: LabelTemplate
  properties: { pattern: "Clause %n" }
- name: ClauseLabeller
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: clause
    template: [ref: ClauseTemplate]
    anchor: clause-%n
- name: CiteTemplate
  type: LabelTemplate
  properties: { pattern: "cite" }
- name: CiteLabeller
  type: Labeller
  properties:
    id: cite_labeller
    context: {ref: DocContext}
    type: citation
    template: [ref: CiteTemplate]
    anchor: cite-%target
"""


def test_the_native_core_serves_anchor_profiles_naming_targets():
    # kaleidl-rs 375fa10 (#145): resolve_targets includes anchor_base in
    # the marker check, so an anchor pattern that is the sole %target*
    # reader is served by the native core like any other anchor profile.
    assert NATIVE is True
    profile = ProfileLoader.load_yaml(ANCHOR_TARGET_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        Element(type="clause", id="a"),
        Element(type="citation", id="c", target="a"),
    ])
    engine = Engine(profile).label(tree)
    assert engine._native_session is not None
    anchors = engine.result.anchors_by_element_id()
    assert anchors == {"a": "clause-1", "c": "cite-Clause 1"}
    pure = run_pure(profile, tree)
    assert pure._native_session is None
    assert pure.result.anchors_by_element_id() == anchors
    assert engine.result.manifest() == pure.result.manifest()


def test_an_anchor_only_target_marker_with_a_dangling_target_errors_on_both():
    profile = ProfileLoader.load_yaml(ANCHOR_TARGET_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        Element(type="clause", id="a"),
        Element(type="citation", id="c", target="missing"),
    ])
    with pytest.raises(
        RuntimeError,
        match="target reference names no labeled element",
    ):
        native.label(
            native.load_yaml(ANCHOR_TARGET_PROFILE),
            {
                "id": "doc",
                "type": "document",
                "context": "DocContext",
                "children": [
                    {"id": "a", "type": "clause", "children": []},
                    {"id": "c", "type": "citation", "target": "missing",
                     "children": []},
                ],
            },
        )
    with pytest.raises(
        ResolutionError,
        match="target reference names no labeled element",
    ):
        Engine(profile).label(tree)
    with pytest.raises(
        ResolutionError,
        match="target reference names no labeled element",
    ):
        run_pure(profile, tree)
