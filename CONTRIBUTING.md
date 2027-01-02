# Contributing to kaleidl-py

This package is the Python runtime: a PyO3 extension over the Rust core,
plus a pure-Python engine that always ships as the fallback. Both paths
must give identical labels.

## Where behavior changes start

The conformance reference is the Rust core,
[kaleidl-rs](https://github.com/kaleidl/kaleidl-rs): a change to labeling
behavior lands there first, with the vectors that pin it, and then flows
out to the runtimes. This repository consumes the core as a pinned git
revision (`Cargo.toml`) and carries its own binding, its pure-Python
mirror and its file loaders — those are the parts that belong here. A fix
to the pure-Python engine alone, or to the extension alone, is a fleet
divergence: both must agree, and both must agree with the core.

## Development

Python 3.10 or newer, plus a Rust toolchain to build the extension:

```sh
python -m venv .venv && . .venv/bin/activate
pip install . pytest     # builds the PyO3 extension through maturin
pytest                   # the suite, over the native path
KALEIDL_PURE=1 pytest    # the same suite, extension switched off
```

CI runs both of those on Linux, macOS and Windows. `KALEIDL_PURE=1` is
how a user forces the fallback, so a green native run alone is not enough.

### Pinned dependencies

Every `pip install` in CI uses hash-pinned lock files under `requirements/`
(`pip install --require-hashes -r requirements/<file>.txt`). The `.in`
files list the direct requirements; the `.txt` files pin every package
with `==` and carry hashes for all of its published wheels and sdist:

- `runtime` — the project runtime dependencies, mirrored from
  `[project].dependencies` in `pyproject.toml` (`precono` is pinned to the
  pure-Python 0.1.5 on `i686`/`armv7l`, the last release with a wheel for
  every smoke target);
- `ci` — the CI/test/build tools (`pytest`, `coverage`, `maturin`); the
  audit and SBOM tools live in their own locks below;
- `test` — `pytest` for the wheel smoke legs;
- `audit` — `pip-audit` and `maturin` for the advisory audit workflow,
  compiled for that workflow's Python 3.12 (see below);
- `sbom` — `cyclonedx-bom` and `maturin` for the SBOM workflows;
- `precono-legacy` — `precono==0.1.5` for the qemu smoke legs without a
  native `precono` wheel.

Refresh the lock files with uv after changing a `.in` file, a dependency
floor in `pyproject.toml`, or to pick up newer tool releases; do not
hand-edit the `.txt` files:

```sh
for f in runtime ci test sbom precono-legacy; do
  uv pip compile --generate-hashes --universal --python-version 3.10 \
    "requirements/$f.in" -o "requirements/$f.txt"
done
uv pip compile --generate-hashes --universal --python-version 3.12 \
  requirements/audit.in -o requirements/audit.txt
```

`--python-version 3.10` pins the floor of the universal files to the
project's `requires-python`: uv would otherwise take the floor from
whichever interpreter it discovers, and a compile without the floor drops
the `python_full_version < '3.11'` branch the Python 3.10 CI leg needs.
`audit.txt` is compiled for Python 3.12, the interpreter the audit
workflow runs: `pip-audit` depends on `filelock` via `cachecontrol`, and
`filelock` 4.3.0 (the first release after the 4.1.0 advisory) requires
Python 3.11+, so a universal compile pins the vulnerable 4.1.0 for the
`python_full_version < '3.11'` branch. The py3.10 test leg does not need
`pip-audit`: `ci.txt` carries only `pytest`, `coverage` and `maturin`.

## Shared examples

Profiles and worked documents live in
[kaleidl-testsuite](https://github.com/kaleidl/kaleidl-testsuite),
published as `v`-prefixed tags. `vectors/` here is a vendored snapshot at
one pinned tag, and CI diffs it against that tag (`TESTSUITE_REF` in
`.github/workflows/ci.yml`) before running the suite. Never hand-edit it —
re-vendor from the testsuite and bump the pin deliberately. The flow runs
one way: the core's bins generate and verify the maps, the testsuite
publishes the snapshot, this repository vendors it. See the
[testsuite README](https://github.com/kaleidl/kaleidl-testsuite#sync).

## Releases

The fleet shares one version number across the core crate and the
runtimes; the maintainer sets the number and bumps `pyproject.toml` in a
PR together with the changelog entry. Publishing goes through the
`release` workflow (`workflow_dispatch`), which builds the wheels and
sdist and publishes the project version to PyPI via Trusted Publishing.
Never publish by hand and never pick a version number unasked.

## Docs

The guide and the playground live on
[www.kaleidl.org](https://www.kaleidl.org); the README here stays short
and links there.

## Pull requests

- Every change arrives as a pull request; nothing lands on `main` by
  direct commit.
- CI must be green before merge, on every platform leg.
- Keep a pull request to one concern.
- Commits carry their human author only — no tool attribution trailers.

## Code of Conduct

Participation in this project is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).
Report unacceptable behavior to open.source@ribose.com.

## Issues and discussions

Use the issue templates for bug reports, feature requests and
conformance-vector proposals. Questions and ideas are welcome in
[Discussions](https://github.com/kaleidl/kaleidl-py/discussions).
