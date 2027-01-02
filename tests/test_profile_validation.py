"""MN 112 "Validation": a conforming processor rejects a realization
with invalid syntax, YAML aliases/custom tags/repeated mapping keys,
a wrong schema or missing keys, duplicate instance names, malformed
``{ref:}`` mappings, or references resolving to nothing.

Mirror of the core's tests/profile_validation.rs and the Ruby gem's
yaml_realization_spec.rb validation cases.
"""

import pytest

from kaleidl import ParseError, ProfileLoader, ResolutionError

HEADER = "schema: mn112/1\ninstances:\n"


def yaml(body):
    return HEADER + body


def test_rejects_wrong_schema_and_missing_or_extra_keys():
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml("schema: mn112/2\ninstances: []\n")
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml("instances: []\n")
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  extra: 1\n  properties: {}\n")
        )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(yaml("- name: A\n  type: LabelStyle\n"))


def test_rejects_unknown_models_and_duplicate_instance_names():
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: NotAModel\n  properties: {}\n")
        )
    duplicate = yaml(
        "- name: A\n  type: LabelStyle\n  properties: {}\n"
        "- name: A\n  type: LabelContext\n  properties: {}\n"
    )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(duplicate)


def test_rejects_malformed_and_unresolved_references():
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  properties: {x: {ref: B, extra: 1}}\n")
        )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  properties: {x: {ref: 3}}\n")
        )
    with pytest.raises(ResolutionError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  properties: {labellers: [{ref: Nowhere}]}\n")
        )
    profile = ProfileLoader.load_yaml(
        yaml(
            "- name: A\n  type: Labeller\n"
            "  properties: {sequence: {ref: DecimalNumericSequence}}\n"
            "- name: S\n  type: LabelStyle\n  properties: {}\n"
        )
    )
    assert profile.instances["A"].properties["sequence"] == {
        "ref": "DecimalNumericSequence"
    }


def test_rejects_yaml_aliases_custom_tags_and_repeated_mapping_keys():
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml(
                "- name: A\n  type: LabelStyle\n  properties: &a {}\n"
                "- name: B\n  type: LabelContext\n  properties: *a\n"
            )
        )
    ProfileLoader.load_yaml(
        "schema: mn112/1\ninstances:\n"
        "- name: A\n  type: LabelStyle\n  properties: &a {}\n"
    )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  properties: {x: !foo bar}\n")
        )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml("- name: A\n  type: LabelStyle\n  properties: {}\n  properties: {}\n")
        )


def test_rejects_non_string_mapping_keys_without_a_type_error():
    # A YAML anchor-only mapping key decodes to None, so the key-shape
    # check compares mixed key types; it must raise ParseError, never
    # TypeError (Atheris fuzz finding, kaleidl/kaleidl-py#161).
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            "schema: mn112/1\n&instances:\n"
            "  - name: Doc\n    type: LabelContext\n    properties: {}\n"
        )
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            yaml(
                "- name: A\n  type: LabelStyle\n  properties: {}\n  &x: 1\n"
            )
        )


def test_rejects_collection_mapping_keys_without_a_type_error():
    # A YAML collection as a mapping key is unhashable: the loader must
    # reject it with ParseError, never TypeError (Atheris fuzz finding,
    # kaleidl/kaleidl-py#165).
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml("? [1]\n: 2\n")
    with pytest.raises(ParseError):
        ProfileLoader.load_yaml(
            '{"schema":"kaleidl-profile-compiled/1","instances":[{"name":"Doc",'
            '"type":"LabelContext","properties":{"na","properties":{"name":"document"}},'
            '{"a=belTattern":"%n"}}]}\n'
        )


def test_an_alias_like_string_inside_quotes_is_plain_text():
    profile = ProfileLoader.load_yaml(
        yaml(
            "- name: A\n  type: LabelStyle\n"
            "  properties:\n    definition: \"see *foo and # bar\"\n"
        )
    )
    assert profile.instances["A"].properties["definition"] == "see *foo and # bar"


def test_lml_enforces_the_same_validation_rules():
    with pytest.raises(ParseError):
        ProfileLoader.load_lml(
            'instance S < LabelStyle { name = "S" }\n'
            'instance S < LabelStyle { name = "T" }\n'
        )
    with pytest.raises(ParseError):
        ProfileLoader.load_lml('instance X < NotANamedModel { name = "X" }\n')
    with pytest.raises(ResolutionError):
        ProfileLoader.load_lml(
            'instance S < LabelStyle { name = "S" }\n'
            'instance L < Labeller { id = "l" context = MissingContext type = "clause" }\n'
        )
    profile = ProfileLoader.load_lml(
        'instance S < LabelStyle { name = "S" }\n'
        'instance L < Labeller { id = "l" sequence = ref:(DecimalNumericSequence) }\n'
    )
    assert profile.instances["L"].properties["sequence"] == {
        "ref": "DecimalNumericSequence"
    }


def test_file_loaders_enforce_validation(tmp_path):
    wrong = tmp_path / "wrong.yaml"
    wrong.write_text("schema: mn112/2\ninstances: []\n", encoding="utf-8")
    with pytest.raises(ParseError):
        ProfileLoader.load_file(wrong)
    unresolved = tmp_path / "unresolved.yaml"
    unresolved.write_text(
        yaml(
            "- name: A\n  type: LabelStyle\n"
            "  properties: {labellers: [{ref: Nowhere}]}\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ResolutionError):
        ProfileLoader.load_file(unresolved)
    duplicate = tmp_path / "duplicate.lml"
    duplicate.write_text(
        'instance S < LabelStyle { name = "S" }\n'
        'instance S < LabelStyle { name = "T" }\n',
        encoding="utf-8",
    )
    with pytest.raises(ParseError):
        ProfileLoader.load_file(duplicate)
