"""The ``kaleidl`` command line (kaleidl/kaleidl-py#104): the console
script and ``python -m kaleidl``, mirroring kaleidl-ruby's CLI —
``label``, ``verify``, ``compile``, ``to-lml``, ``validate`` and ``lint``
(with ``--json`` / ``--sarif``), plus ``version`` and ``help``.

Every test drives the real CLI over the vendored vectors (no mocks).
"""

import importlib.metadata
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kaleidl import Element, Engine, load_profile, load_profile_compiled
from kaleidl.cli import main

VECTORS = Path(__file__).resolve().parent.parent / "vectors"
PROFILES = VECTORS / "profiles"
DOCUMENTS = VECTORS / "documents"
EXPECTED = VECTORS / "expected"

# A profile with one instance of every lint finding (the core's
# tests/lint.rs fixture).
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


def run_cli(capsys, *argv):
    status = main(list(argv))
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def smelly_profile(tmp_path):
    path = tmp_path / "smelly.yaml"
    path.write_text(SMELLY, encoding="utf-8")
    return str(path)


def embed_labels(node, labels):
    """A copy of the document tree with each labeled element carrying
    its expected label as a ``label`` field."""
    node = dict(node)
    node["children"] = [
        embed_labels(child, labels) for child in node.get("children") or []
    ]
    if node.get("id") in labels:
        node["label"] = labels[node["id"]]
    return node


# --- label ---------------------------------------------------------------


def test_label_prints_the_labels_keyed_by_element_id(capsys):
    status, out, err = run_cli(
        capsys,
        "label",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    assert err == ""
    assert json.loads(out) == read_json(EXPECTED / "golden-tree-labels.json")
    # --json selects the same (default) format.
    status_json, out_json, _ = run_cli(
        capsys,
        "label",
        "--json",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status_json == 0
    assert out_json == out


def test_label_text_format_prints_one_tab_separated_line_per_label(capsys):
    status, out, _ = run_cli(
        capsys,
        "label",
        "--format",
        "text",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    assert out == "".join(
        f"{element_id}\t{label['assignment']}\t{label['reference']}\n"
        for element_id, label in expected.items()
    )


def test_label_manifest_format_adds_each_labels_provenance(capsys):
    status, out, _ = run_cli(
        capsys,
        "label",
        "--format",
        "manifest",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    manifest = json.loads(out)
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    assert list(manifest) == list(expected)
    assert manifest["scope"] == {
        "assignment": "1",
        "reference": "Clause 1",
        "hierarchical": "1",
        "sequence_value": "1",
        "position": 1,
        "labeller_id": "clause_labeller",
    }


def test_label_reads_an_lml_profile_and_a_catalog(capsys):
    status, out, _ = run_cli(
        capsys,
        "label",
        "--catalog",
        str(DOCUMENTS / "labels-fr.json"),
        str(PROFILES / "vocab-label-style.lml"),
        str(DOCUMENTS / "vocab-tree.json"),
    )
    assert status == 0
    assert json.loads(out) == read_json(
        EXPECTED / "vocab-tree-labels-fr.json"
    )


def test_label_reads_a_compiled_profile(capsys, tmp_path):
    compiled = tmp_path / "iso.compiled.json"
    status, _, _ = run_cli(
        capsys,
        "compile",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(compiled),
    )
    assert status == 0
    status_default, default_out, _ = run_cli(
        capsys,
        "label",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    status_compiled, compiled_out, _ = run_cli(
        capsys,
        "label",
        "--compiled",
        str(compiled),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status_default == status_compiled == 0
    assert compiled_out == default_out


def test_label_requires_a_profile_and_a_document(capsys):
    status, out, err = run_cli(capsys, "label")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl label [--catalog FILE] "
        "[--format json|text|manifest] [--json] [--compiled] "
        "PROFILE DOCUMENT\n"
    )


# --- verify --------------------------------------------------------------


def test_verify_accepts_a_labels_map(capsys):
    status, out, _ = run_cli(
        capsys,
        "verify",
        "--labels",
        str(EXPECTED / "golden-tree-labels.json"),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    assert out == "ok\t17 labels\n"


def test_verify_accepts_plain_assignment_strings(capsys, tmp_path):
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    labels = tmp_path / "labels.json"
    write_json(labels, {
        element_id: label["assignment"]
        for element_id, label in expected.items()
    })
    status, out, _ = run_cli(
        capsys,
        "verify",
        "--labels",
        str(labels),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    assert out == "ok\t17 labels\n"


def test_verify_reads_labels_embedded_in_the_document(capsys, tmp_path):
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    document = read_json(DOCUMENTS / "golden-tree.json")
    document["root"] = embed_labels(document["root"], expected)
    path = tmp_path / "labeled.json"
    write_json(path, document)
    status, out, _ = run_cli(
        capsys,
        "verify",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(path),
    )
    assert status == 0
    assert out == "ok\t17 labels\n"


def test_verify_reads_kaleidl_assignment_and_reference_fields(capsys, tmp_path):
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    document = read_json(DOCUMENTS / "golden-tree.json")

    def embed(node):
        node = dict(node)
        node["children"] = [
            embed(child) for child in node.get("children") or []
        ]
        if node.get("id") in expected:
            node["kaleidl-assignment"] = expected[node["id"]]["assignment"]
            node["kaleidl-reference"] = expected[node["id"]]["reference"]
        return node

    document["root"] = embed(document["root"])
    path = tmp_path / "labeled.json"
    write_json(path, document)
    status, out, _ = run_cli(
        capsys,
        "verify",
        "--format",
        "json",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(path),
    )
    assert status == 0
    assert json.loads(out) == {"ok": True, "checked": 17, "drift": []}


def test_verify_reports_changed_missing_and_unexpected_labels(capsys, tmp_path):
    expected = read_json(EXPECTED / "golden-tree-labels.json")
    changed = dict(expected)
    changed["scope"] = {"assignment": "99", "reference": "Clause 99"}
    labels = tmp_path / "labels.json"
    write_json(labels, changed)
    status, out, _ = run_cli(
        capsys,
        "verify",
        "--format",
        "json",
        "--labels",
        str(labels),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 1
    report = json.loads(out)
    assert report["ok"] is False
    assert report["checked"] == 17
    assert report["drift"] == [{
        "id": "scope",
        "kind": "changed",
        "found": {"assignment": "99", "reference": "Clause 99"},
        "expected": {"assignment": "1", "reference": "Clause 1"},
        "provenance": {
            "hierarchical": "1",
            "sequence_value": "1",
            "position": 1,
            "labeller_id": "clause_labeller",
        },
    }]
    # The text form prints the same comparison tab-separated.
    status_text, out_text, _ = run_cli(
        capsys,
        "verify",
        "--labels",
        str(labels),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status_text == 1
    assert out_text == (
        "changed\tscope\tfound=99\texpected=1\tfound_reference=Clause 99\t"
        "expected_reference=Clause 1\tlabeller=clause_labeller\t"
        "hierarchical=1\tsequence_value=1\tposition=1\n"
        "drift\t1 of 17 labels\n"
    )

    missing = dict(expected)
    missing.pop("scope")
    write_json(labels, missing)
    status_missing, out_missing, _ = run_cli(
        capsys,
        "verify",
        "--json",
        "--labels",
        str(labels),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status_missing == 1
    missing_drift = json.loads(out_missing)["drift"]
    assert missing_drift == [{
        "id": "scope",
        "kind": "missing",
        "found": None,
        "expected": {"assignment": "1", "reference": "Clause 1"},
        "provenance": {
            "hierarchical": "1",
            "sequence_value": "1",
            "position": 1,
            "labeller_id": "clause_labeller",
        },
    }]

    extra = dict(expected)
    extra["nowhere"] = "X"
    write_json(labels, extra)
    status_extra, out_extra, _ = run_cli(
        capsys,
        "verify",
        "--format",
        "json",
        "--labels",
        str(labels),
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status_extra == 1
    assert json.loads(out_extra)["drift"] == [{
        "id": "nowhere",
        "kind": "unexpected",
        "found": {"assignment": "X"},
        "expected": None,
        "provenance": None,
    }]


def test_verify_fails_when_the_document_carries_no_labels(capsys):
    status, out, err = run_cli(
        capsys,
        "verify",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 1
    assert out == ""
    assert err == (
        "kaleidl: no labels found in "
        f"{DOCUMENTS / 'golden-tree.json'} (put label fields on the "
        "elements or pass --labels FILE)\n"
    )


# --- compile / to-lml / validate -------------------------------------------


def test_compile_prints_the_envelope_or_writes_it_to_out(capsys, tmp_path):
    profile_path = PROFILES / "iso_iec_label_style.yaml"
    status, out, _ = run_cli(capsys, "compile", str(profile_path))
    assert status == 0
    assert out.endswith("\n")
    envelope = json.loads(out)
    assert envelope["schema"] == "kaleidl-profile-compiled/1"
    assert load_profile_compiled(out).instances.keys() == (
        load_profile(profile_path).instances.keys()
    )

    out_path = tmp_path / "iso.compiled.json"
    status, message, _ = run_cli(
        capsys, "compile", str(profile_path), str(out_path)
    )
    assert status == 0
    assert out_path.read_text(encoding="utf-8") == out.rstrip("\n")
    assert message == (
        f"{out_path}\t{len(out.rstrip(chr(10)).encode('utf-8'))} bytes\t"
        "kaleidl-profile-compiled/1\n"
    )


def test_to_lml_prints_the_canonical_lml(capsys):
    path = PROFILES / "iso_iec_label_style.lml"
    status, out, _ = run_cli(capsys, "to-lml", str(path))
    assert status == 0
    lml = load_profile(path).to_lml()
    assert out == (lml if lml.endswith("\n") else lml + "\n")


def test_validate_reports_ok_lines_and_fails_on_an_invalid_profile(
    capsys, tmp_path
):
    good = PROFILES / "iso_iec_label_style.yaml"
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: [valid", encoding="utf-8")
    status, out, err = run_cli(capsys, "validate", str(good), str(bad))
    assert status == 1
    profile = load_profile(good)
    assert out == f"ok\t{good}\t{len(profile.instances)} instances\n"
    assert err.startswith(f"kaleidl: {bad}: ")


# --- lint ----------------------------------------------------------------


def test_lint_prints_findings_and_exits_1_on_an_error_finding(
    capsys, tmp_path
):
    path = smelly_profile(tmp_path)
    status, out, err = run_cli(capsys, "lint", path)
    assert status == 1
    assert err == ""
    lines = out.splitlines()
    assert lines[0] == (
        f"{path}\terror\tlabeller_without_template\tdead_labeller\t"
        'labeller "dead_labeller" has no label template — labeling an '
        "element it labels fails"
    )
    assert len(lines) == 7
    assert all(
        line.startswith(f"{path}\t") for line in lines
    )


def test_lint_reports_a_clean_profile_and_exits_0(capsys):
    path = PROFILES / "iso_iec_label_style.yaml"
    status, out, _ = run_cli(capsys, "lint", str(path))
    assert status == 0
    assert out == f"{path}\tok\t0 findings\n"


def test_lint_json_reports_every_profile_with_its_findings(
    capsys, tmp_path
):
    path = smelly_profile(tmp_path)
    clean = str(PROFILES / "iso_iec_label_style.yaml")
    status, out, _ = run_cli(
        capsys, "lint", "--format", "json", path, clean
    )
    assert status == 1
    report = json.loads(out)
    assert list(report) == [path, clean]
    assert report[clean] == []
    findings = report[path]
    assert [finding["code"] for finding in findings] == [
        "labeller_without_template",
        "sequence_shadows_builtin",
        "context_without_labeller",
        "unreachable_instance",
        "unreachable_instance",
        "duplicate_labeller_id",
        "unreachable_instance",
    ]
    assert set(findings[0]) == {"code", "severity", "instance", "message"}
    assert findings[0]["severity"] == "error"
    assert findings[0]["instance"] == "dead_labeller"

    # --json selects the same format.
    status_json, out_json, _ = run_cli(
        capsys, "lint", "--json", path, clean
    )
    assert status_json == status
    assert out_json == out


def test_lint_sarif_projects_the_findings_through_precono(capsys, tmp_path):
    path = smelly_profile(tmp_path)
    status, out, _ = run_cli(capsys, "lint", "--sarif", path)
    assert status == 1
    sarif = json.loads(out)
    assert sarif["version"] == "2.1.0"
    assert "sarif" in sarif["$schema"]
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "precono"
    rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    assert set(rule_ids) == {
        "KALEIDL_UNREACHABLE_INSTANCE",
        "KALEIDL_CONTEXT_WITHOUT_LABELLER",
        "KALEIDL_LABELLER_WITHOUT_TEMPLATE",
        "KALEIDL_DUPLICATE_LABELLER_ID",
        "KALEIDL_SEQUENCE_SHADOWS_BUILTIN",
    }
    results = run["results"]
    assert len(results) == 7
    assert results[0]["ruleId"] == "KALEIDL_LABELLER_WITHOUT_TEMPLATE"
    assert results[0]["level"] == "error"

    # --format sarif is the same document, and a clean profile exits 0.
    status_format, out_format, _ = run_cli(
        capsys, "lint", "--format", "sarif", path
    )
    assert status_format == 1
    assert out_format == out

    clean = str(PROFILES / "iso_iec_label_style.yaml")
    status_clean, out_clean, _ = run_cli(
        capsys, "lint", "--sarif", clean
    )
    assert status_clean == 0
    assert json.loads(out_clean)["runs"][0]["results"] == []


def test_lint_requires_a_profile(capsys):
    status, out, err = run_cli(capsys, "lint")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl lint [--format text|json|sarif] "
        "[--json] [--sarif] PROFILE...\n"
    )


# --- version / help / errors ----------------------------------------------


def test_version_prints_the_package_version(capsys):
    try:
        version = importlib.metadata.version("kaleidl")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("kaleidl is not installed as a distribution")
    for command in ("version", "--version", "-v"):
        status, out, err = run_cli(capsys, command)
        assert status == 0
        assert out == f"kaleidl {version}\n"
        assert err == ""


def test_help_prints_the_usage(capsys):
    for command in ("help", "--help", "-h"):
        status, out, err = run_cli(capsys, command)
        assert status == 0
        assert out.startswith("usage: kaleidl <command> [options] [args]\n")
        assert "lint [--format text|json|sarif]" in out
        assert err == ""


def test_no_or_unknown_command_is_a_usage_error(capsys):
    status, out, err = run_cli(capsys)
    assert status == 2
    assert out == ""
    assert err == "kaleidl: no command given (see `kaleidl help`)\n"

    status, out, err = run_cli(capsys, "frobnicate")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: unknown command 'frobnicate' (see `kaleidl help`)\n"
    )


@pytest.mark.parametrize(
    "command",
    ["label", "verify", "compile", "to-lml", "validate", "lint"],
)
def test_each_command_requires_its_arguments(capsys, command):
    status, out, err = run_cli(capsys, command)
    assert status == 2
    assert out == ""
    assert err.startswith(f"kaleidl: usage: kaleidl {command}")


def test_a_load_failure_is_reported_and_exits_1(capsys, tmp_path):
    missing = tmp_path / "missing.yaml"
    status, out, err = run_cli(capsys, "lint", str(missing))
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")
    # The OS error message repr-quotes the path (backslashes escaped on
    # Windows), so match the file name rather than the rendered path.
    assert missing.name in err

    bad = tmp_path / "bad.yaml"
    bad.write_text("not: [valid", encoding="utf-8")
    status, out, err = run_cli(capsys, "lint", str(bad))
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")

    document = tmp_path / "bad-document.json"
    document.write_text("{not json", encoding="utf-8")
    status, out, err = run_cli(
        capsys,
        "label",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(document),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")


def test_an_unknown_option_is_a_usage_error(capsys):
    status, out, err = run_cli(capsys, "lint", "--bogus", "x.yaml")
    assert status == 2
    assert out == ""
    assert err.startswith("kaleidl: ")


# --- entry points -----------------------------------------------------------


def test_python_dash_m_kaleidl_runs_the_cli():
    clean = str(PROFILES / "iso_iec_label_style.yaml")
    result = subprocess.run(
        [sys.executable, "-m", "kaleidl", "lint", clean],
        capture_output=True,
        text=True,
        cwd=str(VECTORS.parent),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{clean}\tok\t0 findings\n"

    version = subprocess.run(
        [sys.executable, "-m", "kaleidl", "version"],
        capture_output=True,
        text=True,
        cwd=str(VECTORS.parent),
    )
    assert version.returncode == 0, version.stderr
    assert version.stdout.startswith("kaleidl ")


def test_the_console_script_entry_point_is_declared():
    try:
        scripts = importlib.metadata.entry_points(group="console_scripts")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("kaleidl is not installed as a distribution")
    entry_points = [
        entry_point for entry_point in scripts
        if entry_point.name == "kaleidl"
    ]
    assert any(
        entry_point.value == "kaleidl.cli:main"
        for entry_point in entry_points
    )


def test_the_installed_console_script_runs():
    script = Path(sys.executable).with_name(
        "kaleidl.exe" if os.name == "nt" else "kaleidl"
    )
    if not script.exists():
        pytest.skip("the kaleidl console script is not installed next to python")
    result = subprocess.run(
        [str(script), "version"],
        capture_output=True,
        text=True,
        cwd=str(VECTORS.parent),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("kaleidl ")


def test_label_with_a_missing_document_exits_1(capsys, tmp_path):
    status, out, err = run_cli(
        capsys,
        "label",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(tmp_path / "missing.json"),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")


def test_label_engine_matches_the_in_process_engine(capsys):
    def build(node):
        return Element(
            type=node["type"],
            id=node["id"],
            context=node.get("context"),
            number=node.get("number"),
            target=node.get("target"),
            children=[build(child) for child in node.get("children") or []],
        )

    profile = load_profile(PROFILES / "iso_iec_label_style.yaml")
    document = read_json(DOCUMENTS / "golden-tree.json")
    engine = Engine(profile).label(build(document["root"]))
    expected = {
        element_id: {
            "assignment": label.value,
            "reference": label.reference,
        }
        for element_id, label in (
            engine.result.labels_by_element_id().items()
        )
    }
    status, out, _ = run_cli(
        capsys,
        "label",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    assert json.loads(out) == expected
