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
- `ci` — the CI/test/build tools (`pytest`, `coverage`, `pip-audit`,
  `cyclonedx-bom`, `maturin`);
- `test` — `pytest` for the wheel smoke legs;
- `audit` — `pip-audit` and `maturin` for the advisory audit workflow;
- `sbom` — `cyclonedx-bom` and `maturin` for the SBOM workflows;
- `precono-legacy` — `precono==0.1.5` for the qemu smoke legs without a
  native `precono` wheel.

Refresh the lock files with uv after changing a `.in` file, a dependency
floor in `pyproject.toml`, or to pick up newer tool releases; do not
hand-edit the `.txt` files:

```sh
for f in runtime ci test audit sbom precono-legacy; do
  uv pip compile --generate-hashes --universal \
    "requirements/$f.in" -o "requirements/$f.txt"
done
```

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
