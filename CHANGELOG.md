# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project does not tag releases; versions are anchored on the version-bump commits.

## [0.1.2] - 2026-11-30

- Load LML profiles through the sealed parsanol artifact (`src/kaleidl/lml_artifact.json`), covered by `tests/test_lml.py`.
- Golden parity across the full testsuite: vectors consumed from the pinned kaleidl/kaleidl-testsuite v0.1.0.

## [0.1.1] - 2026-11-29

- MN 112 labeling engine port: thin evaluator over declared context associations plus the faithful reference-algorithm port with the full sequence model (numeric instances, cycle, base, character sequences).
- Vendored conformance vectors (golden tree, MN 112-A, multi-annex, Directives Part 2, list levels, sequences, vocab; expansion and French tranche) with the CI parity gate re-verifying them against the pinned kaleidl/kaleidl-testsuite.
- Label catalog values are Fluent message patterns; Fluent message resolution.
- First PyPI release as `kaleidl` (dist and import package) under the MIT license.

[0.1.2]: https://pypi.org/project/kaleidl/0.1.2/
[0.1.1]: https://pypi.org/project/kaleidl/0.1.1/
