"""The Metanorma flavor profile corpus (kaleidl/kaleidl-testsuite#133,
kaleidl/kaleidl-py#121): the embedded catalogue, the ``flavors()`` /
``flavor(id)`` Python API, and the ``profile list --flavors`` and
``init --flavor`` CLI commands.

Every test drives the real catalogue and loaders (no mocks).
"""

import importlib.resources
import json

from kaleidl import (
    FLAVORS_SCHEMA,
    Flavor,
    ProfileLoader,
    convention,
    conventions,
    flavor,
    flavors,
    load_lml,
    load_profile,
)
from kaleidl.cli import main

IDS = [
    "bipm", "bsh", "bsi", "cc", "cie", "csa", "dsa", "elf", "enosema",
    "evs", "gb", "generic", "iala", "iala-guideline", "iala-standard",
    "icc", "iec", "ieee", "ietf", "iho", "iso", "itu", "jcgm", "jis",
    "m3aawg", "mbxif", "nist", "ogc", "oiml", "oiml-cs", "pdfa",
    "plateau", "ribose", "swf", "un", "wmo",
]


def run_cli(capsys, *argv):
    status = main(list(argv))
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def catalogue_field(text):
    """The text listing's rendering of one catalogue field: whitespace
    runs collapsed to single spaces (the flavor descriptions are
    multi-line)."""
    return " ".join(text.split())


def packaged_catalogue():
    text = (
        importlib.resources.files("kaleidl") / "flavors.json"
    ).read_text(encoding="utf-8")
    return json.loads(text)


def test_the_catalogue_carries_the_thirty_six_flavors_in_catalogue_order():
    catalogue = packaged_catalogue()
    assert catalogue["schema"] == FLAVORS_SCHEMA
    assert catalogue["schema"] == "kaleidl-flavors/1"
    entries = catalogue["flavors"]
    assert [entry["id"] for entry in entries] == IDS
    assert [entry.id for entry in flavors()] == IDS
    assert len(flavors()) == 36


def test_flavors_embed_each_entry_verbatim_as_frozen_records():
    for raw in packaged_catalogue()["flavors"]:
        entry = flavor(raw["id"])
        assert isinstance(entry, Flavor)
        assert entry.title == raw["title"]
        assert entry.description == raw["description"]
        assert entry.lml == raw["lml"]
        assert entry.yaml == raw["yaml"]
        assert entry.to_dict() == {
            "id": raw["id"],
            "title": raw["title"],
            "description": raw["description"],
        }


def test_flavors_returns_a_fresh_list_and_lookup_misses_are_none():
    first = flavors()
    first.clear()
    assert [entry.id for entry in flavors()] == IDS
    assert flavor("no-such-flavor") is None


def test_every_flavor_loads_as_a_profile_in_both_realizations(tmp_path):
    for entry in flavors():
        lml_profile = load_lml(entry.lml)
        yaml_profile = ProfileLoader.load_yaml(entry.yaml)
        assert lml_profile.style is not None
        assert yaml_profile.style is not None
        assert lml_profile.instances
        assert list(yaml_profile.instances) == list(lml_profile.instances)

        # The YAML realization also loads through load_profile (the
        # native YAML loader when the extension is built).
        yaml_path = tmp_path / f"{entry.id}.yaml"
        yaml_path.write_text(entry.yaml, encoding="utf-8")
        file_profile = load_profile(yaml_path)
        assert list(file_profile.instances) == list(lml_profile.instances)


def test_profile_list_flavors_prints_id_title_description_lines(capsys):
    status, out, err = run_cli(capsys, "profile", "list", "--flavors")
    assert status == 0
    assert err == ""
    rows = [line.split("\t", 2) for line in out.splitlines()]
    assert [row[0] for row in rows] == IDS
    assert rows == [
        [
            entry.id,
            catalogue_field(entry.title),
            catalogue_field(entry.description),
        ]
        for entry in flavors()
    ]
    # One tab-separated line per flavor even though the descriptions
    # are multi-line: the text listing collapses their whitespace.
    assert len(rows) == 36
    assert all(len(row) == 3 for row in rows)


def test_profile_list_flavors_json_prints_entries_in_catalogue_order(capsys):
    status, out, err = run_cli(
        capsys, "profile", "list", "--flavors", "--json"
    )
    assert status == 0
    assert err == ""
    entries = json.loads(out)
    assert entries == [
        {
            "id": entry.id,
            "title": entry.title,
            "description": entry.description,
        }
        for entry in flavors()
    ]
    assert list(entries[0]) == ["id", "title", "description"]
    # The JSON keeps the catalogue's raw (multi-line) descriptions.
    assert "\n" in entries[0]["description"]


def test_profile_list_conventions_stays_the_default_and_accepts_the_flag(
    capsys
):
    status, default_out, err = run_cli(capsys, "profile", "list")
    assert status == 0
    assert err == ""
    status, out, err = run_cli(capsys, "profile", "list", "--conventions")
    assert status == 0
    assert err == ""
    assert out == default_out
    assert out.splitlines() == [
        "\t".join([entry.id, entry.title, entry.description])
        for entry in conventions()
    ]
    status, out, err = run_cli(
        capsys, "profile", "list", "--conventions", "--json"
    )
    assert status == 0
    assert err == ""
    assert json.loads(out) == [
        entry.to_dict() for entry in conventions()
    ]


def test_profile_list_conventions_and_flavors_are_exclusive(capsys):
    for argv in (
        ("profile", "list", "--conventions", "--flavors"),
        ("profile", "list", "--flavors", "--conventions"),
    ):
        status, out, err = run_cli(capsys, *argv)
        assert status == 2
        assert out == ""
        assert err == (
            "kaleidl: --conventions and --flavors are mutually exclusive\n"
        )

    status, out, err = run_cli(capsys, "profile", "list", "--flavors", "extra")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl profile list "
        "[--conventions|--flavors] [--json]\n"
    )


def test_init_flavor_prints_the_lml_source_by_default(capsys):
    for entry in flavors():
        status, out, err = run_cli(capsys, "init", "--flavor", entry.id)
        assert status == 0
        assert err == ""
        assert out == entry.lml
        profile = load_lml(out)
        assert profile.style is not None
        assert profile.instances


def test_init_flavor_yaml_prints_the_yaml_realization(capsys, tmp_path):
    for entry in flavors():
        status, out, err = run_cli(
            capsys, "init", "--flavor", entry.id, "--format", "yaml"
        )
        assert status == 0
        assert err == ""
        assert out == entry.yaml
        profile = ProfileLoader.load_yaml(out)
        assert profile.style is not None
        path = tmp_path / f"{entry.id}.yaml"
        path.write_text(out, encoding="utf-8")
        assert list(load_profile(path).instances) == list(
            profile.instances
        )


def test_init_flavor_out_writes_the_file_and_leaves_stdout_empty(
    capsys, tmp_path
):
    lml_path = tmp_path / "bipm.lml"
    status, out, err = run_cli(
        capsys, "init", "--flavor", "bipm", "--out", str(lml_path)
    )
    assert status == 0
    assert out == ""
    assert err == ""
    assert lml_path.read_text(encoding="utf-8") == flavor("bipm").lml
    assert load_profile(lml_path).style is not None

    yaml_path = tmp_path / "bipm.yaml"
    status, out, err = run_cli(
        capsys, "init", "--flavor", "bipm", "--format", "yaml",
        "--out", str(yaml_path),
    )
    assert status == 0
    assert out == ""
    assert err == ""
    assert yaml_path.read_text(encoding="utf-8") == flavor("bipm").yaml
    assert load_profile(yaml_path).style is not None


def test_init_flavor_out_reports_an_unwritable_path_and_exits_1(
    capsys, tmp_path
):
    missing_dir = tmp_path / "missing" / "bipm.lml"
    status, out, err = run_cli(
        capsys, "init", "--flavor", "bipm", "--out", str(missing_dir)
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")
    assert missing_dir.name in err


def test_init_unknown_flavor_exits_2_naming_the_valid_ids(capsys):
    status, out, err = run_cli(capsys, "init", "--flavor", "nonexistent")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: unknown flavor 'nonexistent' "
        f"(valid: {', '.join(IDS)})\n"
    )


def test_init_flavor_usage_and_format_errors(capsys):
    status, out, err = run_cli(capsys, "init", "--flavor")
    assert status == 2
    assert out == ""
    assert err.startswith("kaleidl: ")

    status, out, err = run_cli(capsys, "init", "legal", "--flavor", "bipm")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: init takes either a convention argument or --flavor, "
        "not both\n"
    )

    status, out, err = run_cli(capsys, "init", "--flavor", "bipm", "extra")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: init takes either a convention argument or --flavor, "
        "not both\n"
    )

    status, out, err = run_cli(
        capsys, "init", "--flavor", "bipm", "--format", "json"
    )
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl init <convention> "
        "[--format lml|yaml] [--out FILE]\n"
        "       kaleidl init --flavor <id> "
        "[--format lml|yaml] [--out FILE] "
        "(invalid argument: --format json)\n"
    )


def test_init_convention_still_works_alongside_flavors(capsys):
    status, out, err = run_cli(capsys, "init", "book")
    assert status == 0
    assert err == ""
    assert out == convention("book").lml


def test_help_names_the_flavor_commands(capsys):
    status, out, err = run_cli(capsys, "help")
    assert status == 0
    assert "profile list [--conventions|--flavors] [--json]" in out
    assert "init <convention> [--format lml|yaml] [--out FILE]" in out
    assert "init --flavor <id> [--format lml|yaml] [--out FILE]" in out
    assert err == ""
    status, out, err = run_cli(capsys, "profile", "list", "--help")
    assert status == 0
    assert (
        "usage: kaleidl profile list [--conventions|--flavors] [--json]"
        in out
    )
    assert err == ""
    status, out, err = run_cli(capsys, "init", "--help")
    assert status == 0
    assert (
        "usage: kaleidl init <convention> "
        "[--format lml|yaml] [--out FILE]" in out
    )
    assert (
        "kaleidl init --flavor <id> [--format lml|yaml] [--out FILE]" in out
    )
    assert err == ""
