import json
from pathlib import Path

import pytest

from ladl_py import Engine, load_profile, Element

VECTORS = Path(__file__).resolve().parent.parent / "vectors"


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        children=[build(child) for child in node.get("children", [])],
    )


@pytest.fixture
def tree():
    doc = json.loads((VECTORS / "documents" / "golden-tree.json").read_text())
    return build(doc["root"])


@pytest.fixture
def expected():
    return json.loads((VECTORS / "expected" / "golden-tree-labels.json").read_text())


@pytest.fixture
def labels(profile, tree):
    return Engine(profile).label(tree).labels


@pytest.fixture
def profile():
    return load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")


def test_golden_tree_labels(profile, tree, expected):
    got = {
        k: {"assignment": v.value, "reference": v.reference}
        for k, v in Engine(profile).label(tree).labels.items()
    }
    assert got == expected


def test_iso_reference_rule(profile, tree):
    labels = Engine(profile).label(tree).labels
    # term word on first-level references only
    assert labels["scope"].reference == "Clause 1"
    assert labels["general"].reference == "1.1"
    assert labels["annex_a_intro"].reference == "Clause A.1"



