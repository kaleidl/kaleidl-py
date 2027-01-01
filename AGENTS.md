# AGENTS.md

Repository guide for coding agents working in **kaleidl-py**, the Python
runtime of Kaleidl and its implementation of MN 112 (the published document
labeling specification, LADL). Read this file and `CONTRIBUTING.md` first.

## What this repository is

- A port, not a binding: the PyO3 extension (`kaleidl._native`, built by
  maturin in-repo from `src/lib.rs`) wraps the Rust core, and a pure-Python
  engine (`python/kaleidl/__init__.py`) always ships as the fallback. The
  labels are identical either way; `KALEIDL_PURE=1` forces the fallback.
- **The conformance reference is `kaleidl-rs`** (the Rust core), consumed as
  a pinned git rev in `Cargo.toml`. A change to labeling behavior lands
  there first, with the vectors that pin it, and flows out through
  `kaleidl-testsuite`. A label that differs from the core is a conformance
  failure, not a feature — both the native and pure paths must agree with it.
- Published as `kaleidl` on PyPI; `requires-python >= 3.10`, abi3 wheels
  (cp310+) plus a separate free-threaded cp314t wheel (built with the abi3
  Cargo feature off, `maturin build --no-default-features`).
- The fleet uses patch versions; this line continues its own 0.1.x line.

## Layout

| Path | What lives there |
| --- | --- |
| `src/lib.rs` | The PyO3 extension `kaleidl._native`: a thin FFI shell over the core (profile load, `label`/`Session.relabel`, sequence lookup, canonical LML) |
| `python/kaleidl/__init__.py` | Pure-Python engine and the public API (`load_profile`, `Engine`, `Element`, lint, manifests, diagnostics, Precono); delegates YAML loading and labeling to `_native` when built |
| `python/kaleidl/cli.py`, `__main__.py` | The `kaleidl` console script and `python -m kaleidl` |
| `python/kaleidl/*.json` | Vendored data: `builtins.json`, `conventions.json`, `flavors.json`, `lml_artifact.json` — never hand-edit |
| `tests/` | pytest suites: parity, golden vectors, CLI, conventions, flavors, lint, threads, native (`test_native.py`) |
| `vectors/` | Vendored snapshot from kaleidl-testsuite at `TESTSUITE_REF` — never hand-edit |
| `examples/`, `pyproject.toml`, `Cargo.toml` | `quickstart.py`; maturin/pytest config and the pinned core revision |

## Build and test

Python 3.10 or newer, plus a Rust toolchain to build the extension. CI runs
both backends on Linux, macOS and Windows; a green native run alone is not
enough.

```sh
python -m venv .venv && . .venv/bin/activate
pip install . pytest       # builds the PyO3 extension through maturin
pytest                     # the suite, over the native path
KALEIDL_PURE=1 pytest      # the same suite, extension switched off
```

One file or one test: `.venv/bin/pytest tests/test_lml.py -k name`.
Coverage (CI installs the tool; not a project dependency):

```sh
pip install coverage
coverage run -m pytest
KALEIDL_PURE=1 coverage run -a -m pytest
```

The LML profile loader stays pure Python on both backends so module imports
and error messages are identical; the YAML loader and engine delegate when
`_native` is present (`tests/test_native.py` guards that surface).

## Conventions

### Vendored and generated files — never hand-edit

- `vectors/` is a vendored snapshot of kaleidl-testsuite at `TESTSUITE_REF`
  (`.github/workflows/ci.yml`); CI checks out that tag and runs
  `diff -r vectors kaleidl-testsuite/vectors`. Re-vendor and bump the pin.
- `python/kaleidl/conventions.json` and `flavors.json` are embedded verbatim
  from kaleidl-testsuite `data/`; `builtins.json` is the shared
  `mn112-builtins/1` definitions; `lml_artifact.json` is the sealed parsanol
  grammar artifact. Re-copy/re-vendor, never edit.
- `python/kaleidl/*.so`, `*.egg-info/`, `target/`, `.venv/`, `dist/`,
  `build/` are build output (gitignored).

### Version sync and releases

- Patch versions on the Python line: the maintainer sets the number and
  bumps `pyproject.toml`, `Cargo.toml`/`Cargo.lock`, `CITATION.cff` and the
  changelog in a PR. Never pick a version number unasked.
- Publishing goes through the `release` workflow (`workflow_dispatch`): it
  builds the wheel matrix (`wheels.yml`, smoke-testing every installable
  wheel through the installed package) and publishes the project version to
  PyPI via Trusted Publishing; it refuses a version already on PyPI. After
  the upload it tags the published commit `v<version>` and creates the
  GitHub Release from the version's `CHANGELOG.md` section with
  `GITHUB_TOKEN` (such tags and releases do not chain-trigger other
  workflows). Never publish by hand. `release-notes.yml`
  (`workflow_dispatch`, input `tag`) backfills the GitHub Release for an
  existing tag; it never creates or moves tags.

### Commits and pull requests

- Commit style: imperative subject with a type prefix (`feat:`, `fix:`,
  `docs:`, `chore:`, `release:`) and the issue reference, e.g.
  `fix: ... (kaleidl/kaleidl-py#NNN)`. Match `git log --oneline` precedent.
- **No AI attribution.** Commits carry the human author only: no
  `Co-authored-by:` trailers for tools or agents, no "Generated with ..."
  footers, no invented bot identities.
- **Stage explicitly.** Always `git add <explicit paths>`; never `git add -A`,
  `git add .` or `git add -u`. Check `git diff --cached --name-only` before
  committing; no `.claude/` path, worktree or local note may be staged.
- **Pull requests only.** Never commit to `main`, never push to `main`, never
  push tags, never merge a PR. Branch from `main`, push, open a PR; CI green.
- Never delete source files you did not create; flag them instead. Every
  public method and behavioral edge case gets a test; both backends must
  stay green; assert behavior, not internal calls.
- Dependencies are deliberately few (`PyYAML`, `parsanol`, `precono`,
  `rhoella`, `rhoella-cldr`; `pyo3` for the extension). Do not add one
  unless the task requires it; dependency floors move with the release wave.
- **Where to change what** — public API and pure engine:
  `python/kaleidl/__init__.py`; native extension: `src/lib.rs`; CLI:
  `python/kaleidl/cli.py`; tests in `tests/` (every behavior is exercised on
  both the native and `KALEIDL_PURE=1` paths).

## References

- [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) (private
  vulnerability reporting) · [kaleidl.org](https://www.kaleidl.org)
- MN 112 (LADL), the published specification: https://metanorma.github.io/docs/documents/112/document.html
- [kaleidl-testsuite](https://github.com/kaleidl/kaleidl-testsuite) — `RUNTIME-CONTRACT.md` is normative for the vector contract.
