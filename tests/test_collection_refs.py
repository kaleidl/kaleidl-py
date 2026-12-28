"""Cross-references (kaleidl/kaleidl-rs#103): a collection is one
content tree, and any element may name a `target` — the id of another
element of the same tree — whose label its template renders through the
`%target` placeholders (`%target`, `%target_assignment`, `%target_h`,
`%target_parent`). The placeholders resolve after the whole walk has
labeled every element: forward references and references across a
collection's parts work the same way.

Mirror of the core's tests/collection_refs.rs, on both backends (the
pure walk and, when present, the native extension's core engine).
"""

import pytest

import kaleidl
from kaleidl import Element, Engine, ResolutionError, load_lml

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

LabelTemplate "CrossCitationLabelTemplate" {
  pattern = "see %target of %target_parent"
}

Labeller "CrossCitationLabeller" {
  id = "cross_citation_labeller"
  context = ref:(PartContext)
  type = "cross_citation"
  template = ref:(CrossCitationLabelTemplate)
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

BACKENDS = [
    "pure",
    pytest.param(
        "native",
        marks=pytest.mark.skipif(
            not kaleidl.NATIVE, reason="no native extension (KALEIDL_PURE=1)"
        ),
    ),
]


@pytest.fixture(params=BACKENDS)
def backend(request, monkeypatch):
    monkeypatch.setattr(kaleidl, "NATIVE", request.param == "native")
    return request.param


def el(etype: str, id_: str) -> Element:
    return Element(type=etype, id=id_)


def citation(etype: str, id_: str, target: str | None) -> Element:
    element = el(etype, id_)
    element.target = target
    return element


def part(id_: str, children: list[Element]) -> Element:
    element = el("part", id_)
    element.context = "PartContext"
    element.children = children
    return element


def cross_citation(id_: str, target: str | None) -> Element:
    return citation("cross_citation", id_, target)


def collection() -> Element:
    """Two parts; part 1 cites a clause of part 2 (a forward reference),
    a forms citation reads every target form, and part 2 cites a clause
    of part 1 in the cross-part wording."""
    p1_c2 = el("clause", "p1_c2")
    p1_c2.children = [
        citation("citation", "p1_cit", "p2_c1"),
        citation("forms_citation", "p1_forms", "p2_c2"),
    ]
    p2_c2 = el("clause", "p2_c2")
    p2_c2.children = [cross_citation("p2_cit", "p1_c2")]
    root = el("collection", "coll")
    root.context = "CollectionContext"
    root.children = [
        part("p1", [el("clause", "p1_c1"), p1_c2]),
        part("p2", [el("clause", "p2_c1"), p2_c2]),
    ]
    return root


def label_of(engine: Engine, id_: str):
    labels = engine.result.labels_by_element_id()
    assert id_ in labels, f"no label for {id_}"
    return labels[id_]


def label_error(engine: Engine, tree: Element) -> str:
    with pytest.raises(ResolutionError) as excinfo:
        engine.label(tree)
    return str(excinfo.value)


def test_a_collection_is_one_tree_and_a_citation_renders_its_targets_label(
    backend,
):
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection()
    engine = Engine(profile).label(tree)

    # The parts and clauses number per part, the tree's own contexts
    # doing the scoping — no collection concept in the engine.
    assert label_of(engine, "p1").value == "Part 1"
    assert label_of(engine, "p2").value == "Part 2"
    assert label_of(engine, "p1_c1").value == "1.1"
    assert label_of(engine, "p1_c1").reference == "Clause 1.1"
    assert label_of(engine, "p2_c1").value == "2.1"
    assert label_of(engine, "p2_c1").reference == "Clause 2.1"

    # `%target` is the target's reference form; the target is later in
    # the walk (a forward reference).
    assert label_of(engine, "p1_cit").value == "see Clause 2.1"
    assert (
        label_of(engine, "p1_forms").value
        == "Clause 2.2|2.2|2.2|Part 2"
    )
    # `%target_parent` is the global label of the target's carrier: the
    # "of Part 1" of a reference into another part.
    assert (
        label_of(engine, "p2_cit").value == "see Clause 1.2 of Part 1"
    )


def test_target_references_chain_and_resolve_recursively(backend):
    profile = load_lml(COLLECTION_PROFILE)
    p1 = part("p1", [el("clause", "p1_c1"), el("clause", "p1_c2")])
    # A citation of a citation: its target's own label is a reference.
    p1.children.append(citation("citation", "first", "p1_c2"))
    p1.children.append(citation("citation", "second", "first"))
    tree = el("collection", "coll")
    tree.context = "CollectionContext"
    tree.children = [p1]
    engine = Engine(profile).label(tree)
    assert label_of(engine, "first").value == "see Clause 1.2"
    assert label_of(engine, "second").value == "see see Clause 1.2"


def test_target_errors_name_the_problem(backend):
    profile = load_lml(COLLECTION_PROFILE)

    # A target id that names no labeled element.
    tree = el("collection", "coll")
    tree.context = "CollectionContext"
    tree.children = [
        part("p1", [citation("citation", "c", "absent")])
    ]
    err = label_error(Engine(profile), tree)
    assert "target reference names no labeled element" in err, err

    # `%target` on an element that carries no target.
    tree = el("collection", "coll")
    tree.context = "CollectionContext"
    tree.children = [part("p1", [citation("citation", "c", None)])]
    err = label_error(Engine(profile), tree)
    assert "uses %target but the element has no target" in err, err

    # A cycle through two citations.
    tree = el("collection", "coll")
    tree.context = "CollectionContext"
    tree.children = [
        part(
            "p1",
            [
                citation("citation", "a", "b"),
                citation("citation", "b", "a"),
            ],
        )
    ]
    err = label_error(Engine(profile), tree)
    assert "cyclic target reference" in err, err

    # `%target_h` on a target that carries no hierarchical label.
    tree = el("collection", "coll")
    tree.context = "CollectionContext"
    tree.children = [
        part(
            "p1",
            [
                citation("citation", "seqless", "p1_c1"),
                el("clause", "p1_c1"),
                citation("forms_citation", "f", "seqless"),
            ],
        )
    ]
    err = label_error(Engine(profile), tree)
    assert "has no hierarchical label" in err, err


def test_relabel_re_resolves_target_references(backend):
    profile = load_lml(COLLECTION_PROFILE)
    tree = collection()
    engine = Engine(profile).label(tree)
    assert label_of(engine, "p2_cit").value == "see Clause 1.2 of Part 1"

    # Insert a clause before p1_c2: every later clause of part 1 moves
    # by one, and the citation in part 2 must follow its target.
    p1_c2 = el("clause", "p1_c2")
    p1_c2.children = [
        citation("citation", "p1_cit", "p2_c1"),
        citation("forms_citation", "p1_forms", "p2_c2"),
    ]
    moved = part(
        "p1",
        [el("clause", "p1_c1"), el("clause", "p1_new"), p1_c2],
    )
    engine.relabel([0], moved)
    assert label_of(engine, "p1_c2").value == "1.3"
    assert label_of(engine, "p2_cit").value == "see Clause 1.3 of Part 1"
    assert label_of(engine, "p1_cit").value == "see Clause 2.1"

    # The relabel equals a full label of the edited tree.
    edited = collection()
    edited.children[0] = moved
    full = Engine(profile).label(edited)
    for id_, label in full.result.labels_by_element_id().items():
        assert label_of(engine, id_).value == label.value, (
            f"label of {id_} after relabel"
        )
        assert label_of(engine, id_).reference == label.reference, id_
