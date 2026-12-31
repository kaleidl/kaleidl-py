"""Error-tolerant labeling (kaleidl/kaleidl-rs#136,
kaleidl/kaleidl-py#112): `Engine.label_report(tree)` runs the strict
plan, then renders every element independently — a planning failure
returns an empty Result and the single error; a render or
target-resolution failure records a LabelError for that element and
omits it, keeping every other element's planned labels. Errors are in
document/plan order, and an empty error list makes the result identical
to `label()`.
"""

from pathlib import Path

import pytest

from kaleidl import (
    Element,
    Engine,
    LabelError,
    LabelReport,
    ProfileLoader,
    ResolutionError,
    load_lml,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

COLLECTION_PROFILE = r"""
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
}
LabelTemplate "CitationLabelTemplate" {
  pattern = "see %target"
}
Labeller "CitationLabeller" {
  id = "citation_labeller"
  context = ref:(PartContext)
  type = "citation"
  template = ref:(CitationLabelTemplate)
}
LabelTemplate "FormsLabelTemplate" {
  pattern = "%target|%target_assignment|%target_h|%target_parent"
}
Labeller "FormsLabeller" {
  id = "forms_labeller"
  context = ref:(PartContext)
  type = "forms_citation"
  template = ref:(FormsLabelTemplate)
}
"""

ANCHOR_REPORT_PROFILE = """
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
    anchor: same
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
    anchor: "cite-%target"
"""

SEQ_EXHAUSTED_PROFILE = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: Alpha
  type: CharacterSequence
  properties:
    characters: [A]
    expansion_rule: none
- name: L
  type: Labeller
  properties:
    id: l
    sequence: {ref: Alpha}
    context: {ref: DocContext}
    type: clause
    template: [ref: T]
"""

# The seed-14 fuzz shape (kaleidl/kaleidl-py#132): a labeller whose
# template reads `%pn` but has no parent labeller bound for the element.
# The other two templates exercise the render errors whose message
# quotes the template pattern as the core's `{:?}` does.
RENDER_MESSAGES_PROFILE = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: PnTemplate
  type: LabelTemplate
  properties: { pattern: "%pn.%n" }
- name: PnLabeller
  type: Labeller
  properties:
    id: pn_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: clause
    template: [ref: PnTemplate]
- name: VocabTemplate
  type: LabelTemplate
  properties: { pattern: "{missing} %n" }
- name: VocabLabeller
  type: Labeller
  properties:
    id: vocab_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: DocContext}
    type: keyword
    template: [ref: VocabTemplate]
- name: TargetTemplate
  type: LabelTemplate
  properties: { pattern: "see %target" }
- name: TargetLabeller
  type: Labeller
  properties:
    id: target_labeller
    context: {ref: DocContext}
    type: citation
    template: [ref: TargetTemplate]
"""


def el(etype: str, id_: str | None, target: str | None = None) -> Element:
    return Element(type=etype, id=id_, target=target)


def part(id_: str, children: list[Element]) -> Element:
    return Element(
        type="part", id=id_, context="PartContext", children=children
    )


def collection_root(children: list[Element]) -> Element:
    return Element(
        type="collection", id="coll", context="CollectionContext",
        children=children,
    )


def test_no_errors_makes_the_report_result_identical_to_label():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("clause", "p1_c1"),
            el("citation", "p1_cite", target="p2_c1"),
        ]),
        part("p2", [el("clause", "p2_c1")]),
    ])
    report = Engine(profile).label_report(tree)
    strict = Engine(profile).label(tree)
    assert isinstance(report, LabelReport)
    assert report.errors == []
    assert report.result.labels_by_element_id() == (
        strict.result.labels_by_element_id()
    )
    assert report.result.manifest() == strict.result.manifest()
    assert report.result.anchors_by_element_id() == (
        strict.result.anchors_by_element_id()
    )
    assert list(report.result) == list(strict.result)


def test_anchors_participate_when_the_report_has_no_errors():
    profile = ProfileLoader.load_yaml(ANCHOR_REPORT_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        el("clause", "c1"), el("citation", "good", target="c1"),
    ])
    report = Engine(profile).label_report(tree)
    strict = Engine(profile).label(tree)
    assert report.errors == []
    assert report.result.anchors_by_element_id() == {
        "c1": "same", "good": "cite-Clause 1",
    }
    assert report.result.manifest() == strict.result.manifest()


def test_a_plan_failure_returns_an_empty_result_and_one_error():
    profile = ProfileLoader.load_yaml(SEQ_EXHAUSTED_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        el("clause", "a"), el("clause", "b"),
    ])
    report = Engine(profile).label_report(tree)
    assert report.result.is_empty()
    assert report.result.labels_by_element_id() == {}
    assert report.result.manifest() == {}
    assert report.result.anchors_by_element_id() == {}
    assert report.errors == [LabelError(
        element=None,
        code="KALEIDL_SEQUENCE_EXHAUSTED",
        message="sequence exhausted at position 2 (expansion_rule none)",
    )]
    assert report.errors[0].to_dict() == {
        "element": None,
        "code": "KALEIDL_SEQUENCE_EXHAUSTED",
        "message": "sequence exhausted at position 2 (expansion_rule none)",
    }


def test_a_plan_resolution_failure_maps_to_the_resolution_code():
    profile = load_lml(COLLECTION_PROFILE)
    profile.instances["ClauseLabeller"].properties["parent"] = {
        "ref": "Nope"
    }
    tree = collection_root([
        part("p1", [el("clause", "p1_c1")]),
    ])
    report = Engine(profile).label_report(tree)
    assert report.result.is_empty()
    assert len(report.errors) == 1
    error = report.errors[0]
    assert error.element is None
    assert error.code == "KALEIDL_RESOLUTION_ERROR"
    assert "references undefined parent labeller" in error.message


def test_render_failures_omit_the_element_and_keep_the_others():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("clause", "c1"),
            el("citation", "no_target"),
            el("citation", "missing", target="absent"),
            el("citation", "good", target="c1"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert [(error.element, error.code) for error in report.errors] == [
        ("no_target", "KALEIDL_RESOLUTION_ERROR"),
        ("missing", "KALEIDL_RESOLUTION_ERROR"),
    ]
    assert "uses %target but the element has no target" in (
        report.errors[0].message
    )
    assert "target reference names no labeled element" in (
        report.errors[1].message
    )
    labels = report.result.labels_by_element_id()
    assert list(labels) == ["p1", "c1", "good"]
    assert labels["c1"].value == "1.1"
    assert labels["good"].value == "see Clause 1.1"
    assert report.result.anchors_by_element_id() == {}


def test_an_idless_failing_element_reports_a_null_element():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("clause", "c1"),
            el("citation", "", target="absent"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert len(report.errors) == 1
    assert report.errors[0].element is None
    assert report.errors[0].code == "KALEIDL_RESOLUTION_ERROR"
    assert list(report.result.labels_by_element_id()) == ["p1", "c1"]


def test_an_element_depending_on_a_failed_target_also_fails():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("clause", "c1"),
            el("citation", "first", target="second"),
            el("citation", "second", target="absent"),
            el("citation", "ok", target="c1"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert [(error.element, error.code) for error in report.errors] == [
        ("first", "KALEIDL_RESOLUTION_ERROR"),
        ("second", "KALEIDL_RESOLUTION_ERROR"),
    ]
    assert all("absent" in error.message for error in report.errors)
    assert list(report.result.labels_by_element_id()) == [
        "p1", "c1", "ok",
    ]


def test_a_cyclic_target_reference_fails_every_cycle_member():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("clause", "c1"),
            el("citation", "a", target="b"),
            el("citation", "b", target="a"),
            el("citation", "ok", target="c1"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert [(error.element, error.code) for error in report.errors] == [
        ("a", "KALEIDL_RESOLUTION_ERROR"),
        ("b", "KALEIDL_RESOLUTION_ERROR"),
    ]
    assert all("cyclic target reference" in error.message
               for error in report.errors)
    labels = report.result.labels_by_element_id()
    assert list(labels) == ["p1", "c1", "ok"]
    assert labels["ok"].value == "see Clause 1.1"


def test_an_element_depending_on_a_target_whose_anchor_fails_fails():
    profile = ProfileLoader.load_yaml(ANCHOR_REPORT_PROFILE)
    # The anchor of `bad` names a missing target; `good` targets `bad`.
    # The citation template is plain, so `bad`'s own label renders, but
    # its anchor fails — and `good`, which cites `bad`, fails too.
    tree = Element(type="document", id="doc", context="DocContext", children=[
        el("clause", "c1"),
        el("citation", "bad", target="absent"),
        el("citation", "good", target="bad"),
    ])
    report = Engine(profile).label_report(tree)
    assert [(error.element, error.code) for error in report.errors] == [
        ("bad", "KALEIDL_RESOLUTION_ERROR"),
        ("good", "KALEIDL_RESOLUTION_ERROR"),
    ]
    # The surviving clause keeps its anchor; the failed elements consume
    # no anchor.
    assert report.result.anchors_by_element_id() == {"c1": "same"}
    assert list(report.result.labels_by_element_id()) == ["c1"]


def test_target_h_on_a_target_without_hierarchical_label_fails_the_citer():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("citation", "seqless", target="p1_c1"),
            el("clause", "p1_c1"),
            el("forms_citation", "f", target="seqless"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert [(error.element, error.code) for error in report.errors] == [
        ("f", "KALEIDL_RESOLUTION_ERROR"),
    ]
    assert "has no hierarchical label" in report.errors[0].message
    labels = report.result.labels_by_element_id()
    assert list(labels) == ["p1", "seqless", "p1_c1"]
    assert labels["seqless"].value == "see Clause 1.1"


def test_errors_are_in_document_plan_order():
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection_root([
        part("p1", [
            el("citation", "a", target="z1"),
            el("clause", "c1"),
            el("citation", "b"),
            el("citation", "d", target="z2"),
            el("clause", "c2"),
        ]),
    ])
    report = Engine(profile).label_report(tree)
    assert [error.element for error in report.errors] == ["a", "b", "d"]
    assert list(report.result.labels_by_element_id()) == [
        "p1", "c1", "c2",
    ]


def test_strict_label_still_raises_and_relabel_works_after_a_report():
    profile = ProfileLoader.load_yaml(ANCHOR_REPORT_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        el("clause", "c1"), el("citation", "bad", target="absent"),
    ])
    with pytest.raises(ResolutionError):
        Engine(profile).label(tree)

    engine = Engine(profile)
    report = engine.label_report(tree)
    assert [error.element for error in report.errors] == ["bad"]
    # The report leaves the engine mirror consistent for a relabel.
    engine.relabel([1], el("clause", "c2"))
    fresh_tree = Element(type="document", id="doc", context="DocContext",
                         children=[el("clause", "c1"), el("clause", "c2")])
    fresh = Engine(profile).label(fresh_tree)
    assert engine.result.manifest() == fresh.result.manifest()
    assert engine.result.anchors_by_element_id() == {
        "c1": "same", "c2": "same-2",
    }


def test_render_error_messages_quote_the_template_like_the_core():
    profile = ProfileLoader.load_yaml(RENDER_MESSAGES_PROFILE)
    tree = Element(type="document", id="doc", context="DocContext", children=[
        el("clause", "c1"),
        el("keyword", "k1"),
        el("citation", "cite1"),
    ])
    report = Engine(profile).label_report(tree)
    assert report.result.is_empty()
    assert report.errors == [
        LabelError(
            element="c1",
            code="KALEIDL_RESOLUTION_ERROR",
            message=(
                'template "%pn.%n" uses %pn but the labeller has no parent '
                "labeller bound for this element"
            ),
        ),
        LabelError(
            element="k1",
            code="KALEIDL_RESOLUTION_ERROR",
            message=(
                'template "{missing} %n" uses {missing} but the key is in '
                "neither the labels dictionary nor the default vocabulary"
            ),
        ),
        LabelError(
            element="cite1",
            code="KALEIDL_RESOLUTION_ERROR",
            message=(
                'template "see %target" uses %target but the element has no '
                "target"
            ),
        ),
    ]
    assert [error.to_dict() for error in report.errors] == [
        {
            "element": "c1",
            "code": "KALEIDL_RESOLUTION_ERROR",
            "message": (
                'template "%pn.%n" uses %pn but the labeller has no parent '
                "labeller bound for this element"
            ),
        },
        {
            "element": "k1",
            "code": "KALEIDL_RESOLUTION_ERROR",
            "message": (
                'template "{missing} %n" uses {missing} but the key is in '
                "neither the labels dictionary nor the default vocabulary"
            ),
        },
        {
            "element": "cite1",
            "code": "KALEIDL_RESOLUTION_ERROR",
            "message": (
                'template "see %target" uses %target but the element has no '
                "target"
            ),
        },
    ]
