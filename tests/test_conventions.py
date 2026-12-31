"""The convention profile library (kaleidl/kaleidl-testsuite#121,
kaleidl/kaleidl-py#113): the embedded catalogue, the ``conventions()`` /
``convention(id)`` Python API, and the ``profile list`` and ``init``
CLI commands.

Every test drives the real catalogue and loaders (no mocks).
"""

import importlib.resources
import json
from pathlib import Path

from kaleidl import (
    CONVENTIONS_SCHEMA,
    Convention,
    ProfileLoader,
    convention,
    conventions,
    load_lml,
    load_profile,
)
from kaleidl.cli import main

IDS = [
    "ietf-rfc", "ieee-sa", "legal", "patents", "academic", "book",
    "markdown-docs",
]


def run_cli(capsys, *argv):
    status = main(list(argv))
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def packaged_catalogue():
    text = (
        importlib.resources.files("kaleidl") / "conventions.json"
    ).read_text(encoding="utf-8")
    return json.loads(text)


def test_the_catalogue_carries_the_seven_conventions_in_catalogue_order():
    catalogue = packaged_catalogue()
    assert catalogue["schema"] == CONVENTIONS_SCHEMA
    assert catalogue["schema"] == "kaleidl-conventions/1"
    entries = catalogue["conventions"]
    assert [entry["id"] for entry in entries] == IDS
    assert [entry.id for entry in conventions()] == IDS
    assert len(conventions()) == 7


def test_conventions_embed_each_entry_verbatim_as_frozen_records():
    for raw in packaged_catalogue()["conventions"]:
        entry = convention(raw["id"])
        assert isinstance(entry, Convention)
        assert entry.title == raw["title"]
        assert entry.description == raw["description"]
        assert entry.lml == raw["lml"]
        assert entry.yaml == raw["yaml"]
        assert entry.to_dict() == {
            "id": raw["id"],
            "title": raw["title"],
            "description": raw["description"],
        }


def test_conventions_returns_a_fresh_list_and_lookup_misses_are_none():
    first = conventions()
    first.clear()
    assert [entry.id for entry in conventions()] == IDS
    assert convention("no-such-convention") is None


def test_every_convention_loads_as_a_profile_in_both_realizations(tmp_path):
    for entry in conventions():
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


def test_profile_list_prints_id_title_description_lines(capsys):
    status, out, err = run_cli(capsys, "profile", "list")
    assert status == 0
    assert err == ""
    rows = [line.split("\t", 2) for line in out.splitlines()]
    assert [row[0] for row in rows] == IDS
    assert rows == [
        [entry.id, entry.title, entry.description]
        for entry in conventions()
    ]


def test_profile_list_json_prints_entries_in_catalogue_order(capsys):
    status, out, err = run_cli(capsys, "profile", "list", "--json")
    assert status == 0
    assert err == ""
    entries = json.loads(out)
    assert entries == [
        {
            "id": entry.id,
            "title": entry.title,
            "description": entry.description,
        }
        for entry in conventions()
    ]
    assert list(entries[0]) == ["id", "title", "description"]


def test_profile_command_usage_errors(capsys):
    status, out, err = run_cli(capsys, "profile")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl profile list "
        "[--conventions|--flavors] [--json]\n"
    )

    status, out, err = run_cli(capsys, "profile", "show", "legal")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: unknown profile command 'show' (see `kaleidl help`)\n"
    )

    status, out, err = run_cli(capsys, "profile", "list", "extra")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl profile list "
        "[--conventions|--flavors] [--json]\n"
    )


def test_profile_help_prints_the_usage(capsys):
    for argv in (("profile", "--help"), ("profile", "list", "--help")):
        status, out, err = run_cli(capsys, *argv)
        assert status == 0
        assert (
            "usage: kaleidl profile list "
            "[--conventions|--flavors] [--json]" in out
        )
        assert err == ""

    status, out, err = run_cli(capsys, "init", "--help")
    assert status == 0
    assert "usage: kaleidl init <convention> [--format lml|yaml]" in out
    assert "kaleidl init --flavor <id> [--format lml|yaml]" in out
    assert err == ""


def test_init_prints_the_lml_source_by_default(capsys):
    for entry in conventions():
        status, out, err = run_cli(capsys, "init", entry.id)
        assert status == 0
        assert err == ""
        assert out == entry.lml
        profile = load_lml(out)
        assert profile.style is not None
        assert profile.instances


def test_init_yaml_prints_the_yaml_realization(capsys, tmp_path):
    for entry in conventions():
        status, out, err = run_cli(
            capsys, "init", entry.id, "--format", "yaml"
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


def test_init_out_writes_the_file_and_leaves_stdout_empty(
    capsys, tmp_path
):
    lml_path = tmp_path / "book.lml"
    status, out, err = run_cli(capsys, "init", "book", "--out", str(lml_path))
    assert status == 0
    assert out == ""
    assert err == ""
    assert lml_path.read_text(encoding="utf-8") == convention("book").lml
    assert load_profile(lml_path).style is not None

    yaml_path = tmp_path / "book.yaml"
    status, out, err = run_cli(
        capsys, "init", "book", "--format", "yaml",
        "--out", str(yaml_path),
    )
    assert status == 0
    assert out == ""
    assert err == ""
    assert yaml_path.read_text(encoding="utf-8") == convention("book").yaml
    assert load_profile(yaml_path).style is not None


def test_init_out_reports_an_unwritable_path_and_exits_1(capsys, tmp_path):
    missing_dir = tmp_path / "missing" / "book.lml"
    status, out, err = run_cli(
        capsys, "init", "book", "--out", str(missing_dir)
    )
    assert status == 1
    assert out == ""
    assert err.startswith("kaleidl: ")
    assert missing_dir.name in err


def test_init_unknown_convention_exits_2_naming_the_valid_ids(capsys):
    status, out, err = run_cli(capsys, "init", "nonexistent")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: unknown convention 'nonexistent' "
        f"(valid: {', '.join(IDS)})\n"
    )


def test_init_usage_and_format_errors(capsys):
    status, out, err = run_cli(capsys, "init")
    assert status == 2
    assert out == ""
    assert err == (
        "kaleidl: usage: kaleidl init <convention> "
        "[--format lml|yaml] [--out FILE]\n"
        "       kaleidl init --flavor <id> "
        "[--format lml|yaml] [--out FILE]\n"
    )

    status, out, err = run_cli(capsys, "init", "legal", "extra")
    assert status == 2
    assert out == ""
    assert err.startswith(
        "kaleidl: usage: kaleidl init <convention> "
        "[--format lml|yaml] [--out FILE]"
    )

    status, out, err = run_cli(
        capsys, "init", "legal", "--format", "json"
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


def test_help_names_the_convention_commands(capsys):
    status, out, err = run_cli(capsys, "help")
    assert status == 0
    assert "profile list [--conventions|--flavors] [--json]" in out
    assert "init <convention> [--format lml|yaml] [--out FILE]" in out
    assert "init --flavor <id> [--format lml|yaml] [--out FILE]" in out
    assert err == ""
