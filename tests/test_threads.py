"""Concurrent labeling: one loaded profile serves many threads at once
(kaleidl/kaleidl-py#77).

The binding keeps no Python state between calls: every function takes
the profile and element data, converts it, runs the Rust core and
returns plain data. On a free-threaded CPython (3.14t, Py_GIL_DISABLED)
the threads really run in parallel; on the GIL builds they interleave at
the GIL switch points. Either way a concurrent run must produce exactly
the sequential labels — the profile is read-only shared state and every
run builds its own engine.
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from kaleidl import Element, Engine, load_profile

VECTORS = Path(__file__).resolve().parent.parent / "vectors"
WORKERS = 8
ROUNDS = 4


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        number=node.get("number"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


def labels_of(profile, root, catalog=None):
    return {
        element_id: (label.value, label.reference)
        for element_id, label in Engine(profile, labels=catalog)
        .label(build(root))
        .labels.items()
    }


def test_concurrent_labeling_matches_the_golden_vector():
    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    doc = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8")
    )
    expected = json.loads(
        (VECTORS / "expected" / "golden-tree-labels.json").read_text(encoding="utf-8")
    )
    want = {
        element_id: (label["assignment"], label["reference"])
        for element_id, label in expected.items()
    }

    barrier = threading.Barrier(WORKERS)

    def job(_):
        barrier.wait()
        return labels_of(profile, doc["root"])

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(job, range(WORKERS * ROUNDS)))

    assert results == [want] * len(results)


def test_concurrent_labeling_of_two_profiles_and_a_catalog():
    vocab = load_profile(VECTORS / "profiles" / "vocab-label-style.yaml")
    catalog = json.loads(
        (VECTORS / "documents" / "labels-fr.json").read_text(encoding="utf-8")
    )
    vocab_doc = json.loads(
        (VECTORS / "documents" / "vocab-tree.json").read_text(encoding="utf-8")
    )
    iso = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    iso_doc = json.loads(
        (VECTORS / "documents" / "golden-tree.json").read_text(encoding="utf-8")
    )
    jobs = [(vocab, vocab_doc, catalog), (iso, iso_doc, None)] * 4
    want = [labels_of(profile, doc["root"], labels) for profile, doc, labels in jobs]

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        got = list(
            pool.map(
                lambda j: labels_of(j[0], j[1]["root"], j[2]),
                jobs,
            )
        )

    assert got == want
