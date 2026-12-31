"""Precono (P4): diagnostics as API data and declared channels
(kaleidl/kaleidl-py#100), and the 0.1.2 additions — data
classification, machine-applicable lint fixes and the SARIF
projection (kaleidl/kaleidl-py#103).

A Kaleidl failure is a ``precono.Diagnostic`` value carrying a stable
``KALEIDL_*`` code declared by the ``kaleidl`` profile fragment
(``kaleidl.precono_profile()`` / ``diagnostic_for(error)`` /
``error.diagnostic``); lint findings map to their ``KALEIDL_*`` codes
via ``lint_diagnostics``. Telemetry goes only to the declared channels
of that fragment (``kaleidl.profile``) through the installed channel
handler — a ``NullHandler`` by default, so the library prints nothing.
"""

import re
from pathlib import Path

import precono
import pytest

import kaleidl
from kaleidl import (
    DOCUMENT_LINT_CODES,
    ChannelLogger,
    DocumentFinding,
    Element,
    KaleidlError,
    LabelError,
    LmlError,
    NullHandler,
    ParseError,
    ProfileLoader,
    ResolutionError,
    SequenceExhaustedError,
    diagnostic_for,
    diagnostic_for_document_finding,
    diagnostic_for_finding,
    diagnostic_for_label_error,
    diagnostics_sarif,
    document_lint_diagnostics,
    lint,
    lint_diagnostics,
    lint_document,
    lint_sarif,
    load_lml,
    load_profile,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

CODES = (
    "KALEIDL_ERROR",
    "KALEIDL_PARSE_ERROR",
    "KALEIDL_RESOLUTION_ERROR",
    "KALEIDL_SEQUENCE_EXHAUSTED",
    "KALEIDL_UNREACHABLE_INSTANCE",
    "KALEIDL_CONTEXT_WITHOUT_LABELLER",
    "KALEIDL_LABELLER_WITHOUT_TEMPLATE",
    "KALEIDL_DUPLICATE_LABELLER_ID",
    "KALEIDL_SEQUENCE_SHADOWS_BUILTIN",
    "KALEIDL_MISSING_ELEMENT_ID",
    "KALEIDL_DUPLICATE_ELEMENT_ID",
    "KALEIDL_SELF_TARGET",
    "KALEIDL_DANGLING_TARGET",
)

DEFAULT_SEVERITIES = {
    "KALEIDL_ERROR": "error",
    "KALEIDL_PARSE_ERROR": "error",
    "KALEIDL_RESOLUTION_ERROR": "error",
    "KALEIDL_SEQUENCE_EXHAUSTED": "error",
    "KALEIDL_UNREACHABLE_INSTANCE": "warning",
    "KALEIDL_CONTEXT_WITHOUT_LABELLER": "warning",
    "KALEIDL_LABELLER_WITHOUT_TEMPLATE": "warning",
    "KALEIDL_DUPLICATE_LABELLER_ID": "warning",
    "KALEIDL_SEQUENCE_SHADOWS_BUILTIN": "warning",
    "KALEIDL_MISSING_ELEMENT_ID": "warning",
    "KALEIDL_DUPLICATE_ELEMENT_ID": "error",
    "KALEIDL_SELF_TARGET": "error",
    "KALEIDL_DANGLING_TARGET": "error",
}

# A profile with one instance of every lint finding (the same shape the
# core's tests/lint.rs uses).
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

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class RecordingHandler:
    """A real channel sink: records every precono.LogEvent it receives."""

    def __init__(self):
        self.events = []

    def handle(self, event):
        self.events.append(event)


@pytest.fixture(autouse=True)
def _restore_channel_handler():
    previous = kaleidl.channel_handler
    yield
    kaleidl.set_channel_handler(previous)


def test_the_profile_fragment_validates_and_declares_the_codes_and_channel():
    profile = kaleidl.precono_profile()
    assert precono.validate_profile(profile) == []
    assert precono.validate_profile(kaleidl.PRECONO_PROFILE) == []
    assert profile == kaleidl.PRECONO_PROFILE
    assert profile["source"] == "kaleidl"
    assert profile["profile"] == "kaleidl"
    assert profile["schema_version"] == precono.SCHEMA_VERSION
    assert set(profile["codes"]) == set(CODES)
    for code, entry in profile["codes"].items():
        assert entry["source"] == "kaleidl"
        assert entry["default_severity"] == DEFAULT_SEVERITIES[code]
    assert kaleidl.precono_channels() == profile["channels"]
    assert [channel["name"] for channel in profile["channels"]] == [
        "kaleidl.profile"
    ]
    channel = profile["channels"][0]
    assert channel["level"] == "debug"
    assert channel["source"] == "kaleidl"
    assert channel["classification"] == "internal"
    assert precono.validate("channel", channel) == []

    registry = precono.Registry([profile])
    assert registry.sources() == ["kaleidl"]
    assert set(registry.codes()) == set(CODES)
    assert registry.channels() == profile["channels"]


def test_the_profile_fragment_declares_classified_extensions():
    profile = kaleidl.precono_profile()
    extensions = profile["extensions"]
    assert set(extensions) == {
        "kaleidl.instance", "kaleidl.element", "kaleidl.path",
    }
    assert extensions["kaleidl.instance"] == {
        "type": "string",
        "description": (
            "Profile instance name involved in the diagnostic, e.g. a "
            "lint finding's instance."
        ),
        "applies_to": ["Diagnostic"],
        "classification": "public",
    }
    assert extensions["kaleidl.element"] == {
        "type": "string",
        "description": (
            "Content element id involved in the diagnostic, e.g. a "
            "document-lint finding's or label error's element."
        ),
        "applies_to": ["Diagnostic"],
        "classification": "public",
    }
    assert extensions["kaleidl.path"] == {
        "type": "string",
        "description": "Profile file path involved in the diagnostic or event.",
        "applies_to": ["Diagnostic", "LogEvent"],
        "classification": "internal",
    }
    for key, declaration in extensions.items():
        assert key.startswith("kaleidl.")
        assert precono.validate_profile(
            {**profile, "extensions": {key: declaration}}
        ) == []


def test_the_exposed_profile_is_a_copy_the_host_cannot_corrupt():
    profile = kaleidl.precono_profile()
    profile["codes"].pop("KALEIDL_ERROR")
    profile["channels"].clear()
    profile["extensions"].clear()
    assert set(kaleidl.PRECONO_PROFILE["codes"]) == set(CODES)
    assert [c["name"] for c in kaleidl.PRECONO_CHANNELS] == ["kaleidl.profile"]
    assert set(kaleidl.PRECONO_PROFILE["extensions"]) == {
        "kaleidl.instance",
        "kaleidl.element",
        "kaleidl.path",
    }
    assert precono.validate_profile(kaleidl.precono_profile()) == []


@pytest.mark.parametrize(
    "error_class,code",
    [
        (KaleidlError, "KALEIDL_ERROR"),
        (ParseError, "KALEIDL_PARSE_ERROR"),
        (ResolutionError, "KALEIDL_RESOLUTION_ERROR"),
        (SequenceExhaustedError, "KALEIDL_SEQUENCE_EXHAUSTED"),
        (LmlError, "KALEIDL_PARSE_ERROR"),
    ],
)
def test_maps_each_error_class_to_its_kaleidl_diagnostic(error_class, code):
    error = error_class("something went wrong")
    diagnostic = error.diagnostic
    assert isinstance(diagnostic, precono.Diagnostic)
    assert diagnostic.code == code
    assert diagnostic.severity == "error"
    assert diagnostic.source == "kaleidl"
    assert diagnostic.message == "something went wrong"
    assert diagnostic.classification == "public"
    assert diagnostic.fix is None
    assert diagnostic_for(error) == diagnostic
    payload = diagnostic.to_dict()
    assert precono.validate("diagnostic", payload) == []
    registry = precono.Registry([kaleidl.precono_profile()])
    assert registry.validate("diagnostic", payload) == []


def test_a_yaml_load_failure_maps_to_a_diagnostic_through_the_api():
    with pytest.raises(ParseError) as excinfo:
        ProfileLoader.load_yaml("not: [valid")
    diagnostic = excinfo.value.diagnostic
    assert diagnostic.code == "KALEIDL_PARSE_ERROR"
    assert diagnostic.message == str(excinfo.value)
    payload = diagnostic.to_dict()
    assert precono.validate("diagnostic", payload) == []
    registry = precono.Registry([kaleidl.precono_profile()])
    assert registry.validate("diagnostic", payload) == []


def test_an_lml_load_failure_maps_to_a_diagnostic_through_the_api():
    with pytest.raises(LmlError) as excinfo:
        load_lml('instance "Doc" {\n  name = "document"\n}')
    diagnostic = excinfo.value.diagnostic
    assert diagnostic.code == "KALEIDL_PARSE_ERROR"
    assert diagnostic.message == str(excinfo.value)
    assert precono.validate("diagnostic", diagnostic.to_dict()) == []


@pytest.mark.parametrize(
    "profile_name",
    ["iso_iec_label_style.lml", "iso_iec_label_style.yaml"],
)
def test_emits_profile_load_telemetry_on_the_declared_channel(profile_name):
    handler = RecordingHandler()
    kaleidl.set_channel_handler(handler)
    path = VECTORS / "profiles" / profile_name
    load_profile(path)

    assert len(handler.events) == 1
    event = handler.events[0]
    assert isinstance(event, precono.LogEvent)
    assert event.channel == "kaleidl.profile"
    assert event.level == "debug"
    assert event.message == "profile loaded"
    assert event.attributes == {"path": str(path)}
    assert event.classification == "internal"
    assert TIMESTAMP.match(event.timestamp)
    payload = event.to_dict()
    assert precono.validate("log_event", payload) == []
    registry = precono.Registry([kaleidl.precono_profile()])
    assert registry.validate("log_event", payload) == []


def test_a_load_failure_emits_no_profile_event(tmp_path):
    handler = RecordingHandler()
    kaleidl.set_channel_handler(handler)
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: [valid", encoding="utf-8")
    with pytest.raises(ParseError):
        load_profile(bad)
    assert handler.events == []


def test_drops_telemetry_by_default_and_filters_by_declared_level():
    assert isinstance(kaleidl.channel_handler, NullHandler)
    assert isinstance(kaleidl.log("kaleidl.profile", "debug", "loaded"),
                      precono.LogEvent)
    assert kaleidl.log("kaleidl.profile", "trace", "below the level") is None
    assert kaleidl.log("other.channel", "debug", "undeclared") is None
    assert kaleidl.log("kaleidl.profile", "noisy", "unknown level") is None

    handler = RecordingHandler()
    kaleidl.set_channel_handler(handler)
    assert kaleidl.log("kaleidl.profile", "debug", "delivered") is not None
    assert kaleidl.log("kaleidl.profile", "trace", "dropped") is None
    assert kaleidl.log("other.channel", "debug", "dropped") is None
    assert [(event.channel, event.level) for event in handler.events] == [
        ("kaleidl.profile", "debug")
    ]


def test_a_host_installs_a_handler_by_assignment_or_scoped_helper():
    handler = RecordingHandler()
    kaleidl.channel_handler = handler
    assert kaleidl.log("kaleidl.profile", "info", "by assignment") is not None
    assert len(handler.events) == 1

    other = RecordingHandler()
    with kaleidl.with_channel_handler(other) as installed:
        assert installed is other
        assert kaleidl.log("kaleidl.profile", "debug", "scoped") is not None
    assert len(other.events) == 1
    assert len(handler.events) == 1
    assert kaleidl.channel_handler is handler

    kaleidl.set_channel_handler(None)
    assert isinstance(kaleidl.channel_handler, NullHandler)


def test_the_channel_logger_exposes_the_declared_channels():
    handler = RecordingHandler()
    logger = ChannelLogger(kaleidl.PRECONO_CHANNELS, handler)
    assert logger.channel_names == ["kaleidl.profile"]
    assert logger.handler is handler
    event = logger.emit("kaleidl.profile", "debug", "direct")
    assert isinstance(event, precono.LogEvent)
    assert handler.events == [event]
    assert ChannelLogger(kaleidl.PRECONO_CHANNELS, None).handler is (
        kaleidl.NULL_HANDLER
    )


def test_the_library_prints_nothing_by_default(capsys):
    assert isinstance(kaleidl.channel_handler, NullHandler)
    load_profile(VECTORS / "profiles" / "iso_iec_label_style.lml")
    kaleidl.log("kaleidl.profile", "debug", "loaded")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def _smelly_profile():
    return ProfileLoader.load_yaml(SMELLY)


def test_lint_findings_map_to_their_declared_codes():
    profile = _smelly_profile()
    findings = lint(profile)
    diagnostics = lint_diagnostics(profile)
    assert len(findings) == len(diagnostics) == 7
    assert [diagnostic.code for diagnostic in diagnostics] == [
        "KALEIDL_LABELLER_WITHOUT_TEMPLATE",
        "KALEIDL_SEQUENCE_SHADOWS_BUILTIN",
        "KALEIDL_CONTEXT_WITHOUT_LABELLER",
        "KALEIDL_UNREACHABLE_INSTANCE",
        "KALEIDL_UNREACHABLE_INSTANCE",
        "KALEIDL_DUPLICATE_LABELLER_ID",
        "KALEIDL_UNREACHABLE_INSTANCE",
    ]
    registry = precono.Registry([kaleidl.precono_profile()])
    for finding, diagnostic in zip(findings, diagnostics):
        assert diagnostic.code == kaleidl.LINT_CODES[finding.code]
        assert diagnostic.severity == finding.severity
        assert diagnostic.message == finding.message
        assert diagnostic.source == "kaleidl"
        assert diagnostic.classification == "public"
        assert diagnostic.metadata == {"kaleidl.instance": finding.instance}
        assert diagnostic == finding.diagnostic
        assert diagnostic == diagnostic_for_finding(finding)
        payload = diagnostic.to_dict()
        assert precono.validate("diagnostic", payload) == []
        assert registry.validate("diagnostic", payload) == []
        assert precono.Diagnostic.from_dict(payload) == diagnostic
    # lint_diagnostics takes the findings list as well as the profile.
    assert lint_diagnostics(findings) == diagnostics


def test_diagnostics_and_events_carry_consistent_classification():
    # Failures carry no profile path: public.
    for error_class in (
        KaleidlError,
        ParseError,
        ResolutionError,
        SequenceExhaustedError,
        LmlError,
    ):
        diagnostic = diagnostic_for(error_class("something went wrong"))
        assert diagnostic.classification == "public"
        assert precono.validate("diagnostic", diagnostic.to_dict()) == []
    # Lint findings carry only kaleidl.instance (public).
    diagnostics = lint_diagnostics(_smelly_profile())
    assert diagnostics
    assert all(
        diagnostic.classification == "public" for diagnostic in diagnostics
    )

    # Channel events carry the declared channel classification: the
    # profile path is internal, whether the event names it through the
    # `path` attribute or the declared `kaleidl.path` extension.
    handler = RecordingHandler()
    logger = ChannelLogger(kaleidl.PRECONO_CHANNELS, handler)
    event = logger.emit("kaleidl.profile", "info", "loaded", {"path": "p.lml"})
    assert event.classification == "internal"
    structural = logger.emit(
        "kaleidl.profile", "warn", "profile path", {"kaleidl.path": "p.lml"}
    )
    assert structural.classification == "internal"
    # A public extension key never lowers the channel's internal floor.
    instance_event = logger.emit(
        "kaleidl.profile", "info", "instance", {"kaleidl.instance": "X"}
    )
    assert instance_event.classification == "internal"
    # On a public channel a classified extension still sets the label.
    public = ChannelLogger(
        [{
            "name": "kaleidl.profile",
            "level": "debug",
            "source": "kaleidl",
            "classification": "public",
        }],
        handler,
    )
    public_instance = public.emit(
        "kaleidl.profile", "info", "instance", {"kaleidl.instance": "X"}
    )
    assert public_instance.classification == "public"
    public_path = public.emit(
        "kaleidl.profile", "info", "path", {"kaleidl.path": "p.lml"}
    )
    assert public_path.classification == "internal"

    registry = precono.Registry([kaleidl.precono_profile()])
    for emitted in (event, structural, instance_event, public_instance, public_path):
        payload = emitted.to_dict()
        assert precono.validate("log_event", payload) == []
        assert registry.validate("log_event", payload) == []


def test_unreachable_instance_findings_carry_a_safe_delete_fix():
    profile = _smelly_profile()
    unreachable_instances = []
    for finding in lint(profile):
        diagnostic = finding.diagnostic
        if finding.code == "unreachable_instance":
            instance = finding.instance
            assert instance is not None
            unreachable_instances.append(instance)
            fix = diagnostic.fix
            assert fix is not None
            assert fix["applicability"] == "safe"
            assert 0.0 <= fix["confidence"] <= 1.0
            assert fix["rationale"]
            assert len(fix["edits"]) == 1
            edit = fix["edits"][0]
            assert edit["location"] == {"symbol": instance}
            assert precono.validate("location", edit["location"]) == []
            assert "replacement" not in edit, "the edit deletes the instance"
            assert any("://" in link for link in fix["links"])
            # The fix round-trips through the SDK's validated constructor.
            round_tripped = precono.Diagnostic.from_dict(diagnostic.to_dict())
            assert round_tripped.fix == fix
        else:
            assert diagnostic.fix is None, (
                f"{finding.code} has no machine-applicable fix"
            )
    assert unreachable_instances == [
        "EmptyContext",
        "dead_labeller",
        "other_labeller",
    ]


def test_lint_sarif_projects_the_sdk_sarif_document():
    profile = _smelly_profile()
    findings = lint(profile)
    diagnostics = lint_diagnostics(profile)
    sarif = lint_sarif(profile)
    assert diagnostics_sarif(diagnostics) == sarif
    assert sarif == precono.to_sarif(
        {"diagnostics": [diagnostic.to_dict() for diagnostic in diagnostics]}
    )

    assert sarif["version"] == "2.1.0"
    assert "sarif" in sarif["$schema"]
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "precono"
    rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    for expected in (
        "KALEIDL_UNREACHABLE_INSTANCE",
        "KALEIDL_CONTEXT_WITHOUT_LABELLER",
        "KALEIDL_LABELLER_WITHOUT_TEMPLATE",
        "KALEIDL_DUPLICATE_LABELLER_ID",
        "KALEIDL_SEQUENCE_SHADOWS_BUILTIN",
    ):
        assert expected in rule_ids, f"{expected} in {rule_ids!r}"
    results = run["results"]
    assert len(results) == len(findings) == 7
    assert results[0]["ruleId"] == "KALEIDL_LABELLER_WITHOUT_TEMPLATE"
    assert results[0]["level"] == "error"
    warnings = [
        result for result in results
        if result["ruleId"] == "KALEIDL_UNREACHABLE_INSTANCE"
    ]
    assert len(warnings) == 3
    assert all(result["level"] == "warning" for result in warnings)


# --- document lint and label errors (kaleidl/kaleidl-rs#136) ---------------


def test_document_lint_codes_map_to_their_declared_precono_codes():
    assert DOCUMENT_LINT_CODES == {
        "missing_element_id": "KALEIDL_MISSING_ELEMENT_ID",
        "duplicate_element_id": "KALEIDL_DUPLICATE_ELEMENT_ID",
        "self_target": "KALEIDL_SELF_TARGET",
        "dangling_target": "KALEIDL_DANGLING_TARGET",
    }
    profile = kaleidl.precono_profile()
    for code in DOCUMENT_LINT_CODES.values():
        assert code in profile["codes"]
    assert profile["extensions"]["kaleidl.element"] == {
        "type": "string",
        "description": (
            "Content element id involved in the diagnostic, e.g. a "
            "document-lint finding's or label error's element."
        ),
        "applies_to": ["Diagnostic"],
        "classification": "public",
    }


def test_document_lint_findings_map_to_diagnostics():
    tree = Element(
        type="document",
        id=None,
        target="absent",
        children=[
            Element(type="clause", id="a", target="a"),
            Element(type="clause", id="a", target="gone"),
        ],
    )
    findings = lint_document(tree)
    diagnostics = document_lint_diagnostics(findings)
    assert len(diagnostics) == len(findings) == 5
    assert [diagnostic.code for diagnostic in diagnostics] == [
        "KALEIDL_MISSING_ELEMENT_ID",
        "KALEIDL_DANGLING_TARGET",
        "KALEIDL_SELF_TARGET",
        "KALEIDL_DUPLICATE_ELEMENT_ID",
        "KALEIDL_DANGLING_TARGET",
    ]
    assert document_lint_diagnostics(tree) == diagnostics
    registry = precono.Registry([kaleidl.precono_profile()])
    for finding, diagnostic in zip(findings, diagnostics):
        assert diagnostic.code == DOCUMENT_LINT_CODES[finding.code]
        assert diagnostic.severity == finding.severity
        assert diagnostic.message == finding.message
        assert diagnostic.source == "kaleidl"
        assert diagnostic.classification == "public"
        assert diagnostic.fix is None
        if finding.element is None:
            assert diagnostic.metadata is None
        else:
            assert diagnostic.metadata == {
                "kaleidl.element": finding.element
            }
        assert diagnostic == finding.diagnostic
        assert diagnostic == diagnostic_for_document_finding(finding)
        payload = diagnostic.to_dict()
        assert precono.validate("diagnostic", payload) == []
        assert registry.validate("diagnostic", payload) == []
        assert precono.Diagnostic.from_dict(payload) == diagnostic


def test_document_lint_sarif_projects_through_the_existing_sarif_helper():
    tree = Element(
        type="document", id="doc",
        children=[
            Element(type="clause", id=None),
            Element(type="clause", id="a", target="a"),
        ],
    )
    findings = lint_document(tree)
    sarif = diagnostics_sarif(document_lint_diagnostics(findings))
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    assert set(rule_ids) == {
        "KALEIDL_MISSING_ELEMENT_ID",
        "KALEIDL_SELF_TARGET",
    }
    assert len(run["results"]) == len(findings) == 2
    assert run["results"][0]["ruleId"] == "KALEIDL_MISSING_ELEMENT_ID"
    assert run["results"][0]["level"] == "warning"
    assert run["results"][1]["ruleId"] == "KALEIDL_SELF_TARGET"
    assert run["results"][1]["level"] == "error"


def test_label_errors_map_to_diagnostics():
    with_element = LabelError(
        element="c1",
        code="KALEIDL_RESOLUTION_ERROR",
        message="target reference names no labeled element: \"absent\"",
    )
    diagnostic = with_element.diagnostic()
    assert diagnostic.code == "KALEIDL_RESOLUTION_ERROR"
    assert diagnostic.severity == "error"
    assert diagnostic.message == with_element.message
    assert diagnostic.source == "kaleidl"
    assert diagnostic.classification == "public"
    assert diagnostic.metadata == {"kaleidl.element": "c1"}
    assert diagnostic.fix is None
    assert diagnostic == diagnostic_for_label_error(with_element)
    registry = precono.Registry([kaleidl.precono_profile()])
    for candidate in (with_element, LabelError(
        element=None,
        code="KALEIDL_SEQUENCE_EXHAUSTED",
        message="sequence exhausted at position 2 (expansion_rule none)",
    )):
        payload = candidate.diagnostic().to_dict()
        assert precono.validate("diagnostic", payload) == []
        assert registry.validate("diagnostic", payload) == []
        assert precono.Diagnostic.from_dict(payload) == candidate.diagnostic()
    assert LabelError(
        element=None, code="KALEIDL_ERROR", message="boom"
    ).diagnostic().metadata is None
