import json
from pathlib import Path

import pytest

from ladl_py import Engine, load_profile, Element

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

VECTOR_SETS = [
    ("iso_iec_label_style.yaml", "golden-tree.json",
     "golden-tree-labels.json", None, None),
    ("iso_iec_label_style.yaml", "multi-annex-tree.json",
     "multi-annex-tree-labels.json", None, None),
    ("iso_iec_label_style.yaml", "list-levels-tree.json",
     "list-levels-tree-labels.json", None, None),
    ("iso_iec_label_style.yaml", "directives-rules-tree.json",
     "directives-rules-tree-labels.json", None, None),
    ("vocab-label-style.yaml", "vocab-tree.json",
     "vocab-tree-labels.json", None, None),
    ("vocab-label-style.yaml", "vocab-tree.json",
     "vocab-tree-labels-fr.json", "labels-fr.json", "fr"),
    ("mn112a-label-style.yaml", "mn112a-tree.json",
     "mn112a-tree-labels.json", None, None),
    ("mn112a-label-style.yaml", "mn112a-tree.json",
     "mn112a-tree-labels-fr.json", "labels-fr.json", "fr"),
    ("mn112-sequences.yaml", "sequences-tree.json",
     "sequences-tree-labels.json", None, None),
]


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        children=[build(child) for child in node.get("children", [])],
    )


def run_vectors(profile_name, document_name, labels_name, lang=None):
    profile = load_profile(VECTORS / "profiles" / profile_name)
    doc = json.loads((VECTORS / "documents" / document_name).read_text())
    tree = build(doc["root"])
    labels = None
    if labels_name:
        labels = json.loads((VECTORS / "documents" / labels_name).read_text())
    return Engine(profile, labels=labels, lang=lang).label(tree).labels


@pytest.fixture(
    params=VECTOR_SETS,
    ids=[expected for _, _, expected, _, _ in VECTOR_SETS],
)
def vector_run(request):
    profile_name, document_name, expected_name, labels_name, lang = request.param
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in run_vectors(
            profile_name, document_name, labels_name, lang
        ).items()
    }
    want = json.loads((VECTORS / "expected" / expected_name).read_text())
    return got, want


def test_vector_set(vector_run):
    got, want = vector_run
    assert got == want


def test_iso_reference_rule():
    labels = run_vectors("iso_iec_label_style.yaml", "golden-tree.json", None)
    # term word on first-level references only
    assert labels["scope"].reference == "Clause 1"
    assert labels["general"].reference == "1.1"
    assert labels["annex_a_intro"].reference == "Clause A.1"
