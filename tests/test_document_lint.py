"""Document lint (kaleidl/kaleidl-rs#136, kaleidl/kaleidl-py#112):
`lint_document(tree)` reports structural findings over a content tree
without a profile — missing_element_id, duplicate_element_id,
self_target and dangling_target — in depth-first pre-order, per element
in that fixed order, with the core's codes, severities, messages and
(element) metadata.
"""

from kaleidl import DocumentFinding, Element, lint_document


def el(etype: str, id_: str | None, target: str | None = None,
       children: list[Element] | None = None) -> Element:
    return Element(
        type=etype,
        id=id_,
        target=target,
        children=children or [],
    )


def test_a_clean_document_has_no_findings():
    tree = el("document", "doc", children=[
        el("clause", "c1", children=[el("clause", "c2")]),
        el("clause", "c3", target="c1"),
    ])
    assert lint_document(tree) == []


def test_missing_element_id_reports_none_and_empty_ids():
    tree = el("document", None, children=[el("clause", "")])
    assert lint_document(tree) == [
        DocumentFinding(
            "missing_element_id", "warning", None,
            "Element of type 'document' has no id.",
        ),
        DocumentFinding(
            "missing_element_id", "warning", None,
            "Element of type 'clause' has no id.",
        ),
    ]


def test_duplicate_element_id_reports_every_occurrence_after_the_first():
    tree = el("document", "dup", children=[
        el("clause", "dup"),
        el("clause", "dup"),
    ])
    assert lint_document(tree) == [
        DocumentFinding(
            "duplicate_element_id", "error", "dup",
            "Element id 'dup' is used by more than one element.",
        ),
        DocumentFinding(
            "duplicate_element_id", "error", "dup",
            "Element id 'dup' is used by more than one element.",
        ),
    ]


def test_self_target_is_an_error_naming_the_element():
    tree = el("document", "doc", children=[el("clause", "c1", target="c1")])
    assert lint_document(tree) == [
        DocumentFinding(
            "self_target", "error", "c1",
            "Element 'c1' targets itself.",
        ),
    ]


def test_dangling_target_names_the_element_or_says_without_id():
    tree = el("document", "doc", children=[
        el("clause", "c1", target="missing"),
        el("clause", "", target="gone"),
        el("clause", None, target="lost"),
    ])
    assert lint_document(tree) == [
        DocumentFinding(
            "dangling_target", "error", "c1",
            "Element 'c1' targets unknown element id 'missing'.",
        ),
        DocumentFinding(
            "missing_element_id", "warning", None,
            "Element of type 'clause' has no id.",
        ),
        DocumentFinding(
            "dangling_target", "error", None,
            "Element without id targets unknown element id 'gone'.",
        ),
        DocumentFinding(
            "missing_element_id", "warning", None,
            "Element of type 'clause' has no id.",
        ),
        DocumentFinding(
            "dangling_target", "error", None,
            "Element without id targets unknown element id 'lost'.",
        ),
    ]


def test_a_target_may_name_any_element_anywhere_in_the_tree():
    tree = el("document", "doc", children=[
        el("clause", "a", target="c"),
        el("clause", "b", target="doc", children=[
            el("clause", "c", target="a"),
        ]),
    ])
    assert lint_document(tree) == []


def test_per_element_findings_are_in_fixed_order_and_pre_order():
    # Element `x` is duplicated, targets itself and (also) a missing
    # target? A self-target exists in the tree, so only duplicate and
    # self_target apply; the idless element below exercises missing then
    # dangling in order.
    tree = el("document", "x", children=[
        el("clause", "x", target="x"),
        el("clause", None, target="nope"),
    ])
    assert [
        (finding.code, finding.element) for finding in lint_document(tree)
    ] == [
        ("duplicate_element_id", "x"),
        ("self_target", "x"),
        ("missing_element_id", None),
        ("dangling_target", None),
    ]


def test_duplicate_detection_is_pre_order_across_ancestors_and_siblings():
    tree = el("document", "id", children=[
        el("clause", "id", children=[el("clause", "id", target="id")]),
    ])
    findings = lint_document(tree)
    # First occurrence (root) reports nothing; both later occurrences
    # report duplicate_element_id; the self-target is reported too.
    assert [
        (finding.code, finding.element) for finding in findings
    ] == [
        ("duplicate_element_id", "id"),
        ("duplicate_element_id", "id"),
        ("self_target", "id"),
    ]


def test_document_finding_to_dict_emits_the_json_shape():
    finding = DocumentFinding(
        "dangling_target", "error", "c1",
        "Element 'c1' targets unknown element id 'missing'.",
    )
    assert list(finding.to_dict()) == [
        "code", "severity", "element", "message",
    ]
    assert finding.to_dict() == {
        "code": "dangling_target",
        "severity": "error",
        "element": "c1",
        "message": "Element 'c1' targets unknown element id 'missing'.",
    }
    assert DocumentFinding(
        "missing_element_id", "warning", None, "msg"
    ).to_dict()["element"] is None
