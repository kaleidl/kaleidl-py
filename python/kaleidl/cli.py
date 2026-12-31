"""The ``kaleidl`` command line (kaleidl/kaleidl-py#104): label a
document tree, report the error-tolerant label report, verify the labels
a document carries, print a profile's canonical LML, compile profiles to
the cache form, validate profiles and report the profile lint —
mirroring kaleidl-ruby's ``lib/kaleidl/cli.rb``. Also lists the built-in
profile catalogues (kaleidl/kaleidl-py#113, #121): ``profile list`` and
``init`` expose the convention profile library and the Metanorma flavor
corpus, writing a profile source to start a document family from
instead of writing LML by hand.

Run it as the installed console script (``kaleidl …``) or as
``python -m kaleidl …``; both call :func:`main`, which returns the
process exit status. A profile path ending in ``.yaml`` or ``.yml``
parses as YAML, anything else as LML; a document is JSON in the
testsuite vectors' shape (a ``root`` element, or the bare element,
carrying id, type, context, definition, number, target and children).
"""

import argparse
import dataclasses
import importlib.metadata
import json
import sys
from pathlib import Path

from . import (
    COMPILED_PROFILE_SCHEMA,
    Element,
    Engine,
    KaleidlError,
    convention,
    conventions,
    diagnostics_sarif,
    document_lint_diagnostics,
    flavor,
    flavors,
    lint,
    lint_diagnostics,
    lint_document,
    load_profile,
    load_profile_compiled,
    profile_to_lml,
)

USAGE = """usage: kaleidl <command> [options] [args]

commands:
  label [--catalog FILE] [--format json|text|manifest|jsonld] [--json] [--compiled] PROFILE DOCUMENT
      label the document tree with the profile; prints the labels
      keyed by element id (assignment and reference); manifest adds
      each label's provenance: hierarchical path, sequence_value,
      position and labeller_id; jsonld prints the manifest as the
      kaleidl-label-manifest-jsonld/1 JSON-LD document;
      --compiled reads a compiled profile
  label-report [--catalog FILE] [--format json|text] [--json] [--compiled] PROFILE DOCUMENT
      label the document tree error-tolerantly and print the label
      report: {"labels": {id: {assignment, reference}}, "anchors":
      {id: anchor}, "errors": [{element, code, message}]} as pretty
      JSON, labels and anchors keyed by element id in document order
      and errors (element null when the failure names none) in
      document/plan order; --format text prints one line per item:
      label<TAB>id<TAB>assignment<TAB>reference for each labeled
      element, anchor<TAB>id<TAB>anchor for each anchor, then
      error<TAB>element<TAB>code<TAB>message for each error (element
      empty when null); --compiled reads a compiled profile; exits 0
      even when errors is non-empty
  verify [--labels FILE] [--catalog FILE] [--format text|json] [--json] [--compiled] PROFILE DOCUMENT
      re-label the document and check the labels the document
      carries — each element's "label" (or "kaleidl-assignment" /
      "kaleidl-reference") field, or a {id: label} map given with
      --labels — against the profile; every element whose label
      differs is reported with its expected label and provenance,
      and the command exits 1 on any drift
  compile PROFILE [OUT]
      compile the profile to the cache form (JSON) — loads without
      the grammar; printed to stdout, or written to OUT
  to-lml PROFILE
      print the canonical LML realization of a profile
  validate PROFILE...
      load each profile; the first failure exits 1
  lint [--format text|json|sarif] [--json] [--sarif] PROFILE...
      the profile lint: instances no path from the style reaches,
      contexts no labeller labels in, labellers without a template,
      duplicate labeller ids, sequences shadowing a built-in; one
      finding per line (path, severity, code, instance, message)
      with --format text, a {path: [findings]} JSON object with
      --format json (or --json), the SARIF 2.1.0 log with --format
      sarif (or --sarif); exits 1 on any "error" finding
  diff [--format text|json] [--json] OLD_PROFILE NEW_PROFILE DOCUMENT
      label DOCUMENT under both profiles and report each element
      whose assignment, reference, hierarchical label or anchor
      differs; one line per change (element, field, old, new) with
      --format text, {"changes": [...]} JSON with --format json
  lint-document [--format text|json|sarif] [--json] [--sarif] DOCUMENT
      the document lint: missing element ids, duplicate ids, self
      targets and dangling targets; one line per finding (code,
      severity, element, message) with --format text, a JSON array
      with --format json, the SARIF 2.1.0 log with --format sarif
  profile list [--conventions|--flavors] [--json]
      list the built-in profile catalogues: the convention profile
      library (default, or --conventions) or the Metanorma flavor
      corpus (--flavors), one <id><TAB><title><TAB><description> line
      per entry in catalogue order, or a JSON array of {id, title,
      description} entries with --json
  init <convention> [--format lml|yaml] [--out FILE]
  init --flavor <id> [--format lml|yaml] [--out FILE]
      write a built-in convention or flavor profile's source (the LML
      realization by default, the YAML realization with --format
      yaml) to FILE, or to stdout when --out is omitted
  version
      the package version

A profile path ending in .yaml or .yml parses as YAML, anything else
as LML. A document is JSON in the testsuite vectors' shape: a "root"
element (or the bare element) carrying id, type, context,
definition, number and children.
"""

LABEL_USAGE = (
    "kaleidl label [--catalog FILE] [--format json|text|manifest|jsonld] "
    "[--json] [--compiled] PROFILE DOCUMENT"
)
LABEL_REPORT_USAGE = (
    "kaleidl label-report [--catalog FILE] [--format json|text] "
    "[--json] [--compiled] PROFILE DOCUMENT"
)
VERIFY_USAGE = (
    "kaleidl verify [--labels FILE] [--catalog FILE] "
    "[--format text|json] [--json] [--compiled] PROFILE DOCUMENT"
)
COMPILE_USAGE = "kaleidl compile PROFILE [OUT]"
TO_LML_USAGE = "kaleidl to-lml PROFILE"
VALIDATE_USAGE = "kaleidl validate PROFILE..."
LINT_USAGE = (
    "kaleidl lint [--format text|json|sarif] [--json] [--sarif] PROFILE..."
)
DIFF_USAGE = (
    "kaleidl diff [--format text|json] [--json] "
    "OLD_PROFILE NEW_PROFILE DOCUMENT"
)
LINT_DOCUMENT_USAGE = (
    "kaleidl lint-document [--format text|json|sarif] [--json] [--sarif] "
    "DOCUMENT"
)
PROFILE_LIST_USAGE = (
    "kaleidl profile list [--conventions|--flavors] [--json]"
)
INIT_USAGE = (
    "kaleidl init <convention> [--format lml|yaml] [--out FILE]\n"
    "       kaleidl init --flavor <id> [--format lml|yaml] [--out FILE]"
)


class Failure(Exception):
    """A CLI-level error carrying its exit status (2 for a usage error,
    1 for a failed run, matching the Ruby CLI)."""

    def __init__(self, message: str, status: int = 1):
        super().__init__(message)
        self.status = status


class _Parser(argparse.ArgumentParser):
    """An ArgumentParser whose errors surface as CLI failures rather
    than printing argparse's own message and exiting."""

    def error(self, message):
        raise Failure(message, 2)


def _parser(command: str, usage: str) -> argparse.ArgumentParser:
    return _Parser(
        prog=f"kaleidl {command}",
        usage=usage,
        add_help=True,
        allow_abbrev=False,
    )


def _usage_failure(usage: str) -> Failure:
    return Failure(f"usage: {usage}", 2)


def _output_format(args, default: str, allowed: tuple[str, ...], usage: str):
    """The effective output format: --format, or the --json / --sarif
    convenience flags selecting the format."""
    if args.json and getattr(args, "sarif", False):
        raise _usage_failure(usage)
    if args.json:
        chosen = "json"
    elif getattr(args, "sarif", False):
        chosen = "sarif"
    else:
        chosen = args.format or default
    if chosen not in allowed:
        raise Failure(f"invalid argument: --format {chosen}", 1)
    return chosen


def _json_text(value) -> str:
    """Compact UTF-8 JSON — the shape the Ruby CLI's JSON.generate
    writes."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _read_json(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_profile_arg(path: str, compiled: bool = False):
    """The profile behind a path: the compiled form with --compiled,
    the YAML or LML realization otherwise."""
    if compiled:
        return load_profile_compiled(Path(path).read_text(encoding="utf-8"))
    return load_profile(path)


def _read_document(path: str):
    """The JSON document's root element: a {"root": …} wrapper or the
    bare element."""
    document = _read_json(path)
    if isinstance(document, dict) and "root" in document:
        return document["root"]
    return document


def _build_element(node):
    """The Element tree from a document element in the testsuite
    vectors' shape."""
    if not isinstance(node, dict) or not node.get("type"):
        raise Failure("a document element is a JSON object with a type")
    element = Element(
        type=node["type"],
        id=node.get("id"),
        context=node.get("context"),
        definition=node.get("definition"),
        number=node.get("number"),
        target=node.get("target"),
    )
    for child in node.get("children") or []:
        element.add_child(_build_element(child))
    return element


def _walk_ids(node):
    """The non-empty element ids of a document tree in document order
    (the manifest's key order)."""
    if not isinstance(node, dict):
        return
    node_id = node.get("id")
    if isinstance(node_id, str) and node_id:
        yield node_id
    for child in node.get("children") or []:
        yield from _walk_ids(child)


# --- label ---------------------------------------------------------------


def _label(argv: list[str]) -> int:
    parser = _parser("label", LABEL_USAGE)
    parser.add_argument("--catalog", metavar="FILE")
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--compiled", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if len(args.paths) < 2:
        raise _usage_failure(LABEL_USAGE)
    profile_path, document_path = args.paths[0], args.paths[1]
    fmt = _output_format(
        args, "json", ("json", "text", "manifest", "jsonld"), LABEL_USAGE
    )

    profile = _load_profile_arg(profile_path, args.compiled)
    root = _read_document(document_path)
    catalog = _read_json(args.catalog) if args.catalog else {}
    result = Engine(profile, catalog).label(_build_element(root)).result
    labels = result.labels_by_element_id()
    if fmt == "text":
        for element_id, label in labels.items():
            print(f"{element_id}\t{label.value}\t{label.reference}")
    elif fmt == "manifest":
        out = {}
        for element_id in _walk_ids(root):
            if element_id in labels:
                out[element_id] = labels[element_id].manifest()
        print(_json_text(out))
    elif fmt == "jsonld":
        print(result.manifest_jsonld_json(), end="")
    else:
        print(_json_text({
            element_id: {
                "assignment": label.value,
                "reference": label.reference,
            }
            for element_id, label in labels.items()
        }))
    return 0


# --- label-report ----------------------------------------------------------


def _label_report_dict(report) -> dict:
    """The conformance label report shape (kaleidl/kaleidl-py#125): the
    labels of the elements that rendered and their anchors, keyed by
    element id in document order, and the ordered per-element errors."""
    return {
        "labels": {
            element_id: {
                "assignment": label.value,
                "reference": label.reference,
            }
            for element_id, label in (
                report.result.labels_by_element_id().items()
            )
        },
        "anchors": report.result.anchors_by_element_id(),
        "errors": [error.to_dict() for error in report.errors],
    }


def _label_report(argv: list[str]) -> int:
    """``kaleidl label-report``: error-tolerant labeling
    (kaleidl/kaleidl-py#125) — every element that renders plus the
    per-element failures, as the conformance report shape (pretty JSON
    by default) or one ``kind<TAB>…`` line per item with ``--format
    text``. The report is the result, so the command exits 0 even when
    ``errors`` is non-empty."""
    parser = _parser("label-report", LABEL_REPORT_USAGE)
    parser.add_argument("--catalog", metavar="FILE")
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--compiled", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if len(args.paths) < 2:
        raise _usage_failure(LABEL_REPORT_USAGE)
    profile_path, document_path = args.paths[0], args.paths[1]
    fmt = _output_format(
        args, "json", ("json", "text"), LABEL_REPORT_USAGE
    )

    profile = _load_profile_arg(profile_path, args.compiled)
    root = _read_document(document_path)
    catalog = _read_json(args.catalog) if args.catalog else {}
    report = Engine(profile, catalog).label_report(_build_element(root))
    if fmt == "text":
        for element_id, label in (
            report.result.labels_by_element_id().items()
        ):
            print(
                f"label\t{element_id}\t{label.value}\t{label.reference}"
            )
        for element_id, anchor in (
            report.result.anchors_by_element_id().items()
        ):
            print(f"anchor\t{element_id}\t{anchor}")
        for error in report.errors:
            print("\t".join([
                "error",
                _text_value(error.element),
                error.code,
                error.message,
            ]))
    else:
        print(json.dumps(
            _label_report_dict(report),
            ensure_ascii=False,
            indent=2,
        ))
    return 0


# --- verify --------------------------------------------------------------


def _found_in_tree(node, found: dict) -> dict:
    """The labels a tree carries on its elements: any element's "label"
    (a string, or an {assignment, reference} object) or its
    "kaleidl-assignment" / "kaleidl-reference" fields, keyed by id."""
    if not isinstance(node, dict):
        return found
    node_id = node.get("id")
    record = _found_record(node.get("label"))
    if record is None and (
        "kaleidl-assignment" in node or "kaleidl-reference" in node
    ):
        record = _found_record({
            "assignment": node.get("kaleidl-assignment"),
            "reference": node.get("kaleidl-reference"),
        })
    if record is not None and isinstance(node_id, str) and node_id:
        found[node_id] = record
    for child in node.get("children") or []:
        _found_in_tree(child, found)
    return found


def _found_record(value):
    """One carried label normalized to {"assignment": …, "reference": …}."""
    if isinstance(value, str):
        return {"assignment": value}
    if isinstance(value, dict):
        record = {}
        if "assignment" in value:
            record["assignment"] = value["assignment"]
        if "reference" in value:
            record["reference"] = value["reference"]
        return record or None
    return None


def _found_from_map(mapping) -> dict:
    """A {id => label} map from --labels, each label a string or an
    {assignment, reference} object."""
    if not isinstance(mapping, dict):
        raise Failure("--labels must be a JSON object: element id -> label")
    return {
        element_id: (_found_record(value) or {})
        for element_id, value in mapping.items()
    }


def _verify_entry(kind: str, element_id: str, found_label, expected_label):
    entry = {"id": element_id, "kind": kind, "found": found_label}
    if expected_label is not None:
        manifest = expected_label.manifest()
        entry["expected"] = {
            "assignment": expected_label.value,
            "reference": expected_label.reference,
        }
        entry["provenance"] = {
            key: manifest[key]
            for key in (
                "hierarchical", "sequence_value", "position", "labeller_id",
            )
        }
    else:
        entry["expected"] = None
        entry["provenance"] = None
    return entry


def _compare_label(
    element_id: str,
    found_label,
    expected_label,
    carried: bool,
    drift: list,
) -> None:
    if expected_label is None:
        if carried:
            drift.append(_verify_entry(
                "unexpected", element_id, found_label, None
            ))
    elif not carried:
        drift.append(_verify_entry("missing", element_id, None, expected_label))
    elif (
        found_label.get("assignment") != expected_label.value
        or (
            "reference" in found_label
            and found_label["reference"] != expected_label.reference
        )
    ):
        drift.append(_verify_entry(
            "changed", element_id, found_label, expected_label
        ))


def _verify_drift(root, found: dict, expected: dict) -> list:
    """Every element whose carried label differs from what the profile
    produces: changed (assignment or carried reference differs), missing
    (the profile labels the element, the document carries no label) or
    unexpected (the document carries a label the profile does not give)."""
    drift: list = []
    seen: set[str] = set()
    for element_id in _walk_ids(root):
        if element_id in seen:
            continue
        seen.add(element_id)
        _compare_label(
            element_id,
            found.get(element_id),
            expected.get(element_id),
            element_id in found,
            drift,
        )
    for element_id, found_label in found.items():
        if element_id not in seen:
            drift.append(_verify_entry(
                "unexpected", element_id, found_label, None
            ))
    return drift


def _text_value(value) -> str:
    return "" if value is None else str(value)


def _verify_line(entry: dict) -> str:
    provenance = entry.get("provenance") or {}
    found = entry.get("found") or {}
    expected = entry.get("expected") or {}
    return "\t".join([
        _text_value(entry["kind"]),
        _text_value(entry["id"]),
        "found=" + _text_value(found.get("assignment")),
        "expected=" + _text_value(expected.get("assignment")),
        "found_reference=" + _text_value(found.get("reference")),
        "expected_reference=" + _text_value(expected.get("reference")),
        "labeller=" + _text_value(provenance.get("labeller_id")),
        "hierarchical=" + _text_value(provenance.get("hierarchical")),
        "sequence_value=" + _text_value(provenance.get("sequence_value")),
        "position=" + _text_value(provenance.get("position")),
    ])


def _verify(argv: list[str]) -> int:
    parser = _parser("verify", VERIFY_USAGE)
    parser.add_argument("--labels", metavar="FILE")
    parser.add_argument("--catalog", metavar="FILE")
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--compiled", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if len(args.paths) < 2:
        raise _usage_failure(VERIFY_USAGE)
    profile_path, document_path = args.paths[0], args.paths[1]
    fmt = _output_format(args, "text", ("text", "json"), VERIFY_USAGE)

    profile = _load_profile_arg(profile_path, args.compiled)
    root = _read_document(document_path)
    catalog = _read_json(args.catalog) if args.catalog else {}
    expected = (
        Engine(profile, catalog)
        .label(_build_element(root))
        .result.labels_by_element_id()
    )
    if args.labels:
        found = _found_from_map(_read_json(args.labels))
    else:
        found = _found_in_tree(root, {})
    if not found:
        raise Failure(
            f"no labels found in {document_path} (put label fields on the "
            "elements or pass --labels FILE)"
        )

    drift = _verify_drift(root, found, expected)
    if fmt == "json":
        print(_json_text({
            "ok": not drift,
            "checked": len(found),
            "drift": drift,
        }))
    elif not drift:
        print(f"ok\t{len(found)} labels")
    else:
        for entry in drift:
            print(_verify_line(entry))
        print(f"drift\t{len(drift)} of {len(found)} labels")
    return 0 if not drift else 1


# --- compile / to-lml / validate ------------------------------------------


def _compile(argv: list[str]) -> int:
    parser = _parser("compile", COMPILE_USAGE)
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.paths:
        raise _usage_failure(COMPILE_USAGE)
    profile_path = args.paths[0]
    out_path = args.paths[1] if len(args.paths) > 1 else None

    text = load_profile(profile_path).to_compiled()
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8", newline="\n")
        print(
            f"{out_path}\t{len(text.encode('utf-8'))} bytes\t"
            f"{COMPILED_PROFILE_SCHEMA}"
        )
    else:
        print(text if text.endswith("\n") else text + "\n", end="")
    return 0


def _to_lml(argv: list[str]) -> int:
    parser = _parser("to-lml", TO_LML_USAGE)
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.paths:
        raise _usage_failure(TO_LML_USAGE)

    lml = profile_to_lml(load_profile(args.paths[0]))
    print(lml if lml.endswith("\n") else lml + "\n", end="")
    return 0


def _validate(argv: list[str]) -> int:
    parser = _parser("validate", VALIDATE_USAGE)
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.paths:
        raise _usage_failure(VALIDATE_USAGE)

    status = 0
    for path in args.paths:
        try:
            profile = load_profile(path)
        except KaleidlError as error:
            print(f"kaleidl: {path}: {error}", file=sys.stderr)
            status = 1
        else:
            print(f"ok\t{path}\t{len(profile.instances)} instances")
    return status


# --- lint ----------------------------------------------------------------


def _lint(argv: list[str]) -> int:
    parser = _parser("lint", LINT_USAGE)
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sarif", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.paths:
        raise _usage_failure(LINT_USAGE)
    fmt = _output_format(
        args, "text", ("text", "json", "sarif"), LINT_USAGE
    )

    profiles = {path: load_profile(path) for path in args.paths}
    findings = {
        path: lint(profile) for path, profile in profiles.items()
    }
    if fmt == "sarif":
        all_findings = [
            finding
            for path_findings in findings.values()
            for finding in path_findings
        ]
        sarif = diagnostics_sarif(lint_diagnostics(all_findings))
        print(_json_text(sarif))
    elif fmt == "json":
        print(_json_text({
            path: [dataclasses.asdict(finding) for finding in path_findings]
            for path, path_findings in findings.items()
        }))
    else:
        for path, path_findings in findings.items():
            if not path_findings:
                print(f"{path}\tok\t0 findings")
            else:
                for finding in path_findings:
                    print(
                        f"{path}\t{finding.severity}\t{finding.code}\t"
                        f"{finding.instance or ''}\t{finding.message}"
                    )
    has_error = any(
        finding.severity == "error"
        for path_findings in findings.values()
        for finding in path_findings
    )
    return 1 if has_error else 0


# --- diff ----------------------------------------------------------------


def _diff_value(label, anchors: dict, element_id: str, field: str):
    """One compared field of an element id under a profile: None when
    the element is not labeled under that profile (or has no anchor for
    the anchor field)."""
    if field == "anchor":
        return anchors.get(element_id)
    if label is None:
        return None
    if field == "assignment":
        return label.value
    if field == "reference":
        return label.reference
    return label.hierarchical


def _diff(argv: list[str]) -> int:
    parser = _parser("diff", DIFF_USAGE)
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if len(args.paths) < 3:
        raise _usage_failure(DIFF_USAGE)
    old_path, new_path, document_path = args.paths[:3]
    fmt = _output_format(args, "text", ("text", "json"), DIFF_USAGE)

    old_profile = load_profile(old_path)
    new_profile = load_profile(new_path)
    document = _read_document(document_path)
    old_engine = Engine(old_profile).label(_build_element(document))
    new_engine = Engine(new_profile).label(_build_element(document))
    old_labels = old_engine.result.labels_by_element_id()
    new_labels = new_engine.result.labels_by_element_id()
    old_anchors = old_engine.result.anchors_by_element_id()
    new_anchors = new_engine.result.anchors_by_element_id()

    order = list(new_labels) + [
        element_id for element_id in old_labels
        if element_id not in new_labels
    ]
    changes = []
    for element_id in order:
        old_label = old_labels.get(element_id)
        new_label = new_labels.get(element_id)
        for field in ("assignment", "reference", "hierarchical", "anchor"):
            old_value = _diff_value(
                old_label, old_anchors, element_id, field
            )
            new_value = _diff_value(
                new_label, new_anchors, element_id, field
            )
            if old_value != new_value:
                changes.append({
                    "element": element_id,
                    "field": field,
                    "old": old_value,
                    "new": new_value,
                })
    if fmt == "json":
        print(_json_text({"changes": changes}))
    else:
        for change in changes:
            print("\t".join([
                change["element"],
                change["field"],
                _text_value(change["old"]),
                _text_value(change["new"]),
            ]))
    return 0


# --- lint-document -------------------------------------------------------


def _lint_document(argv: list[str]) -> int:
    parser = _parser("lint-document", LINT_DOCUMENT_USAGE)
    parser.add_argument("--format")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sarif", action="store_true")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.paths:
        raise _usage_failure(LINT_DOCUMENT_USAGE)
    fmt = _output_format(
        args, "text", ("text", "json", "sarif"), LINT_DOCUMENT_USAGE
    )

    root = _build_element(_read_document(args.paths[0]))
    findings = lint_document(root)
    if fmt == "sarif":
        print(_json_text(
            diagnostics_sarif(document_lint_diagnostics(findings))
        ))
    elif fmt == "json":
        print(_json_text([finding.to_dict() for finding in findings]))
    else:
        for finding in findings:
            print("\t".join([
                finding.code,
                finding.severity,
                _text_value(finding.element),
                finding.message,
            ]))
    return 0


# --- profile list / init ---------------------------------------------------


def _profile(argv: list[str]) -> int:
    subcommand = argv[0] if argv else None
    rest = argv[1:]
    if subcommand == "list":
        return _profile_list(rest)
    if subcommand in ("help", "--help", "-h"):
        sys.stdout.write(f"usage: {PROFILE_LIST_USAGE}\n")
        return 0
    if subcommand is None:
        raise _usage_failure(PROFILE_LIST_USAGE)
    raise Failure(
        f"unknown profile command {subcommand!r} (see `kaleidl help`)", 2
    )


def _profile_list(argv: list[str]) -> int:
    """``kaleidl profile list``: the convention profile library (the
    default, or ``--conventions``) or the Metanorma flavor corpus
    (``--flavors``) in catalogue order — one
    ``<id><TAB><title><TAB><description>`` line each, or a JSON array
    of ``{id, title, description}`` entries with ``--json``."""
    parser = _parser("profile list", PROFILE_LIST_USAGE)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--conventions", action="store_true")
    parser.add_argument("--flavors", action="store_true")
    parser.add_argument("extra", nargs="*", metavar="ARG")
    args = parser.parse_args(argv)
    if args.extra:
        raise _usage_failure(PROFILE_LIST_USAGE)
    if args.conventions and args.flavors:
        raise Failure(
            "--conventions and --flavors are mutually exclusive", 2
        )
    entries = flavors() if args.flavors else conventions()
    if args.json:
        print(_json_text([entry.to_dict() for entry in entries]))
    else:
        for entry in entries:
            print(
                "\t".join([
                    entry.id,
                    _catalogue_field(entry.title),
                    _catalogue_field(entry.description),
                ])
            )
    return 0


def _catalogue_field(text: str) -> str:
    """One catalogue field rendered for a text listing: whitespace runs
    (the flavor definitions are multi-line) collapsed to single spaces
    so every entry stays on one tab-separated line."""
    return " ".join(text.split())


def _init(argv: list[str]) -> int:
    """``kaleidl init``: write a convention's (positionally) or a
    Metanorma flavor's (``--flavor ID``) profile source — the LML
    realization by default, the YAML realization with ``--format
    yaml`` — to ``--out FILE``, or to stdout."""
    parser = _parser("init", INIT_USAGE)
    parser.add_argument("--format")
    parser.add_argument("--out", metavar="FILE")
    parser.add_argument("--flavor", metavar="ID")
    parser.add_argument("paths", nargs="*", metavar="CONVENTION")
    args = parser.parse_args(argv)
    if args.flavor is not None:
        if args.paths:
            raise Failure(
                "init takes either a convention argument or --flavor, "
                "not both",
                2,
            )
    elif len(args.paths) != 1:
        raise _usage_failure(INIT_USAGE)
    fmt = args.format if args.format is not None else "lml"
    if fmt not in ("lml", "yaml"):
        raise Failure(
            f"usage: {INIT_USAGE} (invalid argument: --format {fmt})", 2
        )
    if args.flavor is not None:
        entry = flavor(args.flavor)
        if entry is None:
            valid = ", ".join(item.id for item in flavors())
            raise Failure(
                f"unknown flavor {args.flavor!r} (valid: {valid})", 2
            )
    else:
        convention_id = args.paths[0]
        entry = convention(convention_id)
        if entry is None:
            valid = ", ".join(item.id for item in conventions())
            raise Failure(
                f"unknown convention {convention_id!r} (valid: {valid})", 2
            )
    source = entry.yaml if fmt == "yaml" else entry.lml
    if args.out:
        Path(args.out).write_text(source, encoding="utf-8", newline="\n")
    else:
        print(source if source.endswith("\n") else source + "\n", end="")
    return 0


# --- version / dispatch -----------------------------------------------------


def _package_version() -> str:
    try:
        return importlib.metadata.version("kaleidl")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _version() -> int:
    print(f"kaleidl {_package_version()}")
    return 0


def _emit_error(message: str) -> None:
    print(f"kaleidl: {message}", file=sys.stderr)


def run(argv: list[str]) -> int:
    """Runs the command line and returns the process exit status."""
    command = argv[0] if argv else None
    rest = argv[1:]
    try:
        if command == "label":
            return _label(rest)
        if command == "label-report":
            return _label_report(rest)
        if command == "verify":
            return _verify(rest)
        if command == "compile":
            return _compile(rest)
        if command == "to-lml":
            return _to_lml(rest)
        if command == "validate":
            return _validate(rest)
        if command == "lint":
            return _lint(rest)
        if command == "diff":
            return _diff(rest)
        if command == "lint-document":
            return _lint_document(rest)
        if command == "profile":
            return _profile(rest)
        if command == "init":
            return _init(rest)
        if command in ("version", "--version", "-v"):
            return _version()
        if command in ("help", "--help", "-h"):
            sys.stdout.write(USAGE)
            return 0
        if command is None:
            raise Failure("no command given (see `kaleidl help`)", 2)
        raise Failure(
            f"unknown command {command!r} (see `kaleidl help`)", 2
        )
    except Failure as failure:
        _emit_error(str(failure))
        return failure.status
    except SystemExit as exit_:  # argparse --help
        return int(exit_.code or 0)
    except (KaleidlError, json.JSONDecodeError, OSError) as error:
        _emit_error(str(error))
        return 1


def main(argv: list[str] | None = None) -> int:
    """Runs the ``kaleidl`` command line and returns the process exit
    status; the console script and ``python -m kaleidl`` call this."""
    return run(list(sys.argv[1:] if argv is None else argv))
