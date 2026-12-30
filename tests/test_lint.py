"""Profile lint (kaleidl/kaleidl-rs#101, kaleidl/kaleidl-py#103): the
findings a reviewer wants before a profile ships, computed from the
profile alone — the same checks, codes, severities, messages and order
as the Rust core's ``kaleidl::lint``.

A profile loads clean and still smells: instances no path from the style
reaches, contexts no labeller labels in, labellers without a template,
duplicate labeller ids and profile sequences that shadow a built-in. The
lint rules and messages mirror kaleidl-rs/src/lint.rs and kaleidl-ts's
lint.ts.
"""

from pathlib import Path

import pytest

from kaleidl import (
    Finding,
    Instance,
    Profile,
    ProfileLoader,
    lint,
    load_lml_file,
    load_profile,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

# One instance of every lint finding (the shape of the core's
# tests/lint.rs fixture): the style reaches clause_labeller by its
# `id:clause_labeller` reference, leaving the duplicate labeller, the
# unbound context and the template-less labeller dead.
SMELLY = """
schema: mn112/1
instances:
- name: Style
  type: LabelStyle
  properties:
    name: "Lint style"
    contexts: [ref: DocContext]
    labellers: ["id:clause_labeller"]
- name: DocContext
  type: LabelContext
  properties: { name: doc }
- name: EmptyContext
  type: LabelContext
  properties: { name: empty }
- name: clause_labeller
  type: Labeller
  properties:
    id: clause_labeller
    context: {ref: DocContext}
    type: clause
    sequence: {ref: DecimalNumericSequence}
    template: [ref: ClauseTemplate]
- name: other_labeller
  type: Labeller
  properties:
    id: clause_labeller
    context: {ref: DocContext}
    type: subclause
    sequence: {ref: DecimalNumericSequence}
    template: [ref: ClauseTemplate]
- name: dead_labeller
  type: Labeller
  properties: { id: dead, context: {ref: DocContext}, type: figure }
- name: ClauseTemplate
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: DecimalNumericSequence
  type: NumericSequence
  properties: { format: decimal }
"""


def codes_for(findings, instance):
    return [
        finding.code for finding in findings
        if finding.instance == instance
    ]


def test_each_check_names_its_instance_and_the_errors_sort_first():
    profile = ProfileLoader.load_yaml(SMELLY)
    findings = lint(profile)
    assert findings[0].severity == "error"
    assert codes_for(findings, "dead_labeller") == [
        "labeller_without_template",
        "unreachable_instance",
    ]
    assert codes_for(findings, "EmptyContext") == [
        "context_without_labeller",
        "unreachable_instance",
    ]
    # The style's `id:clause_labeller` reaches the first labeller with
    # that id; the duplicate is both ambiguous and unreachable.
    assert codes_for(findings, "other_labeller") == [
        "duplicate_labeller_id",
        "unreachable_instance",
    ]
    assert codes_for(findings, "DecimalNumericSequence") == [
        "sequence_shadows_builtin",
    ]
    assert codes_for(findings, "clause_labeller") == []
    assert codes_for(findings, "ClauseTemplate") == []
    assert findings == [
        Finding(
            "labeller_without_template",
            "error",
            "dead_labeller",
            'labeller "dead_labeller" has no label template — labeling '
            "an element it labels fails",
        ),
        Finding(
            "sequence_shadows_builtin",
            "warning",
            "DecimalNumericSequence",
            'sequence "DecimalNumericSequence" shadows the built-in '
            "sequence of the same name",
        ),
        Finding(
            "context_without_labeller",
            "warning",
            "EmptyContext",
            'label context "EmptyContext" has no labeller bound to it — '
            "an element declaring it takes the nearest ancestor's label",
        ),
        Finding(
            "unreachable_instance",
            "warning",
            "EmptyContext",
            'LabelContext "EmptyContext" is not reachable from the style '
            "— no context, labeller or template references it",
        ),
        Finding(
            "unreachable_instance",
            "warning",
            "dead_labeller",
            'Labeller "dead_labeller" is not reachable from the style — '
            "no context, labeller or template references it",
        ),
        Finding(
            "duplicate_labeller_id",
            "warning",
            "other_labeller",
            'labeller id "clause_labeller" is also declared by '
            '"clause_labeller" — a label\'s labeller_id does not say '
            "which labeller assigned it",
        ),
        Finding(
            "unreachable_instance",
            "warning",
            "other_labeller",
            'Labeller "other_labeller" is not reachable from the style — '
            "no context, labeller or template references it",
        ),
    ]


def test_profile_lint_is_the_module_function():
    profile = ProfileLoader.load_yaml(SMELLY)
    assert profile.lint() == lint(profile)


def test_lint_is_the_same_through_every_loader(tmp_path):
    # The pure YAML loader, the file loader (native when the extension
    # is installed) and the LML realization all derive the same instance
    # data, and the lint reads only that data.
    from_yaml_text = ProfileLoader.load_yaml(SMELLY)
    path = tmp_path / "smelly.yaml"
    path.write_text(SMELLY, encoding="utf-8")
    from_file = load_profile(path)
    assert lint(from_file) == lint(from_yaml_text) == ProfileLoader.load_yaml(
        SMELLY
    ).lint()


def test_the_lml_and_yaml_realizations_lint_alike():
    # vocab-label-style carries a finding (context_without_labeller);
    # its LML and YAML realizations derive the same instance data and
    # must report the same findings.
    lml = load_lml_file(VECTORS / "profiles" / "vocab-label-style.lml")
    yaml_profile = load_profile(VECTORS / "profiles" / "vocab-label-style.yaml")
    assert lint(lml) == lint(yaml_profile)
    assert any(
        finding.code == "context_without_labeller" for finding in lint(lml)
    )


def test_a_profile_without_a_style_reports_nothing_as_dead():
    profile = ProfileLoader.load_yaml(
        "schema: mn112/1\n"
        "instances:\n"
        "- name: DocContext\n"
        "  type: LabelContext\n"
        "  properties: { name: doc }\n"
    )
    findings = lint(profile)
    assert all(
        finding.code != "unreachable_instance" for finding in findings
    )


def test_every_vector_profile_lints_without_an_error():
    profiles = sorted(
        path for path in (VECTORS / "profiles").iterdir()
        if path.suffix in (".lml", ".yaml")
    )
    assert profiles
    for path in profiles:
        profile = load_profile(path)
        errors = [
            finding for finding in lint(profile)
            if finding.severity == "error"
        ]
        assert errors == [], f"{path.name}: {errors!r}"


def test_the_iso_iec_profile_has_no_dead_instances():
    profile = load_profile(VECTORS / "profiles" / "iso_iec_label_style.yaml")
    dead = [
        finding for finding in lint(profile)
        if finding.code == "unreachable_instance"
    ]
    assert dead == []


def test_reachability_follows_refs_at_any_depth_and_id_references():
    profile = Profile(instances={
        "Style": Instance("Style", "LabelStyle", {
            "labellers": ["id:clause"],
            "custom": {"nested": [{"ref": "DeepTemplate"}]},
        }),
        "Clause": Instance("Clause", "Labeller", {
            "id": "clause",
            "context": {"ref": "Ctx"},
            "template": [{"ref": "DeepTemplate"}],
        }),
        "Ctx": Instance("Ctx", "LabelContext", {
            "name": "doc",
            "parent": {"ref": "Parent"},
        }),
        "Parent": Instance("Parent", "LabelContext", {"name": "parent"}),
        "DeepTemplate": Instance(
            "DeepTemplate", "LabelTemplate", {"pattern": "%n"}
        ),
        "Alone": Instance("Alone", "LabelContext", {"name": "alone"}),
    })
    assert [(finding.code, finding.instance) for finding in lint(profile)] == [
        ("context_without_labeller", "Alone"),
        ("unreachable_instance", "Alone"),
        ("context_without_labeller", "Parent"),
    ]


def test_reference_cycles_terminate_and_reach_every_member():
    profile = Profile(instances={
        "Style": Instance("Style", "LabelStyle", {
            "contexts": [{"ref": "A"}],
        }),
        "A": Instance("A", "LabelContext", {
            "name": "a", "parent": {"ref": "B"},
        }),
        "B": Instance("B", "LabelContext", {
            "name": "b", "parent": {"ref": "A"},
        }),
    })
    findings = lint(profile)
    assert all(
        finding.code != "unreachable_instance" for finding in findings
    )
    assert [(finding.code, finding.instance) for finding in findings] == [
        ("context_without_labeller", "A"),
        ("context_without_labeller", "B"),
    ]


def test_an_id_reference_names_only_the_first_labeller_with_that_id():
    profile = Profile(instances={
        "Style": Instance("Style", "LabelStyle", {
            "labellers": ["id:shared"],
        }),
        "First": Instance("First", "Labeller", {
            "id": "shared",
            "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Second": Instance("Second", "Labeller", {
            "id": "shared",
            "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Ctx": Instance("Ctx", "LabelContext", {"name": "doc"}),
        "T": Instance("T", "LabelTemplate", {"pattern": "%n"}),
    })
    findings = lint(profile)
    assert codes_for(findings, "First") == []
    assert codes_for(findings, "Second") == [
        "duplicate_labeller_id",
        "unreachable_instance",
    ]


@pytest.mark.parametrize(
    "template,missing",
    [
        (None, True),
        ([], True),
        ([{"ref": "T"}], False),
        ({"ref": "T"}, False),
        ("T", False),
    ],
)
def test_a_labeller_without_a_template_is_an_error(template, missing):
    properties = {"id": "l", "context": {"ref": "Ctx"}}
    if template is not None:
        properties["template"] = template
    profile = Profile(instances={
        "Style": Instance("Style", "LabelStyle", {"labellers": ["L"]}),
        "L": Instance("L", "Labeller", properties),
        "Ctx": Instance("Ctx", "LabelContext", {"name": "doc"}),
        "T": Instance("T", "LabelTemplate", {"pattern": "%n"}),
    })
    findings = lint(profile)
    template_findings = [
        finding for finding in findings
        if finding.code == "labeller_without_template"
    ]
    if missing:
        assert template_findings == [Finding(
            "labeller_without_template",
            "error",
            "L",
            'labeller "L" has no label template — labeling an element '
            "it labels fails",
        )]
    else:
        assert template_findings == []


def test_every_later_duplicate_labeller_id_names_the_first():
    profile = Profile(instances={
        "Style": Instance("Style", "LabelStyle", {}),
        "First": Instance("First", "Labeller", {
            "id": "same", "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Second": Instance("Second", "Labeller", {
            "id": "same", "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Third": Instance("Third", "Labeller", {
            "id": "same", "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Unnamed": Instance("Unnamed", "Labeller", {
            "id": 7, "context": {"ref": "Ctx"},
            "template": [{"ref": "T"}],
        }),
        "Ctx": Instance("Ctx", "LabelContext", {"name": "doc"}),
        "T": Instance("T", "LabelTemplate", {"pattern": "%n"}),
    })
    duplicates = [
        finding for finding in lint(profile)
        if finding.code == "duplicate_labeller_id"
    ]
    assert [finding.instance for finding in duplicates] == ["Second", "Third"]
    for finding in duplicates:
        assert finding.message == (
            'labeller id "same" is also declared by "First" — a label\'s '
            "labeller_id does not say which labeller assigned it"
        )


def test_sequence_shadows_builtin_only_for_sequence_instances():
    profile = Profile(instances={
        "DecimalNumericSequence": Instance(
            "DecimalNumericSequence", "NumericSequence",
            {"format": "decimal"},
        ),
        "CyrillicLowerCharacterSequence": Instance(
            "CyrillicLowerCharacterSequence", "CharacterSequence",
            {"characters": ["а"]},
        ),
        "RomanUpperNumericSequence": Instance(
            "RomanUpperNumericSequence", "LabelTemplate", {"pattern": "%n"},
        ),
        "MySequence": Instance(
            "MySequence", "CharacterSequence", {"characters": ["a"]},
        ),
    })
    findings = lint(profile)
    assert [
        (finding.code, finding.instance) for finding in findings
        if finding.code == "sequence_shadows_builtin"
    ] == [
        ("sequence_shadows_builtin", "CyrillicLowerCharacterSequence"),
        ("sequence_shadows_builtin", "DecimalNumericSequence"),
    ]
    assert all(
        finding.message == (
            f'sequence "{finding.instance}" shadows the built-in '
            "sequence of the same name"
        )
        for finding in findings
    )
