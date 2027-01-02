"""kaleidl: MN 112 labeling engine (Python port of the Ruby kaleidl reference).

Conformance contract: kaleidl/kaleidl-testsuite. Faithful port of
Kaleidl::Runtime::Engine: the element's label resolves through the
association chain (declared context first, then ancestors nearest-first;
contexts that bind no labeller for the type are skipped — they scope but
do not label), counters are scoped by the declaring carrier element and
restart per hierarchical scope, %pn chains through the labeller parent
tree with an element-type fallback, and templates render %n, %pn,
%parent, %self with {key} vocabulary tokens resolved through the host
labels dictionary and the English default vocabulary. An element's
optional `target` (kaleidl/kaleidl-rs#103) names another element of the
same content tree whose rendered label a template reads through the
`%target`, `%target_assignment`, `%target_h` and `%target_parent`
placeholders; the markers resolve after the whole walk, so forward
references and chains work alike.

Backends: the pure-Python engine below is the reference implementation
and the always-available fallback. When this distribution's own PyO3
extension is built (kaleidl._native — the Rust kaleidl engine of
kaleidl/kaleidl-rs, compiled by maturin when the kaleidl wheel is
built), the YAML profile loader and the engine delegate to it and
rebuild this port's own Label/Result objects from the returned
plain-data maps — the public surface is identical either way, guarded
by tests/test_native.py. The LML profile loader (including `import`
resolution) stays pure Python on both backends so the module semantics
and error messages are identical. The NATIVE flag records which backend
serves the run; an unbuilt source checkout or KALEIDL_PURE=1 forces the
pure-Python engine.

Public surface mirroring the Ruby reference (testsuite audit,
kaleidl#28 item 3): the full Label fields and the Runtime::Result
accessors (engine.result), the Profile named tables (style, typed
lookups and *_names listings), the public sequence evaluation
(value_for + Registry over BUILTIN_SEQUENCE_SPECS) and the
ContentElement completeness (definition, add_child, depth-first each).

Profile lint (kaleidl/kaleidl-rs#101): `lint(profile)` / `Profile.lint()`
reports the five checks — unreachable_instance, context_without_labeller,
labeller_without_template, duplicate_labeller_id,
sequence_shadows_builtin — with the same codes, severities and messages
as the Rust core's `kaleidl::lint`.

Precono (kaleidl/kaleidl-py#100, kaleidl/kaleidl-py#103): a failure is
exposed as a `precono.Diagnostic` value (`diagnostic_for(error)` /
`error.diagnostic`) carrying a `KALEIDL_*` code declared by the `kaleidl`
profile fragment (`PRECONO_PROFILE` / `precono_profile()`); lint findings
map to their `KALEIDL_*` codes via `diagnostic_for_finding` /
`lint_diagnostics`, with a validated precono `fix` where a
machine-applicable remedy exists, and `diagnostics_sarif` / `lint_sarif`
project through Precono's `to_sarif`. Every diagnostic and channel event
carries its data classification. Telemetry is emitted on the declared
`kaleidl.profile` channel through a channel logger whose default
`NullHandler` discards every event — the library prints nothing unless a
host installs a handler.

Engine parity (kaleidl/kaleidl-rs#136, kaleidl/kaleidl-py#112): a
labeller's optional `anchor` inline template renders `Label.anchor`
(unique per document with `base-2`, `base-3` collision suffixes;
`Result.anchors_by_element_id()`, the manifest's `anchor` field, and
relabel parity); `lint_document(tree)` reports structural document
findings (`DocumentFinding`) without a profile; and
`Engine.label_report(tree)` labels error-tolerantly, omitting failed
elements into `LabelError` records (`KALEIDL_*` diagnostics through
`diagnostic_for_label_error`). The document-lint and label-error codes
and the `kaleidl.element` extension live in the same Precono profile
fragment. The native core serves anchor profiles too, including
anchor patterns naming `%target*` directly (pinned kaleidl-rs
375fa10, whose `resolve_targets` includes the anchor in the marker
check).

Convention profiles (kaleidl/kaleidl-testsuite#121): `conventions()`
returns the built-in convention profile library — the seven ready-made
profiles embedded from the testsuite's data/conventions.json (schema
kaleidl-conventions/1) — as `Convention` records carrying the id,
title, description and both profile sources (lml, yaml);
`convention(id)` looks one up.

Metanorma flavor profiles (kaleidl/kaleidl-testsuite#133): `flavors()`
returns the Metanorma flavor profile corpus — the 36 real flavor
profiles embedded from the testsuite's data/flavors.json (schema
kaleidl-flavors/1) — as `Flavor` records carrying the id, title,
description and both profile sources (lml, yaml); `flavor(id)` looks
one up.
"""

from __future__ import annotations

import contextlib
import copy
import datetime
import functools
import importlib.resources
import json
import os
import re
from collections.abc import Hashable
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import precono
import yaml


class KaleidlError(Exception):
    """Base error class for all LADL failures (the gem's Kaleidl::Error)."""

    @property
    def diagnostic(self) -> precono.Diagnostic:
        """This failure as a precono.Diagnostic record (Precono P4,
        kaleidl/kaleidl-py#100): code KALEIDL_PARSE_ERROR for
        ParseError/LmlError, KALEIDL_RESOLUTION_ERROR for
        ResolutionError, KALEIDL_SEQUENCE_EXHAUSTED for
        SequenceExhaustedError, KALEIDL_ERROR otherwise — severity
        "error", source "kaleidl", message the exception message."""
        return diagnostic_for(self)


class ParseError(KaleidlError):
    """A profile document cannot be parsed."""


class ResolutionError(KaleidlError):
    """A profile references an instance that does not exist."""


class SequenceExhaustedError(KaleidlError):
    """A sequence is asked for a position it cannot produce."""


@functools.lru_cache(maxsize=1)
def _builtins_data() -> dict:
    """The runtime-independent built-ins (builtins.json, the
    mn112-builtins/1 SSOT shared by every runtime): default sequences,
    labeling formats and the default English label vocabulary."""
    text = (
        importlib.resources.files("kaleidl") / "builtins.json"
    ).read_text(encoding="utf-8")
    return json.loads(text)


_builtins = _builtins_data()

# The default sequences required of a LADL-compliant runtime (MN 112
# "NumericSequence"), loaded from the shared definitions.
BUILTIN_SEQUENCE_SPECS = {
    name: (spec["type"], dict(spec["properties"]))
    for name, spec in _builtins["sequences"].items()
}

# The convention profile library (kaleidl/kaleidl-testsuite#121):
# ready-made labeling profiles for common document conventions.
# conventions.json is embedded verbatim from the testsuite's
# data/conventions.json (schema kaleidl-conventions/1, added in
# kaleidl/kaleidl-testsuite commit 179e45f, "Add the convention profile
# library (#121)", 2026-12-31). Re-copy it from the testsuite; do not
# edit conventions.json by hand.
CONVENTIONS_SCHEMA = "kaleidl-conventions/1"


@dataclass(frozen=True)
class Convention:
    """One entry of the convention profile library: its `id`, `title`
    and `description`, and the profile source in both realizations —
    `lml` (the source of truth) and `yaml` (the realization deriving the
    same instance data)."""

    id: str
    title: str
    description: str
    lml: str
    yaml: str

    def to_dict(self) -> dict[str, str]:
        """The catalogue listing entry: id, title and description."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
        }


@functools.lru_cache(maxsize=1)
def _conventions_data() -> dict:
    text = (
        importlib.resources.files("kaleidl") / "conventions.json"
    ).read_text(encoding="utf-8")
    data = json.loads(text)
    if data.get("schema") != CONVENTIONS_SCHEMA:
        raise KaleidlError(
            f"conventions: unsupported catalogue schema "
            f"{data.get('schema')!r} (want {CONVENTIONS_SCHEMA!r})"
        )
    return data


def conventions() -> list[Convention]:
    """The convention profile library (kaleidl/kaleidl-testsuite#121):
    ready-made profiles to start a document family from instead of
    hand-written LML — ietf-rfc, ieee-sa, legal, patents, academic,
    book and markdown-docs — in catalogue order, each with its
    description and both profile realizations (`lml` and `yaml`)."""
    return [
        Convention(
            id=entry["id"],
            title=entry["title"],
            description=entry["description"],
            lml=entry["lml"],
            yaml=entry["yaml"],
        )
        for entry in _conventions_data()["conventions"]
    ]


def convention(convention_id: str) -> Convention | None:
    """The convention with the given id, or None."""
    for entry in conventions():
        if entry.id == convention_id:
            return entry
    return None


# The Metanorma flavor profile corpus (kaleidl/kaleidl-testsuite#133):
# the label-style profiles the Metanorma flavors ship. flavors.json is
# embedded verbatim from the testsuite's data/flavors.json (schema
# kaleidl-flavors/1, added in kaleidl/kaleidl-testsuite commit 58823db,
# "Add the Metanorma flavor profile catalogue (data/flavors.json)",
# 2026-12-31). Re-copy it from the testsuite; do not edit flavors.json
# by hand.
FLAVORS_SCHEMA = "kaleidl-flavors/1"


@dataclass(frozen=True)
class Flavor:
    """One entry of the Metanorma flavor profile corpus: its `id`,
    `title` and `description`, and the profile source in both
    realizations — `lml` (the source of truth) and `yaml` (the
    realization deriving the same instance data)."""

    id: str
    title: str
    description: str
    lml: str
    yaml: str

    def to_dict(self) -> dict[str, str]:
        """The catalogue listing entry: id, title and description."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
        }


@functools.lru_cache(maxsize=1)
def _flavors_data() -> dict:
    text = (
        importlib.resources.files("kaleidl") / "flavors.json"
    ).read_text(encoding="utf-8")
    data = json.loads(text)
    if data.get("schema") != FLAVORS_SCHEMA:
        raise KaleidlError(
            f"flavors: unsupported catalogue schema "
            f"{data.get('schema')!r} (want {FLAVORS_SCHEMA!r})"
        )
    return data


def flavors() -> list[Flavor]:
    """The Metanorma flavor profile corpus (kaleidl/kaleidl-testsuite#133):
    the 36 real flavor profiles — bipm, bsh, bsi, … wmo — in catalogue
    order, each with its description and both profile realizations
    (`lml` and `yaml`)."""
    return [
        Flavor(
            id=entry["id"],
            title=entry["title"],
            description=entry["description"],
            lml=entry["lml"],
            yaml=entry["yaml"],
        )
        for entry in _flavors_data()["flavors"]
    ]


def flavor(flavor_id: str) -> Flavor | None:
    """The flavor with the given id, or None."""
    for entry in flavors():
        if entry.id == flavor_id:
            return entry
    return None


class Formatters:
    """Labeling formats: renders a 1-based numeric value in a particular
    alphanumeric system (MN 112 "labeling format"). The rules are
    data-driven from builtins.json's formats section."""

    @classmethod
    def format(cls, fmt: str, number: int) -> str:
        if number < 1:
            raise ResolutionError(
                f"sequence value must be positive, got {number}"
            )
        spec = _builtins["formats"].get(fmt)
        if spec is None:
            raise ResolutionError(
                f"unknown labeling format: {_debug_quote(fmt)}"
            )
        kind = spec["kind"]
        if kind == "decimal":
            return str(number)
        if kind == "additive":
            out = cls._additive(number, spec["table"])
            return out.lower() if spec.get("lowercase") else out
        if kind == "bijective_alpha":
            radix = spec.get("radix", 26)
            first = spec.get("first", 65)
            return "".join(
                chr(first + d - 1) for d in cls.digits(number, radix)
            )
        if kind == "positional":
            return cls._positional(spec["zero"], number)
        if kind == "enclosed":
            return cls._enclosed(fmt, spec, number)
        if kind == "cjk":
            return cls._cjk(spec, number)
        if kind == "ethiopic":
            return cls._ethiopic(spec, number)
        raise ResolutionError(
            f"unknown labeling format: {_debug_quote(fmt)}"
        )

    @classmethod
    def roman(cls, number: int) -> str:
        return cls.format("roman_upper", number)

    @classmethod
    def alpha(cls, number: int) -> str:
        return cls.format("alpha_upper", number)

    @classmethod
    def arabic_indic(cls, number: int) -> str:
        return cls.format("arabic_indic", number)

    @classmethod
    def east_asian(cls, fmt: str, number: int) -> str:
        return cls.format(fmt, number)

    @staticmethod
    def _additive(number: int, table) -> str:
        out = ""
        n = number
        for value, letters in table:
            while n >= value and value > 0:
                out += letters
                n -= value
        return out

    @staticmethod
    def _positional(zero: int, number: int) -> str:
        return "".join(chr(zero + int(digit)) for digit in str(number))

    @classmethod
    def _enclosed(cls, fmt: str, spec: dict, number: int) -> str:
        for from_value, to_value, base in spec.get("ranges", []):
            if from_value <= number <= to_value:
                return chr(base + number - from_value)
        fallback = spec.get("fallback_format", "decimal")
        rendered = cls.format(fallback, number)
        template = spec.get("fallback_template")
        if template is not None:
            rendered = template.replace("{value}", rendered)
        return rendered

    @classmethod
    def _cjk(cls, spec: dict, number: int) -> str:
        units = spec["units"]
        markers = (spec["thousand"], spec["hundred"], spec["ten"])
        groups = cls._cjk_groups(number)
        group_markers = spec["groups"]
        mandatory = spec.get("mandatory_unit_on_tens", False)
        zero_on_empty = spec.get("zero_on_empty_position", False)
        out = ""
        empty_position = False
        for index, group in enumerate(groups):
            if group == 0:
                continue
            digits = (
                group // 1000, group // 100 % 10, group // 10 % 10, group % 10,
            )
            for position, digit in enumerate(digits):
                if digit == 0:
                    if out:
                        empty_position = True
                    continue
                if empty_position and zero_on_empty:
                    out += units[0]
                empty_position = False
                if position < 3:
                    out += cls._compound(
                        units, digit, markers[position],
                        drop_single_unit=(position == 2 and not mandatory),
                    )
                else:
                    out += units[digit]
            group_index = len(groups) - index - 1
            if group_index > 0:
                out += group_markers[min(group_index - 1, len(group_markers) - 1)]
        return out

    @staticmethod
    def _cjk_groups(number: int) -> list[int]:
        groups = []
        rest = number
        while rest > 0:
            groups.insert(0, rest % 10_000)
            rest //= 10_000
        return groups

    @staticmethod
    def _compound(units, count: int, marker: str,
                  drop_single_unit: bool = True) -> str:
        prefix = "" if count == 1 and drop_single_unit else units[count]
        return f"{prefix}{marker}"

    @classmethod
    def _ethiopic(cls, spec: dict, number: int) -> str:
        if number >= 10_000:
            return cls._ethiopic_mark(
                number, 10_000, spec["ten_thousand_mark"], spec
            )
        if number >= 100:
            return cls._ethiopic_mark(number, 100, spec["hundred_mark"], spec)
        units = spec["units"]
        tens = spec["tens"]
        out = ""
        t, o = divmod(number, 10)
        if t > 0:
            out += tens[t - 1]
        if o > 0:
            out += units[o - 1]
        return out

    @classmethod
    def _ethiopic_mark(cls, number: int, scale: int, mark: str,
                      spec: dict) -> str:
        out = ""
        count = number // scale
        if count > 1:
            out += cls._ethiopic(spec, count)
        out += mark
        rest = number % scale
        if rest > 0:
            out += cls._ethiopic(spec, rest)
        return out

    @staticmethod
    def digits(number: int, radix: int) -> list[int]:
        """Bijective (spreadsheet-style) decomposition of a 1-based
        number into digits of the given radix."""
        digits = []
        n = number
        while n > 0:
            n -= 1
            digits.insert(0, (n % radix) + 1)
            n //= radix
        return digits


@dataclass
class Instance:
    name: str
    type: str
    properties: dict = field(default_factory=dict)

    def ref(self, key: str) -> str:
        value = self.properties.get(key)
        if isinstance(value, dict):
            return value.get("ref", "")
        return value or ""

    def refs(self, key: str) -> list[str]:
        value = self.properties.get(key)
        if value is None:
            return []
        values = value if isinstance(value, list) else [value]
        return [
            v.get("ref") if isinstance(v, dict) else v for v in values
        ]


@dataclass
class Profile:
    """A loaded LADL profile: the instance table keyed by instance
    name, with the gem's typed named tables over it — the LabelStyle
    instance, per-base-class lookups and the four name listings."""

    instances: dict[str, Instance]

    def to_compiled(self) -> str:
        """The compiled-profile form of this profile (see
        profile_to_compiled)."""
        return profile_to_compiled(self)

    def instance(self, name: str) -> Instance | None:
        return self.instances.get(name)

    def _typed(self, name: str, *instance_types: str) -> Instance | None:
        found = self.instances.get(name)
        if found is not None and found.type in instance_types:
            return found
        return None

    def _typed_names(self, *instance_types: str) -> list[str]:
        return [
            name for name, inst in self.instances.items()
            if inst.type in instance_types
        ]

    @property
    def style(self) -> Instance | None:
        """The profile's LabelStyle instance (the gem's Profile#style)."""
        for inst in self.instances.values():
            if inst.type == "LabelStyle":
                return inst
        return None

    def labeller(self, name: str) -> Instance | None:
        return self._typed(name, "Labeller")

    def labeller_by_id(self, labeller_id: str) -> Instance | None:
        for inst in self.instances.values():
            if inst.type == "Labeller" and inst.properties.get("id") == labeller_id:
                return inst
        return None

    def context(self, name: str) -> Instance | None:
        return self._typed(name, "LabelContext")

    def template(self, name: str) -> Instance | None:
        return self._typed(name, "LabelTemplate")

    def sequence(self, name: str) -> Instance | None:
        return self._typed(name, "NumericSequence", "CharacterSequence")

    def element(self, name: str) -> Instance | None:
        """The ContentElement instance (the gem's Profile#element)."""
        return self._typed(name, "ContentElement")

    def label(self, name: str) -> Instance | None:
        """The Label instance (the gem's Profile#label)."""
        return self._typed(name, "Label")

    def labeller_names(self) -> list[str]:
        return self._typed_names("Labeller")

    def context_names(self) -> list[str]:
        return self._typed_names("LabelContext")

    def template_names(self) -> list[str]:
        return self._typed_names("LabelTemplate")

    def sequence_names(self) -> list[str]:
        return self._typed_names("NumericSequence", "CharacterSequence")

    def to_lml(self) -> str:
        """The profile as a canonical LML document (the inverse of
        load_lml): `instance Name < Type { ... }` headers,
        `ref:(Name)` references, quoted strings and prose definitions."""
        return profile_to_lml(self)

    def lint(self) -> list["Finding"]:
        """The profile lint findings of this profile (see lint)."""
        return lint(self)


@dataclass
class Element:
    """MN 112 "ContentElement" — a content element in an information
    container that can potentially hold a LabelContext object; elements
    form the content tree, one of the three model trees of MN 112."""

    type: str
    id: str
    context: str | None = None
    children: list["Element"] = field(default_factory=list)
    definition: str | None = None
    # An explicit number the host sets on the element (an author's
    # `number="3bis"` or `number="0"`). When present the engine uses
    # it verbatim as the element's sequence value instead of the next
    # value of its sequence and chains it into the descendants'
    # hierarchical labels. An all-digit number also moves the counter,
    # so the next sibling follows on from it ("0" then 1, "10" then
    # 11); any other ("3bis") leaves the counter alone. No other
    # counter changes.
    number: str | None = None
    # The id of another element of the content tree this element refers
    # to (kaleidl/kaleidl-rs#103). A template renders the target's label
    # through the `%target` placeholders resolved once the full walk has
    # labeled every element, so forward references and references across
    # a collection's parts work identically.
    target: str | None = None

    @property
    def label_context(self):
        """The gem's label_context name for the context association."""
        return self.context

    @label_context.setter
    def label_context(self, value):
        self.context = value

    def add_child(self, child: "Element") -> "Element":
        self.children.append(child)
        return child

    def each(self):
        """Depth-first enumeration of the subtree rooted at this
        element (the gem's ContentElement#each)."""
        yield self
        for child in self.children:
            yield from child.each()


@dataclass
class Label:
    """MN 112 "Label" — a machine-readable label assigned to a content
    element: the rendered local (`value`) and global (`reference`, the
    gem's `global_value`) strings plus the intermediate values used to
    build them. Conscious delta: no runtime element backref — the
    Result carries the element association instead."""

    value: str
    reference: str
    hierarchical: str | None = None
    sequence_value: str | None = None
    position: int | None = None
    labeller_id: str | None = None
    content_element: str | None = None
    # The anchor assigned to the element (kaleidl/kaleidl-rs#136): the
    # labeller's `anchor` pattern rendered with the element's bindings
    # and suffixed to stay unique in the document; None when the
    # labeller declares no anchor or the pattern renders empty.
    anchor: str | None = None

    @property
    def global_value(self) -> str:
        """The gem's name for the rendered global label string."""
        return self.reference

    def manifest(self) -> dict:
        """The explainable-labels record of this label: the full label as
        a dict — `assignment` (the `value`), `reference`, `hierarchical`
        (the ancestor-chain path), `sequence_value`, `position`,
        `labeller_id` and `anchor`; the nilable members are None
        (kaleidl/kaleidl-rs#85, kaleidl/kaleidl-rs#136). The same record
        the core's `manifest` bin prints per element."""
        return {
            "assignment": self.value,
            "reference": self.reference,
            "hierarchical": self.hierarchical,
            "sequence_value": self.sequence_value,
            "position": self.position,
            "labeller_id": self.labeller_id,
            "anchor": self.anchor,
        }


class Result:
    """The output of a labeling run: the Label assigned to each content
    element, in document order, with lookup by element identity (the
    gem's Runtime::Result). Elements are tracked by object identity —
    two distinct elements sharing an id resolve separately."""

    def __init__(self):
        self._labels: list[Label] = []
        self._by_element: dict[int, Label] = {}
        self._elements: list[Element | None] = []

    def add(self, label: Label, element: Element | None = None) -> Label:
        self._labels.append(label)
        self._elements.append(element)
        if element is not None:
            self._by_element[id(element)] = label
        return label

    def __iter__(self):
        return iter(self._labels)

    def __len__(self) -> int:
        return len(self._labels)

    def is_empty(self) -> bool:
        return not self._labels

    def label_for(self, element: Element) -> Label | None:
        """The label for the given content element, or None."""
        return self._by_element.get(id(element))

    def local_for(self, element: Element) -> str | None:
        """The rendered local label for the given content element, or None."""
        label = self.label_for(element)
        return label.value if label is not None else None

    def global_for(self, element: Element) -> str | None:
        """The rendered global label for the given content element, or None."""
        label = self.label_for(element)
        return label.reference if label is not None else None

    def labels_by_element_id(self) -> dict[str, Label]:
        """Labels keyed by the content element id (elements without an
        id are omitted)."""
        out: dict[str, Label] = {}
        for element, label in zip(self._elements, self._labels):
            if element is not None and element.id:
                out[element.id] = label
        return out

    def anchors_by_element_id(self) -> dict[str, str]:
        """The assigned anchors keyed by element id (elements without a
        non-empty id, and elements without an anchor, are omitted; a
        repeated id keeps its first position and takes the last anchor)."""
        out: dict[str, str] = {}
        for element, label in zip(self._elements, self._labels):
            if element is not None and element.id and label.anchor is not None:
                out[element.id] = label.anchor
        return out

    def manifest(self) -> dict[str, dict]:
        """The label manifest (kaleidl/kaleidl-rs#85): every labeled
        element's full Label.manifest() record keyed by element id, in
        document order — the provenance behind each label, not only its
        two rendered forms. Elements without an id are omitted; a
        repeated id keeps its first position and takes the last label.
        The same entries, in the same order, as the core's `manifest`
        bin for the same inputs."""
        out: dict[str, dict] = {}
        for element, label in zip(self._elements, self._labels):
            if element is not None and element.id:
                out[element.id] = label.manifest()
        return out

    def manifest_json(self) -> str:
        """The manifest as pretty-printed JSON with a trailing newline —
        the text the core's `manifest` bin prints."""
        return json.dumps(self.manifest(), indent=2, ensure_ascii=False) + "\n"

    def manifest_jsonld(self) -> dict:
        """The label manifest projected as JSON-LD (kaleidl/kaleidl-py#130,
        format `kaleidl-label-manifest-jsonld/1`): a deterministic
        `LabelManifest` envelope whose `labels` carry one `ElementLabel`
        per entry of `manifest()`, in exactly that manifest's order and
        under its rules (idless elements omitted; a repeated id keeps its
        first position and takes the last label). Derived only — it adds
        no labeling semantics; `anchor` doubles as a stable fragment
        identifier. Keys are built in the fixed serialization order:
        top level `@context`, `@type`, `schema`, `labels`; each entry
        `@type`, `element`, then the manifest record's own fields."""
        labels = []
        for element_id, record in self.manifest().items():
            labels.append({
                "@type": "ElementLabel",
                "element": element_id,
                "assignment": record["assignment"],
                "reference": record["reference"],
                "hierarchical": record["hierarchical"],
                "sequence_value": record["sequence_value"],
                "position": record["position"],
                "labeller_id": record["labeller_id"],
                "anchor": record["anchor"],
            })
        return {
            "@context": {
                "@vocab": "https://www.kaleidl.org/ns#",
                "labels": {"@container": "@list"},
            },
            "@type": "LabelManifest",
            "schema": "kaleidl-label-manifest-jsonld/1",
            "labels": labels,
        }

    def manifest_jsonld_json(self) -> str:
        """The JSON-LD manifest as pretty-printed JSON (2-space indent,
        UTF-8, trailing newline), mirroring `manifest_json`."""
        return json.dumps(
            self.manifest_jsonld(), indent=2, ensure_ascii=False
        ) + "\n"


class Registry:
    """The default labeling sequences a LADL-compliant runtime must
    provide (MN 112 "NumericSequence"), backed by
    BUILTIN_SEQUENCE_SPECS — the Python shape of
    Sequences::Registry."""

    @classmethod
    def defaults(cls) -> dict[str, Instance]:
        """The built-in sequences by instance name. The sequence
        objects are pure position→string formatters (value_for carries
        no internal counter), so sharing them across labellers is safe;
        a fresh mapping is built per call to protect the registry."""
        return {
            name: Instance(
                name=name, type=spec[0], properties=dict(spec[1])
            )
            for name, spec in BUILTIN_SEQUENCE_SPECS.items()
        }

    @classmethod
    def lookup(cls, name: str) -> Instance | None:
        """Looks up a sequence by instance name in the default registry."""
        spec = BUILTIN_SEQUENCE_SPECS.get(name)
        if spec is None:
            return None
        return Instance(name=name, type=spec[0], properties=dict(spec[1]))


def value_for(sequence: Instance, position: int, lookup=None) -> str:
    """MN 112 Sequence#value_for_position: the rendered value of a
    sequence model at a 1-based position. `lookup` resolves
    NumericSequence#base_sequence references; when omitted, base
    sequences resolve against the default registry only."""
    sequence_type = getattr(sequence, "type", type(sequence).__name__)
    if sequence_type == "NumericSequence":
        return _numeric_value(sequence, position, lookup)
    if sequence_type == "CharacterSequence":
        return _character_value(sequence, position)
    raise KaleidlError(
        f"unsupported sequence: {_debug_quote(sequence_type)}"
    )


def _numeric_value(sequence: Instance, position: int, lookup) -> str:
    initial = sequence.properties.get("initial_value") or 1
    increment = sequence.properties.get("increment") or 1
    raw = initial + (position - 1) * increment
    base_name = sequence.ref("base_sequence")
    if base_name:
        base = (
            lookup(base_name) if lookup is not None
            else Registry.lookup(base_name)
        )
        if base is None:
            raise ResolutionError(
                "sequence references undefined base sequence "
                f"{_debug_quote(base_name)}"
            )
        return value_for(base, raw, lookup=lookup)
    fmt = sequence.properties.get("format") or "decimal"
    cycle_length = sequence.properties.get("cycle_length")
    if isinstance(cycle_length, int) and cycle_length > 0:
        return "".join(
            Formatters.format(fmt, digit)
            for digit in Formatters.digits(raw, cycle_length)
        )
    return Formatters.format(fmt, raw)


def _character_value(sequence: Instance, position: int) -> str:
    chars = list(sequence.properties.get("characters") or [])
    if not chars:
        raise SequenceExhaustedError("sequence has no characters")
    pos = position - 1
    if 0 <= pos < len(chars):
        return chars[pos]
    return _expand(chars, pos, sequence)


def _expand(chars: list[str], pos: int, sequence: Instance) -> str:
    size = len(chars)
    cycle = pos // size
    rule = sequence.properties.get("expansion_rule")
    if rule == "repeat_label":
        return chars[pos % size]
    if rule == "prepend_prefix":
        prefixes = _prefixes_for(sequence, chars)
        return prefixes[(cycle - 1) % len(prefixes)] + chars[pos % size]
    if rule == "double_character":
        return chars[pos % size] * (cycle + 1)
    if rule == "append_suffix":
        suffixes = _prefixes_for(sequence, chars)
        return chars[pos % size] + suffixes[(cycle - 1) % len(suffixes)]
    if rule in ("none", None):
        raise SequenceExhaustedError(
            f"sequence exhausted at position {pos + 1} "
            "(expansion_rule none)"
        )
    raise ResolutionError(
        f"unknown expansion_rule: {_debug_quote(rule)}"
    )


def _prefixes_for(sequence: Instance, chars: list[str]) -> list[str]:
    prefixes = sequence.properties.get("expansion_prefix") or []
    if isinstance(prefixes, str):
        prefixes = [prefixes]
    prefixes = [p for p in prefixes if p]
    return prefixes if prefixes else chars


# The English label vocabulary backing {key} tokens in template patterns —
# loaded from the shared builtins.json definitions (the isodoc i18n key set).
LABEL_VOCABULARY = dict(_builtins["label_vocabulary"])

# The target placeholder tokens (kaleidl/kaleidl-rs#103): a template
# reads the label of the element its `target` names. The forms mirror
# the existing placeholders — `%target` is the target's reference form
# (as `%parent` is the carrier's global label), `%target_assignment`
# its assignment form (as `%self` is the element's own assignment),
# `%target_h` its hierarchical path and `%target_parent` the global
# label of the target's carrier (the "of Part 1" of a cross-part
# citation). A rendered token is a marker until the engine's
# `Engine._resolve_targets` substitutes the target's rendered forms
# once the whole tree is labeled — so forward references resolve.
TARGET_MARKER_OPEN = "\x01"
TARGET_MARKER_SEP = "\x02"
TARGET_MARKER_CLOSE = "\x03"

# Longest token first: `%target_parent` and its siblings must match
# before the bare `%target`.
_TARGET_TOKENS = {
    "%target_assignment": "assignment",
    "%target_parent": "parent",
    "%target_h": "hierarchical",
    "%target": "reference",
}
_TARGET_FORMS = frozenset(_TARGET_TOKENS.values())


def _has_target_marker(text: str) -> bool:
    return TARGET_MARKER_OPEN in text


PLACEHOLDER = re.compile(
    r"%target_assignment|%target_parent|%target_h|%target"
    r"|%pn|%parent|%self|%h|%n|\{([A-Za-z][A-Za-z0-9_]*)\}"
)


# Label catalog values are Fluent message patterns (metanorma/
# fluent-min semantics): `{ $var }` placeables bind from the labeller
# bindings, `{ $var -> [key] pattern *[default] pattern }` selects by
# exact match, `{ message }` references resolve within the catalog
# (default vocabulary + host labels), depth is bounded, and a missing
# variable renders as its own literal `{$name}`.
# Label catalog values are Fluent message patterns resolved by the
# rhoella engine (metanorma/fluent-min, the fleet's l10n layer):
# `{ $var }` placeables bind from the labeller bindings, `{ message }`
# references resolve within the catalog (default vocabulary + host
# labels), and `{ $var -> [key] ... *[default] ... }` selects by exact
# match, then the CLDR cardinal plural category of an integer value
# under the catalog's reserved `_locale` entry (default "en"), then the
# default arm. A missing variable renders as its own literal `{$name}`;
# the four labeller variables stay always-bound.


def _merged_catalog(labels: dict | None) -> dict:
    """The host labels over the English default vocabulary. The
    reserved underscore namespace (`_locale` and friends) is metadata,
    never a message."""
    merged = dict(LABEL_VOCABULARY)
    for key, value in (labels or {}).items():
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key):
            merged[key] = value
    return merged


def _catalog_source(labels: dict | None, entry: str) -> str:
    """The catalog as synthesized FTL (`id = pattern`), the pattern's
    newlines indented as continuation lines, plus the entry pattern
    under a reserved id. Deterministic order (sorted ids) so parse
    behavior cannot depend on dict layout."""
    merged = _merged_catalog(labels)
    source = ""
    for message_id in sorted(merged):
        source += f"{message_id} = {merged[message_id].replace(chr(10), chr(10) + '    ')}\n"
    source += f"kaleidl_entry = {entry.replace(chr(10), chr(10) + '    ')}\n"
    return source


def _check_catalog(entry_references: list, messages: dict) -> None:
    """The catalog contract's profile errors, checked before
    resolution: an unknown message reference, and a reference cycle.
    rhoella renders both softly (its Fluent-source fallbacks); MN 112
    raises them. The reference sets are rhoella's own
    (`Message.references()`) — the engine parses, the contract rules."""
    stack: list[str] = []

    def visit(refs: list) -> None:
        for reference in refs:
            if len(stack) >= 5:
                raise ResolutionError("catalog message nesting too deep")
            message = messages.get(reference)
            if message is None:
                raise ResolutionError(
                    "catalog message references unknown message "
                    f"{_debug_quote(reference)}"
                )
            if reference in stack:
                raise ResolutionError(
                    f"cyclic catalog message reference: {reference}"
                )
            stack.append(reference)
            visit(message.references())
            stack.pop()

    visit(entry_references)


def _ensure_cldr_data() -> None:
    """Point the rhoella engine at the sealed rhoella-cldr data package.

    Both backends resolve CLDR plural tables through RHOELLA_CLDR_DATA:
    the pure path's rhoella call reads it, and the native Rust core
    (the PyO3 delegation) reads the same variable. Hand the
    rhoella-cldr package's resolved path over when the environment has
    not pointed it anywhere — the loader caches its first resolution.
    """
    if os.environ.get("RHOELLA_CLDR_DATA"):
        return
    try:
        from rhoella_cldr import PATH
    except ImportError:
        return
    os.environ["RHOELLA_CLDR_DATA"] = str(PATH)


def resolve_message(value: str, bindings: dict) -> str:
    import rhoella

    _ensure_cldr_data()
    locale = (bindings.get("labels") or {}).get("_locale") or "en"
    source = _catalog_source(bindings.get("labels"), value)
    parsed = rhoella.parse(source)
    messages = {message.id: message for message in parsed}
    entry = messages.get("kaleidl_entry")
    if entry is None:
        # The entry pattern parsed as junk: a malformed catalog value is
        # a profile parse error (MN 112 "Error reporting"), never a
        # silent literal.
        raise ResolutionError("catalog parse failed: malformed Fluent pattern")
    _check_catalog(entry.references(), messages)
    bundle = rhoella.Bundle(locale=locale)
    bundle.add_resource(source)
    rendered = bundle.format("kaleidl_entry", {
        "n": bindings.get("n") if bindings.get("n") is not None else "",
        "pn": bindings.get("pn") if bindings.get("pn") is not None else "",
        "parent": bindings.get("parent") if bindings.get("parent") is not None else "",
        "self": bindings.get("self") if bindings.get("self") is not None else "",
    })
    if rendered is None:
        raise ResolutionError("catalog message renders nothing")
    return rendered


def render(pattern: str, bindings: dict) -> str:
    def sub(match: re.Match) -> str:
        token = match.group(0)
        if token in _TARGET_TOKENS:
            target = bindings.get("target")
            if target is None:
                raise ResolutionError(
                    f"template {_debug_quote(pattern)} uses {token} "
                    "but the element has no target"
                )
            form = _TARGET_TOKENS[token]
            return (
                f"{TARGET_MARKER_OPEN}{form}"
                f"{TARGET_MARKER_SEP}{target}{TARGET_MARKER_CLOSE}"
            )
        if token in ("%n", "%pn", "%h", "%parent", "%self"):
            value = bindings.get(token[1:])
            if value is None:
                if token in ("%parent", "%self"):
                    return ""
                raise ResolutionError(
                    f"template {_debug_quote(pattern)} uses {token} "
                    "but the labeller has no parent labeller bound for "
                    "this element"
                )
            return str(value)
        key = match.group(1)
        labels = bindings.get("labels") or {}
        if key in labels:
            value = str(labels[key])
        elif key in LABEL_VOCABULARY:
            value = LABEL_VOCABULARY[key]
        else:
            raise ResolutionError(
                f"template {_debug_quote(pattern)} uses {{{key}}} but the "
                "key is in neither the labels dictionary nor the default "
                "vocabulary"
            )
        return resolve_message(value, bindings)

    return PLACEHOLDER.sub(sub, pattern)


class _TargetResolver:
    """Expands the `%target…` markers of one labeling run against the
    plan's label map (kaleidl/kaleidl-rs#103): a marker names a target
    element id and a label form; the form resolves recursively so a
    target that is itself a reference resolves too. `stack` holds the
    (entry, form) pair being expanded for cycle detection, `cache` the
    forms already expanded."""

    def __init__(self, by_id: dict[str, int], local: list, globals_: list,
                 hierarchical: list, carrier: list):
        self.by_id = by_id
        self.local = local
        self.globals = globals_
        self.hierarchical = hierarchical
        self.carrier = carrier
        self.cache: dict[tuple[int, str], str] = {}
        self.stack: list[tuple[int, str]] = []

    def expand(self, text: str) -> str:
        if not _has_target_marker(text):
            return text
        out: list[str] = []
        rest = text
        while True:
            at = rest.find(TARGET_MARKER_OPEN)
            if at < 0:
                break
            out.append(rest[:at])
            after = rest[at + 1:]
            sep = after.find(TARGET_MARKER_SEP)
            if sep < 0:
                raise KaleidlError(
                    "malformed target marker in a rendered label"
                )
            form = after[:sep]
            if form not in _TARGET_FORMS:
                raise KaleidlError(
                    "malformed target marker in a rendered label"
                )
            after_sep = after[sep + 1:]
            close = after_sep.find(TARGET_MARKER_CLOSE)
            if close < 0:
                raise KaleidlError(
                    "malformed target marker in a rendered label"
                )
            element_id = after_sep[:close]
            out.append(self.value(element_id, form))
            rest = after_sep[close + 1:]
        out.append(rest)
        return "".join(out)

    def value(self, element_id: str, form: str) -> str:
        index = self.by_id.get(element_id)
        if index is None:
            raise ResolutionError(
                "target reference names no labeled element: "
                f"{_debug_quote(element_id)}"
            )
        key = (index, form)
        if key in self.cache:
            return self.cache[key]
        if key in self.stack:
            raise ResolutionError(
                "cyclic target reference through element "
                f"{_debug_quote(element_id)}"
            )
        if form == "reference":
            raw = self.globals[index] or ""
        elif form == "assignment":
            raw = self.local[index] or ""
        elif form == "hierarchical":
            hierarchical = self.hierarchical[index]
            if hierarchical is None:
                raise ResolutionError(
                    "template uses %target_h but the target element "
                    f"{_debug_quote(element_id)} has no hierarchical label"
                )
            raw = hierarchical
        else:  # "parent"
            carrier = self.carrier[index]
            raw = (self.globals[carrier] or "") if carrier is not None else ""
        self.stack.append(key)
        try:
            expanded = self.expand(raw)
        finally:
            self.stack.pop()
        self.cache[key] = expanded
        return expanded


# --- native delegation ---------------------------------------------------
#
# The `kaleidl_native` module speaks plain data: a profile is
# `{"instances": [{"name":, "type":, "properties":}, ...]}` and a
# content element is `{"id":, "type":, "context":, "children":
# [...]}`. The port converts its model objects to those shapes (and
# the returned label maps back) so both backends serve the same public
# surface. The module raises every core failure as
# `RuntimeError("kaleidl: <message>")` — the messages quote the shared
# engine text, mapped back onto this port's KaleidlError taxonomy.

# The module's rejection of data outside its JSON-representable shape;
# delegation falls back to the pure walk instead of surfacing it.
_NATIVE_SHAPE_MESSAGE = "value is not representable as JSON profile data"

# Known core error fragments → the port exception carrying the same
# meaning (the fragments quote the port's own messages; anything else
# lands on the KaleidlError base).
_NATIVE_ERROR_MAP = (
    ("sequence exhausted", SequenceExhaustedError),
    ("sequence references undefined base sequence", ResolutionError),
    ("undefined sequence", ResolutionError),
    ("unknown labeling format", ResolutionError),
    ("catalog message nesting too deep", ResolutionError),
    ("references undefined parent labeller", ResolutionError),
    ("references undefined instance", ResolutionError),
    ("has no label template", ResolutionError),
    ("but the labeller has no parent labeller bound", ResolutionError),
    ("but the key is in neither the labels dictionary", ResolutionError),
    ("but the element has no target", ResolutionError),
    ("target reference names no labeled element", ResolutionError),
    ("cyclic target reference", ResolutionError),
    ("has no hierarchical label", ResolutionError),
    ("duplicate instance name", ParseError),
    ("realizes unknown model", ParseError),
    ("a YAML realization is a mapping", ParseError),
    ("each instance mapping has exactly", ParseError),
    ("has a ref mapping", ParseError),
    ("aliases are not allowed", ParseError),
    ("custom tags are not allowed", ParseError),
    ("repeated mapping keys", ParseError),
    ("unsupported schema", ParseError),
    ("`instances` must be a sequence", ParseError),
    ("instance name must be a non-empty string", ParseError),
    ("properties must be a mapping", ParseError),
    ("mapping keys must be plain scalars", ParseError),
    ("YAML profile parse failed", ParseError),
    ("invalid YAML realization", ParseError),
)


def _native_error(exc: Exception) -> KaleidlError:
    """Map a native RuntimeError onto the port's KaleidlError
    taxonomy, stripping the module's `kaleidl: ` prefix so the message
    is the engine's own text."""
    message = str(exc)
    prefix = "kaleidl: "
    if message.startswith(prefix):
        message = message[len(prefix):]
    for fragment, error_class in _NATIVE_ERROR_MAP:
        if fragment in message:
            return error_class(message)
    return KaleidlError(message)


def _profile_to_native(profile: Profile) -> dict:
    """The Profile as the module's plain-data shape."""
    return {
        "instances": [
            {
                "name": instance.name,
                "type": instance.type,
                "properties": instance.properties,
            }
            for instance in profile.instances.values()
        ]
    }


def _element_to_native(element: Element) -> dict:
    """The content element subtree as the module's plain-data shape."""
    out = {
        "id": element.id,
        "type": element.type,
        "context": element.context,
        "definition": element.definition,
        "number": element.number,
        "target": element.target,
        "children": [
            _element_to_native(child) for child in element.children
        ],
    }
    target = getattr(element, "target", None)
    if target is not None:
        out["target"] = target
    return out


def _profile_from_native(data: dict) -> Profile:
    """The module's plain-data profile shape back onto the Profile
    model — the same instance data the pure loaders derive."""
    instances: dict[str, Instance] = {}
    for entry in data.get("instances") or []:
        name = entry.get("name") or ""
        instances[name] = Instance(
            name=name,
            type=entry["type"],
            properties=entry.get("properties") or {},
        )
    return Profile(instances=instances)


def _native_profile_load(load, source: str, error_class) -> Profile:
    """Run a native realization loader and map its failure onto the
    port's taxonomy (`error_class` is ParseError for the YAML
    realization, LmlError for LML; a typed error the map names —
    ResolutionError for an undefined reference, ParseError for a
    validation rejection — is raised as itself)."""
    try:
        return _profile_from_native(load(source))
    except RuntimeError as exc:
        typed = _native_error(exc)
        if type(typed) is not KaleidlError:
            raise typed from exc
        raise error_class(typed) from exc


class Resolver:
    """Indexes a loaded profile: labellers by (context, element type),
    instance names, and the labeller-tree ancestor chains used for %pn."""

    def __init__(self, profile: Profile):
        self.profile = profile
        style = profile.style
        if style is not None:
            missing: list[str] = []
            for reference in style.refs("labellers"):
                identifier = (
                    reference[3:]
                    if reference.startswith("id:")
                    else reference
                )
                if (
                    profile.labeller_by_id(identifier) is None
                    and profile.labeller(reference) is None
                ):
                    missing.append(reference)
            for reference in style.refs("contexts"):
                if profile.context(reference) is None:
                    missing.append(reference)
            for reference in style.refs("templates"):
                if profile.template(reference) is None:
                    missing.append(reference)
            for reference in style.refs("sequences"):
                if (
                    profile.sequence(reference) is None
                    and reference not in BUILTIN_SEQUENCE_SPECS
                ):
                    missing.append(reference)
            if missing:
                style_name = style.properties.get("name", style.name)
                raise ResolutionError(
                    f"label style {_debug_quote(style_name)} references "
                    f"undefined instances: {', '.join(missing)}"
                )
        self._name_of: dict[int, str] = {}
        self.labellers_by_context: dict[str, dict[str, Instance]] = {}
        for name, inst in profile.instances.items():
            if inst.type != "Labeller":
                continue
            context = inst.ref("context")
            if not context:
                raise ResolutionError(
                    f"labeller {_debug_quote(name)} declares no context"
                )
            if profile.context(context) is None:
                raise ResolutionError(
                    f"labeller {_debug_quote(name)} references undefined "
                    f"context {_debug_quote(context)}"
                )
            self._name_of[id(inst)] = name
            element_type = inst.properties.get("type")
            self.labellers_by_context.setdefault(context, {})[element_type] = inst

    def context_name(self, instance_name: str) -> str | None:
        context = self.profile.context(instance_name)
        if context is None:
            return None
        name = context.properties.get("name")
        return None if name is None else str(name)

    def contexts_with_parent(self, instance_name: str) -> list[str]:
        return [
            name for name in self.profile.context_names()
            if (context := self.profile.context(name)) is not None
            and context.ref("parent") == instance_name
        ]

    def contexts_named(self, element_type: str) -> list[str]:
        return [
            name for name in self.profile.context_names()
            if self.context_name(name) == element_type
        ]

    def lookup_sequence(self, name: str) -> Instance | None:
        return self.profile.sequence(name) or Registry.lookup(name)

    def sequence_value(self, sequence_name: str, position: int) -> str | None:
        if not sequence_name:
            return None
        sequence = self.lookup_sequence(sequence_name)
        if sequence is None:
            raise ResolutionError(
                f"undefined sequence: {_debug_quote(sequence_name)}"
            )
        return value_for(sequence, position, self.lookup_sequence)

    def descendant_labeller(
        self, ancestor_name: str, labeller_name: str
    ) -> bool:
        return (
            labeller_name != ancestor_name
            and ancestor_name in self.ancestor_chain(labeller_name)
        )

    def parent_labeller_name(self, labeller: Instance) -> str | None:
        return labeller.ref("parent") or None

    def labeller_for_context(
        self, context_name: str, element_type: str
    ) -> Instance | None:
        return self.labellers_by_context.get(context_name, {}).get(element_type)

    def instance_name_of(self, labeller: Instance) -> str:
        return self._name_of[id(labeller)]

    def ancestor_chain(self, labeller_name: str) -> list[str]:
        chain = [labeller_name]
        seen = {labeller_name}
        current = labeller_name
        while True:
            labeller = self.profile.instance(current)
            if labeller is None:
                break
            parent = labeller.ref("parent")
            if not parent or parent in seen:
                break
            chain.append(parent)
            seen.add(parent)
            current = parent
        return chain


class _StrictProfileLoader(yaml.SafeLoader):
    """SafeLoader enforcing the MN 112 "Validation" rejection list for
    the YAML realization: no aliases and no repeated mapping keys."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            event = self.peek_event()
            raise ParseError(
                "aliases are not allowed in a realization "
                f"(line {event.start_mark.line + 1})"
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                # A YAML collection as a mapping key cannot be a profile
                # key: reject it as a ParseError rather than letting the
                # duplicate-key set raise TypeError (fuzz finding,
                # kaleidl/kaleidl-py#165).
                raise ParseError(
                    "a mapping key must be a scalar, not a collection"
                )
            if key in seen:
                raise ParseError(f"repeated mapping keys: {key}")
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _collect_profile_refs(value, instance_name: str, refs: list[str]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_profile_refs(item, instance_name, refs)
        return
    if not isinstance(value, dict):
        return
    if "ref" in value:
        if set(value.keys()) != {"ref"}:
            raise ParseError(
                f"instance {instance_name!r} has a ref mapping with keys "
                "other than `ref`"
            )
        ref = value["ref"]
        if not isinstance(ref, str) or not ref:
            raise ParseError(
                f"instance {instance_name!r} has a ref mapping whose value "
                "is not a string"
            )
        refs.append(ref)
        return
    for item in value.values():
        _collect_profile_refs(item, instance_name, refs)


def _validate_profile_entries(entries: list[Instance]) -> None:
    """MN 112 "Validation" over a realization's instance list: unique
    names, known model types, well-formed `{ref:}` mappings, and
    references resolving to a declared instance or a built-in
    sequence."""
    seen: set[str] = set()
    repeated: list[str] = []
    for entry in entries:
        if entry.name in seen and entry.name not in repeated:
            repeated.append(entry.name)
        seen.add(entry.name)
    if repeated:
        raise ParseError(
            "duplicate instance name in profile: " + ", ".join(repeated)
        )
    for entry in entries:
        if entry.type not in _builtins["profile_instance_types"]:
            raise ParseError(
                f"instance {entry.name!r} realizes unknown model {entry.type!r}"
            )
    declared = {entry.name for entry in entries}
    for entry in entries:
        refs: list[str] = []
        _collect_profile_refs(entry.properties, entry.name, refs)
        for ref in refs:
            if ref in declared or ref in BUILTIN_SEQUENCE_SPECS:
                continue
            raise ResolutionError(
                f"instance {_debug_quote(entry.name)} references undefined "
                f"instance {_debug_quote(ref)}"
            )


class ProfileLoader:
    @classmethod
    def load_yaml(cls, text: str) -> Profile:
        try:
            data = yaml.load(text, Loader=_StrictProfileLoader)
        except yaml.YAMLError as exc:
            raise ParseError(f"invalid YAML realization: {exc}") from exc
        # Compare key sets rather than sorted key lists: a mapping key can
        # decode to a non-string (a YAML anchor-only key is None), and
        # sorting mixed types would raise TypeError instead of ParseError
        # (kaleidl/kaleidl-py#161).
        if not isinstance(data, dict) or set(data.keys()) != {
            "instances",
            "schema",
        }:
            raise ParseError(
                "a YAML realization is a mapping with exactly the keys "
                "`schema` and `instances`"
            )
        expected_schema = _builtins["profile_schema"]
        if data.get("schema") != expected_schema:
            raise ParseError(
                f"unsupported schema {data.get('schema')!r}; "
                f"expected {expected_schema!r}"
            )
        raw_instances = data.get("instances")
        if not isinstance(raw_instances, list):
            raise ParseError("`instances` must be a sequence")
        entries: list[Instance] = []
        for entry in raw_instances:
            if not isinstance(entry, dict) or set(entry.keys()) != {
                "name",
                "properties",
                "type",
            }:
                raise ParseError(
                    "each instance mapping has exactly the keys `name`, "
                    "`type` and `properties`"
                )
            name = entry["name"]
            instance_type = entry["type"]
            properties = entry["properties"]
            if not isinstance(name, str) or not name:
                raise ParseError("instance name must be a non-empty string")
            if not isinstance(instance_type, str) or not instance_type:
                raise ParseError(f"instance needs name and type: {name!r}")
            if not isinstance(properties, dict):
                raise ParseError(
                    f"instance {name!r} properties must be a mapping"
                )
            entries.append(
                Instance(name=name, type=instance_type, properties=properties)
            )
        _validate_profile_entries(entries)
        return Profile(instances={entry.name: entry for entry in entries})

    @classmethod
    def load_file(cls, path: str | Path) -> Profile:
        """Dispatches on the file extension: `.yaml`/`.yml` load through
        the YAML realization, anything else (`.lml`) through the LML
        realization — equivalent realizations derive the same instance
        data (MN 112 "Label style realizations"). When the native
        module is installed the YAML loader delegates to it (the
        optional accelerator); the LML file loader is the pure module
        loader so `import` resolution behaves the same on both
        backends."""
        suffix = Path(path).suffix.lower()
        if suffix in (".yaml", ".yml"):
            text = Path(path).read_text(encoding="utf-8")
            if NATIVE:
                return _native_profile_load(
                    _native.load_yaml, text, ParseError
                )
            return cls.load_yaml(text)
        return cls.load_lml_file(path)

    @classmethod
    def load_lml(cls, text: str) -> Profile:
        """Parse LML source (the textual MN 112 realization) through
        the sealed parsanol `lml` artifact. The source has no base
        path: an `import` in it is an error (use `load_lml_file` or
        `load_lml_with_base`)."""
        artifact = _lml_artifact()
        return profile_from_lml_tree(artifact.parse(text, "main"))

    @classmethod
    def load_lml_file(cls, path: str | Path) -> Profile:
        """Parse an LML profile file; its `import "path"` directives
        resolve relative to the file's directory (kaleidl/kaleidl-rs#87)."""
        return cls.load_lml_file_with_imports(path)[0]

    @classmethod
    def load_lml_file_with_imports(
        cls, path: str | Path
    ) -> tuple[Profile, list[str]]:
        """`load_lml_file` and the files it composed, in composition
        order (imported files before the importing file; the root file
        last)."""
        loader = _LmlLoader()
        loader.load_file(path)
        return loader.profile(), list(loader.composed)

    @classmethod
    def load_lml_with_base(cls, source: str, base_path: str | Path) -> Profile:
        """Parse LML source with a base directory its `import` paths
        resolve from — the string API's form of `load_lml_file`
        (kaleidl/kaleidl-rs#87)."""
        artifact = _lml_artifact()
        module = lml_module_from_tree(artifact.parse(source, "main"))
        loader = _LmlLoader()
        base = os.fspath(base_path)
        for import_path in module.imports:
            loader.load_file(os.path.join(base, import_path))
        loader.merge(module, "<source>")
        return loader.profile()


def load_profile(path: str | Path) -> Profile:
    """Load a LADL profile from a file path, dispatching on the
    realization: `.lml` (the LML realization) or `.yaml`/`.yml` (the
    YAML realization). Emits the profile-load telemetry event on the
    declared `kaleidl.profile` channel (attributes: the path)."""
    profile = ProfileLoader.load_file(path)
    log(
        "kaleidl.profile",
        "debug",
        "profile loaded",
        attributes={"path": os.fspath(path)},
    )
    return profile


def load_lml(source: str) -> Profile:
    return ProfileLoader.load_lml(source)


def load_lml_file(path: str | Path) -> Profile:
    return ProfileLoader.load_lml_file(path)


def load_lml_with_base(source: str, base_path: str | Path) -> Profile:
    return ProfileLoader.load_lml_with_base(source, base_path)


def load_lml_file_with_imports(
    path: str | Path,
) -> tuple[Profile, list[str]]:
    return ProfileLoader.load_lml_file_with_imports(path)


COMPILED_PROFILE_SCHEMA = "kaleidl-profile-compiled/1"


def profile_to_compiled(profile: Profile) -> str:
    """The compiled-profile form of a loaded profile (kaleidl/kaleidl-rs#86,
    kaleidl/kaleidl-rs#92): the cache envelope the Rust core writes — the
    same bytes every runtime writes for the same profile."""
    return json.dumps(
        {
            "schema": COMPILED_PROFILE_SCHEMA,
            "instances": [
                {
                    "name": instance.name,
                    "type": instance.type,
                    "properties": instance.properties,
                }
                for instance in profile.instances.values()
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def load_profile_compiled(source: str | bytes) -> Profile:
    """Loads a compiled profile (the inverse of profile_to_compiled) →
    Profile. The loaders' validation applies: a foreign schema tag is a
    ParseError, an unresolved `{ref:}` a ResolutionError."""
    try:
        data = json.loads(source)
    except (TypeError, ValueError) as exc:
        raise ParseError(f"compiled profile parse failed: {exc}") from exc
    if not isinstance(data, dict):
        raise ParseError("compiled profile parse failed: expected an object")
    if data.get("schema") != COMPILED_PROFILE_SCHEMA:
        raise ParseError(
            f"unsupported compiled profile schema {data.get('schema')!r}; "
            f"expected {COMPILED_PROFILE_SCHEMA!r}"
        )
    raw_instances = data.get("instances")
    if not isinstance(raw_instances, list):
        raise ParseError(
            "compiled profile parse failed: `instances` must be a list"
        )
    entries: list[Instance] = []
    for raw in raw_instances:
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("name"), str)
            or not raw["name"]
            or not isinstance(raw.get("type"), str)
            or not raw["type"]
        ):
            raise ParseError(
                "compiled profile instance must be an object with name and type"
            )
        properties = raw.get("properties")
        if properties is None:
            properties = {}
        if not isinstance(properties, dict):
            raise ParseError(
                f"instance {raw['name']!r} properties must be a mapping"
            )
        entries.append(
            Instance(name=raw["name"], type=raw["type"], properties=properties)
        )
    _validate_profile_entries(entries)
    return Profile(instances={entry.name: entry for entry in entries})


def profile_to_lml(profile: Profile) -> str:
    """Serialize a loaded profile to the canonical LML document (the
    inverse of load_lml), matching kaleidl-ts profileToLml and the
    pure-Ruby Kaleidl::Profile#to_lml."""
    if NATIVE:
        try:
            return _native.profile_to_lml(_profile_to_native(profile))
        except RuntimeError as exc:
            raise _native_error(exc) from exc
    return _pure_profile_to_lml(profile)


def _quote_lml(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _format_lml_value(value) -> str:
    if isinstance(value, str):
        return _quote_lml(value)
    if isinstance(value, bool):
        raise KaleidlError("cannot serialize boolean attribute")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        raise KaleidlError(f"cannot serialize non-integer number {value}")
    if isinstance(value, list):
        return "[" + ", ".join(_format_lml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        if len(value) == 1 and isinstance(value.get("ref"), str):
            return f"ref:({value['ref']})"
        inner = " ".join(
            f"{key} = {_format_lml_value(nested)}"
            for key, nested in value.items()
        )
        return f"{{ {inner} }}"
    if value is None:
        raise KaleidlError("cannot serialize null attribute")
    raise KaleidlError(f"cannot serialize {type(value).__name__} attribute")


def _write_lml_instance(instance: Instance) -> str:
    lines = [f"instance {instance.name} < {instance.type} {{"]
    for key, value in (instance.properties or {}).items():
        if key == "definition" and isinstance(value, str) and "\n" in value:
            lines.append(f"  definition {{\n{value}\n  }}")
            continue
        lines.append(f"  {key} = {_format_lml_value(value)}")
    lines.append("}")
    return "\n".join(lines)


def _pure_profile_to_lml(profile: Profile) -> str:
    body = "\n\n".join(
        _write_lml_instance(instance)
        for instance in profile.instances.values()
    )
    return f"{body}\n"


class LmlError(KaleidlError):
    """An LML (LutaML) profile failed to load: artifact verification,
    parse rejection, or a tree without the instance shape."""


# LML (LutaML) profile loading — the textual MN 112 realization —
# through the sealed parsanol `ladl` grammar artifact.
#
# Provenance: parsanol/grammars grammars/ladl.parg (the `ladl` flavor,
# the MN 112 LADL labeling-profile realization), artifact
# sha256:8589c19b551a97bdd94c20320c14bf45a4d0bb3b23ada2b47d69dfba9a6e8608,
# compiled with parsanol 1.8.18.3. This is parsanol/grammars' re-baked
# capture-token seal: the grammar marks every lexical keyword and
# punctuation token as a named capture, and the mapper strips them
# (`_decapture`). The registry's corpus freezes the kaleidl golden fixtures.
# Re-vendor the artifact from parsanol/grammars when its seal changes —
# never hand-edit it here. The seal is a raw-byte digest, so the
# artifact travels as a vendored data file and PargArtifact re-verifies
# it on every load.
LML_ARTIFACT_CHECKSUM = (
    "sha256:8589c19b551a97bdd94c20320c14bf45a4d0bb3b23ada2b47d69dfba9a6e8608"
)


@functools.lru_cache(maxsize=1)
def _lml_artifact():
    from parsanol import PargArtifact

    artifact_text = (
        importlib.resources.files("kaleidl") / "lml_artifact.json"
    ).read_text(encoding="utf-8")
    return PargArtifact(artifact_text)


def _unquote(raw: str) -> str:
    """Strip one level of quoting and the escape backslashes: the raw
    span text `"a \\"b\\""` yields `a "b"`."""
    inner = raw
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        inner = raw[1:-1]
    return re.sub(r"\\(.)", r"\1", inner)


def _span(node, key: str) -> str:
    try:
        return node[key]["value"]
    except (KeyError, TypeError):
        raise LmlError(f"LML parse tree: missing span {key!r}") from None


def _items(node):
    """The items of a repetition site (`block`, `array`, the instance
    spine). The parslet shape law flattens a single iteration to the
    bare node, an empty repetition to null (or the empty string) —
    normalize to a list."""
    if not node:
        return []
    if isinstance(node, list):
        return node
    return [node]


def _map_value(node):
    """Map a parsanol `lml` value node to the property value the engine
    consumes (the YAML property conventions)."""
    if "string" in node:
        return _unquote(_span(node, "string"))
    if "integer" in node:
        return int(_span(node, "integer"))
    if "symbol" in node:
        # A bare identifier is a reference: `{ref: Name}`.
        return {"ref": _span(node, "symbol")}
    if "ref" in node:
        return {"ref": _span(node["ref"], "symbol")}
    if "prose" in node:
        # Free text inside braces. The `ladl` artifact captures the body as
        # `definition_text` inside the `prose` node; the older `lml` seal
        # carried the braced span in `prose` itself — accept both.
        prose = node["prose"]
        if isinstance(prose, dict) and "value" in prose:
            raw = _span(node, "prose")
        else:
            raw = ((prose or {}).get("definition_text") or {}).get("value", "")
        return re.sub(r"[}\s]+$", "", re.sub(r"^[{ \n\r\t]+", "", raw))
    if "array" in node:
        return [
            _map_value(item)
            for item in _items(node["array"])
            if not (isinstance(item, dict) and "comment_line" in item)
        ]
    if "block" in node:
        # Inline block: a nested attribute object.
        out = {}
        for entry in _items(node["block"]):
            attr = entry.get("attr") if isinstance(entry, dict) else None
            if not attr:
                continue
            out[_span(attr, "key")] = _map_value(attr)
        return out
    raise LmlError("unreachable LML value kind")


def _is_blank_span(node: dict) -> bool:
    """A bare span node holding only whitespace — the parse tree of a
    document of blank lines, which carries no instance."""
    value = node.get("value")
    return "offset" in node and isinstance(value, str) and not value.strip()


def _debug_quote(value: str) -> str:
    """Quote a name or path the way the core's `{:?}` does in error
    messages."""
    return json.dumps(value, ensure_ascii=False)


@dataclass
class LmlInstanceDecl:
    """One parsed instance declaration: its mapped data and whether the
    `override` keyword preceded it (kaleidl/kaleidl-rs#87)."""
    instance: Instance
    override: bool


@dataclass
class LmlModule:
    """One LML source's top-level statements (kaleidl/kaleidl-rs#87): its
    `import "path"` directives in file order, and the instances it
    declares."""
    imports: list[str]
    instances: list[LmlInstanceDecl]


_CAPTURE_TOKENS = frozenset(
    {
        "keyword_instance",
        "keyword_isa",
        "keyword_definition",
        "keyword_ref",
        "keyword_import",
        "lt_header",
        "equals_attr",
        "semicolon_isa",
        "colon_ref",
        "lparen_ref",
        "rparen_ref",
        "lbrace_attr_block",
        "rbrace_attr_block",
        "lbrace_inline_block",
        "rbrace_inline_block",
        "lbrace_prose_block",
        "rbrace_prose_block",
        "lbracket_array",
        "rbracket_array",
        "comma_array",
        "comma_array_trailing",
    }
)


def _decapture(node):
    """Strip the registry artifact's lexical-token captures from a parse
    tree (kaleidl/kaleidl-rs#87): capture-only nodes (punctuation and
    keywords) are dropped, and the `definition` shorthand's key capture
    (`key: { keyword_definition: span }`) unwraps to the span."""
    if isinstance(node, list):
        out = []
        for item in node:
            cleaned = _decapture(item)
            if isinstance(cleaned, dict) and not cleaned:
                continue
            out.append(cleaned)
        return out
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key in _CAPTURE_TOKENS:
                continue
            if (
                key == "key"
                and isinstance(value, dict)
                and "keyword_definition" in value
            ):
                out[key] = value["keyword_definition"]
                continue
            out[key] = _decapture(value)
        return out
    return node


def lml_module_from_tree(tree) -> LmlModule:
    """Map a parsanol `lml` parse tree to the module it declares (no
    validation, no import resolution — profile_from_lml_tree and the
    file loaders do that)."""
    imports: list[str] = []
    instances: list[LmlInstanceDecl] = []
    for node in _items(_decapture(tree)):
        if isinstance(node, dict) and node.get("import") is not None:
            path = _unquote(_span(node["import"], "string"))
            if path == "":
                raise LmlError("LML import: the path is empty")
            imports.append(path)
            continue
        inst = node.get("instance") if isinstance(node, dict) else None
        if not inst:
            # Comments are captured by the `ladl` artifact wherever `sp`
            # appears; skip them at the instance spine. A document of blank
            # lines parses to a bare whitespace span: nothing to map either,
            # and the empty profile, as the reference reads it.
            if isinstance(node, dict) and (
                "comment_line" in node or _is_blank_span(node)
            ):
                continue
            raise LmlError("LML parse tree: expected an instance node")
        # The quoted-name header form (Type "Name") captures the name
        # with its quotes; normalize to the bare identifier.
        raw_name = (inst.get("name") or {}).get("value") or ""
        name = _unquote(raw_name) if raw_name.startswith('"') else raw_name
        properties = {}
        isa_type = None
        for entry in _items(inst.get("block")):
            if not isinstance(entry, dict):
                continue
            isa = entry.get("isa")
            if isa:
                isa_type = (isa.get("type") or {}).get("value")
                continue
            attr = entry.get("attr")
            if not attr:
                continue
            properties[_span(attr, "key")] = _map_value(attr)
        instance_type = (inst.get("type") or {}).get("value") or isa_type
        if not name or not instance_type:
            raise LmlError("LML parse tree: instance needs name and type")
        instances.append(
            LmlInstanceDecl(
                instance=Instance(
                    name=name, type=instance_type, properties=properties
                ),
                override=inst.get("override") is not None,
            )
        )
    return LmlModule(imports=imports, instances=instances)


def profile_from_lml_tree(tree) -> Profile:
    """Map a parsanol `lml` parse tree to the Profile the engine
    consumes. The tree is one LML source without a file path: an
    `import` in it is an error (only the file loaders resolve imports —
    use load_lml_file or load_lml_with_base)."""
    module = lml_module_from_tree(tree)
    if module.imports:
        raise LmlError(
            f"LML import {_debug_quote(module.imports[0])} requires a base "
            "path: load the profile from a file (load_lml_file) or pass "
            "its directory (load_lml_with_base)"
        )
    override = next(
        (decl for decl in module.instances if decl.override), None
    )
    if override is not None:
        raise LmlError(
            f"override of instance {_debug_quote(override.instance.name)}: "
            "no imported base instance to replace"
        )
    entries = [decl.instance for decl in module.instances]
    _validate_profile_entries(entries)
    return Profile(instances={entry.name: entry for entry in entries})


class _LmlLoader:
    """The loader state while an LML profile's imports compose
    (kaleidl/kaleidl-rs#87): the instance list so far, each entry's
    declaring file, the modules already merged (diamond imports load
    once), and the stack being loaded (cycle detection)."""

    def __init__(self):
        self.instances: list[Instance] = []
        self.origins: list[str] = []
        self.index: dict[str, int] = {}
        self.composed: list[str] = []
        self.loaded: set[str] = set()
        self.stack: list[str] = []

    def load_file(self, path: str | Path) -> None:
        path_text = os.fspath(path)
        try:
            canonical = os.path.realpath(path_text, strict=True)
        except OSError as exc:
            raise LmlError(f"cannot read {path_text}: {exc}") from exc
        if canonical in self.stack:
            chain = [*self.stack, canonical]
            raise LmlError("LML import cycle: " + " -> ".join(chain))
        if canonical in self.loaded:
            return
        try:
            source = Path(canonical).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise LmlError(f"cannot read {canonical}: {exc}") from exc
        tree = _lml_artifact().parse(source, "main")
        module = lml_module_from_tree(tree)
        directory = os.path.dirname(canonical)
        self.stack.append(canonical)
        for import_path in module.imports:
            self.load_file(os.path.join(directory, import_path))
        self.stack.pop()
        self.merge(module, canonical)
        self.loaded.add(canonical)
        self.composed.append(canonical)

    def merge(self, module: LmlModule, origin: str) -> None:
        """Merge a module's own instances into the composition: an
        `override` replaces the same-named instance at its position (the
        instance type must not change); an unmarked duplicate name is a
        duplicate-instance error naming both files."""
        for decl in module.instances:
            instance = decl.instance
            name = instance.name
            if decl.override:
                at = self.index.get(name)
                if at is None:
                    raise LmlError(
                        f"override of instance {_debug_quote(name)}: no "
                        f"instance of that name is declared ({origin})"
                    )
                current = self.instances[at]
                if current.type != instance.type:
                    raise LmlError(
                        f"override of instance {_debug_quote(name)} changes "
                        f"its type from {_debug_quote(current.type)} to "
                        f"{_debug_quote(instance.type)} ({origin})"
                    )
                self.instances[at] = instance
            elif name in self.index:
                at = self.index[name]
                raise ParseError(
                    "duplicate instance name in profile: "
                    f"{name} (declared in {self.origins[at]} and {origin})"
                )
            else:
                self.index[name] = len(self.instances)
                self.instances.append(instance)
                self.origins.append(origin)

    def profile(self) -> Profile:
        _validate_profile_entries(self.instances)
        return Profile(
            instances={entry.name: entry for entry in self.instances}
        )


@dataclass
class Entry:
    element: Element
    etype: str
    labeller: Instance
    labeller_name: str
    context_name: str
    carrier_object_id: int
    carrier_entry: "Entry | None"
    position: int | None
    raw_value: str | None
    parent_hier: str | None
    parent_entry: "Entry | None"
    hierarchical: str | None
    local: str | None = None
    global_: str | None = None
    # The hierarchical separator the entry's path was joined with.
    separator: str = "."
    # The element's `target` id (kaleidl/kaleidl-rs#103), captured when
    # the element is planned: the element whose label the template's
    # `%target…` placeholders render.
    target: str | None = None
    # The labeller's `anchor` pattern rendered with this element's
    # bindings, before target resolution and before uniqueness suffixing
    # (kaleidl/kaleidl-rs#136); None when the labeller declares no
    # anchor or the pattern renders empty.
    anchor: str | None = None
    anchor_base: str | None = None


@dataclass
class LabelError:
    """One element that failed while labeling under the error-tolerant
    engine (kaleidl/kaleidl-rs#136): the element id (None when the
    element has no id), the KALEIDL_* diagnostic code and the error
    message."""

    element: str | None
    code: str
    message: str

    def diagnostic(self) -> precono.Diagnostic:
        """This failure as a precono.Diagnostic (see
        diagnostic_for_label_error): its code, severity, message and
        `kaleidl.element` metadata when it names an element."""
        return diagnostic_for_label_error(self)

    def to_dict(self) -> dict:
        return {
            "element": self.element,
            "code": self.code,
            "message": self.message,
        }


@dataclass
class LabelReport:
    """The result of `Engine.label_report`: the labels of every element
    that rendered (a `Result`) and the per-element `LabelError` records,
    in document/plan order (kaleidl/kaleidl-rs#136)."""

    result: Result
    errors: list[LabelError] = field(default_factory=list)


@dataclass
class DocumentFinding:
    """One document-lint finding (kaleidl/kaleidl-rs#136): the rule's
    code, severity, the element id it names (None when it names none)
    and the message."""

    code: str
    severity: str
    element: str | None
    message: str

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "element": self.element,
            "message": self.message,
        }

    @property
    def diagnostic(self) -> precono.Diagnostic:
        """This finding as a precono.Diagnostic (see
        diagnostic_for_document_finding)."""
        return diagnostic_for_document_finding(self)


def lint_document(tree: Element) -> list[DocumentFinding]:
    """The document lint (kaleidl/kaleidl-rs#136): structural findings
    over a content tree, in depth-first pre-order; per element, findings
    in a fixed order — missing_element_id, duplicate_element_id,
    self_target, dangling_target. Needs no profile."""
    elements = list(tree.each())
    all_ids = {
        element.id for element in elements if element.id is not None
    }
    seen: set[str] = set()
    findings: list[DocumentFinding] = []
    for element in elements:
        element_id = element.id
        if element_id is None or element_id == "":
            findings.append(DocumentFinding(
                code="missing_element_id",
                severity="warning",
                element=None,
                message=(
                    f"Element of type '{element.type}' has no id."
                ),
            ))
        else:
            if element_id in seen:
                findings.append(DocumentFinding(
                    code="duplicate_element_id",
                    severity="error",
                    element=element_id,
                    message=(
                        f"Element id '{element_id}' is used by more than "
                        "one element."
                    ),
                ))
            seen.add(element_id)
        target = element.target
        if target is not None:
            if element_id and target == element_id:
                findings.append(DocumentFinding(
                    code="self_target",
                    severity="error",
                    element=element_id,
                    message=f"Element '{element_id}' targets itself.",
                ))
            if target not in all_ids:
                if element_id:
                    message = (
                        f"Element '{element_id}' targets unknown element "
                        f"id '{target}'."
                    )
                else:
                    message = (
                        "Element without id targets unknown element id "
                        f"'{target}'."
                    )
                findings.append(DocumentFinding(
                    code="dangling_target",
                    severity="error",
                    element=element_id or None,
                    message=message,
                ))
    return findings


def _error_code(error: BaseException) -> str:
    """The KALEIDL_* diagnostic code for an error (the Error mapping)."""
    return diagnostic_for(error).code


def _label_error(entry: Entry, error: BaseException) -> LabelError:
    """The LabelError for a plan entry that failed to render or resolve."""
    return LabelError(
        element=entry.element.id or None,
        code=_error_code(error),
        message=str(error),
    )


def _clear_entry(entry: Entry) -> None:
    """Drop a failed entry's rendered fields so it is omitted from the
    error-tolerant result."""
    entry.local = None
    entry.global_ = None
    entry.anchor = None
    entry.anchor_base = None


def _entry_has_markers(entry: Entry) -> bool:
    return any(
        text is not None and _has_target_marker(text)
        for text in (entry.local, entry.global_, entry.anchor_base)
    )


def _snapshot(element: Element) -> dict:
    """The labeled tree's mirror (kaleidl/kaleidl-rs#91): every node's
    element and declared context keyed by child-index position — what
    `relabel` reads the ancestor frames off and splices into. Holding
    the elements keeps their ids (the carrier identity) valid."""
    return {
        "element": element,
        "declared": element.context,
        "children": [_snapshot(child) for child in element.children],
    }


class Engine:
    """The LADL labeling evaluator (MN 112 "Algorithm to resolve the
    label for a content element") over a profile and a content tree.

    When the native module is installed the run delegates to it and
    the labels/Result surface is rebuilt from the returned map (see
    _native_label); the walk bookkeeping (`plan`, `totals`) then stays
    empty — it is the pure walk's intermediate state. Construction
    always validates through the pure Resolver, so profile errors
    raise the same canonical messages on both backends."""

    def __init__(self, profile: Profile | Resolver, labels: dict | None = None):
        self.resolved = (
            profile if isinstance(profile, Resolver) else Resolver(profile)
        )
        self.labels_input = labels or {}
        self.plan: list[Entry] = []
        # The element path of each plan entry (parallel to `plan`): the
        # range a relabel splices (kaleidl/kaleidl-rs#91).
        self.paths: list[list[int]] = []
        # The labeled tree's mirror, set by `label` and spliced by
        # `relabel`; None before the first label.
        self.snapshot: dict | None = None
        # The native relabel session, when the native backend served
        # the run and the module carries the core's `Session`.
        self._native_session = None
        self.totals: dict[tuple, int] = {}
        self.counts: dict[tuple, int] = {}
        self.labels: dict[str, Label] = {}
        self.result = Result()

    def label(self, root: Element) -> "Engine":
        """Walks the tree and returns self; read the labels through
        `labels` / `result`. The labeled tree stays mirrored by the
        engine, so `relabel` can edit the labeling afterwards."""
        # The native backend serves the run when the module is
        # installed and the inputs fit its shapes; the pure walk is
        # the reference and the fallback.
        self.snapshot = _snapshot(root)
        self._native_session = None
        if NATIVE and self._native_label(root):
            return self
        self.plan = []
        self.paths = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()
        self._walk(root, [], [])
        self._render()
        return self

    def label_report(self, root: Element) -> LabelReport:
        """Error-tolerant labeling (kaleidl/kaleidl-rs#136): the strict
        `label` plan, then each element rendered independently. A
        planning failure returns an empty Result and the single error
        (element None); a render or target-resolution failure omits that
        element from the result and records a LabelError for it, while
        every other element keeps its planned labels. Errors are in
        document/plan order; an empty error list makes the result
        identical to `label()`."""
        self.snapshot = _snapshot(root)
        self._native_session = None
        self.plan = []
        self.paths = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()
        try:
            self._walk(root, [], [])
        except KaleidlError as error:
            self.plan = []
            self.paths = []
            self.totals = {}
            self.counts = {}
            self.labels = {}
            self.result = Result()
            return LabelReport(
                result=self.result,
                errors=[LabelError(
                    element=None,
                    code=_error_code(error),
                    message=str(error),
                )],
            )

        failed: set[int] = set()
        errors: list[tuple[int, LabelError]] = []
        for index in range(len(self.plan)):
            try:
                self._render_entry(index)
            except KaleidlError as error:
                failed.add(index)
                entry = self.plan[index]
                errors.append((index, _label_error(entry, error)))
                _clear_entry(entry)

        # Target resolution in passes: an entry whose markers fail to
        # resolve is dropped, and the remaining entries resolve again
        # against the surviving set, so an element that depends on a
        # failed element's target fails the same way.
        usable = set(range(len(self.plan))) - failed
        while True:
            resolutions: dict[int, tuple] = {}
            new_failures: list[tuple[int, KaleidlError]] = []
            for index in sorted(usable):
                entry = self.plan[index]
                if not _entry_has_markers(entry):
                    continue
                try:
                    resolutions[index] = self._resolve_entry_markers(
                        entry, usable
                    )
                except KaleidlError as error:
                    new_failures.append((index, error))
            if not new_failures:
                for index, (local, glob, anchor_base) in resolutions.items():
                    self.plan[index].local = local
                    self.plan[index].global_ = glob
                    self.plan[index].anchor_base = anchor_base
                break
            for index, error in new_failures:
                usable.discard(index)
                entry = self.plan[index]
                errors.append((index, _label_error(entry, error)))
                _clear_entry(entry)

        self._assign_anchors()
        self._rebuild_result()
        errors.sort(key=lambda pair: pair[0])
        return LabelReport(
            result=self.result,
            errors=[error for _, error in errors],
        )

    def relabel(self, path: list[int], subtree: Element) -> "Engine":
        """Re-labels one replaced subtree from the checkpoint the last
        `label` (or `relabel`) left — the core's incremental relabel
        (kaleidl/kaleidl-rs#91). `path` is the child-index path of the
        replaced element from the tree root (`[1, 0]` is the first
        child of the root's second child) and `subtree` its new
        content. The rest of the tree is not walked again: the subtree
        is planned from the counters as they stood at its entry, the
        counters are replayed over the entries after it, and only the
        labels that moved are rendered again — `labels` and `result`
        then equal a full `label` of the edited tree. Returns self."""
        if self.snapshot is None:
            raise KaleidlError("relabel requires a completed label()")
        path = list(path)
        if self._native_session is not None:
            return self._native_relabel(path, subtree)

        # 1. The ancestor frames, from the snapshot at `path`; a path
        #    the labeled tree does not have is an error.
        ancestors: list[dict] = []
        prefix: list[int] = []
        node = self.snapshot
        for index in path:
            ancestors.append({
                "element": node["element"],
                "declared": node["declared"],
                "entry": self._entry_at_path(prefix),
            })
            if index >= len(node["children"]):
                raise KaleidlError(
                    f"relabel path {path} is not in the labeled tree"
                )
            node = node["children"][index]
            prefix = [*prefix, index]

        # 2. The plan range the replaced subtree occupies (contiguous:
        #    the plan is in document order, the lexicographic path order).
        def inside(p: list[int]) -> bool:
            return len(p) >= len(path) and p[:len(path)] == path

        lo, hi = 0, len(self.paths)
        while lo < hi:
            mid = (lo + hi) // 2
            if not inside(self.paths[mid]) and self.paths[mid] < path:
                lo = mid + 1
            else:
                hi = mid
        start = lo
        end = start
        while end < len(self.paths) and inside(self.paths[end]):
            end += 1

        # 3. The counter state at the subtree's entry, and the final
        #    counts before the edit.
        pre_counts: dict[tuple, int] = {}
        pre_totals: dict[tuple, int] = {}
        self._replay_counters(self.plan[:start], pre_counts, pre_totals)
        old_final_counts = dict(self.counts)

        # 4. Walk the new subtree from the state before the old one.
        self.counts, self.totals = pre_counts, pre_totals
        old_plan_len = len(self.plan)
        self._walk(subtree, ancestors, list(path))
        added = len(self.plan) - old_plan_len

        # 5. Splice the new entries over the old range.
        new_entries = self.plan[old_plan_len:]
        new_paths = self.paths[old_plan_len:]
        self.plan = self.plan[:start] + new_entries + self.plan[end:old_plan_len]
        self.paths = self.paths[:start] + new_paths + self.paths[end:old_plan_len]

        # 6. Replay the counters over the entries after the subtree:
        #    positions, raw values and hierarchical paths that moved are
        #    recomputed; entries whose data did not move keep theirs.
        needs_render = [False] * len(self.plan)
        for i in range(start, start + added):
            needs_render[i] = True
        for i in range(start + added, len(self.plan)):
            entry = self.plan[i]
            parent_hier = (
                entry.parent_entry.hierarchical
                if entry.parent_entry is not None else None
            )
            key = self._counter_key_of(
                entry.carrier_object_id, entry.labeller_name, parent_hier
            )
            if entry.position is not None:
                position = self._increment_counter_key(key)
                raw = self._sequence_raw(entry.labeller, position)
            else:
                raw = entry.raw_value
                if raw is not None:
                    self._take_explicit_key(key, raw)
                position = None
            hierarchical = self._join_hierarchical(parent_hier, raw, entry.separator)
            if (entry.parent_hier != parent_hier or entry.position != position
                    or entry.raw_value != raw
                    or entry.hierarchical != hierarchical):
                needs_render[i] = True
            entry.parent_hier = parent_hier
            entry.position = position
            entry.raw_value = raw
            entry.hierarchical = hierarchical

        # 7. Any entry whose counter key's final count changed (the
        #    template conditions select by the final count) renders again
        #    too — the entries before the subtree included.
        for i, flag in enumerate(needs_render):
            if flag:
                continue
            entry = self.plan[i]
            key = self._counter_key_of(
                entry.carrier_object_id, entry.labeller_name, entry.parent_hier
            )
            if old_final_counts.get(key) != self.counts.get(key):
                needs_render[i] = True

        # 8. Render the affected entries; an entry whose carrier's label
        #    changed renders again as well (its %parent moved).
        old_globals = [entry.global_ for entry in self.plan]
        while True:
            for i, flag in enumerate(needs_render):
                if flag:
                    self._render_entry(i)
            propagated = False
            for j, old in enumerate(old_globals):
                if old != self.plan[j].global_:
                    old_globals[j] = self.plan[j].global_
                    for i, flag in enumerate(needs_render):
                        if not flag and self.plan[i].carrier_entry is self.plan[j]:
                            needs_render[i] = True
                            propagated = True
            if not propagated:
                break
        # A target reference (`%target…`, kaleidl/kaleidl-rs#103)
        # resolves against the whole label map: a target elsewhere in
        # the tree may have moved in the replay. With any target in the
        # plan, render the whole plan again and rebuild, so every
        # reference is re-resolved; the incremental reuse is skipped.
        if any(entry.target is not None for entry in self.plan):
            self._render()
            self._splice_snapshot(path, subtree)
            return self
        self._assign_anchors()
        self._rebuild_result()

        # 9. Splice the subtree into the snapshot for the next relabel.
        self._splice_snapshot(path, subtree)
        return self

    def _entry_at_path(self, path: list[int]) -> Entry | None:
        """The plan entry at exactly `path`, or None (a binary search
        over the document-ordered paths)."""
        lo, hi = 0, len(self.paths)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.paths[mid] < path:
                lo = mid + 1
            else:
                hi = mid
        if lo < len(self.paths) and self.paths[lo] == path:
            return self.plan[lo]
        return None

    @staticmethod
    def _replay_counters(entries, counts: dict, totals: dict) -> None:
        """Replay the counter steps of `entries` into `counts` and
        `totals` — what the walk did to them — so a relabel rebuilds
        the state at any point of the plan."""
        for entry in entries:
            key = (
                entry.carrier_object_id,
                entry.labeller_name,
                entry.parent_hier or "",
            )
            counts[key] = counts.get(key, 0) + 1
            if entry.position is not None:
                totals[key] = totals.get(key, 0) + 1
            elif (entry.raw_value and entry.raw_value.isascii()
                    and entry.raw_value.isdigit()):
                totals[key] = int(entry.raw_value)

    def _splice_snapshot(self, path: list[int], subtree: Element) -> None:
        """Replaces the snapshot node at `path` with `subtree`'s (the
        path was validated against the snapshot above)."""
        if not path:
            self.snapshot = _snapshot(subtree)
            return
        node = self.snapshot
        for index in path[:-1]:
            node = node["children"][index]
        node["children"][path[-1]] = _snapshot(subtree)

    def _native_relabel(self, path: list[int], subtree: Element) -> "Engine":
        """The native session serves the relabel; the labels and the
        Result are rebuilt from its map over the spliced mirror."""
        try:
            self._native_session.relabel(path, _element_to_native(subtree))
            native_map = self._native_session.labels_by_element_id()
        except RuntimeError as exc:
            raise _native_error(exc) from exc
        self._splice_snapshot(path, subtree)
        rendered = {
            element_id: Label(
                value=entry["value"],
                reference=entry["reference"],
                hierarchical=entry.get("hierarchical"),
                sequence_value=entry.get("sequence_value"),
                position=entry.get("position"),
                labeller_id=entry.get("labeller_id"),
                content_element=element_id,
                anchor=entry.get("anchor"),
            )
            for element_id, entry in native_map.items()
        }
        self.plan = []
        self.paths = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()
        self._attach_labels(rendered)
        return self

    def _native_shaped(self, root: Element) -> bool:
        """True when the delegation is faithful. The module's label
        map is keyed by element id, so every element must carry a
        unique non-empty id for the rebuilt Result to keep the
        identity association the pure Result tracks (idless and
        duplicated-id trees fall back to the pure walk); the host
        labels must be plain strings."""
        if self.labels_input and not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in self.labels_input.items()
        ):
            return False
        seen: set[str] = set()
        stack = [root]
        while stack:
            element = stack.pop()
            if not element.id or element.id in seen:
                return False
            seen.add(element.id)
            stack.extend(element.children)
        return True

    def _native_label(self, root: Element) -> bool:
        """Run kaleidl_native.label over the converted profile and
        tree and rebuild this engine's `labels` dict and `Result` from
        the returned element-id → label map, in the tree's document
        walk order (the same order the pure plan renders in). Returns
        False — leaving the engine untouched — when the inputs are not
        in the module's shape, so the pure walk serves the run and
        raises its own canonical errors."""
        if not self._native_shaped(root):
            return False
        _ensure_cldr_data()
        try:
            native_map = _native.label(
                _profile_to_native(self.resolved.profile),
                _element_to_native(root),
                self.labels_input or None,
            )
        except RuntimeError as exc:
            if _NATIVE_SHAPE_MESSAGE in str(exc):
                return False
            raise _native_error(exc) from exc
        rendered = {
            element_id: Label(
                value=entry["value"],
                reference=entry["reference"],
                hierarchical=entry.get("hierarchical"),
                sequence_value=entry.get("sequence_value"),
                position=entry.get("position"),
                labeller_id=entry.get("labeller_id"),
                content_element=element_id,
                anchor=entry.get("anchor"),
            )
            for element_id, entry in native_map.items()
        }
        self.plan = []
        self.paths = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()
        self._attach_labels(rendered)
        # The core's relabel session (kaleidl/kaleidl-rs#91), when the
        # module carries it: `relabel` then runs in the core.
        self._native_session = None
        if getattr(_native, "Session", None) is not None:
            try:
                self._native_session = _native.Session(
                    _profile_to_native(self.resolved.profile),
                    _element_to_native(root),
                    self.labels_input or None,
                )
            except RuntimeError as exc:
                raise _native_error(exc) from exc
        return True

    def _walk(self, element: Element, ancestors: list[dict],
              path: list[int]):
        labeller, context_name, label_carrier = self._resolve_own_label(
            element, ancestors
        )
        association = self._nearest_association(element, ancestors)
        frame = {"element": element, "declared": element.context, "entry": None}
        if labeller is not None:
            frame["entry"] = self._plan_element(
                element, labeller, context_name, label_carrier,
                association, ancestors, path,
            )
        ancestors.append(frame)
        for index, child in enumerate(element.children):
            path.append(index)
            self._walk(child, ancestors, path)
            path.pop()
        ancestors.pop()

    def _resolve_own_label(self, element: Element, ancestors: list[dict]):
        if element.context:
            labeller = self.resolved.labeller_for_context(
                element.context, element.type
            )
            if labeller is not None:
                carrier = {
                    "element": element,
                    "context_name": element.context,
                    "entry": None,
                }
                return labeller, element.context, carrier
        for frame in reversed(ancestors):
            if not frame["declared"]:
                continue
            labeller = self.resolved.labeller_for_context(
                frame["declared"], element.type
            )
            if labeller is not None:
                return labeller, frame["declared"], frame
        return None, None, None

    def _nearest_association(
        self, element: Element, ancestors: list[dict]
    ) -> dict | None:
        if element.context:
            return {
                "element": element,
                "context_name": element.context,
                "entry": None,
            }
        for frame in reversed(ancestors):
            if frame["declared"]:
                return frame
        return None

    def _plan_element(self, element, labeller, context_name, label_carrier,
                      scope_association, ancestors, path) -> Entry:
        parent = self._find_parent_entry(labeller, ancestors)
        parent_hier = parent.hierarchical if parent is not None else None
        # MN 112 Labeller#hierarchical_separator: the separator written
        # after the parent entry's labeller value in the hierarchical
        # path (default "."). A lettered-part labeller declares " ".
        # This labeller's own `parent_separator` overrides it, so an
        # asset can join "1-1" under a clause whose subclauses stay "1.1".
        sep_value = labeller.properties.get("parent_separator")
        if sep_value is None:
            sep_value = (
                parent.labeller.properties.get("hierarchical_separator")
                if parent is not None else None
            )
        separator = "." if sep_value is None else str(sep_value)
        if element.number is not None:
            # An explicit number takes no sequence position: it is the
            # element's sequence value verbatim, and an all-digit
            # number moves the counter so the next sibling follows on
            # from it (an author numbering by hand expects that); any
            # other number leaves the counter where it was.
            self._take_explicit(
                label_carrier, labeller, parent_hier, element.number
            )
            position = None
            raw = element.number
        else:
            position = self._increment_counter(
                label_carrier, labeller, parent_hier
            )
            raw = self._sequence_raw(labeller, position)
        entry = Entry(
            element=element,
            etype=element.type,
            labeller=labeller,
            labeller_name=self.resolved.instance_name_of(labeller),
            context_name=context_name,
            carrier_object_id=id(label_carrier["element"]),
            carrier_entry=(
                scope_association["entry"]
                if scope_association is not None else None
            ),
            position=position,
            raw_value=raw,
            parent_hier=parent_hier,
            parent_entry=parent,
            hierarchical=self._join_hierarchical(parent_hier, raw, separator),
            separator=separator,
            target=element.target,
        )
        if scope_association is not None and scope_association["element"] is element:
            scope_association["entry"] = entry
            entry.carrier_entry = entry
        self.plan.append(entry)
        self.paths.append(list(path))
        return entry

    def _find_parent_entry(self, labeller: Instance, ancestors: list[dict]):
        parent_name = labeller.ref("parent")
        if not parent_name:
            return None
        parent_labeller = self.resolved.profile.instance(parent_name)
        if parent_labeller is None:
            raise ResolutionError(
                f"labeller "
                f"{_debug_quote(self.resolved.instance_name_of(labeller))} "
                f"references undefined parent labeller "
                f"{_debug_quote(parent_name)}"
            )
        chain = self.resolved.ancestor_chain(
            self.resolved.instance_name_of(labeller)
        )
        for frame in reversed(ancestors):
            entry = frame["entry"]
            if entry is not None and entry.labeller_name in chain:
                return entry
        parent_type = parent_labeller.properties.get("type")
        for frame in reversed(ancestors):
            entry = frame["entry"]
            if entry is not None and entry.etype == parent_type:
                return entry
        return None

    def _counter_key_of(self, carrier_object_id: int, labeller_name: str,
                        parent_hier: str | None) -> tuple:
        """The counter key of a carrier, labeller and hierarchical
        scope — the same key for a frame and for a plan entry's
        recorded values."""
        return (carrier_object_id, labeller_name, parent_hier or "")

    def _counter_key(self, carrier: dict, labeller: Instance,
                     parent_hier: str | None) -> tuple:
        return self._counter_key_of(
            id(carrier["element"]),
            self.resolved.instance_name_of(labeller),
            parent_hier,
        )

    def _increment_counter(self, carrier: dict, labeller: Instance,
                           parent_hier: str | None) -> int:
        return self._increment_counter_key(
            self._counter_key(carrier, labeller, parent_hier)
        )

    def _increment_counter_key(self, key: tuple) -> int:
        """Take the next position of `key`: one more element labeled,
        one more position taken. Elements labeled per counter key,
        explicit numbers included, are what the template conditions
        count."""
        self.counts[key] = self.counts.get(key, 0) + 1
        self.totals[key] = self.totals.get(key, 0) + 1
        return self.totals[key]

    def _take_explicit(self, carrier: dict, labeller: Instance,
                       parent_hier: str | None, number: str) -> None:
        self._take_explicit_key(
            self._counter_key(carrier, labeller, parent_hier), number
        )

    def _take_explicit_key(self, key: tuple, number: str) -> None:
        self.counts[key] = self.counts.get(key, 0) + 1
        if number and number.isascii() and number.isdigit():
            self.totals[key] = int(number)

    def _sequence_raw(self, labeller: Instance, position: int) -> str | None:
        sequence = labeller.ref("sequence")
        if not sequence:
            return None
        return value_for(
            self._lookup_sequence(sequence), position,
            lookup=self._sequence_instance,
        )

    def _sequence_instance(self, name: str) -> Instance | None:
        """Sequence reference resolution (the gem's
        Resolver#lookup_sequence): a declared sequence instance, else
        the default registry; None when neither resolves."""
        instance = self.resolved.profile.instance(name)
        if instance is not None and instance.type in (
            "NumericSequence", "CharacterSequence",
        ):
            return instance
        return Registry.lookup(name)

    def _lookup_sequence(self, name: str) -> Instance:
        instance = self._sequence_instance(name)
        if instance is None:
            raise ResolutionError(
                f"undefined sequence: {_debug_quote(name)}"
            )
        return instance

    @staticmethod
    def _join_hierarchical(parent_hier: str | None, raw: str | None,
                           separator: str = "."):
        if parent_hier and raw is None:
            return parent_hier
        if parent_hier is None:
            return raw
        return f"{parent_hier}{separator}{raw}"

    def _render(self):
        for i in range(len(self.plan)):
            self._render_entry(i)
        self._resolve_targets()
        self._assign_anchors()
        self._rebuild_result()

    def _render_entry(self, i: int) -> None:
        """Render one plan entry: select its templates by the final
        count of its counter key and fill `local` / `global_` / the
        rendered anchor pattern."""
        entry = self.plan[i]
        labeller = entry.labeller
        key = self._counter_key_of(
            entry.carrier_object_id, entry.labeller_name, entry.parent_hier
        )
        # The template conditions count the elements labeled per
        # counter key, explicit numbers included.
        total = self.counts.get(key, 1)
        local_template = self._select_template(
            self._templates(labeller, "template"), total
        )
        if local_template is None:
            raise ResolutionError(
                f"labeller {_debug_quote(entry.labeller_name)} has no "
                "label template"
            )
        pattern = local_template.properties.get("pattern")
        bindings = {
            "n": entry.raw_value,
            "pn": entry.parent_hier,
            "h": entry.hierarchical,
            "parent": (
                entry.carrier_entry.global_
                if entry.carrier_entry is not None else None
            ),
            "labels": self.labels_input,
            "pattern": pattern,
            "target": entry.target,
        }
        entry.local = render(pattern, bindings)
        globals_ = self._templates(labeller, "global_template")
        if not globals_:
            entry.global_ = entry.local
        else:
            global_template = self._select_template(globals_, total)
            bindings = dict(
                bindings,
                pattern=global_template.properties.get("pattern"),
                self=entry.local,
            )
            entry.global_ = render(
                global_template.properties.get("pattern"), bindings
            )
        # The anchor pattern (kaleidl/kaleidl-rs#136) renders with the
        # local template's bindings, `%self` the element's rendered local
        # label; empty renders no anchor. Uniqueness suffixing happens
        # after target resolution (see _assign_anchors).
        anchor_pattern = labeller.properties.get("anchor")
        entry.anchor_base = None
        if isinstance(anchor_pattern, str):
            anchor_bindings = dict(
                bindings,
                pattern=anchor_pattern,
                self=entry.local,
            )
            rendered_anchor = render(anchor_pattern, anchor_bindings)
            if rendered_anchor != "":
                entry.anchor_base = rendered_anchor

    def _target_resolver_for(self, indices) -> _TargetResolver:
        """A `_TargetResolver` over the plan entries in `indices`: target
        ids resolve only to those entries (failed entries omitted from
        the error-tolerant pass)."""
        by_id: dict[str, int] = {}
        for index in sorted(set(indices)):
            entry = self.plan[index]
            if entry.element.id:
                by_id[entry.element.id] = index
        local = [entry.local for entry in self.plan]
        globals_ = [entry.global_ for entry in self.plan]
        hierarchical = [entry.hierarchical for entry in self.plan]
        index_of = {
            id(entry): index for index, entry in enumerate(self.plan)
        }
        carrier = [
            index_of[id(entry.carrier_entry)]
            if entry.carrier_entry is not None else None
            for entry in self.plan
        ]
        return _TargetResolver(
            by_id, local, globals_, hierarchical, carrier
        )

    def _resolve_entry_markers(self, entry: Entry, usable: set[int]):
        """Expand the `%target…` markers of one entry's local, global and
        anchor text against the usable entries; returns the three texts."""
        resolver = self._target_resolver_for(usable)
        local = entry.local
        if local is not None and _has_target_marker(local):
            local = resolver.expand(local)
        glob = entry.global_
        if glob is not None and _has_target_marker(glob):
            glob = resolver.expand(glob)
        anchor_base = entry.anchor_base
        if anchor_base is not None and _has_target_marker(anchor_base):
            anchor_base = resolver.expand(anchor_base)
        return local, glob, anchor_base

    def _resolve_targets(self) -> None:
        """Substitutes the `%target…` markers (kaleidl/kaleidl-rs#103)
        from the completed label map: an id lookup over the labeled
        elements (the same map `labels_by_element_id` exposes), so a
        forward reference — the target labeled later in the walk — and
        a reference across a collection's parts resolve the same way.
        A target whose own label carries a marker resolves recursively;
        a cycle is an error."""
        has_markers = any(_entry_has_markers(entry) for entry in self.plan)
        if not has_markers:
            return
        resolver = self._target_resolver_for(range(len(self.plan)))
        resolved: list[tuple[str | None, str | None, str | None]] = []
        for index in range(len(self.plan)):
            entry = self.plan[index]
            local_text = entry.local
            if local_text is not None and _has_target_marker(local_text):
                local_text = resolver.expand(local_text)
            global_text = entry.global_
            if global_text is not None and _has_target_marker(global_text):
                global_text = resolver.expand(global_text)
            anchor_text = entry.anchor_base
            if anchor_text is not None and _has_target_marker(anchor_text):
                anchor_text = resolver.expand(anchor_text)
            resolved.append((local_text, global_text, anchor_text))
        for index, (local_text, global_text, anchor_text) in enumerate(resolved):
            self.plan[index].local = local_text
            self.plan[index].global_ = global_text
            self.plan[index].anchor_base = anchor_text

    def _assign_anchors(self) -> None:
        """Assign unique anchors in document (plan) order
        (kaleidl/kaleidl-rs#136): the first occurrence keeps the base
        form, later collisions take `base-2`, `base-3`, …; an empty base
        assigns no anchor."""
        used: set[str] = set()
        for entry in self.plan:
            base = entry.anchor_base
            if not base:
                entry.anchor = None
                continue
            candidate = base
            if candidate in used:
                suffix = 2
                while f"{base}-{suffix}" in used:
                    suffix += 1
                candidate = f"{base}-{suffix}"
            used.add(candidate)
            entry.anchor = candidate

    def _rebuild_result(self) -> None:
        """Rebuild the run's outputs — the document-order Result and the
        id-keyed labels — from the rendered plan entries."""
        self.result = Result()
        self.labels = {}
        for entry in self.plan:
            if entry.local is None or entry.global_ is None:
                continue
            label = Label(
                value=entry.local,
                reference=entry.global_,
                hierarchical=entry.hierarchical,
                sequence_value=entry.raw_value,
                position=entry.position,
                labeller_id=entry.labeller.properties.get("id"),
                content_element=entry.element.id,
                anchor=entry.anchor,
            )
            self.result.add(label, entry.element)
            if entry.element.id:
                self.labels[entry.element.id] = label

    def _attach_labels(self, rendered: dict[str, Label]) -> None:
        """Rebuild the Result over the tree mirror from an element-id →
        Label map, in document order (the native backend's shape)."""
        def attach(node: dict) -> None:
            element = node["element"]
            label = rendered.get(element.id)
            if label is not None:
                self.result.add(label, element)
                self.labels[element.id] = label
            for child in node["children"]:
                attach(child)

        attach(self.snapshot)

    def _templates(self, labeller: Instance, key: str) -> list[Instance]:
        names = labeller.refs(key)
        found = [self.resolved.profile.instance(n) for n in names]
        return [t for t in found if t is not None]

    @staticmethod
    def _select_template(templates: list[Instance], total: int):
        for template in templates:
            condition = template.properties.get("condition")
            if condition is not None and Engine._condition_holds(condition, total):
                return template
        for template in templates:
            if template.properties.get("condition") is None:
                return template
        return templates[0] if templates else None

    @staticmethod
    def _condition_holds(condition: dict, total: int) -> bool:
        """The MN 112 label context condition: compares the count of
        similar elements in the same label context against the
        condition threshold. An unknown condition type raises — a
        typo'd condition must never silently mislabel."""
        kind = condition.get("type")
        if not isinstance(kind, str):
            kind = ""
        threshold = condition.get("threshold")
        if kind == "element_count_gt":
            return total > threshold
        if kind == "element_count_eq":
            return total == threshold
        if kind == "element_count_lt":
            return total < threshold
        raise KaleidlError(
            f"unknown label context condition type: {_debug_quote(kind)}"
        )


# --- Profile lint (kaleidl/kaleidl-rs#101) ---------------------------------
#
# The findings a reviewer wants before a profile ships, computed from the
# profile alone — no document needed. The loaders already refuse what MN
# 112 "Validation" rejects (dangling references, duplicate names, unknown
# model types); the lint covers what loads and still smells: instances no
# path from the style reaches, contexts no labeller labels in, ambiguous
# labeller ids, labellers without a template, and profile sequences that
# shadow a built-in. The rules and messages mirror kaleidl-rs/src/lint.rs.

# The properties whose values name other instances (as `{ref:}` objects
# or plain strings) — the references reachability walks. A style's
# `labellers` list may name a labeller by its `id` property instead
# (`id:clause_labeller`), the form the resolver accepts too.
_LINT_REFERENCE_KEYS = (
    "labellers",
    "contexts",
    "templates",
    "sequences",
    "elements",
    "labels",
    "parent",
    "context",
    "sequence",
    "template",
    "global_template",
    "label",
)


@dataclass
class Finding:
    """One profile lint finding: the check's stable code
    (`unreachable_instance`, `context_without_labeller`,
    `labeller_without_template`, `duplicate_labeller_id`,
    `sequence_shadows_builtin`), its severity (`error` — labeling an
    element the finding is about fails; `warning` — a house-style
    smell), the instance it names (when it is about one) and the
    message. The same records as the Rust core's `kaleidl::Finding`."""

    code: str
    severity: str
    instance: str | None
    message: str

    @property
    def diagnostic(self) -> precono.Diagnostic:
        """This finding as a precono.Diagnostic (see
        diagnostic_for_finding): its check code mapped to its KALEIDL_*
        profile code, its severity and message, its instance carried as
        the `kaleidl.instance` extension attribute, and a validated
        machine-applicable fix where one exists."""
        return diagnostic_for_finding(self)


def _collect_lint_refs(value, out: list[str]) -> None:
    """Every `{"ref": "Name"}` in a property tree, at any depth."""
    if isinstance(value, dict):
        if len(value) == 1 and isinstance(value.get("ref"), str):
            out.append(value["ref"])
            return
        for nested in value.values():
            _collect_lint_refs(nested, out)
    elif isinstance(value, list):
        for item in value:
            _collect_lint_refs(item, out)


def _lint_references(instance: Instance) -> list[str]:
    """Every reference an instance carries: the `{ref:}` objects anywhere
    in its properties, plus the plain strings under the reference keys."""
    out: list[str] = []
    _collect_lint_refs(instance.properties, out)
    for key in _LINT_REFERENCE_KEYS:
        if key not in instance.properties:
            continue
        value = instance.properties[key]
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, str):
                out.append(item)
    return out


def _lint_reached(profile: Profile) -> set[str] | None:
    """The names of the instances reachable from the LabelStyle through
    references. None when the profile declares no style — nothing is
    reachable then, and nothing is reported as dead either."""
    queue = [
        instance.name
        for instance in profile.instances.values()
        if instance.type == "LabelStyle"
    ]
    if not queue:
        return None
    reached: set[str] = set()
    while queue:
        name = queue.pop()
        if name in reached:
            continue
        reached.add(name)
        instance = profile.instances.get(name)
        if instance is None:
            continue
        for reference in _lint_references(instance):
            target = None
            if reference.startswith("id:"):
                identifier = reference[3:]
                target = next(
                    (
                        candidate.name
                        for candidate in profile.instances.values()
                        if candidate.type == "Labeller"
                        and isinstance(candidate.properties.get("id"), str)
                        and candidate.properties.get("id") == identifier
                    ),
                    None,
                )
            if target is None and reference in profile.instances:
                target = reference
            if target is not None:
                queue.append(target)
    return reached


def _has_lint_refs(instance: Instance, key: str) -> bool:
    """Whether a reference-list property holds at least one item, the
    way the core's `Instance::refs(key).is_empty()` decides it."""
    if key not in instance.properties:
        return False
    value = instance.properties[key]
    items = value if isinstance(value, list) else [value]
    return len(items) > 0


def lint(profile: Profile) -> list[Finding]:
    """Lints a loaded profile: the findings a reviewer wants before a
    profile ships, computed from the profile alone. The five checks are
    `unreachable_instance` (no path from the style reaches the
    instance), `context_without_labeller`, `labeller_without_template`,
    `duplicate_labeller_id` and `sequence_shadows_builtin`, with the
    same codes, severities and messages as the Rust core's
    `kaleidl::lint`. Ordered most severe first, then by the instance
    they name and the check code."""
    findings: list[Finding] = []

    reached = _lint_reached(profile)
    if reached is not None:
        for instance in profile.instances.values():
            if instance.name not in reached:
                findings.append(Finding(
                    code="unreachable_instance",
                    severity="warning",
                    instance=instance.name,
                    message=(
                        f"{instance.type} {_debug_quote(instance.name)} is "
                        "not reachable from the style — no context, "
                        "labeller or template references it"
                    ),
                ))

    labeled_contexts = [
        instance.ref("context")
        for instance in profile.instances.values()
        if instance.type == "Labeller"
    ]
    for instance in profile.instances.values():
        if instance.type == "LabelContext":
            if instance.name not in labeled_contexts:
                findings.append(Finding(
                    code="context_without_labeller",
                    severity="warning",
                    instance=instance.name,
                    message=(
                        f"label context {_debug_quote(instance.name)} has "
                        "no labeller bound to it — an element declaring "
                        "it takes the nearest ancestor's label"
                    ),
                ))
        elif instance.type == "Labeller":
            if not _has_lint_refs(instance, "template"):
                findings.append(Finding(
                    code="labeller_without_template",
                    severity="error",
                    instance=instance.name,
                    message=(
                        f"labeller {_debug_quote(instance.name)} has no "
                        "label template — labeling an element it labels "
                        "fails"
                    ),
                ))
        elif (
            instance.type in ("NumericSequence", "CharacterSequence")
            and instance.name in BUILTIN_SEQUENCE_SPECS
        ):
            findings.append(Finding(
                code="sequence_shadows_builtin",
                severity="warning",
                instance=instance.name,
                message=(
                    f"sequence {_debug_quote(instance.name)} shadows the "
                    "built-in sequence of the same name"
                ),
            ))

    first_by_labeller_id: dict[str, str] = {}
    for instance in profile.instances.values():
        if instance.type != "Labeller":
            continue
        identifier = instance.properties.get("id")
        if not isinstance(identifier, str):
            continue
        first = first_by_labeller_id.get(identifier)
        if first is not None:
            findings.append(Finding(
                code="duplicate_labeller_id",
                severity="warning",
                instance=instance.name,
                message=(
                    f"labeller id {_debug_quote(identifier)} is also "
                    f"declared by {_debug_quote(first)} — a label's "
                    "labeller_id does not say which labeller assigned it"
                ),
            ))
        else:
            first_by_labeller_id[identifier] = instance.name

    findings.sort(
        key=lambda finding: (
            0 if finding.severity == "error" else 1,
            finding.instance is not None,
            finding.instance or "",
            finding.code,
        )
    )
    return findings


# --- Precono diagnostics and channels (kaleidl/kaleidl-py#100) ------------
#
# Precono (precono.org) is the shared diagnostics-and-channels data
# model: a failure is a precono.Diagnostic value carrying a stable
# KALEIDL_* code declared by the kaleidl profile fragment below, lint
# findings map to their KALEIDL_* codes (with a validated machine-
# applicable fix where one exists), and telemetry is emitted on the
# declared channels to a handler the host installs. Every diagnostic and
# channel event carries its data classification. The default NullHandler
# discards every event — the library prints nothing.

PRECONO_SOURCE = "kaleidl"

# The classification of a message that names no profile path: its
# content is public.
PUBLIC_CLASSIFICATION = "public"

# The classification of a profile path: the path is a filesystem
# location, so `kaleidl.path` and the `kaleidl.profile` channel that
# reports one are internal.
PATH_CLASSIFICATION = "internal"

# The profile lint check code to the KALEIDL_* profile diagnostic code
# (kaleidl/kaleidl-rs#127).
LINT_CODES = {
    "unreachable_instance": "KALEIDL_UNREACHABLE_INSTANCE",
    "context_without_labeller": "KALEIDL_CONTEXT_WITHOUT_LABELLER",
    "labeller_without_template": "KALEIDL_LABELLER_WITHOUT_TEMPLATE",
    "duplicate_labeller_id": "KALEIDL_DUPLICATE_LABELLER_ID",
    "sequence_shadows_builtin": "KALEIDL_SEQUENCE_SHADOWS_BUILTIN",
}

# The document lint check code to the KALEIDL_* profile diagnostic code
# (kaleidl/kaleidl-rs#136).
DOCUMENT_LINT_CODES = {
    "missing_element_id": "KALEIDL_MISSING_ELEMENT_ID",
    "duplicate_element_id": "KALEIDL_DUPLICATE_ELEMENT_ID",
    "self_target": "KALEIDL_SELF_TARGET",
    "dangling_target": "KALEIDL_DANGLING_TARGET",
}

# The kaleidl library's Precono profile fragment: source "kaleidl", the
# diagnostic codes the port raises and the lint findings map to, the
# namespaced extension attributes (each with its data classification)
# and the declared channel kaleidl.profile. Validated by
# precono.validate_profile; hosts aggregate it into a precono.Registry.
PRECONO_PROFILE = {
    "profile": "kaleidl",
    "profile_version": "0.1.0",
    "schema_version": precono.SCHEMA_VERSION,
    "source": PRECONO_SOURCE,
    "description": (
        "Kaleidl — the MN 112 (LADL) labeling engine: LADL profile "
        "loading, linting and labeling of content trees."
    ),
    "codes": {
        "KALEIDL_ERROR": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": "A Kaleidl failure that is not otherwise classified.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_PARSE_ERROR": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": "A profile document could not be parsed.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_RESOLUTION_ERROR": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": (
                "A profile references an instance that is not declared."
            ),
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_SEQUENCE_EXHAUSTED": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": "A sequence cannot produce the requested position.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_UNREACHABLE_INSTANCE": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": (
                "A profile instance is not reachable from the label style."
            ),
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_CONTEXT_WITHOUT_LABELLER": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": "A label context has no labeller.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_LABELLER_WITHOUT_TEMPLATE": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": "A labeller has no label template.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_DUPLICATE_LABELLER_ID": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": "More than one labeller shares the same model id.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_SEQUENCE_SHADOWS_BUILTIN": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": (
                "A profile sequence shadows a built-in MN 112 sequence."
            ),
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_MISSING_ELEMENT_ID": {
            "source": PRECONO_SOURCE,
            "default_severity": "warning",
            "summary": "A content element has no id.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_DUPLICATE_ELEMENT_ID": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": (
                "More than one content element uses the same id."
            ),
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_SELF_TARGET": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": "A content element targets itself.",
            "doc_url": "https://www.kaleidl.org/",
        },
        "KALEIDL_DANGLING_TARGET": {
            "source": PRECONO_SOURCE,
            "default_severity": "error",
            "summary": (
                "A content element targets an element id that does not "
                "exist in the tree."
            ),
            "doc_url": "https://www.kaleidl.org/",
        },
    },
    "extensions": {
        "kaleidl.instance": {
            "type": "string",
            "description": (
                "Profile instance name involved in the diagnostic, e.g. a "
                "lint finding's instance."
            ),
            "applies_to": ["Diagnostic"],
            "classification": PUBLIC_CLASSIFICATION,
        },
        "kaleidl.element": {
            "type": "string",
            "description": (
                "Content element id involved in the diagnostic, e.g. a "
                "document-lint finding's or label error's element."
            ),
            "applies_to": ["Diagnostic"],
            "classification": PUBLIC_CLASSIFICATION,
        },
        "kaleidl.path": {
            "type": "string",
            "description": (
                "Profile file path involved in the diagnostic or event."
            ),
            "applies_to": ["Diagnostic", "LogEvent"],
            "classification": PATH_CLASSIFICATION,
        },
    },
    "channels": [
        {
            "name": "kaleidl.profile",
            "level": "debug",
            "source": PRECONO_SOURCE,
            "description": "Profile loading and validation telemetry.",
            "classification": PATH_CLASSIFICATION,
        },
    ],
}

PRECONO_CHANNELS = PRECONO_PROFILE["channels"]


def precono_profile() -> dict:
    """The kaleidl library's Precono profile fragment (a copy: the
    declarations belong to the library, not to the host)."""
    return copy.deepcopy(PRECONO_PROFILE)


def precono_channels() -> list:
    """The channels the kaleidl profile declares (a copy)."""
    return copy.deepcopy(PRECONO_CHANNELS)


def _classification_with(attributes: dict | None, floor: str) -> str:
    """The data classification of a message given the attributes it
    carries: the most restrictive classification the profile declares
    for them, or ``floor`` when none is more restrictive. Only keys the
    profile declares as extensions (`<profile>.<attribute>`) carry a
    label; any other attribute leaves the classification at ``floor``."""
    labels = [floor]
    if attributes is not None:
        extensions = PRECONO_PROFILE["extensions"]
        for key in attributes:
            declaration = extensions.get(key)
            if (
                isinstance(declaration, dict)
                and declaration.get("classification") is not None
            ):
                labels.append(declaration["classification"])
    resolved = precono.most_restrictive_classification(*labels)
    return resolved if resolved is not None else floor


def diagnostic_for(error: BaseException) -> precono.Diagnostic:
    """The precono.Diagnostic record for a Kaleidl failure: the error
    class's code — KALEIDL_PARSE_ERROR for ParseError and LmlError (an
    LML document that failed to load), KALEIDL_RESOLUTION_ERROR for
    ResolutionError, KALEIDL_SEQUENCE_EXHAUSTED for
    SequenceExhaustedError, KALEIDL_ERROR otherwise — severity "error",
    source "kaleidl", message the error message, classification
    "public" (a failure names no profile path)."""
    if isinstance(error, (ParseError, LmlError)):
        code = "KALEIDL_PARSE_ERROR"
    elif isinstance(error, ResolutionError):
        code = "KALEIDL_RESOLUTION_ERROR"
    elif isinstance(error, SequenceExhaustedError):
        code = "KALEIDL_SEQUENCE_EXHAUSTED"
    else:
        code = "KALEIDL_ERROR"
    return precono.Diagnostic.from_dict({
        "code": code,
        "severity": "error",
        "message": str(error),
        "source": PRECONO_SOURCE,
        "classification": PUBLIC_CLASSIFICATION,
    })


def _finding_fix(finding: Finding) -> dict | None:
    """The machine-applicable fix for a lint finding, when one exists.

    An `unreachable_instance` finding deletes the instance: the edit is
    anchored on an abstract precono.Location carrying the instance name
    as its `symbol`, and carries no replacement (deletion). Nothing in
    the style reaches the instance, so deleting it changes no label. The
    other lint findings have no single deterministic edit — a missing
    template, an ambiguous labeller id or a shadowed sequence needs a
    human choice — and carry no fix."""
    if finding.code != "unreachable_instance" or finding.instance is None:
        return None
    location = precono.Location.from_dict({"symbol": finding.instance})
    return {
        "applicability": "safe",
        "confidence": 0.9,
        "rationale": (
            f"Instance {_debug_quote(finding.instance)} is not reachable "
            "from the label style — no context, labeller or template "
            "references it — so deleting it changes no label."
        ),
        "edits": [{"location": location.to_dict()}],
        "links": ["https://www.precono.org/docs/"],
    }


def diagnostic_for_finding(finding: Finding) -> precono.Diagnostic:
    """The precono.Diagnostic record for a lint finding: the finding's
    check code mapped to its declared KALEIDL_* profile code, its
    severity and message, its instance carried as the `kaleidl.instance`
    extension attribute, and a validated machine-applicable fix where
    one exists."""
    code = LINT_CODES.get(finding.code, "KALEIDL_ERROR")
    metadata = (
        {"kaleidl.instance": finding.instance}
        if finding.instance is not None else None
    )
    payload = {
        "code": code,
        "severity": finding.severity,
        "message": finding.message,
        "source": PRECONO_SOURCE,
        "classification": _classification_with(
            metadata, PUBLIC_CLASSIFICATION
        ),
    }
    if metadata is not None:
        payload["metadata"] = metadata
    fix = _finding_fix(finding)
    if fix is not None:
        payload["fix"] = fix
    return precono.Diagnostic.from_dict(payload)


def diagnostic_for_document_finding(
    finding: DocumentFinding,
) -> precono.Diagnostic:
    """The precono.Diagnostic record for a document-lint finding: the
    finding's check code mapped to its declared KALEIDL_* profile code,
    its severity and message, and the element id carried as the
    `kaleidl.element` extension attribute when it names one."""
    code = DOCUMENT_LINT_CODES.get(finding.code, "KALEIDL_ERROR")
    metadata = (
        {"kaleidl.element": finding.element}
        if finding.element is not None else None
    )
    payload = {
        "code": code,
        "severity": finding.severity,
        "message": finding.message,
        "source": PRECONO_SOURCE,
        "classification": _classification_with(
            metadata, PUBLIC_CLASSIFICATION
        ),
    }
    if metadata is not None:
        payload["metadata"] = metadata
    return precono.Diagnostic.from_dict(payload)


def document_lint_diagnostics(findings) -> list[precono.Diagnostic]:
    """The precono.Diagnostic records for document-lint findings (or a
    content tree, which is linted with `lint_document`), one per
    finding."""
    if isinstance(findings, Element):
        findings = lint_document(findings)
    return [
        diagnostic_for_document_finding(finding)
        for finding in findings
    ]


def diagnostic_for_label_error(error: LabelError) -> precono.Diagnostic:
    """The precono.Diagnostic record for a LabelError from
    `Engine.label_report`: its code, severity "error", message, and the
    element id carried as the `kaleidl.element` extension attribute when
    it names one."""
    metadata = (
        {"kaleidl.element": error.element}
        if error.element is not None else None
    )
    payload = {
        "code": error.code,
        "severity": "error",
        "message": error.message,
        "source": PRECONO_SOURCE,
        "classification": _classification_with(
            metadata, PUBLIC_CLASSIFICATION
        ),
    }
    if metadata is not None:
        payload["metadata"] = metadata
    return precono.Diagnostic.from_dict(payload)


def lint_diagnostics(profile_or_findings) -> list[precono.Diagnostic]:
    """The precono.Diagnostic records for the lint findings of a profile
    — or of a list of Finding values (see lint) — one per finding, built
    by diagnostic_for_finding: its KALEIDL_* code, its severity and
    message, its `kaleidl.instance` extension attribute, its data
    classification and, where one exists, a validated fix."""
    if isinstance(profile_or_findings, Profile):
        findings = lint(profile_or_findings)
    else:
        findings = list(profile_or_findings)
    return [diagnostic_for_finding(finding) for finding in findings]


def diagnostics_sarif(diagnostics) -> dict:
    """A SARIF 2.1.0 log for diagnostics — a Diagnostic, Diagnostics, a
    list of them or a `{"diagnostics": [...]}` mapping — projected
    through the SDK's precono.to_sarif."""
    return precono.to_sarif(diagnostics)


def lint_sarif(profile: Profile) -> dict:
    """The SARIF 2.1.0 log for every lint finding of profile, projected
    through the SDK's precono.to_sarif (see diagnostics_sarif)."""
    return diagnostics_sarif(lint_diagnostics(profile))


class NullHandler:
    """The default channel handler: drops every event. The library
    prints nothing unless a host installs a handler."""

    def handle(self, event: precono.LogEvent) -> None:
        """Discard the event."""


NULL_HANDLER = NullHandler()


class ChannelLogger:
    """Emits precono.LogEvent values on the profile's declared channels.

    Only declared channels are accepted, and an event below its
    channel's declared minimum level is dropped; both cases return None.
    Each event carries its data classification: the most restrictive of
    the channel's declared classification and those of the profile
    extension attributes the event carries. Events are handed to the
    installed handler (a NullHandler by default)."""

    LEVELS = precono.LEVELS

    def __init__(self, channels, handler):
        self._levels = {
            channel["name"]: self.LEVELS.index(channel["level"])
            for channel in channels
        }
        self._classifications = {
            channel["name"]: channel.get(
                "classification", PUBLIC_CLASSIFICATION
            )
            for channel in channels
        }
        self._handler = handler if handler is not None else NULL_HANDLER

    @property
    def handler(self):
        """The handler events are delivered to."""
        return self._handler

    @property
    def channel_names(self) -> list[str]:
        """The declared channel names."""
        return list(self._levels)

    def emit(
        self,
        channel: str,
        level: str,
        message: str | None = None,
        attributes: dict | None = None,
    ) -> precono.LogEvent | None:
        """Emit ``level`` on a declared ``channel``; returns the
        LogEvent, or None when the channel is undeclared or the level is
        below the channel's declared minimum (or not a Precono level)."""
        minimum = self._levels.get(channel)
        rank = self.LEVELS.index(level) if level in self.LEVELS else None
        if minimum is None or rank is None or rank < minimum:
            return None
        payload = {
            "timestamp": datetime.datetime.now(
                datetime.timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": channel,
            "level": level,
            "classification": _classification_with(
                attributes, self._classifications[channel]
            ),
        }
        if message is not None:
            payload["message"] = message
        if attributes is not None:
            payload["attributes"] = dict(attributes)
        event = precono.LogEvent.from_dict(payload)
        self._handler.handle(event)
        return event


# The channel handler the host has installed: an object whose
# ``handle(event)`` receives precono.LogEvent values. NullHandler while
# the host has not installed one.
channel_handler = NULL_HANDLER


def set_channel_handler(handler):
    """Install the channel sink (an object whose ``handle`` takes a
    precono.LogEvent); None restores the NullHandler. Returns the
    installed handler."""
    global channel_handler
    channel_handler = NULL_HANDLER if handler is None else handler
    return channel_handler


@contextlib.contextmanager
def with_channel_handler(handler):
    """Run a block with ``handler`` as the channel sink, restoring the
    previous handler afterwards; yields the installed handler."""
    previous = channel_handler
    set_channel_handler(handler)
    try:
        yield channel_handler
    finally:
        set_channel_handler(previous)


def channel_logger() -> ChannelLogger:
    """The channel logger over the profile's declared channels and the
    installed channel handler."""
    return ChannelLogger(PRECONO_CHANNELS, channel_handler)


def log(
    channel: str,
    level: str = "debug",
    message: str | None = None,
    attributes: dict | None = None,
) -> precono.LogEvent | None:
    """Emit a telemetry event on a declared channel — e.g.
    ``log("kaleidl.profile", "debug", "profile loaded", {"path": path})``.
    Returns the precono.LogEvent, or None when the channel is undeclared
    or the level is below its declared minimum."""
    return channel_logger().emit(channel, level, message, attributes)


# --- the native backend ---------------------------------------------------
#
# The extension lives inside this very distribution: the crate at the
# repository root builds `kaleidl._native` (the Rust kaleidl engine
# over PyO3, compiled by maturin when the kaleidl wheel is built). It
# is an optional accelerator — never a dependency; when the extension
# is absent (an unbuilt source checkout) the pure-Python engine above
# serves everything with zero behavior change, and KALEIDL_PURE=1 opts
# the environment out of the delegation entirely. Only ImportError is
# swallowed — a broken extension must surface, never hide.
if os.environ.get("KALEIDL_PURE"):
    _native = None
    NATIVE = False
else:
    try:
        from . import _native

        NATIVE = True
    except ImportError:
        _native = None
        NATIVE = False
