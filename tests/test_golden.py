"""The vector suite's expected labels maps (kaleidl/kaleidl-py#120).

Every ``vectors/expected/**/*-labels*.json`` map is discovered
dynamically and run against its profile, document and optional label
catalog, resolved by the same path rules as the conformance kit
(kaleidl-testsuite ``tools/conformance.py``): an explicit registry for
the golden and extra vector sets (whose file names predate the
directory layout), then ``_heuristic_metadata`` for the self-describing
convention and Metanorma flavor vector directories.

Every test drives the real profile loader and engine — no mocks.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from kaleidl import Engine, load_profile, Element

VECTORS = Path(__file__).resolve().parent.parent / "vectors"
EXPECTED = VECTORS / "expected"

_LABELS_NAME = re.compile(r"^(?P<base>.+)-labels(?:-(?P<lang>[A-Za-z0-9]+))?$")

# Expected-map relative path -> (profile, document, catalog). Mirrors
# the conformance kit's registry for the golden vector sets
# (contract_matrix.GOLDEN) and the extra vector sets
# (tools/conformance.py EXTRA_VECTORS): the vectors whose names do not
# spell out their profile.
REGISTERED = {
    "golden-tree-labels.json":
        ("iso_iec_label_style.yaml", "golden-tree.json", None),
    "multi-annex-tree-labels.json":
        ("iso_iec_label_style.yaml", "multi-annex-tree.json", None),
    "list-levels-tree-labels.json":
        ("iso_iec_label_style.yaml", "list-levels-tree.json", None),
    "directives-rules-tree-labels.json":
        ("iso_iec_label_style.yaml", "directives-rules-tree.json", None),
    "clause-prefixed-tree-labels.json":
        ("iso_iec_clause_prefixed_label_style.yaml",
         "clause-prefixed-tree.json", None),
    "explicit-number-tree-labels.json":
        ("iso_iec_label_style.yaml", "explicit-number-tree.json", None),
    "vocab-tree-labels.json":
        ("vocab-label-style.yaml", "vocab-tree.json", None),
    "vocab-tree-labels-fr.json":
        ("vocab-label-style.yaml", "vocab-tree.json", "labels-fr.json"),
    "mn112a-tree-labels.json":
        ("mn112a-label-style.yaml", "mn112a-tree.json", None),
    "mn112a-tree-labels-fr.json":
        ("mn112a-label-style.yaml", "mn112a-tree.json", "labels-fr.json"),
    "sequences-tree-labels.json":
        ("mn112-sequences.yaml", "sequences-tree.json", None),
    "zoo-tree-labels.json":
        ("sequence_zoo_label_style.yaml", "zoo-tree.json", None),
    "gb-tree-labels.json":
        ("gb_2020_label_style.yaml", "gb-tree.json", None),
    "gb-terms-tree-labels.json":
        ("gb_2020_label_style.yaml", "gb-terms-tree.json", None),
    "jis-tree-labels.json":
        ("jis_2019_label_style.yaml", "jis-tree.json", None),
    "ledger-financial-tree-labels.json":
        ("chinese_ledger_financial_label_style.yaml",
         "ledger-financial-tree.json", None),
    "i18n-sota-tree-labels.json":
        ("i18n_sota_label_style.yaml", "i18n-sota-tree.json",
         "i18n-sota-labels.json"),
    "cldr-plurals-tree-labels.json":
        ("cldr_plurals_label_style.yaml", "cldr-plurals-tree.json",
         "cldr-plurals-labels.json"),
    "mixed-join-tree-labels.json":
        ("mixed_join_label_style.yaml", "mixed-join-tree.json", None),
    "parent-separator-tree-labels.json":
        ("parent_separator_label_style.yaml",
         "parent-separator-tree.json", None),
    "collection-tree-labels.json":
        ("collection_label_style.yaml", "collection-tree.json", None),
    "modules-tree-labels.json":
        ("modules/child.lml", "modules-tree.json", None),
    "anchors-tree-labels.json":
        ("anchors_label_style.yaml", "anchors-tree.json", None),
}


@dataclass(frozen=True)
class VectorCase:
    """One expected labels map and the run it checks."""

    expected: Path
    profile: Path
    document: Path
    catalog: Path | None

    @property
    def id(self) -> str:
        return self.expected.relative_to(EXPECTED).as_posix()


def _first_existing(paths):
    for path in paths:
        if path.is_file():
            return path
    return None


def _heuristic_metadata(rel_parent, base, lang):
    """Resolve (profile, document, catalog) for an expected map from its
    path (the conformance kit's rules): ``expected/<dir>/<name>-labels
    [-lang].json`` mirrors ``documents/<dir>/<name>-tree.json`` (or
    ``<name>.json``) and ``profiles/<stem>_label_style.yaml`` (hyphens
    to underscores in the stem); ``-labels-<lang>`` names
    ``documents/[dir/]labels-<lang>.json``; a CLDR/i18n run names
    ``documents/[dir/]<doc-stem>-labels.json``."""
    doc_stem = base[:-5] if base.endswith("-tree") else base
    document = _first_existing([
        VECTORS / "documents" / rel_parent / f"{base}-tree.json",
        VECTORS / "documents" / rel_parent / f"{base}.json",
        VECTORS / "documents" / f"{base}-tree.json",
        VECTORS / "documents" / f"{base}.json",
    ])
    if lang:
        catalog = _first_existing([
            VECTORS / "documents" / rel_parent / f"labels-{lang}.json",
            VECTORS / "documents" / f"labels-{lang}.json",
        ])
    else:
        catalog = _first_existing([
            VECTORS / "documents" / rel_parent / f"{doc_stem}-labels.json",
            VECTORS / "documents" / f"{doc_stem}-labels.json",
            VECTORS / "documents" / rel_parent / f"{base}-labels.json",
            VECTORS / "documents" / f"{base}-labels.json",
        ])
    profile_stem = doc_stem.replace("-", "_")
    profile = _first_existing([
        VECTORS / "profiles" / rel_parent / f"{profile_stem}_label_style.yaml",
        VECTORS / "profiles" / f"{profile_stem}_label_style.yaml",
        VECTORS / "profiles" / rel_parent / f"{profile_stem}_label_style.lml",
        VECTORS / "profiles" / f"{profile_stem}_label_style.lml",
        VECTORS / "profiles" / rel_parent / f"{profile_stem}.lml",
        VECTORS / "profiles" / f"{profile_stem}.lml",
    ])
    return profile, document, catalog


def _resolve_case(expected):
    rel = expected.relative_to(EXPECTED)
    rel_posix = rel.as_posix()
    registered = REGISTERED.get(rel_posix)
    if registered is not None:
        profile_name, document_name, catalog_name = registered
        profile = VECTORS / "profiles" / profile_name
        document = VECTORS / "documents" / document_name
        catalog = (
            (VECTORS / "documents" / catalog_name) if catalog_name else None
        )
    else:
        match = _LABELS_NAME.match(expected.stem)
        if match is None:
            raise LookupError(
                f"cannot parse the expected map name vectors/expected/{rel_posix}"
            )
        profile, document, catalog = _heuristic_metadata(
            rel.parent, match.group("base"), match.group("lang")
        )
    for path, what in ((profile, "profile"), (document, "document")):
        if path is None:
            raise LookupError(
                f"cannot resolve a {what} for vectors/expected/{rel_posix}"
            )
        if not path.is_file():
            raise LookupError(
                f"missing {what} for vectors/expected/{rel_posix}: {path}"
            )
    if catalog is not None and not catalog.is_file():
        raise LookupError(
            f"missing catalog for vectors/expected/{rel_posix}: {catalog}"
        )
    return VectorCase(
        expected=expected, profile=profile, document=document, catalog=catalog
    )


def discover_vectors():
    return [_resolve_case(path)
            for path in sorted(EXPECTED.rglob("*-labels*.json"))]


CASES = discover_vectors()


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        number=node.get("number"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


def run_vectors(profile_path, document_path, catalog_path=None):
    profile = load_profile(profile_path)
    doc = json.loads(Path(document_path).read_text(encoding="utf-8"))
    tree = build(doc["root"])
    labels = None
    if catalog_path:
        labels = json.loads(
            Path(catalog_path).read_text(encoding="utf-8")
        )
    return Engine(profile, labels=labels).label(tree).labels


@pytest.fixture(
    params=CASES,
    ids=[case.id for case in CASES],
)
def vector_run(request):
    case = request.param
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in run_vectors(
            case.profile, case.document, case.catalog
        ).items()
    }
    want = json.loads(case.expected.read_text(encoding="utf-8"))
    return got, want


def test_vector_set(vector_run):
    got, want = vector_run
    assert got == want


def test_every_expected_labels_map_is_exercised():
    discovered = {
        path.relative_to(EXPECTED).as_posix()
        for path in EXPECTED.rglob("*-labels*.json")
    }
    assert {case.id for case in CASES} == discovered
    assert len(CASES) == len(discovered)


def test_iso_reference_rule():
    labels = run_vectors(
        VECTORS / "profiles" / "iso_iec_label_style.yaml",
        VECTORS / "documents" / "golden-tree.json",
    )
    # term word on first-level references only
    assert labels["scope"].reference == "Clause 1"
    assert labels["general"].reference == "1.1"
    assert labels["annex_a_intro"].reference == "Clause A.1"
