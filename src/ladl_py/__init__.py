"""ladl-py: MN 112 labeling engine (Python port of the Ruby ladl reference).

Conformance contract: metanorma/ladl-testsuite. Faithful port of
Ladl::Runtime::Engine: the element's label resolves through the
association chain (declared context first, then ancestors nearest-first;
contexts that bind no labeller for the type are skipped — they scope but
do not label), counters are scoped by the declaring carrier element and
restart per hierarchical scope, %pn chains through the labeller parent
tree with an element-type fallback, and templates render %n, %pn,
%parent, %self with {key} vocabulary tokens resolved through the host
labels dictionary and the English default vocabulary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ParseError(ValueError):
    pass


class ResolutionError(ValueError):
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

    def instance(self, name: str) -> Instance | None:
        return self.instances.get(name)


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


# The English label vocabulary backing {key} tokens in template
# patterns — the isodoc i18n key set, so a host document's i18n table
# slots in directly through Engine(labels:).
LABEL_VOCABULARY = {
    "clause": "Clause",
    "subclause": "Clause",
    "annex": "Annex",
    "appendix": "Appendix",
    "section": "Section",
    "figure": "Figure",
    "table": "Table",
    "formula": "Formula",
    "inequality": "Inequality",
    "note": "NOTE",
    "note_xref": "NOTE",
    "example": "EXAMPLE",
    "example_xref": "EXAMPLE",
    "termexample": "EXAMPLE",
    "list": "List",
    "introduction": "Introduction",
    "norm_annex": "normative",
    "inform_annex": "informative",
}

PLACEHOLDER = re.compile(r"%pn|%parent|%self|%n|\{([A-Za-z][A-Za-z0-9_]*)\}")


def render(pattern: str, bindings: dict) -> str:
    def sub(match: re.Match) -> str:
        token = match.group(0)
        if token in ("%n", "%pn", "%parent", "%self"):
            value = bindings.get(token[1:])
            if value is None:
                if token in ("%parent", "%self"):
                    return ""
                raise ResolutionError(
                    f"template {bindings.get('pattern')!r} uses {token} "
                    "but the labeller has no parent labeller bound for "
                    "this element"
                )
            return str(value)
        key = match.group(1)
        labels = bindings.get("labels") or {}
        if key in labels:
            return str(labels[key])
        if key in LABEL_VOCABULARY:
            return LABEL_VOCABULARY[key]
        raise ResolutionError(
            f"template {bindings.get('pattern')!r} uses {{{key}}} but the "
            "key is in neither the labels dictionary nor the default "
            "vocabulary"
        )

    return PLACEHOLDER.sub(sub, pattern)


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


class Resolver:
    """Indexes a loaded profile: labellers by (context, element type),
    instance names, and the labeller-tree ancestor chains used for %pn."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self._name_of: dict[int, str] = {}
        self.labellers_by_context: dict[str, dict[str, Instance]] = {}
        for name, inst in profile.instances.items():
            if inst.type != "Labeller":
                continue
            context = inst.ref("context")
            if not context:
                raise ResolutionError(
                    f"labeller {name!r} declares no context"
                )
            self._name_of[id(inst)] = name
            element_type = inst.properties.get("type")
            self.labellers_by_context.setdefault(context, {})[element_type] = inst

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


@dataclass
class Entry:
    element: Element
    etype: str
    labeller: Instance
    labeller_name: str
    context_name: str
    carrier_object_id: int
    carrier_entry: "Entry | None"
    position: int
    raw_value: str | None
    parent_hier: str | None
    parent_entry: "Entry | None"
    hierarchical: str | None
    local: str | None = None
    global_: str | None = None


class Engine:
    """The LADL labeling evaluator (MN 112 "Algorithm to resolve the
    label for a content element") over a profile and a content tree."""

    def __init__(self, profile: Profile, labels: dict | None = None):
        self.resolved = Resolver(profile)
        self.labels_input = labels or {}
        self.plan: list[Entry] = []
        self.totals: dict[tuple, int] = {}
        self.labels: dict[str, Label] = {}

    def label(self, root: Element) -> "Engine":
        self.plan = []
        self.totals = {}
        self.labels = {}
        self._walk(root, [])
        self._render()
        return self

    def _walk(self, element: Element, ancestors: list[dict]):
        labeller, context_name, label_carrier = self._resolve_own_label(
            element, ancestors
        )
        association = self._nearest_association(element, ancestors)
        frame = {"element": element, "declared": element.context, "entry": None}
        if labeller is not None:
            frame["entry"] = self._plan_element(
                element, labeller, context_name, label_carrier,
                association, ancestors,
            )
        ancestors.append(frame)
        for child in element.children:
            self._walk(child, ancestors)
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
                      scope_association, ancestors) -> Entry:
        parent = self._find_parent_entry(labeller, ancestors)
        parent_hier = parent.hierarchical if parent is not None else None
        position = self._increment_counter(label_carrier, labeller, parent_hier)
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
            hierarchical=self._join_hierarchical(parent_hier, raw),
        )
        if scope_association is not None and scope_association["element"] is element:
            scope_association["entry"] = entry
            entry.carrier_entry = entry
        self.plan.append(entry)
        return entry

    def _find_parent_entry(self, labeller: Instance, ancestors: list[dict]):
        parent_name = labeller.ref("parent")
        if not parent_name:
            return None
        parent_labeller = self.resolved.profile.instance(parent_name)
        if parent_labeller is None:
            raise ResolutionError(
                f"labeller {self.resolved.instance_name_of(labeller)!r} "
                f"references undefined parent labeller {parent_name!r}"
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

    def _increment_counter(self, carrier: dict, labeller: Instance,
                           parent_hier: str | None) -> int:
        key = (
            id(carrier["element"]),
            self.resolved.instance_name_of(labeller),
            parent_hier or "",
        )
        self.totals[key] = self.totals.get(key, 0) + 1
        return self.totals[key]

    def _sequence_raw(self, labeller: Instance, position: int) -> str | None:
        sequence = labeller.ref("sequence")
        if not sequence:
            return None
        return SequenceRenderer.render(sequence, position)

    @staticmethod
    def _join_hierarchical(parent_hier: str | None, raw: str | None):
        if parent_hier and raw is None:
            return parent_hier
        if parent_hier is None:
            return raw
        return f"{parent_hier}.{raw}"

    def _render(self):
        for entry in self.plan:
            labeller = entry.labeller
            key = (
                entry.carrier_object_id,
                entry.labeller_name,
                entry.parent_hier or "",
            )
            total = self.totals.get(key, 1)
            local_template = self._select_template(
                self._templates(labeller, "template"), total
            )
            if local_template is None:
                raise ResolutionError(
                    f"labeller {entry.labeller_name!r} has no label template"
                )
            pattern = local_template.properties.get("pattern")
            bindings = {
                "n": entry.raw_value,
                "pn": entry.parent_hier,
                "parent": (
                    entry.carrier_entry.global_
                    if entry.carrier_entry is not None else None
                ),
                "labels": self.labels_input,
                "pattern": pattern,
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
            if entry.element.id:
                self.labels[entry.element.id] = Label(
                    value=entry.local, reference=entry.global_
                )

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
        kind = condition.get("type", "")
        threshold = condition.get("threshold")
        if kind == "element_count_gt":
            return total > threshold
        if kind == "element_count_lt":
            return total < threshold
        return False
