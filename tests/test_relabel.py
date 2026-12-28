"""Incremental relabel (kaleidl/kaleidl-rs#91): `Engine.relabel(path,
subtree)` equals a full `Engine.label` of the edited tree — the labels
keyed by element id, the document-order Result and the manifest — for
every subtree of the vector documents, on both backends (the native
extension's core `Session` and the pure walk).
"""
import copy
import json
from pathlib import Path

import pytest

import kaleidl
from kaleidl import Element, Engine, KaleidlError, load_profile

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

SETS = [
    ("iso_iec_label_style.yaml", "golden-tree.json"),
    ("iso_iec_label_style.yaml", "multi-annex-tree.json"),
    ("iso_iec_label_style.yaml", "list-levels-tree.json"),
    ("iso_iec_label_style.yaml", "directives-rules-tree.json"),
    ("iso_iec_label_style.yaml", "explicit-number-tree.json"),
    ("parent_separator_label_style.yaml", "parent-separator-tree.json"),
    ("mn112a-label-style.yaml", "mn112a-tree.json"),
    ("mn112-sequences.yaml", "sequences-tree.json"),
    ("sequence_zoo_label_style.yaml", "zoo-tree.json"),
    ("gb_2020_label_style.yaml", "gb-tree.json"),
    ("gb_2020_label_style.yaml", "gb-terms-tree.json"),
    ("jis_2019_label_style.yaml", "jis-tree.json"),
    ("chinese_ledger_financial_label_style.yaml", "ledger-financial-tree.json"),
    ("numerals_2_label_style.yaml", "numerals-2-tree.json"),
    ("mixed_join_label_style.yaml", "mixed-join-tree.json"),
]

BACKENDS = [
    "pure",
    pytest.param(
        "native",
        marks=pytest.mark.skipif(
            not kaleidl.NATIVE, reason="no native extension (KALEIDL_PURE=1)"
        ),
    ),
]


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        number=node.get("number"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


def all_paths(node, prefix=(), out=None):
    out = [] if out is None else out
    out.append(list(prefix))
    for index, child in enumerate(node.get("children", [])):
        all_paths(child, [*prefix, index], out)
    return out


def at(root, path):
    node = root
    for index in path:
        node = node["children"][index]
    return node


def replace_at(root, path, replacement):
    edited = copy.deepcopy(root)
    if not path:
        return copy.deepcopy(replacement)
    parent = at(edited, path[:-1])
    parent["children"][path[-1]] = copy.deepcopy(replacement)
    return edited


# The three edits a subtree gets: a child appended (a counter moves),
# the last child removed, and the subtree replaced unchanged.
def mutate(node, kind):
    edited = copy.deepcopy(node)
    if kind == 0:
        template = (
            copy.deepcopy(edited["children"][0]) if edited.get("children") else
            {"type": "clause", "id": "new-clause", "context": "ClauseContext",
             "children": []}
        )
        template["id"] = f"{template.get('id', 'node')}--added"
        template["children"] = []
        edited.setdefault("children", []).append(template)
    elif kind == 1 and edited.get("children"):
        edited["children"].pop()
    return edited


def assert_same(got: Engine, want: Engine, context: str):
    assert list(got.result) == list(want.result), f"result entries differ: {context}"
    assert got.labels == want.labels, f"labels differ: {context}"
    assert got.result.manifest() == want.result.manifest(), f"manifest differs: {context}"


@pytest.fixture(params=BACKENDS)
def backend(request, monkeypatch):
    monkeypatch.setattr(kaleidl, "NATIVE", request.param == "native")
    return request.param


@pytest.mark.parametrize("profile_name, document_name", SETS)
def test_relabel_equals_label_for_every_subtree(backend, profile_name, document_name):
    profile = load_profile(VECTORS / "profiles" / profile_name)
    root = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )["root"]
    tree = build(root)
    for path in all_paths(root):
        for kind in range(3):
            replaced = mutate(at(root, path), kind)
            edited = replace_at(root, path, replaced)
            want = Engine(profile).label(build(edited))
            incremental = Engine(profile).label(tree)
            assert incremental.relabel(path, build(replaced)) is incremental
            context = f"{document_name} {backend} path {path} kind {kind}"
            assert_same(incremental, want, context)
            if kind == 2:
                continue
            # Chained: a second relabel on the same engine stays equal too.
            twice = mutate(at(edited, path), (kind + 1) % 2)
            edited_twice = replace_at(edited, path, twice)
            want_twice = Engine(profile).label(build(edited_twice))
            incremental.relabel(path, build(twice))
            assert_same(incremental, want_twice, f"{context} (chained)")


def test_relabel_requires_a_prior_label(backend):
    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    root = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8")
    )["root"]
    with pytest.raises(KaleidlError, match="relabel requires a completed label"):
        Engine(profile).relabel([0], build(root))


def test_relabel_refuses_a_path_the_tree_does_not_have(backend):
    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    root = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8")
    )["root"]
    engine = Engine(profile).label(build(root))
    with pytest.raises(KaleidlError, match="not in the labeled tree"):
        engine.relabel([99], build(root))


def test_the_native_session_serves_the_native_relabel(monkeypatch):
    if not kaleidl.NATIVE:
        pytest.skip("no native extension (KALEIDL_PURE=1)")
    monkeypatch.setattr(kaleidl, "NATIVE", True)
    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    root = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8")
    )["root"]
    engine = Engine(profile).label(build(root))
    assert engine._native_session is not None
    session = engine._native_session
    engine.relabel([0], build(at(root, [0])))
    assert engine._native_session is session
    # The Result still resolves by element identity over the mirror.
    assert engine.result.label_for(engine.snapshot["element"]) is None  # the root carries no label
    assert engine.result.label_for(engine.snapshot["children"][0]["element"]) is not None
