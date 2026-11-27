"""ladl-py: MN 112 labeling engine (Python port of the Ruby ladl reference).

Conformance contract: metanorma/ladl-testsuite. Implements the MN 112
labeling model: declared context associations resolved through the
labeller parent chain — a labeller's counter anchors at its declared
context frame, its %pn is the path of its parent labeller's frame, and
templates render %n, %pn, %parent, %self.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ParseError(ValueError):
    pass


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
    instances: dict[str, Instance]

    def by_type(self, instance_type: str) -> list[Instance]:
        return [i for i in self.instances.values() if i.type == instance_type]


@dataclass
class Element:
    type: str
    id: str
    context: str | None = None
    children: list["Element"] = field(default_factory=list)


@dataclass
class Label:
    value: str
    reference: str


class SequenceRenderer:
    ROMAN = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]

    @classmethod
    def render(cls, sequence_name: str, n: int) -> str:
        if sequence_name.startswith("AlphaUpper"):
            return cls._alpha(n)
        if sequence_name.startswith("AlphaLower"):
            return cls._alpha(n).lower()
        if sequence_name.startswith("RomanUpper"):
            return cls._roman(n)
        if sequence_name.startswith("RomanLower"):
            return cls._roman(n).lower()
        return str(n)

    @staticmethod
    def _alpha(n: int) -> str:
        out = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out

    @classmethod
    def _roman(cls, n: int) -> str:
        out = ""
        for value, glyph in cls.ROMAN:
            while n >= value:
                out += glyph
                n -= value
        return out


class ProfileLoader:
    @classmethod
    def load_yaml(cls, text: str) -> Profile:
        data = yaml.safe_load(text)
        entries = data.get("instances")
        if not isinstance(entries, list):
            raise ParseError("profile must be a mapping with an 'instances' list")
        instances = {}
        for entry in entries:
            if not entry.get("name") or not entry.get("type"):
                raise ParseError(f"instance needs name and type: {entry!r}")
            instances[entry["name"]] = Instance(
                name=entry["name"], type=entry["type"],
                properties=entry.get("properties", {}),
            )
        return Profile(instances=instances)

    @classmethod
    def load_file(cls, path: str | Path) -> Profile:
        return cls.load_yaml(Path(path).read_text(encoding="utf-8"))


def load_profile(path: str | Path) -> Profile:
    return ProfileLoader.load_file(path)


PLACEHOLDER = re.compile(r"%pn|%parent|%self|%n|\{([A-Za-z][A-Za-z0-9_]*)\}")


class Engine:
    """Labels a document tree under a profile (thin evaluator over the
    declared context associations)."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.counters: dict[tuple[int, str], int] = {}
        self.labels: dict[str, Label] = {}
        self.frames: list[dict] = []

    def label(self, element: Element) -> "Engine":
        self._walk(element, [], 0)
        return self

    def _walk(self, element: Element, ancestors: list[dict], depth: int):
        context_ref = element.context or (
            ancestors[-1]["context_ref"] if ancestors else element.context or ""
        )
        candidates = self._candidate_labellers(element, ancestors)
        labeller = None
        if candidates:
            def rank(labeller):
                chain = self._context_chain(labeller.ref("context"))
                for index, frame in enumerate(ancestors[::-1]):
                    if frame["context_ref"] in chain:
                        return (-len(ancestors) + index, 0 if index == 0 else 1)
                return (-len(ancestors) - 1, 2)
            labeller = sorted(candidates, key=rank)[0]
        frame = {
            "element": element,
            "context_ref": context_ref,
            "labeller": labeller,
            "anchor": None,
            "path": "",
            "value": "",
            "global": "",
        }
        if labeller is not None:
            total = self._sibling_total(element, ancestors, labeller)
            self._instantiate(frame, labeller, ancestors, total)
            self.labels[element.id] = Label(
                value=frame["raw"], reference=frame["global"]
            )
        ancestors.append(frame)
        for child in element.children:
            self._walk(child, ancestors, depth + 1)
        ancestors.pop()

    def _candidate_labellers(self, element: Element, ancestors: list[dict]):
        return [
            labeller
            for labeller in self.profile.by_type("Labeller")
            if labeller.properties.get("type") == element.type
        ]

    def _context_chain(self, context_ref: str) -> list[str]:
        chain, seen, current = [context_ref], set(), context_ref
        while current and current not in seen:
            seen.add(current)
            instance = self.profile.instances.get(current)
            if instance is None:
                break
            current = instance.ref("parent")
            chain.append(current)
        return [c for c in chain if c]

    def _anchor(self, labeller: Instance, ancestors: list[dict], depth: int):
        """Nearest enclosing frame whose context lies in the labeller
        context's chain (itself + its ancestor contexts). Returns the
        frame dict, or the root frame (document-wide anchoring)."""
        chain = set(self._context_chain(labeller.ref("context")))
        for frame in ancestors[::-1]:
            if frame["context_ref"] in chain:
                return frame
        return ancestors[0] if ancestors else None

    def _sibling_total(self, element: Element, ancestors: list[dict],
                       labeller: Instance) -> int:
        parent = ancestors[-1]["element"] if ancestors else None
        if parent is None:
            return 1
        element_type = labeller.properties.get("type")
        return len([c for c in parent.children if c.type == element_type]) or 1

    def _instantiate(self, frame: dict, labeller: Instance,
                     ancestors: list[dict], total: int):
        anchor = frame["anchor"]
        anchor_id = f"{anchor['context_ref']}:{anchor['element'].id}" if anchor else "root"
        counter_key = (anchor_id, labeller.name)
        self.counters[counter_key] = self.counters.get(counter_key, 0) + 1
        n = self.counters[counter_key]
        sequence_ref = labeller.ref("sequence")
        value = SequenceRenderer.render(sequence_ref, n)

        # %pn chains through the labeller's declared parent: an annex
        # figure's %pn is the annex's own path ("A"), an annex clause's
        # is the annex path ("A") — restarting at the annex level. With
        # no declared parent, %pn falls back to the nearest enclosing
        # labeled frame's path. %parent is the nearest enclosing labeled
        # frame's reference form.
        parent_labeller_ref = labeller.ref("parent")
        parent_frame = None
        if parent_labeller_ref:
            for frame_entry in ancestors[::-1]:
                entry_labeller = frame_entry.get("labeller")
                if entry_labeller is not None and entry_labeller.name == parent_labeller_ref:
                    parent_frame = frame_entry
                    break
        if parent_frame is None:
            for frame_entry in ancestors[::-1]:
                if frame_entry.get("labeller") is not None:
                    parent_frame = frame_entry
                    break
        parent_path = parent_frame["path"] if parent_frame else ""
        parent_global = parent_frame["global"] if parent_frame else ""

        path = f"{parent_path}.{value}" if parent_path else value
        frame["path"] = path
        frame["value"] = value

        local_pattern = self._select(labeller.refs("template"), total)
        global_pattern = self._select(labeller.refs("global_template"), total)
        bindings = {
            "n": value, "pn": parent_path, "parent": parent_global,
            "self": path, "labels": {},
        }
        frame["raw"] = self._render(local_pattern, bindings, value)
        frame["global"] = self._render(global_pattern, bindings, frame["raw"])

    def _select(self, refs: list[str], total: int) -> str | None:
        for ref in refs:
            instance = self.profile.instances.get(ref)
            if instance is None:
                continue
            condition = instance.properties.get("condition")
            if condition:
                kind = condition.get("type", "")
                threshold = condition.get("threshold")
                if kind == "element_count_gt" and not total > threshold:
                    continue
                if kind == "element_count_lt" and not total < threshold:
                    continue
            return instance
        return None

    def _render(self, pattern, bindings: dict, fallback: str) -> str:
        if pattern is None:
            return fallback
        if not isinstance(pattern, str):
            pattern = pattern.properties.get("pattern")

        def sub(match: re.Match) -> str:
            token = match.group(0)
            if token == "%n":
                return str(bindings.get("n", ""))
            if token == "%pn":
                return str(bindings.get("pn", ""))
            if token == "%parent":
                return str(bindings.get("parent", ""))
            if token == "%self":
                return str(bindings.get("self", ""))
            key = match.group(1)
            return str(bindings.get("labels", {}).get(key, f"{{{key}}}"))

        return PLACEHOLDER.sub(sub, pattern)


def load_profile(path: str | Path) -> Profile:
    return ProfileLoader.load_file(path)
