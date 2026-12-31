"""Anchors (kaleidl/kaleidl-rs#136, kaleidl/kaleidl-py#112): a
labeller's optional `anchor` property is an inline template pattern
rendered with the local template's bindings (self = the rendered local
label, %target* resolved like label templates), assigned unique per
document in plan order with `base-2`, `base-3`, ... collision suffixes,
carried on `Label.anchor` / the manifest, and recomputed by `relabel`.
"""

import copy

import pytest

from kaleidl import (
    Element,
    Engine,
    Label,
    ProfileLoader,
    ResolutionError,
    load_lml,
    load_profile_compiled,
    profile_to_lml,
)

ANCHOR_PROFILE = r"""
LabelContext "CollectionContext" {
  name = "collection"
}
LabelContext "PartContext" {
  name = "part"
  parent = ref:(CollectionContext)
}
LabelTemplate "PartLabelTemplate" {
  pattern = "Part %n"
}
Labeller "PartLabeller" {
  id = "part_labeller"
  sequence = ref:(DecimalNumericSequence)
  context = ref:(CollectionContext)
  type = "part"
  template = ref:(PartLabelTemplate)
  anchor = "part-%n-%h-%self"
}
LabelTemplate "ClauseLabelTemplate" {
  pattern = "%pn.%n"
}
LabelTemplate "ClauseGlobalLabelTemplate" {
  pattern = "Clause %pn.%n"
}
Labeller "ClauseLabeller" {
  id = "clause_labeller"
  sequence = ref:(DecimalNumericSequence)
  context = ref:(PartContext)
  parent = ref:(PartLabeller)
  type = "clause"
  template = ref:(ClauseLabelTemplate)
  global_template = ref:(ClauseGlobalLabelTemplate)
  anchor = "clause-%n-%pn-%h-%parent-%self"
}
LabelTemplate "CitationLabelTemplate" {
  pattern = "see %target"
}
Labeller "CitationLabeller" {
  id = "citation_labeller"
  context = ref:(PartContext)
  type = "citation"
  template = ref:(CitationLabelTemplate)
  anchor = "cite-%target"
}
LabelTemplate "FormsLabelTemplate" {
  pattern = "%target|%target_assignment|%target_h|%target_parent"
}
Labeller "FormsLabeller" {
  id = "forms_labeller"
  context = ref:(PartContext)
  type = "forms_citation"
  template = ref:(FormsLabelTemplate)
  anchor = "forms-%target|%target_assignment|%target_h|%target_parent"
}
"""

SAME_ANCHOR = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: ClauseTemplate
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: ClauseLabeller
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: clause
    template: [ref: ClauseTemplate]
    anchor: same
"""


def el(etype: str, id_: str | None) -> Element:
    return Element(type=etype, id=id_)


def part(id_: str, children: list[Element]) -> Element:
    return Element(
        type="part", id=id_, context="PartContext", children=children
    )


def collection() -> Element:
    cite = el("citation", "cite")
    cite.target = "p2_c1"
    forms = el("forms_citation", "forms")
    forms.target = "p1_c1"
    return Element(
        type="collection",
        id="coll",
        context="CollectionContext",
        children=[
            part("p1", [el("clause", "p1_c1"), forms]),
            part("p2", [el("clause", "p2_c1"), cite]),
        ],
    )


def test_a_labellers_anchor_renders_with_the_local_template_bindings():
    profile = load_lml(ANCHOR_PROFILE)
    engine = Engine(profile).label(collection())
    anchors = engine.result.anchors_by_element_id()
    assert anchors == {
        "p1": "part-1-1-Part 1",
        "p1_c1": "clause-1-1-1.1-Part 1-1.1",
        "forms": "forms-Clause 1.1|1.1|1.1|Part 1",
        "p2": "part-2-2-Part 2",
        "p2_c1": "clause-1-2-2.1-Part 2-2.1",
        "cite": "cite-Clause 2.1",
    }
    labels = engine.result.labels_by_element_id()
    for element_id, anchor in anchors.items():
        assert labels[element_id].anchor == anchor
    # `%self` is the element's rendered local (assignment) label, not
    # its global reference; `%target` resolves against the target.
    assert labels["p1_c1"].value == "1.1"
    assert labels["p1_c1"].reference == "Clause 1.1"
    assert labels["cite"].value == "see Clause 2.1"


def test_anchor_collisions_take_numeric_suffixes_in_document_order():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a"), el("clause", "b"), el("clause", "c")],
    )
    engine = Engine(profile).label(root)
    assert engine.result.anchors_by_element_id() == {
        "a": "same", "b": "same-2", "c": "same-3",
    }
    assert [label.anchor for label in engine.result] == [
        "same", "same-2", "same-3",
    ]


def test_a_collision_skips_an_already_used_suffix_base():
    profile = ProfileLoader.load_yaml("""
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: A
  type: Labeller
  properties:
    id: a
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: a
    template: [ref: T]
    anchor: "x"
- name: B
  type: Labeller
  properties:
    id: b
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: b
    template: [ref: T]
    anchor: "x-2"
- name: C
  type: Labeller
  properties:
    id: c
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: c
    template: [ref: T]
    anchor: "x"
""")
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("a", "e1"), el("c", "e2"), el("b", "e3")],
    )
    anchors = Engine(profile).label(root).result.anchors_by_element_id()
    assert anchors == {"e1": "x", "e2": "x-2", "e3": "x-2-2"}


def test_an_empty_anchor_assigns_no_anchor_and_is_not_an_error():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR.replace(
        "anchor: same", 'anchor: ""'
    ))
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a")],
    )
    engine = Engine(profile).label(root)
    assert engine.result.anchors_by_element_id() == {}
    assert engine.result.labels_by_element_id()["a"].anchor is None


def test_an_anchor_pattern_rendering_empty_assigns_no_anchor():
    profile = ProfileLoader.load_yaml("""
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: EmptyTemplate
  type: LabelTemplate
  properties: { pattern: "" }
- name: Labeller
  type: Labeller
  properties:
    id: l
    context: {ref: DocContext}
    type: clause
    template: [ref: EmptyTemplate]
    anchor: "%self"
""")
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a")],
    )
    engine = Engine(profile).label(root)
    assert engine.result.labels_by_element_id()["a"].value == ""
    assert engine.result.labels_by_element_id()["a"].anchor is None
    assert engine.result.anchors_by_element_id() == {}


def test_a_labeller_without_anchor_assigns_none():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR.replace(
        "    anchor: same\n", ""
    ))
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a")],
    )
    engine = Engine(profile).label(root)
    label = engine.result.labels_by_element_id()["a"]
    assert label.anchor is None
    assert engine.result.anchors_by_element_id() == {}
    assert engine.result.manifest()["a"]["anchor"] is None
    assert Label(value="1", reference="1").anchor is None


def test_anchors_by_element_id_omits_idless_elements_but_they_consume_anchors():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", ""), el("clause", "a")],
    )
    engine = Engine(profile).label(root)
    labels = list(engine.result)
    assert labels[0].anchor == "same"
    assert labels[1].anchor == "same-2"
    assert engine.result.anchors_by_element_id() == {"a": "same-2"}


def test_anchors_by_element_id_a_repeated_id_keeps_first_position_and_last_anchor():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[
            el("clause", "first"), el("clause", "dup"), el("clause", "dup"),
        ],
    )
    anchors = Engine(profile).label(root).result.anchors_by_element_id()
    assert list(anchors) == ["first", "dup"]
    assert anchors == {"first": "same", "dup": "same-3"}


def test_manifest_carries_the_anchor():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a"), el("clause", "b")],
    )
    engine = Engine(profile).label(root)
    manifest = engine.result.manifest()
    assert manifest["a"]["anchor"] == "same"
    assert manifest["b"]["anchor"] == "same-2"
    assert list(manifest["a"]) == [
        "assignment", "reference", "hierarchical",
        "sequence_value", "position", "labeller_id", "anchor",
    ]
    assert '"anchor": "same-2"' in engine.result.manifest_json()


def test_manifest_jsonld_carries_the_anchor():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("clause", "a"), el("clause", "b")],
    )
    engine = Engine(profile).label(root)
    labels = engine.result.manifest_jsonld()["labels"]
    assert [entry["element"] for entry in labels] == ["a", "b"]
    assert [entry["anchor"] for entry in labels] == ["same", "same-2"]
    assert '"anchor": "same-2"' in engine.result.manifest_jsonld_json()


def test_an_anchor_using_self_with_a_target_in_the_local_label_resolves():
    profile = load_lml(r"""
LabelContext "Doc" {
  name = "document"
}
LabelTemplate "T" {
  pattern = "see %target"
}
Labeller "L" {
  id = "citation_labeller"
  context = ref:(Doc)
  type = "citation"
  template = ref:(T)
  anchor = "a-%self"
}
LabelTemplate "C" {
  pattern = "Clause %n"
}
Labeller "CL" {
  id = "clause_labeller"
  sequence = ref:(DecimalNumericSequence)
  context = ref:(Doc)
  type = "clause"
  template = ref:(C)
}
""")
    tree = Element(type="document", id="doc", context="Doc", children=[
        el("clause", "c1"),
        Element(type="citation", id="cit", target="c1"),
    ])
    anchors = Engine(profile).label(tree).result.anchors_by_element_id()
    assert anchors == {"cit": "a-see Clause 1"}


def test_a_missing_target_used_by_an_anchor_raises_like_a_label_template():
    profile = load_lml(r"""
LabelContext "DocContext" {
  name = "document"
}
LabelTemplate "PlainTemplate" {
  pattern = "citation"
}
Labeller "CitationLabeller" {
  id = "citation_labeller"
  context = ref:(DocContext)
  type = "citation"
  template = ref:(PlainTemplate)
  anchor = "cite-%target"
}
""")
    root = Element(
        type="document", id="doc", context="DocContext",
        children=[el("citation", "c")],
    )
    with pytest.raises(
        ResolutionError, match="uses %target but the element has no target"
    ):
        Engine(profile).label(root)


def test_relabel_recomputes_anchors_to_equal_a_fresh_label():
    profile = ProfileLoader.load_yaml(SAME_ANCHOR)

    def tree():
        return Element(
            type="document", id="doc", context="DocContext",
            children=[el("clause", "a"), el("clause", "b"), el("clause", "c")],
        )

    engine = Engine(profile).label(tree())
    note = el("note", "n0")
    engine.relabel([0], note)
    fresh_tree = tree()
    fresh_tree.children[0] = el("note", "n0")
    fresh = Engine(profile).label(fresh_tree)
    assert engine.result.anchors_by_element_id() == {
        "b": "same", "c": "same-2",
    }
    assert engine.result.manifest() == fresh.result.manifest()
    assert engine.result.anchors_by_element_id() == (
        fresh.result.anchors_by_element_id()
    )
    assert [
        (label.anchor, label.value) for label in engine.result
    ] == [
        (label.anchor, label.value) for label in fresh.result
    ]


def test_relabel_recomputes_anchors_with_targets_equal_to_a_fresh_label():
    profile = load_lml(ANCHOR_PROFILE)

    def tree():
        return collection()

    engine = Engine(profile).label(tree())
    replacement = part("p1", [
        el("clause", "p1_c1"),
        el("clause", "p1_c2"),
    ])
    engine.relabel([0], replacement)
    fresh_tree = tree()
    fresh_tree.children[0] = copy.deepcopy(replacement)
    fresh = Engine(profile).label(fresh_tree)
    assert engine.result.manifest() == fresh.result.manifest()
    assert engine.result.anchors_by_element_id() == (
        fresh.result.anchors_by_element_id()
    )
    # Formatted citations / anchors moved with the part.
    assert engine.result.anchors_by_element_id()["cite"] == (
        "cite-Clause 2.1"
    )


@pytest.mark.parametrize("realization", ["lml", "yaml", "compiled", "to_lml"])
def test_loaders_and_writers_preserve_the_anchor_property(realization):
    yaml_source = SAME_ANCHOR
    if realization == "lml":
        profile = load_lml(r"""
LabelContext "DocContext" {
  name = "document"
}
LabelTemplate "ClauseTemplate" {
  pattern = "%n"
}
Labeller "ClauseLabeller" {
  id = "clause_labeller"
  sequence = ref:(DecimalNumericSequence)
  context = ref:(DocContext)
  type = "clause"
  template = ref:(ClauseTemplate)
  anchor = "clause-%h"
}
""")
    else:
        profile = ProfileLoader.load_yaml(yaml_source)
    if realization == "compiled":
        profile = load_profile_compiled(profile.to_compiled())
    elif realization == "to_lml":
        profile = load_lml(profile_to_lml(profile))
    assert profile.instance("ClauseLabeller").properties["anchor"] == (
        "clause-%h" if realization == "lml" else "same"
    )
