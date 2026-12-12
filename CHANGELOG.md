# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not tag releases; versions are anchored on the version-bump commits.

## [0.1.12] - 2026-12-12

- Added: the fourteen amended sequences (metanorma/docs#16/#17 rulings; mirroring the core) — the three enclosed families (circled, parenthesized, circled CJK), the seven positional digit mappings, the Armenian, Georgian and Ethiopic letter-numeral traditions and the Chinese ledger numerals — pure and native paths.
- Changed: vectors at v0.1.3 (the numerals-2 set); the native engine pinned to kaleidl-rs a9d4444.

## [0.1.11] - 2026-12-11

- Added: the explicit element number (verbatim value, hierarchical chaining, all-digit counter movement; mirrors the core, #16) — pure and native paths.
- Changed: vectors at v0.1.2; version aligned to the fleet line.

## [0.1.10] - 2026-12-10

- Added: native wheels for macOS (Intel + Apple silicon) and Windows, plus linux aarch64 — the release workflow builds the multi-platform wheel matrix and one final job publishes everything to PyPI (Trusted Publishing unchanged).
- The PyO3 extension builds with abi3 (`abi3-py310`, matching the `requires-python >= 3.10` floor): one wheel per platform covers the whole supported CPython range instead of per-version wheels; the full suite stays green in both native and pure mode.

## [0.1.9] - 2026-12-10

- Changed: version aligned to the fleet-wide 0.1.9 line.

## [0.1.4] - 2026-12-09

- The in-repo PyO3 extension: this repository now owns its native binding — a Rust crate at the repo root (`kaleidl_py`, the `kaleidl._native` module) built into the wheel by maturin, depending on the Rust kaleidl engine pinned to the kaleidl/kaleidl-rs main rev. The `kaleidl` distribution is wheel-native: `pip install kaleidl` compiles and ships the extension through the same PyPI project.
- The package moves to the maturin mixed layout (`python/kaleidl/` + `src/lib.rs`); the import surface is unchanged (`import kaleidl`, `from kaleidl import Engine, load_profile, ...`), the delegation and its plain-data conversion logic are the merged #10 code paths, now sourced from the in-repo extension.
- Pure-Python fallback: an unbuilt source checkout serves everything from the port as before, and `KALEIDL_PURE=1` opts an environment out of the delegation at import time; CI runs the suite twice (native default, pure with the env).
- The external `kaleidl-native` experiment (kaleidl/kaleidl-rs bindings/python, published as a separate distribution) is superseded by this in-repo build.
- Release workflow builds with maturin (`maturin build --release` + `maturin sdist`, Trusted Publishing unchanged); CI grows the stable Rust toolchain and `pip install .` so the conformance suite exercises the native path.

## [0.1.3] - 2026-12-09

- Parity fixes: unknown label-context condition types raise, the complete `element_count_*` condition family (gt/eq/lt), and `load_profile` dispatching on the file extension (#8).
- Deep additive API: the full `Label` fields and the `Result` accessors (`engine.result`, `label_for`/`local_for`/`global_for`, `labels_by_element_id`), the Profile named tables, the public sequences surface and the ContentElement completeness (#9).
- The native backend: when the optional `kaleidl-native` PyO3 wheel (the Rust engine's bindings, kaleidl/kaleidl-rs bindings/python) is installed, the file-level profile loaders and the engine delegate to it and rebuild this port's own `Label`/`Result` surface from the returned maps — the pure-Python engine stays intact as the fallback, with zero behavior change when the wheel is absent (`NATIVE` records the backend; pinned by `tests/test_native.py`).
- New conformance sets vendored from kaleidl/kaleidl-testsuite v0.1.1 (sequence-zoo, GB/T 1.1—2020 walks, JIS Z 8301:2019) with `TESTSUITE_REF` re-pinned to v0.1.1.

## [0.1.2] - 2026-11-30

- Load LML profiles through the sealed parsanol artifact (`src/kaleidl/lml_artifact.json`), covered by `tests/test_lml.py`.
- Golden parity across the full testsuite: vectors consumed from the pinned kaleidl/kaleidl-testsuite v0.1.0.

## [0.1.1] - 2026-11-29

- MN 112 labeling engine port: thin evaluator over declared context associations plus the faithful reference-algorithm port with the full sequence model (numeric instances, cycle, base, character sequences).
- Vendored conformance vectors (golden tree, MN 112-A, multi-annex, Directives Part 2, list levels, sequences, vocab; expansion and French tranche) with the CI parity gate re-verifying them against the pinned kaleidl/kaleidl-testsuite.
- Label catalog values are Fluent message patterns; Fluent message resolution.
- First PyPI release as `kaleidl` (dist and import package) under the MIT license.

[0.1.11]: https://pypi.org/project/kaleidl/0.1.11/
[0.1.10]: https://pypi.org/project/kaleidl/0.1.10/
[0.1.9]: https://pypi.org/project/kaleidl/0.1.9/
[0.1.4]: https://pypi.org/project/kaleidl/0.1.4/
[0.1.3]: https://pypi.org/project/kaleidl/0.1.3/
[0.1.2]: https://pypi.org/project/kaleidl/0.1.2/
[0.1.1]: https://pypi.org/project/kaleidl/0.1.1/
