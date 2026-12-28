import json
from pathlib import Path

import pytest

from kaleidl import Engine, load_profile, Element

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

VECTOR_SETS = [
    ("iso_iec_label_style.yaml", "golden-tree.json",
     "golden-tree-labels.json", None),
    ("iso_iec_label_style.yaml", "multi-annex-tree.json",
     "multi-annex-tree-labels.json", None),
    ("iso_iec_label_style.yaml", "list-levels-tree.json",
     "list-levels-tree-labels.json", None),
    ("iso_iec_label_style.yaml", "directives-rules-tree.json",
     "directives-rules-tree-labels.json", None),
    ("iso_iec_label_style.yaml", "explicit-number-tree.json",
     "explicit-number-tree-labels.json", None),
    ("numerals_2_label_style.yaml", "numerals-2-tree.json",
     "numerals-2-tree-labels.json", None),
    ("vocab-label-style.yaml", "vocab-tree.json",
     "vocab-tree-labels.json", None),
    ("vocab-label-style.yaml", "vocab-tree.json",
     "vocab-tree-labels-fr.json", "labels-fr.json"),
    ("mn112a-label-style.yaml", "mn112a-tree.json",
     "mn112a-tree-labels.json", None),
    ("mn112a-label-style.yaml", "mn112a-tree.json",
     "mn112a-tree-labels-fr.json", "labels-fr.json"),
    ("mn112-sequences.yaml", "sequences-tree.json",
     "sequences-tree-labels.json", None),
    ("sequence_zoo_label_style.yaml", "zoo-tree.json",
     "zoo-tree-labels.json", None),
    ("gb_2020_label_style.yaml", "gb-tree.json",
     "gb-tree-labels.json", None),
    ("gb_2020_label_style.yaml", "gb-terms-tree.json",
     "gb-terms-tree-labels.json", None),
    ("jis_2019_label_style.yaml", "jis-tree.json",
     "jis-tree-labels.json", None),
    ("chinese_ledger_financial_label_style.yaml", "ledger-financial-tree.json",
     "ledger-financial-tree-labels.json", None),
    ("i18n_sota_label_style.yaml", "i18n-sota-tree.json",
     "i18n-sota-tree-labels.json", "i18n-sota-labels.json"),
    ("cldr_plurals_label_style.yaml", "cldr-plurals-tree.json",
     "cldr-plurals-tree-labels.json", "cldr-plurals-labels.json"),
    ("mixed_join_label_style.yaml", "mixed-join-tree.json",
     "mixed-join-tree-labels.json", None),
    ("parent_separator_label_style.yaml", "parent-separator-tree.json",
     "parent-separator-tree-labels.json", None),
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


def run_vectors(profile_name, document_name, labels_name):
    profile = load_profile(VECTORS / "profiles" / profile_name)
    doc = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )
    tree = build(doc["root"])
    labels = None
    if labels_name:
        labels = json.loads(
            (VECTORS / "documents" / labels_name).read_text(encoding="utf-8")
        )
    return Engine(profile, labels=labels).label(tree).labels


@pytest.fixture(
    params=VECTOR_SETS,
    ids=[expected for _, _, expected, _ in VECTOR_SETS],
)
def vector_run(request):
    profile_name, document_name, expected_name, labels_name = request.param
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in run_vectors(
            profile_name, document_name, labels_name
        ).items()
    }
    want = json.loads(
        (VECTORS / "expected" / expected_name).read_text(encoding="utf-8")
    )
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
