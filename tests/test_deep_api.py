"""The deep additive API (kaleidl#28 item 3, testsuite audit): the
Result/full-Label surface, the Profile named tables, the public
sequences surface and Element completeness, mirroring the Ruby
reference (lib/kaleidl/{label,content_element,profile,sequences}.rb and
runtime/{engine,result}.rb).

All tests run real vendored profiles and documents through the engine —
no mocks.
"""

import json
from pathlib import Path

import pytest

from kaleidl import (
    BUILTIN_SEQUENCE_SPECS,
    Element,
    Engine,
    Instance,
    KaleidlError,
    Label,
    Profile,
    Registry,
    ResolutionError,
    Resolver,
    Result,
    SequenceExhaustedError,
    load_profile,
    value_for,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"


def build_tree(node):
    """Builds the Element tree from a vector document and indexes it by
    element id."""
    index = {}

    def build(node):
        element = Element(
            type=node["type"],
            id=node["id"],
            context=node.get("context"),
            target=node.get("target"),
            children=[build(child) for child in node.get("children", [])],
        )
        index[element.id] = element
        return element

    return build(node), index


def run_vector(profile_name, document_name):
    profile = load_profile(VECTORS / "profiles" / profile_name)
    doc = json.loads(
        (VECTORS / "documents" / document_name).read_text(encoding="utf-8")
    )
    tree, index = build_tree(doc["root"])
    engine = Engine(profile).label(tree)
    return profile, tree, index, engine


# --- the Result surface ---


def test_a_fresh_result_is_empty():
    result = Result()
    assert result.is_empty()
    assert len(result) == 0
    assert list(result) == []
    assert result.labels_by_element_id() == {}


def test_result_add_registers_the_element_and_iterates_in_order():
    result = Result()
    element = Element(type="note", id="n1")
    label = Label(value="NOTE 1", reference="Clause 1, NOTE 1")
    assert result.add(label, element) is label
    assert not result.is_empty()
    assert len(result) == 1
    assert list(result) == [label]
    assert result.label_for(element) is label
    assert result.local_for(element) == "NOTE 1"
    assert result.global_for(element) == "Clause 1, NOTE 1"
    assert result.labels_by_element_id() == {"n1": label}


def test_result_omits_idless_elements_from_the_id_map():
    result = Result()
    element = Element(type="note", id="")
    label = Label(value="NOTE", reference="NOTE")
    result.add(label, element)
    assert result.labels_by_element_id() == {}
    # the identity lookup still resolves
    assert result.label_for(element) is label


def test_labels_by_element_id_matches_the_golden_vector_map():
    _, _, _, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    got = {
        element_id: {"assignment": label.value, "reference": label.reference}
        for element_id, label in engine.result.labels_by_element_id().items()
    }
    want = json.loads(
        (VECTORS / "expected" / "golden-tree-labels.json").read_text(
            encoding="utf-8"
        )
    )
    assert got == want


def test_manifest_carries_every_label_record_in_document_order():
    _, tree, _, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    manifest = engine.result.manifest()
    # Key order is the walk's: the labeled elements' ids as the tree
    # yields them.
    labeled_ids = [
        element.id for element in tree.each()
        if engine.result.label_for(element) is not None
    ]
    assert list(manifest) == labeled_ids
    want = json.loads(
        (VECTORS / "expected" / "golden-tree-labels.json").read_text(
            encoding="utf-8"
        )
    )
    for element_id, entry in manifest.items():
        assert entry == engine.result.labels_by_element_id()[element_id].manifest()
        assert list(entry) == [
            "assignment", "reference", "hierarchical",
            "sequence_value", "position", "labeller_id", "anchor",
        ]
        assert entry["assignment"] == want[element_id]["assignment"]
        assert entry["reference"] == want[element_id]["reference"]
        assert entry["anchor"] is None
    # The provenance behind three golden-tree labels.
    assert manifest["scope"] == {
        "assignment": "1", "reference": "Clause 1", "hierarchical": "1",
        "sequence_value": "1", "position": 1, "labeller_id": "clause_labeller",
        "anchor": None,
    }
    assert manifest["general"]["hierarchical"] == "1.1"
    assert manifest["fig_arch"]["labeller_id"] == "figure_labeller"
    assert manifest["note_single"]["reference"] == "Clause 2, NOTE"
    assert manifest["note_single"]["labeller_id"] == "note_labeller"
    # The text form is the same manifest, newline-terminated.
    text = engine.result.manifest_json()
    assert text.endswith("\n")
    assert json.loads(text) == manifest


JSONLD_CONTEXT = {
    "@vocab": "https://www.kaleidl.org/ns#",
    "labels": {"@container": "@list"},
}


def test_manifest_jsonld_is_the_label_manifest_jsonld_envelope():
    _, _, _, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    document = engine.result.manifest_jsonld()
    manifest = engine.result.manifest()
    assert list(document) == ["@context", "@type", "schema", "labels"]
    assert document["@context"] == JSONLD_CONTEXT
    assert list(document["@context"]) == ["@vocab", "labels"]
    assert list(document["@context"]["labels"]) == ["@container"]
    assert document["@type"] == "LabelManifest"
    assert document["schema"] == "kaleidl-label-manifest-jsonld/1"
    labels = document["labels"]
    assert [entry["element"] for entry in labels] == list(manifest)
    for entry in labels:
        record = manifest[entry["element"]]
        assert list(entry) == [
            "@type", "element", "assignment", "reference", "hierarchical",
            "sequence_value", "position", "labeller_id", "anchor",
        ]
        assert entry["@type"] == "ElementLabel"
        assert {key: entry[key] for key in record} == record
    assert labels[0] == {
        "@type": "ElementLabel",
        "element": "scope",
        "assignment": "1",
        "reference": "Clause 1",
        "hierarchical": "1",
        "sequence_value": "1",
        "position": 1,
        "labeller_id": "clause_labeller",
        "anchor": None,
    }
    # The manifest's anchor field is always present, None here.
    assert all("anchor" in entry for entry in labels)
    assert all(entry["anchor"] is None for entry in labels)


def test_manifest_jsonld_json_is_pretty_json_with_a_trailing_newline():
    _, _, _, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    text = engine.result.manifest_jsonld_json()
    assert text == json.dumps(
        engine.result.manifest_jsonld(), indent=2, ensure_ascii=False
    ) + "\n"
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    assert json.loads(text) == engine.result.manifest_jsonld()
    assert '  "schema": "kaleidl-label-manifest-jsonld/1"' in text
    assert '"@container": "@list"' in text


def test_manifest_jsonld_of_an_empty_result_is_the_envelope_with_no_labels():
    empty = Result()
    assert empty.manifest_jsonld() == {
        "@context": JSONLD_CONTEXT,
        "@type": "LabelManifest",
        "schema": "kaleidl-label-manifest-jsonld/1",
        "labels": [],
    }
    assert list(empty.manifest_jsonld()) == [
        "@context", "@type", "schema", "labels",
    ]
    assert empty.manifest_jsonld_json() == (
        '{\n'
        '  "@context": {\n'
        '    "@vocab": "https://www.kaleidl.org/ns#",\n'
        '    "labels": {\n'
        '      "@container": "@list"\n'
        '    }\n'
        '  },\n'
        '  "@type": "LabelManifest",\n'
        '  "schema": "kaleidl-label-manifest-jsonld/1",\n'
        '  "labels": []\n'
        '}\n'
    )


def test_manifest_jsonld_follows_the_manifest_rules():
    result = Result()
    result.add(
        Label(value="1", reference="Clause 1", hierarchical="1",
              sequence_value="1", position=1,
              labeller_id="clause_labeller"),
        Element(type="clause", id=""),
    )
    result.add(
        Label(value="1", reference="Clause 1"),
        Element(type="clause", id="a"),
    )
    result.add(
        Label(value="2", reference="Clause 2"),
        Element(type="clause", id="dup"),
    )
    result.add(
        Label(value="3", reference="Clause 3"),
        Element(type="clause", id="dup"),
    )
    labels = result.manifest_jsonld()["labels"]
    assert [entry["element"] for entry in labels] == ["a", "dup"]
    assert labels[1]["assignment"] == "3"
    assert labels[1]["reference"] == "Clause 3"
    assert [entry["element"] for entry in labels] == list(result.manifest())
    assert labels[0]["position"] is None
    assert labels[0]["anchor"] is None


def test_result_enumerates_labels_in_document_order():
    _, tree, _, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    labels = list(engine.result)
    assert len(labels) == len(engine.result)
    assert not engine.result.is_empty()
    # Document order is the depth-first walk of the content tree; the
    # root carries the association but binds no labeller for its own
    # type, so every labeled element appears in walk order.
    labeled_ids = [
        element.id for element in tree.each()
        if engine.result.label_for(element) is not None
    ]
    assert [label.content_element for label in labels] == labeled_ids
    assert set(engine.result.labels_by_element_id()) == set(labeled_ids)


def test_label_for_local_and_global_resolve_by_element_identity():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    scope = index["scope"]
    assert engine.result.local_for(scope) == "1"
    assert engine.result.global_for(scope) == "Clause 1"
    # A distinct element that happens to share the id is not the same
    # object: the gem's Result is keyed by element identity.
    impostor = Element(type="clause", id="scope", context="ClauseContext")
    assert engine.result.label_for(impostor) is None


def test_engine_exposes_the_result_and_keeps_the_labels_dict():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert isinstance(engine.result, Result)
    assert len(engine.result) == len(engine.labels)
    by_id = engine.result.labels_by_element_id()
    assert set(by_id) == set(engine.labels)
    for element_id, label in engine.labels.items():
        assert by_id[element_id] is label


# --- the full Label surface ---


def test_label_hierarchical_is_the_dotted_parent_chain():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert engine.result.label_for(index["scope"]).hierarchical == "1"
    assert engine.result.label_for(index["general"]).hierarchical == "1.1"
    assert (
        engine.result.label_for(index["annex_a_intro"]).hierarchical == "A.1"
    )
    assert (
        engine.result.label_for(index["fig_a1_a"]).hierarchical == "A.1.a"
    )


def test_label_hierarchical_covers_the_three_level_dotted_path():
    # The "1.2.1" shape: an annex clause's subclause three levels deep.
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "directives-rules-tree.json"
    )
    label = engine.result.label_for(index["ax_a_c1_s1"])
    assert label.hierarchical == "A.1.1"
    assert label.value == "A.1.1"


def test_label_position_matches_the_assignment_numbers():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    result = engine.result
    assert result.label_for(index["scope"]).position == 1
    assert result.label_for(index["requirements"]).position == 2
    assert result.label_for(index["compliance"]).position == 3
    # Annexes number independently of the clauses.
    assert result.label_for(index["annex_a"]).position == 1
    assert result.label_for(index["annex_b"]).position == 2


def test_label_sequence_value_is_the_rendered_numeral_source():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    result = engine.result
    # Annexes render alpha upper; the annex clause keeps decimal "1"
    # under the "A" parent path.
    assert result.label_for(index["annex_a"]).sequence_value == "A"
    assert result.label_for(index["annex_b"]).sequence_value == "B"
    assert result.label_for(index["annex_a_intro"]).sequence_value == "1"
    # First-level list items and subfigures render alpha lower.
    assert result.label_for(index["li_a"]).sequence_value == "a"
    assert result.label_for(index["fig_a1_a"]).sequence_value == "a"
    # Clauses render decimal.
    assert result.label_for(index["requirements"]).sequence_value == "2"


def test_label_labeller_id_resolves_through_the_profile():
    profile, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    label = engine.result.label_for(index["scope"])
    assert label.labeller_id == "clause_labeller"
    labeller = profile.labeller_by_id("clause_labeller")
    assert labeller is not None
    assert labeller.name == "ClauseLabeller"
    assert (
        engine.result.label_for(index["annex_a_intro"]).labeller_id
        == "annex_clause_labeller"
    )


def test_label_global_value_mirrors_the_gem_field_name():
    _, _, index, engine = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    label = engine.result.label_for(index["scope"])
    assert label.global_value == label.reference == "Clause 1"


# --- the Profile named tables ---


def test_profile_style_is_the_label_style_instance():
    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert profile.style is not None
    assert profile.style.name == "ISOIECLabelStyle"
    assert profile.style.type == "LabelStyle"


def test_profile_typed_lookups():
    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    # The lookup returns the instance and only for the matching type.
    assert profile.labeller("ClauseLabeller") is profile.instance(
        "ClauseLabeller"
    )
    assert profile.labeller("ClauseContext") is None
    assert profile.context("ClauseContext") is profile.instance(
        "ClauseContext"
    )
    assert profile.template("ClauseLabelTemplate") is profile.instance(
        "ClauseLabelTemplate"
    )
    assert profile.template("ClauseLabeller") is None


def test_profile_labeller_by_id_and_misses():
    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert profile.labeller_by_id("subclause_labeller").name == (
        "SubclauseLabeller"
    )
    assert profile.labeller_by_id("no_such_labeller") is None


def test_profile_name_listings_cover_the_typed_instances():
    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert "ClauseLabeller" in profile.labeller_names()
    assert "ClauseContext" in profile.context_names()
    assert "ClauseLabelTemplate" in profile.template_names()
    assert profile.labeller_names() == [
        name for name, inst in profile.instances.items()
        if inst.type == "Labeller"
    ]
    assert profile.context_names() == [
        name for name, inst in profile.instances.items()
        if inst.type == "LabelContext"
    ]
    assert profile.template_names() == [
        name for name, inst in profile.instances.items()
        if inst.type == "LabelTemplate"
    ]
    assert profile.sequence_names() == [
        name for name, inst in profile.instances.items()
        if inst.type in ("NumericSequence", "CharacterSequence")
    ]


def test_profile_sequence_table_holds_only_declared_sequences():
    profile, _, _, _ = run_vector(
        "mn112-sequences.yaml", "sequences-tree.json"
    )
    declared = profile.sequence("Mn112CycleSequence")
    assert declared is not None
    assert declared.type == "NumericSequence"
    assert declared.properties["cycle_length"] == 2
    assert "Mn112ThreeIncrementSequence" in profile.sequence_names()
    # Built-in sequences resolve through the registry, not the profile
    # table — the gem's Profile#sequence covers declared instances only.
    assert profile.sequence("RomanUpperNumericSequence") is None
    assert "RomanUpperNumericSequence" not in profile.sequence_names()
    # The ISO/IEC style declares no sequence instances at all.
    iso, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    assert iso.sequence_names() == []
    assert iso.sequence("DecimalNumericSequence") is None


# --- the public sequences surface ---


def test_registry_defaults_back_the_thirty_four_builtins():
    # Fifteen from the published spec plus the sequences amendment's
    # fifteen (enclosed, positional, letter-numeral and the two ledger
    # conventions), plus the i18n/l10n alignment's four national-standards
    # character sequences.
    defaults = Registry.defaults()
    assert len(defaults) == 34
    assert set(defaults) == set(BUILTIN_SEQUENCE_SPECS)
    assert defaults["RomanUpperNumericSequence"].type == "NumericSequence"
    assert (
        defaults["CyrillicUpperCharacterSequence"].properties["characters"][0]
        == "А"
    )
    assert (
        defaults["ArabicIndicNumericSequence"].properties["char_direction"]
        == "rtl"
    )
    assert (
        defaults["ExtendedArabicNumericSequence"].properties["char_direction"]
        == "rtl"
    )


def test_registry_lookup_resolves_by_name():
    roman = Registry.lookup("RomanLowerNumericSequence")
    assert roman is not None
    assert roman.name == "RomanLowerNumericSequence"
    assert roman.type == "NumericSequence"
    assert Registry.lookup("NoSuchSequence") is None


def test_value_for_renders_the_builtin_sequences():
    assert value_for(Registry.lookup("DecimalNumericSequence"), 3) == "3"
    assert value_for(Registry.lookup("RomanUpperNumericSequence"), 4) == "IV"
    assert value_for(Registry.lookup("RomanLowerNumericSequence"), 9) == "ix"
    assert value_for(Registry.lookup("AlphaUpperNumericSequence"), 27) == "AA"
    assert value_for(Registry.lookup("ArabicIndicNumericSequence"), 2) == "٢"


def test_value_for_matches_the_sequences_tree_cyrillic_positions():
    # li1..li3 are assigned А) Б) В) in the sequences-tree expected map.
    cyrillic = Registry.lookup("CyrillicUpperCharacterSequence")
    assert [value_for(cyrillic, p) for p in (1, 2, 3)] == ["А", "Б", "В"]
    _, _, index, engine = run_vector(
        "mn112-sequences.yaml", "sequences-tree.json"
    )
    result = engine.result
    for element_id, expected in (("li1", "А"), ("li2", "Б"), ("li3", "В")):
        label = result.label_for(index[element_id])
        assert label.sequence_value == expected
        assert label.value == f"{expected})"


def test_value_for_matches_the_sequences_tree_custom_sequences():
    _, _, index, engine = run_vector(
        "mn112-sequences.yaml", "sequences-tree.json"
    )
    result = engine.result
    # Subclauses render Japanese numerals over the arabic-indic parent
    # path (c1_s1 is ١.一).
    subclause = result.label_for(index["c1_s1"])
    assert subclause.sequence_value == "一"
    assert subclause.hierarchical == "١.一"
    # Notes count by three from three (the MN 112 custom sequence).
    assert result.label_for(index["c1_n1"]).sequence_value == "3"
    assert result.label_for(index["c1_n2"]).sequence_value == "6"
    # Tables render the bijective two-digit cycle decomposition: the
    # third table is "11".
    assert result.label_for(index["t3"]).sequence_value == "11"
    assert result.label_for(index["t3"]).position == 3
    # Clauses render arabic-indic digits.
    assert result.label_for(index["c2"]).sequence_value == "٢"


def test_value_for_resolves_base_sequences_through_the_lookup():
    base = Instance(
        name="Base", type="NumericSequence",
        properties={"format": "roman_upper"},
    )
    derived = Instance(
        name="Derived", type="NumericSequence",
        properties={
            "base_sequence": {"ref": "Base"},
            "initial_value": 1,
            "increment": 1,
        },
    )
    assert value_for(derived, 2, lookup=lambda name: base) == "II"


def test_value_for_defaults_base_resolution_to_the_registry():
    derived = Instance(
        name="Derived", type="NumericSequence",
        properties={
            "base_sequence": {"ref": "RomanUpperNumericSequence"},
        },
    )
    assert value_for(derived, 3) == "III"


def test_value_for_raises_on_an_undefined_base_sequence():
    derived = Instance(
        name="Derived", type="NumericSequence",
        properties={"base_sequence": {"ref": "Missing"}},
    )
    with pytest.raises(
        ResolutionError,
        match="sequence references undefined base sequence 'Missing'",
    ):
        value_for(derived, 1)


def test_value_for_raises_on_unsupported_sequences():
    with pytest.raises(KaleidlError, match="unsupported sequence"):
        value_for(
            Instance(name="X", type="LabelContext", properties={}), 1
        )


def test_value_for_exercises_the_expansion_rules():
    # The sequences-tree level-3 list doubles its two base characters
    # past the list end (d1..d5 are A B AA BB AAA).
    double = Instance(
        name="Double", type="CharacterSequence",
        properties={
            "characters": ["A", "B"],
            "expansion_rule": "double_character",
        },
    )
    assert [value_for(double, p) for p in (1, 2, 3, 4, 5)] == [
        "A", "B", "AA", "BB", "AAA",
    ]


def test_value_for_raises_when_a_none_rule_sequence_is_exhausted():
    exhausted = Instance(
        name="Exhausted", type="CharacterSequence",
        properties={"characters": ["A", "B"], "expansion_rule": "none"},
    )
    with pytest.raises(SequenceExhaustedError, match="exhausted"):
        value_for(exhausted, 3)


# --- Element completeness ---


def test_element_carries_the_definition():
    element = Element(
        type="clause", id="c1", definition="A top-level clause"
    )
    assert element.definition == "A top-level clause"
    assert Element(type="clause", id="c2").definition is None


def test_element_add_child_appends_and_returns_the_child():
    root = Element(type="document", id="doc")
    first = Element(type="clause", id="c1")
    second = Element(type="clause", id="c2")
    assert root.add_child(first) is first
    root.add_child(second)
    assert root.children == [first, second]


def test_element_each_walks_the_subtree_depth_first():
    root = Element(type="document", id="doc")
    c1 = Element(type="clause", id="c1")
    s1 = Element(type="subclause", id="s1")
    c2 = Element(type="clause", id="c2")
    c1.add_child(s1)
    root.add_child(c1)
    root.add_child(c2)
    assert [element.id for element in root.each()] == [
        "doc", "c1", "s1", "c2",
    ]


def test_profile_element_and_label_lookups():
    profile = Profile(instances={
        "S": Instance(name="S", type="LabelStyle"),
        "CE": Instance(name="CE", type="ContentElement"),
        "L": Instance(name="L", type="Label"),
    })
    assert profile.style is profile.instance("S")
    assert profile.element("CE") is profile.instance("CE")
    assert profile.label("L") is profile.instance("L")
    assert profile.element("S") is None
    assert profile.label("CE") is None


def test_resolver_validates_style_references_and_exposes_the_gem_accessors():
    missing = Profile(instances={
        "S": Instance(
            name="S", type="LabelStyle",
            properties={"name": "S", "labellers": ["id:nope"]},
        ),
        "DocumentContext": Instance(
            name="DocumentContext", type="LabelContext",
            properties={"name": "document"},
        ),
    })
    with pytest.raises(ResolutionError, match="references undefined instances: id:nope"):
        Resolver(missing)
    bad_context = Profile(instances={
        "L": Instance(
            name="L", type="Labeller",
            properties={"id": "l", "context": {"ref": "NoSuch"}, "type": "clause"},
        ),
    })
    with pytest.raises(ResolutionError, match="references undefined context"):
        Resolver(bad_context)

    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    resolver = Resolver(profile)
    assert resolver.context_name("ClauseContext") == "clause"
    assert "SubclauseContext" in resolver.contexts_with_parent("ClauseContext")
    assert "ClauseContext" in resolver.contexts_named("clause")
    assert resolver.lookup_sequence("DecimalNumericSequence").name == (
        "DecimalNumericSequence"
    )
    assert resolver.sequence_value("DecimalNumericSequence", 2) == "2"
    assert resolver.sequence_value("", 2) is None
    with pytest.raises(ResolutionError, match="undefined sequence"):
        resolver.sequence_value("NoSuchSequence", 1)
    assert resolver.descendant_labeller("ClauseLabeller", "SubclauseLabeller")
    assert not resolver.descendant_labeller("SubclauseLabeller", "ClauseLabeller")
    subclause = profile.labeller("SubclauseLabeller")
    assert resolver.parent_labeller_name(subclause) == "ClauseLabeller"


def test_engine_accepts_resolver_and_element_label_context_alias():
    profile, _, _, _ = run_vector(
        "iso_iec_label_style.yaml", "golden-tree.json"
    )
    resolver = Resolver(profile)
    engine = Engine(resolver)
    assert engine.resolved is resolver
    element = Element(type="clause", id="c1")
    element.label_context = "ClauseContext"
    assert element.context == "ClauseContext"
    assert element.label_context == "ClauseContext"
