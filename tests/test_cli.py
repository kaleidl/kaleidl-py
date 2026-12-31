"""The ``kaleidl`` command line (kaleidl/kaleidl-py#104): the console
script and ``python -m kaleidl``, mirroring kaleidl-ruby's CLI —
``label``, ``label-report``, ``verify``, ``compile``, ``to-lml``,
``validate`` and ``lint`` (with ``--json`` / ``--sarif``), plus
``version`` and ``help``.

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
        "anchor": None,
    }


def test_label_jsonld_format_prints_the_json_ld_manifest(capsys):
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
    result = Engine(profile).label(build(document["root"])).result
    status, out, err = run_cli(
        capsys,
        "label",
        "--format",
        "jsonld",
        str(PROFILES / "iso_iec_label_style.yaml"),
        str(DOCUMENTS / "golden-tree.json"),
    )
    assert status == 0
    assert err == ""
    assert out == result.manifest_jsonld_json()
    document_json = json.loads(out)
    assert list(document_json) == ["@context", "@type", "schema", "labels"]
    assert document_json["@type"] == "LabelManifest"
    assert document_json["schema"] == "kaleidl-label-manifest-jsonld/1"
    labels = document_json["labels"]
    assert [entry["element"] for entry in labels] == list(result.manifest())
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


def test_label_jsonld_format_uses_the_anchors(capsys, tmp_path):
    profile = write_text(tmp_path / "anchored.yaml", """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: L
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
    anchor: "c-%n"
""")
    document = write_json(tmp_path / "doc.json", simple_document())
    status, out, _ = run_cli(
        capsys, "label", "--format", "jsonld", profile, document
    )
    assert status == 0
    labels = json.loads(out)["labels"]
    assert [entry["element"] for entry in labels] == ["a", "b"]
    assert [entry["anchor"] for entry in labels] == ["c-1", "c-2"]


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
        "[--format json|text|manifest|jsonld] [--json] [--compiled] "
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
        assert (
            "label-report [--catalog FILE] [--format json|text] [--json] "
            "[--compiled] PROFILE DOCUMENT" in out
        )
        assert "profile list [--conventions|--flavors] [--json]" in out
        assert "init <convention> [--format lml|yaml] [--out FILE]" in out
        assert "init --flavor <id> [--format lml|yaml] [--out FILE]" in out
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
    [
        "label", "label-report", "verify", "compile", "to-lml", "validate",
        "lint", "diff", "lint-document", "profile", "init",
    ],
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


# --- diff / lint-document / anchors (kaleidl/kaleidl-py#112) ---------------


DIFF_OLD = """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: G
  type: LabelTemplate
  properties: { pattern: "Clause %n" }
- name: L
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
    global_template: [ref: G]
"""

DIFF_NEW = """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: G
  type: LabelTemplate
  properties: { pattern: "Section %n" }
- name: L
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
    global_template: [ref: G]
    anchor: "c-%n"
"""


def write_text(path, text):
    Path(path).write_text(text, encoding="utf-8")
    return str(path)


def simple_document():
    return {
        "root": {
            "type": "document",
            "id": "doc",
            "context": "Doc",
            "children": [
                {"type": "clause", "id": "a"},
                {"type": "clause", "id": "b"},
            ],
        }
    }


def test_diff_reports_changed_labels_and_anchors(capsys, tmp_path):
    old = write_text(tmp_path / "old.yaml", DIFF_OLD)
    new = write_text(tmp_path / "new.yaml", DIFF_NEW)
    document = write_json(tmp_path / "doc.json", simple_document())

    status, out, err = run_cli(
        capsys, "diff", "--format", "json", old, new, document
    )
    assert status == 0
    assert err == ""
    assert json.loads(out) == {"changes": [
        {"element": "a", "field": "reference",
         "old": "Clause 1", "new": "Section 1"},
        {"element": "a", "field": "anchor",
         "old": None, "new": "c-1"},
        {"element": "b", "field": "reference",
         "old": "Clause 2", "new": "Section 2"},
        {"element": "b", "field": "anchor",
         "old": None, "new": "c-2"},
    ]}

    status_text, out_text, _ = run_cli(capsys, "diff", old, new, document)
    assert status_text == 0
    assert out_text == (
        "a\treference\tClause 1\tSection 1\n"
        "a\tanchor\t\tc-1\n"
        "b\treference\tClause 2\tSection 2\n"
        "b\tanchor\t\tc-2\n"
    )

    # The reversed comparison flips old and new.
    status_rev, out_rev, _ = run_cli(
        capsys, "diff", "--json", new, old, document
    )
    assert status_rev == 0
    changes = json.loads(out_rev)["changes"]
    assert changes[0] == {
        "element": "a", "field": "reference",
        "old": "Section 1", "new": "Clause 1",
    }
    assert changes[1] == {
        "element": "a", "field": "anchor",
        "old": "c-1", "new": None,
    }


def test_diff_orders_new_elements_first_then_old_only_elements(
    capsys, tmp_path
):
    old = write_text(tmp_path / "old.yaml", """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: ClauseLabeller
  type: Labeller
  properties:
    id: clause
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
- name: NoteLabeller
  type: Labeller
  properties:
    id: note
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: note
    template: [ref: T]
""")
    new = write_text(tmp_path / "new.yaml", """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: ClauseLabeller
  type: Labeller
  properties:
    id: clause
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
- name: SubclauseLabeller
  type: Labeller
  properties:
    id: subclause
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: subclause
    template: [ref: T]
""")
    document = write_json(tmp_path / "doc.json", {"root": {
        "type": "document", "id": "doc", "context": "Doc",
        "children": [
            {"type": "note", "id": "n1"},
            {"type": "clause", "id": "c1"},
            {"type": "subclause", "id": "s1"},
        ],
    }})
    status, out, _ = run_cli(capsys, "diff", old, new, document)
    assert status == 0
    assert out == (
        "s1\tassignment\t\t1\n"
        "s1\treference\t\t1\n"
        "s1\thierarchical\t\t1\n"
        "n1\tassignment\t1\t\n"
        "n1\treference\t1\t\n"
        "n1\thierarchical\t1\t\n"
    )
    status_json, out_json, _ = run_cli(
        capsys, "diff", "--format", "json", old, new, document
    )
    assert status_json == 0
    assert [change["element"] for change in
            json.loads(out_json)["changes"]] == [
        "s1", "s1", "s1", "n1", "n1", "n1",
    ]
    assert json.loads(out_json)["changes"][0] == {
        "element": "s1", "field": "assignment", "old": None, "new": "1",
    }
    assert json.loads(out_json)["changes"][3] == {
        "element": "n1", "field": "assignment", "old": "1", "new": None,
    }


def test_diff_of_identical_profiles_reports_no_changes(capsys, tmp_path):
    old = write_text(tmp_path / "old.yaml", DIFF_OLD)
    document = write_json(tmp_path / "doc.json", simple_document())
    status, out, _ = run_cli(capsys, "diff", old, old, document)
    assert status == 0
    assert out == ""
    status_json, out_json, _ = run_cli(
        capsys, "diff", "--format", "json", old, old, document
    )
    assert status_json == 0
    assert json.loads(out_json) == {"changes": []}


def test_diff_usage_and_format_errors(capsys, tmp_path):
    status, out, err = run_cli(capsys, "diff")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl diff [--format text|json] [--json] "
        "OLD_PROFILE NEW_PROFILE DOCUMENT\n"
    )
    old = write_text(tmp_path / "old.yaml", DIFF_OLD)
    document = write_json(tmp_path / "doc.json", simple_document())
    status_bad, out_bad, err_bad = run_cli(
        capsys, "diff", "--format", "xml", old, old, document
    )
    assert status_bad == 1
    assert out_bad == ""
    assert err_bad == "kaleidl: invalid argument: --format xml\n"


LINT_DOCUMENT = {
    "root": {
        "type": "document",
        "id": "doc",
        "children": [
            {"type": "note", "id": ""},
            {"type": "clause", "id": "a", "target": "a"},
            {"type": "clause", "id": "a", "target": "missing"},
            {"type": "clause", "id": "b", "target": "doc"},
            {"type": "clause", "id": "c", "target": "nope"},
        ],
    }
}


def test_lint_document_prints_text_json_and_sarif(capsys, tmp_path):
    document = write_json(tmp_path / "doc.json", LINT_DOCUMENT)
    status, out, err = run_cli(
        capsys, "lint-document", "--format", "json", document
    )
    assert status == 0
    assert err == ""
    findings = json.loads(out)
    assert findings == [
        {
            "code": "missing_element_id", "severity": "warning",
            "element": None,
            "message": "Element of type 'note' has no id.",
        },
        {
            "code": "self_target", "severity": "error", "element": "a",
            "message": "Element 'a' targets itself.",
        },
        {
            "code": "duplicate_element_id", "severity": "error",
            "element": "a",
            "message": "Element id 'a' is used by more than one element.",
        },
        {
            "code": "dangling_target", "severity": "error", "element": "a",
            "message": "Element 'a' targets unknown element id 'missing'.",
        },
        {
            "code": "dangling_target", "severity": "error", "element": "c",
            "message": "Element 'c' targets unknown element id 'nope'.",
        },
    ]

    status_text, out_text, _ = run_cli(capsys, "lint-document", document)
    assert status_text == 0
    assert out_text == (
        "missing_element_id\twarning\t\t"
        "Element of type 'note' has no id.\n"
        "self_target\terror\ta\tElement 'a' targets itself.\n"
        "duplicate_element_id\terror\ta\t"
        "Element id 'a' is used by more than one element.\n"
        "dangling_target\terror\ta\t"
        "Element 'a' targets unknown element id 'missing'.\n"
        "dangling_target\terror\tc\t"
        "Element 'c' targets unknown element id 'nope'.\n"
    )

    status_sarif, out_sarif, _ = run_cli(
        capsys, "lint-document", "--format", "sarif", document
    )
    assert status_sarif == 0
    sarif = json.loads(out_sarif)
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    assert set(rule_ids) == {
        "KALEIDL_MISSING_ELEMENT_ID",
        "KALEIDL_SELF_TARGET",
        "KALEIDL_DUPLICATE_ELEMENT_ID",
        "KALEIDL_DANGLING_TARGET",
    }
    assert len(run["results"]) == 5
    assert run["results"][0]["ruleId"] == "KALEIDL_MISSING_ELEMENT_ID"
    assert run["results"][0]["level"] == "warning"

    # --json and --sarif are the same formats.
    status_json, out_json, _ = run_cli(
        capsys, "lint-document", "--json", document
    )
    assert status_json == 0
    assert out_json == out
    status_sarif_flag, out_sarif_flag, _ = run_cli(
        capsys, "lint-document", "--sarif", document
    )
    assert status_sarif_flag == 0
    assert out_sarif_flag == out_sarif


def test_lint_document_reports_a_clean_document(capsys, tmp_path):
    document = write_json(tmp_path / "clean.json", {"root": {
        "type": "document", "id": "doc",
        "children": [{"type": "clause", "id": "c1", "target": "doc"}],
    }})
    status, out, _ = run_cli(capsys, "lint-document", document)
    assert status == 0
    assert out == ""
    status_json, out_json, _ = run_cli(
        capsys, "lint-document", "--format", "json", document
    )
    assert status_json == 0
    assert json.loads(out_json) == []
    status_sarif, out_sarif, _ = run_cli(
        capsys, "lint-document", "--format", "sarif", document
    )
    assert status_sarif == 0
    assert json.loads(out_sarif)["runs"][0]["results"] == []


def test_lint_document_usage_and_format_errors(capsys, tmp_path):
    status, out, err = run_cli(capsys, "lint-document")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl lint-document "
        "[--format text|json|sarif] [--json] [--sarif] DOCUMENT\n"
    )
    document = write_json(tmp_path / "doc.json", LINT_DOCUMENT)
    status_bad, out_bad, err_bad = run_cli(
        capsys, "lint-document", "--format", "yaml", document
    )
    assert status_bad == 1
    assert out_bad == ""
    assert err_bad == "kaleidl: invalid argument: --format yaml\n"


def test_label_manifest_format_includes_the_anchor(capsys, tmp_path):
    profile = write_text(tmp_path / "anchored.yaml", """
schema: mn112/1
instances:
- name: Doc
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: L
  type: Labeller
  properties:
    id: clause_labeller
    sequence: {ref: DecimalNumericSequence}
    context: {ref: Doc}
    type: clause
    template: [ref: T]
    anchor: "c-%n"
""")
    document = write_json(tmp_path / "doc.json", simple_document())
    status, out, _ = run_cli(
        capsys, "label", "--format", "manifest", profile, document
    )
    assert status == 0
    manifest = json.loads(out)
    assert manifest["a"]["anchor"] == "c-1"
    assert manifest["b"]["anchor"] == "c-2"
    assert list(manifest["a"]) == [
        "assignment", "reference", "hierarchical",
        "sequence_value", "position", "labeller_id", "anchor",
    ]


# --- label-report (kaleidl/kaleidl-py#125) ----------------------------------

SEQ_EXHAUSTED_PROFILE = """
schema: mn112/1
instances:
- name: DocContext
  type: LabelContext
  properties: { name: document }
- name: T
  type: LabelTemplate
  properties: { pattern: "%n" }
- name: Alpha
  type: CharacterSequence
  properties:
    characters: [A]
    expansion_rule: none
- name: L
  type: Labeller
  properties:
    id: l
    sequence: {ref: Alpha}
    context: {ref: DocContext}
    type: clause
    template: [ref: T]
"""


def test_label_report_prints_the_conformance_report_for_the_vector(capsys):
    args = (
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    status, out, err = run_cli(capsys, *args)
    expected = read_json(EXPECTED / "label-report.json")
    assert status == 0
    assert err == ""
    assert out.endswith("\n") and not out.endswith("\n\n")
    assert json.loads(out) == expected
    # Pretty JSON, the exact bytes of the conformance vector's expected
    # file.
    assert out == json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
    report = json.loads(out)
    assert list(report) == ["labels", "anchors", "errors"]
    assert list(report["labels"]) == ["c1", "n1", "r_good", "c2"]
    assert list(report["anchors"]) == ["c1", "n1", "r_good", "c2"]
    assert [error["element"] for error in report["errors"]] == [
        "r_no_target", "r_dangling",
    ]
    # --json selects the same (default) format.
    status_json, out_json, err_json = run_cli(
        capsys, "label-report", "--json", *args[1:]
    )
    assert status_json == 0
    assert err_json == ""
    assert out_json == out
    # --format json names the default format.
    status_format, out_format, _ = run_cli(
        capsys, "label-report", "--format", "json", *args[1:]
    )
    assert status_format == 0
    assert out_format == out


def test_label_report_exits_0_when_errors_are_reported(capsys):
    # The vector's report carries two errors and the command still
    # exits 0: the report is the result.
    status, out, _ = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status == 0
    assert len(json.loads(out)["errors"]) == 2


def test_label_report_maps_a_planning_failure_to_a_null_element_error(
    capsys, tmp_path
):
    profile = write_text(tmp_path / "exhausted.yaml", SEQ_EXHAUSTED_PROFILE)
    document = write_json(tmp_path / "doc.json", {
        "root": {
            "type": "document",
            "id": "doc",
            "context": "DocContext",
            "children": [
                {"type": "clause", "id": "a"},
                {"type": "clause", "id": "b"},
            ],
        },
    })
    status, out, err = run_cli(capsys, "label-report", profile, document)
    assert status == 0
    assert err == ""
    expected = {
        "labels": {},
        "anchors": {},
        "errors": [{
            "element": None,
            "code": "KALEIDL_SEQUENCE_EXHAUSTED",
            "message": (
                "sequence exhausted at position 2 (expansion_rule none)"
            ),
        }],
    }
    assert json.loads(out) == expected
    # A null element renders as an empty text field.
    status_text, out_text, _ = run_cli(
        capsys, "label-report", "--format", "text", profile, document
    )
    assert status_text == 0
    assert out_text == (
        "error\t\tKALEIDL_SEQUENCE_EXHAUSTED\t"
        "sequence exhausted at position 2 (expansion_rule none)\n"
    )


def test_label_report_reads_a_compiled_profile(capsys, tmp_path):
    compiled = tmp_path / "anchors.compiled.json"
    status, _, _ = run_cli(
        capsys,
        "compile",
        str(PROFILES / "anchors_label_style.yaml"),
        str(compiled),
    )
    assert status == 0
    status_default, default_out, _ = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    status_compiled, compiled_out, compiled_err = run_cli(
        capsys,
        "label-report",
        "--compiled",
        str(compiled),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status_default == status_compiled == 0
    assert compiled_err == ""
    assert compiled_out == default_out


def test_label_report_reads_an_lml_profile_and_a_catalog(capsys):
    status, out, err = run_cli(
        capsys,
        "label-report",
        "--catalog",
        str(DOCUMENTS / "labels-fr.json"),
        str(PROFILES / "vocab-label-style.lml"),
        str(DOCUMENTS / "vocab-tree.json"),
    )
    assert status == 0
    assert err == ""
    report = json.loads(out)
    assert report["labels"] == read_json(
        EXPECTED / "vocab-tree-labels-fr.json"
    )
    assert report["anchors"] == {}
    assert report["errors"] == []


def test_label_report_text_format_prints_labels_anchors_then_errors(capsys):
    status, out, err = run_cli(
        capsys,
        "label-report",
        "--format",
        "text",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status == 0
    assert err == ""
    assert out == (
        "label\tc1\t1\tClause 1\n"
        "label\tn1\tNOTE\tNOTE\n"
        "label\tr_good\tsee Clause 2\tsee Clause 2\n"
        "label\tc2\t2\tClause 2\n"
        "anchor\tc1\tclause-1\n"
        "anchor\tn1\tnote-1\n"
        "anchor\tr_good\tref-2\n"
        "anchor\tc2\tclause-2\n"
        "error\tr_no_target\tKALEIDL_RESOLUTION_ERROR\t"
        'template "see %target" uses %target but the element has no target\n'
        "error\tr_dangling\tKALEIDL_RESOLUTION_ERROR\t"
        'target reference names no labeled element: "ghost"\n'
    )


def test_label_report_accepts_a_bare_element_document(capsys, tmp_path):
    document = read_json(DOCUMENTS / "label-report-tree.json")
    bare = write_json(tmp_path / "bare.json", document["root"])
    status, out, err = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        bare,
    )
    assert status == 0
    assert err == ""
    assert json.loads(out) == read_json(EXPECTED / "label-report.json")


def test_label_report_usage_and_format_errors(capsys, tmp_path):
    status, out, err = run_cli(capsys, "label-report")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl label-report [--catalog FILE] "
        "[--format json|text] [--json] [--compiled] PROFILE DOCUMENT\n"
    )
    status_one, out_one, err_one = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
    )
    assert status_one == 2
    assert out_one == ""
    assert err_one == err
    status_bad, out_bad, err_bad = run_cli(
        capsys,
        "label-report",
        "--format",
        "yaml",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status_bad == 1
    assert out_bad == ""
    assert err_bad == "kaleidl: invalid argument: --format yaml\n"
    status_unknown, out_unknown, err_unknown = run_cli(
        capsys,
        "label-report",
        "--bogus",
        str(PROFILES / "anchors_label_style.yaml"),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status_unknown == 2
    assert out_unknown == ""
    assert err_unknown.startswith("kaleidl: ")


def test_label_report_load_failures_exit_1(capsys, tmp_path):
    missing = tmp_path / "missing.yaml"
    status, out, err = run_cli(
        capsys,
        "label-report",
        str(missing),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")
    assert missing.name in err

    status, out, err = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        str(tmp_path / "missing.json"),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")

    bad_profile = tmp_path / "bad.yaml"
    bad_profile.write_text("not: [valid", encoding="utf-8")
    status, out, err = run_cli(
        capsys,
        "label-report",
        str(bad_profile),
        str(DOCUMENTS / "label-report-tree.json"),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")

    bad_document = tmp_path / "bad-document.json"
    bad_document.write_text("{not json", encoding="utf-8")
    status, out, err = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        str(bad_document),
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")

    not_an_element = write_json(tmp_path / "list.json", ["not", "an element"])
    status, out, err = run_cli(
        capsys,
        "label-report",
        str(PROFILES / "anchors_label_style.yaml"),
        not_an_element,
    )
    assert status == 1
    assert out == ""
    assert err == "kaleidl: a document element is a JSON object with a type\n"


def test_python_dash_m_kaleidl_label_report():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "kaleidl",
            "label-report",
            str(PROFILES / "anchors_label_style.yaml"),
            str(DOCUMENTS / "label-report-tree.json"),
        ],
        capture_output=True,
        text=True,
        cwd=str(VECTORS.parent),
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert json.loads(result.stdout) == read_json(
        EXPECTED / "label-report.json"
    )
