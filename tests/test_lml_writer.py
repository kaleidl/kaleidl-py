"""LML serialization: profile_to_lml / Profile.to_lml writes a loaded
profile back to the canonical LML realization, and the output parses
back to the same instance data — from either realization, for every
vector profile. Mirrors kaleidl-ts test/lml-writer.test.ts and the
pure-Ruby spec/lml/writer_spec.rb."""

from pathlib import Path

import pytest

from kaleidl import (
    Instance,
    KaleidlError,
    Profile,
    load_lml,
    load_profile,
    profile_to_lml,
)

VECTORS = Path(__file__).resolve().parent.parent / "vectors"
PROFILES = VECTORS / "profiles"


def records(profile):
    return {
        name: (instance.name, instance.type, instance.properties)
        for name, instance in profile.instances.items()
    }


YAML_PROFILES = sorted(PROFILES.glob("*.yaml"))


def test_profile_to_lml_emits_canonical_headers_references_and_blocks():
    gb = load_profile(PROFILES / "gb_2020_label_style.yaml")
    text = profile_to_lml(gb)
    assert text.startswith("instance GB2020LabelStyle < LabelStyle {")
    assert "sequence = ref:(DecimalNumericSequence)" in text

    iso = load_profile(PROFILES / "iso_iec_label_style.yaml")
    iso_text = iso.to_lml()
    assert (
        'condition = { type = "element_count_gt" threshold = 1 }' in iso_text
    )
    assert (
        "template = [ref:(NoteSingleLabelTemplate), "
        "ref:(NoteMultipleLabelTemplate)]"
    ) in iso_text
    assert "definition {\n" in iso_text
    assert profile_to_lml(iso) == iso_text


@pytest.mark.parametrize("path", YAML_PROFILES, ids=lambda path: path.stem)
def test_yaml_to_lml_round_trip_keeps_instance_data(path):
    profile = load_profile(path)
    lml = profile.to_lml()
    reparsed = load_lml(lml)
    assert records(reparsed) == records(profile)
    assert reparsed.to_lml() == lml, "serialization is deterministic"


@pytest.mark.parametrize("path", YAML_PROFILES, ids=lambda path: path.stem)
def test_lml_to_lml_round_trip_keeps_instance_data(path):
    source = path.with_suffix(".lml").read_text(encoding="utf-8")
    profile = load_lml(source)
    lml = profile.to_lml()
    reparsed = load_lml(lml)
    assert records(reparsed) == records(profile)


@pytest.mark.parametrize(
    "properties",
    [{"ratio": 1.5}, {"enabled": True}, {"empty": None}],
    ids=["float", "bool", "null"],
)
def test_unserializable_values_are_refused(properties):
    profile = Profile(
        instances={
            "S": Instance(
                name="S", type="NumericSequence", properties=properties
            )
        }
    )
    with pytest.raises(KaleidlError):
        profile.to_lml()
