"""LML loading: the textual MN 112 realization must land on the same
engine semantics as the YAML path. The golden expectation is the same
vector set the YAML profile passes (vectors/expected), so any drift
between the two loaders fails here, not downstream."""

import json
import os
from pathlib import Path

import pytest

from kaleidl import (
    Engine,
    Element,
    LML_ARTIFACT_CHECKSUM,
    LmlError,
    ParseError,
    ProfileLoader,
    load_lml,
    load_lml_file,
    load_lml_file_with_imports,
    load_lml_with_base,
    load_profile,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

LML_VECTORS = [
    ("iso_iec_label_style.lml", "golden-tree.json", "golden-tree-labels.json"),
    ("iso_iec_label_style.lml", "multi-annex-tree.json",
     "multi-annex-tree-labels.json"),
    ("iso_iec_label_style.lml", "directives-rules-tree.json",
     "directives-rules-tree-labels.json"),
    # The amended-numerals profile is the SSOT of its vector set; its
    # YAML realization passes the same expected map in the golden parity
    # suite, so the two realizations agree on the labels too.
    ("numerals_2_label_style.lml", "numerals-2-tree.json",
     "numerals-2-tree-labels.json"),
]


def build(node):
    return Element(
        type=node["type"],
        id=node["id"],
        context=node.get("context"),
        target=node.get("target"),
        children=[build(child) for child in node.get("children", [])],
    )


def run_lml_vector(profile_name, document_name):
    profile = load_lml_file(VECTORS / "profiles" / profile_name)
    doc = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )
    tree = build(doc["root"])
    return Engine(profile).label(tree).labels


@pytest.mark.parametrize(
    "profile,document,expected",
    LML_VECTORS,
    ids=[expected for _, _, expected in LML_VECTORS],
)
def test_lml_vector_matches_the_yaml_vector(profile, document, expected):
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in run_lml_vector(profile, document).items()
    }
    want = json.loads(
        (VECTORS / "expected" / expected).read_text(encoding="utf-8")
    )
    assert got == want


def test_the_artifact_seal_matches_the_published_snapshot():
    assert LML_ARTIFACT_CHECKSUM == (
        "sha256:8589c19b551a97bdd94c20320c14bf45a4d0bb3b23ada2b47d69dfba9a6e8608"
    )


def test_a_minimal_profile_maps_to_the_engine_model():
    source = """
        LabelContext "Doc" {
          name = "document"
        }
        Labeller "ClauseLabeller" {
          id = "clause_labeller"
          sequence = ref:(DecimalNumericSequence)
          context = ref:(Doc)
          type = "clause"
          template = ref:(T)
          definition "one line"
          count = 3
        }
        LabelTemplate "T" {
          pattern = "%n"
        }
    """
    profile = load_lml(source)
    assert len(profile.instances) == 3
    labeller = profile.instance("ClauseLabeller")
    assert labeller.type == "Labeller"
    assert labeller.ref("sequence") == "DecimalNumericSequence"
    assert labeller.ref("context") == "Doc"
    assert labeller.properties["type"] == "clause"
    assert labeller.ref("definition") == "one line"
    assert labeller.properties["count"] == 3


def test_single_element_repetition_sites_normalize():
    # A one-attribute block and a one-item explicit list both flatten
    # to the bare node in the shaped tree.
    source = """
        LabelTemplate "T" {
          pattern = "%n"
        }
        Labeller "L" {
          template = [ref:(T)]
        }
    """
    profile = load_lml(source)
    assert profile.instance("T").properties["pattern"] == "%n"
    assert profile.instance("L").refs("template") == ["T"]


def test_prose_blocks_trim_the_braces():
    source = '''LabelStyle "S" {
      definition {
        first line
        * bullet
      }
    }'''
    profile = load_lml(source)
    assert profile.instance("S").properties["definition"] == (
        "first line\n        * bullet"
    )


def test_an_empty_document_yields_an_empty_profile():
    assert load_lml("").instances == {}


def test_a_broken_document_raises_parse_failure():
    from parsanol import ParseFailed

    with pytest.raises(ParseFailed):
        load_lml("NotALmlDocument")


def test_isa_body_statements_map_to_the_same_instance_type_as_the_header_form():
    quoted = load_lml('instance "Doc" {\n  isa LabelContext;\n  name = "document"\n}')
    assert quoted.instance("Doc").type == "LabelContext"
    assert quoted.instance("Doc").properties == {"name": "document"}
    bare = load_lml('instance Doc {\n  isa LabelContext\n  name = "document"\n}')
    assert bare.instance("Doc").type == "LabelContext"
    with pytest.raises(LmlError, match="instance needs name and type"):
        load_lml('instance "Doc" {\n  name = "document"\n}')


def test_negative_integers_map_through_the_lml_loader():
    profile = load_lml(
        'instance S < NumericSequence {\n  definition = "descending"\n  increment = -1\n}'
    )
    assert profile.instance("S").properties["increment"] == -1
    threshold = load_lml(
        'instance A < Labeller {\n  condition = {\n    type = "element_count_gt"\n    threshold = -2\n  }\n}'
    )
    assert threshold.instance("A").properties["condition"]["threshold"] == -2


def test_definition_shorthand_and_assignment():
    from parsanol import ParseFailed

    with pytest.raises(ParseFailed):
        load_lml('instance A < LabelTemplate {\n  name "x"\n}')
    profile = load_lml('instance A < LabelTemplate {\n  definition = "ordinary"\n}')
    assert profile.instance("A").properties["definition"] == "ordinary"


def test_integer_array_items_map_through_the_lml_loader():
    profile = load_lml("instance A < LabelStyle {\n  values = [1, -2]\n}")
    assert profile.instance("A").properties["values"] == [1, -2]


def test_spaced_reference_tokens_map_through_the_lml_loader():
    profile = load_lml(
        "instance A < Labeller {\n  x = ref : (DecimalNumericSequence)\n}"
    )
    assert profile.instance("A").properties["x"] == {"ref": "DecimalNumericSequence"}


def test_a_document_of_blank_lines_is_the_empty_profile_and_round_trips():
    """A document of blank lines is the empty profile, as the reference
    reads it (the core's LML fuzz target found the mapper refusing the
    parse tree's bare whitespace span); the canonical LML of the empty
    profile reads back."""
    from kaleidl import load_lml, profile_to_lml

    for text in ("", "\n", "  \n\n"):
        assert len(load_lml(text).instances) == 0, repr(text)
    empty = load_lml("")
    assert profile_to_lml(empty) == "\n"
    assert len(load_lml(profile_to_lml(empty)).instances) == 0


# LML modules (kaleidl/kaleidl-rs#87): `import "path"` adopts another LML
# file's instances; `override` replaces the same-named instance at its
# position (same type required). The loader resolves imports relative to
# the importing file's directory, depth-first, diamond imports load once,
# cycles are errors.
BASE_MODULE = (
    'LabelContext "C" {\n'
    '  name = "c"\n'
    "}\n"
    'LabelTemplate "T" {\n'
    '  pattern = "%n"\n'
    "}\n"
    'Labeller "L" {\n'
    '  id = "l"\n'
    '  type = "clause"\n'
    "  context = ref:(C)\n"
    "  template = ref:(T)\n"
    "  sequence = ref:(DecimalNumericSequence)\n"
    "}\n"
)

CHILD_MODULE = (
    'import "base.lml"\n\n'
    'override Labeller "L" {\n'
    '  id = "l2"\n'
    '  type = "clause"\n'
    "  context = ref:(C)\n"
    "  template = ref:(T)\n"
    "  sequence = ref:(DecimalNumericSequence)\n"
    "}\n\n"
    'LabelTemplate "U" {\n'
    '  pattern = "U%n"\n'
    "}\n"
)


def test_an_lml_module_imports_and_an_override_replaces_in_place(tmp_path):
    (tmp_path / "base.lml").write_text(BASE_MODULE, encoding="utf-8")
    (tmp_path / "child.lml").write_text(CHILD_MODULE, encoding="utf-8")
    profile = load_lml_file(tmp_path / "child.lml")
    assert list(profile.instances) == ["C", "T", "L", "U"]
    assert profile.instances["L"].properties["id"] == "l2"
    # load_profile and ProfileLoader.load_file route through the same
    # LML module loader.
    assert load_profile(tmp_path / "child.lml") == profile
    assert ProfileLoader.load_file(tmp_path / "child.lml") == profile


def test_an_import_without_a_base_path_and_a_bare_override_are_errors():
    with pytest.raises(LmlError) as excinfo:
        load_lml('import "base.lml"\n')
    assert str(excinfo.value) == (
        'LML import "base.lml" requires a base path: load the profile '
        "from a file (load_lml_file) or pass its directory "
        "(load_lml_with_base)"
    )
    with pytest.raises(LmlError) as excinfo:
        load_lml('override LabelStyle "S" {\n  name = "S"\n}\n')
    assert str(excinfo.value) == (
        'override of instance "S": no imported base instance to replace'
    )
    with pytest.raises(LmlError) as excinfo:
        load_lml('import ""\n')
    assert str(excinfo.value) == "LML import: the path is empty"


def test_module_cycles_and_bad_overrides_and_bare_duplicates_are_refused(
    tmp_path,
):
    cycle = tmp_path / "cycle"
    cycle.mkdir()
    (cycle / "a.lml").write_text('import "b.lml"\n', encoding="utf-8")
    (cycle / "b.lml").write_text('import "a.lml"\n', encoding="utf-8")
    with pytest.raises(LmlError) as excinfo:
        load_lml_file(cycle / "a.lml")
    a = os.path.realpath(cycle / "a.lml")
    b = os.path.realpath(cycle / "b.lml")
    assert str(excinfo.value) == f"LML import cycle: {a} -> {b} -> {a}"

    base = tmp_path / "base.lml"
    base.write_text(BASE_MODULE, encoding="utf-8")
    with pytest.raises(LmlError) as excinfo:
        load_lml_with_base(
            'import "base.lml"\n\n'
            'override LabelTemplate "Nope" {\n'
            '  pattern = "%n"\n'
            "}\n",
            str(tmp_path),
        )
    assert str(excinfo.value) == (
        'override of instance "Nope": no instance of that name is declared '
        "(<source>)"
    )
    with pytest.raises(LmlError) as excinfo:
        load_lml_with_base(
            'import "base.lml"\n\n'
            'override LabelStyle "L" {\n'
            '  name = "S"\n'
            "}\n",
            str(tmp_path),
        )
    assert str(excinfo.value) == (
        'override of instance "L" changes its type from "Labeller" to '
        '"LabelStyle" (<source>)'
    )
    with pytest.raises(ParseError) as excinfo:
        load_lml_with_base(
            'import "base.lml"\n\n'
            'LabelStyle "L" {\n'
            '  name = "S"\n'
            "}\n",
            str(tmp_path),
        )
    assert str(excinfo.value) == (
        "duplicate instance name in profile: L (declared in "
        f"{os.path.realpath(base)} and <source>)"
    )


def test_a_diamond_import_loads_once(tmp_path):
    (tmp_path / "base.lml").write_text(BASE_MODULE, encoding="utf-8")
    (tmp_path / "b.lml").write_text('import "base.lml"\n', encoding="utf-8")
    (tmp_path / "c.lml").write_text('import "base.lml"\n', encoding="utf-8")
    profile = load_lml_with_base(
        'import "b.lml"\nimport "c.lml"\n', str(tmp_path)
    )
    assert list(profile.instances) == ["C", "T", "L"]


def test_nested_imports_resolve_relative_to_the_importing_file(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "inner.lml").write_text(
        'LabelContext "C" {\n  name = "c"\n}\n', encoding="utf-8"
    )
    (sub / "base.lml").write_text(
        'import "inner.lml"\n\n' 'LabelTemplate "T" {\n  pattern = "%n"\n}\n',
        encoding="utf-8",
    )
    (tmp_path / "child.lml").write_text(
        'import "sub/base.lml"\n\n'
        'Labeller "L" {\n'
        '  id = "l"\n'
        '  type = "clause"\n'
        "  context = ref:(C)\n"
        "  template = ref:(T)\n"
        "  sequence = ref:(DecimalNumericSequence)\n"
        "}\n",
        encoding="utf-8",
    )
    profile, composed = load_lml_file_with_imports(tmp_path / "child.lml")
    assert list(profile.instances) == ["C", "T", "L"]
    assert composed == [
        os.path.realpath(sub / "inner.lml"),
        os.path.realpath(sub / "base.lml"),
        os.path.realpath(tmp_path / "child.lml"),
    ]


def test_a_missing_import_or_file_names_the_path_and_is_an_lml_error(tmp_path):
    with pytest.raises(LmlError) as excinfo:
        load_lml_with_base('import "absent.lml"\n', tmp_path)
    missing = os.path.join(str(tmp_path), "absent.lml")
    assert str(excinfo.value).startswith(f"cannot read {missing}: ")
    with pytest.raises(LmlError) as excinfo:
        load_lml_file(tmp_path / "absent.lml")
    assert str(excinfo.value).startswith(
        f"cannot read {os.path.join(str(tmp_path), 'absent.lml')}: "
    )
