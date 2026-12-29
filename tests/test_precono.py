"""Precono (P4): diagnostics as API data and declared channels
(kaleidl/kaleidl-py#100).

A Kaleidl failure is a ``precono.Diagnostic`` value carrying a stable
``KALEIDL_*`` code declared by the ``kaleidl`` profile fragment
(``kaleidl.precono_profile()`` / ``diagnostic_for(error)`` /
``error.diagnostic``). Telemetry goes only to the declared channels of
that fragment (``kaleidl.profile``) through the installed channel
handler — a ``NullHandler`` by default, so the library prints nothing.
"""

import re
from pathlib import Path

import precono
import pytest

import kaleidl
from kaleidl import (
    ChannelLogger,
    KaleidlError,
    LmlError,
    NullHandler,
    ParseError,
    ProfileLoader,
    ResolutionError,
    SequenceExhaustedError,
    diagnostic_for,
    load_lml,
    load_profile,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"

CODES = (
    "KALEIDL_ERROR",
    "KALEIDL_PARSE_ERROR",
    "KALEIDL_RESOLUTION_ERROR",
    "KALEIDL_SEQUENCE_EXHAUSTED",
)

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
    for entry in profile["codes"].values():
        assert entry["source"] == "kaleidl"
        assert entry["default_severity"] == "error"
    assert kaleidl.precono_channels() == profile["channels"]
    assert [channel["name"] for channel in profile["channels"]] == [
        "kaleidl.profile"
    ]
    channel = profile["channels"][0]
    assert channel["level"] == "debug"
    assert channel["source"] == "kaleidl"
    assert precono.validate("channel", channel) == []

    registry = precono.Registry([profile])
    assert registry.sources() == ["kaleidl"]
    assert set(registry.codes()) == set(CODES)
    assert registry.channels() == profile["channels"]


def test_the_exposed_profile_is_a_copy_the_host_cannot_corrupt():
    profile = kaleidl.precono_profile()
    profile["codes"].pop("KALEIDL_ERROR")
    profile["channels"].clear()
    assert set(kaleidl.PRECONO_PROFILE["codes"]) == set(CODES)
    assert [c["name"] for c in kaleidl.PRECONO_CHANNELS] == ["kaleidl.profile"]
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
