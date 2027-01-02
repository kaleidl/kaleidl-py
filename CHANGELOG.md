# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Each release is tagged `v<version>` on the release commit and published as a
GitHub Release carrying the version's section of this file.

## [0.1.36] - 2027-01-02

### Changed

- Dependency floors refreshed (kaleidl/kaleidl-py#155): `rhoella>=0.3.80`
  (was 0.3.78) and `rhoella-cldr>=0.2.58` (was 0.2.57). `parsanol` stays
  at `~=1.8.35.0` (newer releases lack free-threaded cp314t wheels) and
  `precono` stays at `~=0.1.1` (newer releases lack i686/armv7l wheels),
  both now noted in `pyproject.toml`; `PyYAML>=6.0.5` and `pyo3 0.30.1`
  stay current.
- The core pin moves to kaleidl-rs 0.1.36 (`fd7cdce0`); `Cargo.lock`
  regenerated against the new rev (the fresh resolution also moves
  `parsanol` 1.8.44 → 1.8.45 and `rhoella` 0.3.82 → 0.3.83). No Python
  API or engine behavior changes.
- `TESTSUITE_REF` moves to kaleidl-testsuite v0.1.18 (vector content
  unchanged; the snapshot adds signed snapshot releases and an Atheris
  fuzz target for the Python LML parsers).

## [0.1.35] - 2027-01-02

### Added

- Tag and GitHub Release on publish (kaleidl/kaleidl-py#145): after the
  PyPI Trusted Publishing upload, the `release` workflow creates the
  annotated tag `v<version>` on the published commit (a re-run only
  accepts an existing tag that already points at that commit) and opens
  the GitHub Release carrying the version's `CHANGELOG.md` section, using
  `GITHUB_TOKEN` (`contents: write`). Tags and releases created with
  `GITHUB_TOKEN` do not chain-trigger other workflows.
- Release-notes backfill workflow (kaleidl/kaleidl-py#145):
  `.github/workflows/release-notes.yml` (`workflow_dispatch`, input
  `tag`) creates the GitHub Release for an existing tag from its
  CHANGELOG section, checking the tag against the `pyproject.toml`
  version at that tag; it never creates or moves tags.

### Changed

- Packaging metadata (kaleidl/kaleidl-py#145): PEP 639 license metadata
  — `license = "MIT"` and `license-files = ["LICENSE"]` replace the
  deprecated `license = { text = "MIT" }` table, the
  `License :: OSI Approved :: MIT License` classifier is dropped, and
  the `Typing :: Typed` classifier is added (`python/kaleidl/py.typed`
  ships in the wheel). Built distributions now record
  `Metadata-Version: 2.4`, `License-Expression: MIT` and the license
  under `dist-info/licenses/LICENSE`.
- The core pin moves to kaleidl-rs 0.1.35 (`13a0c1d5`), the wave-11
  core: its YAML loader moves from `serde_yaml_ng`/`unsafe-libyaml` to
  `yaml_serde` over the safe `libyaml-rs`, the release assets and
  binstall metadata are added, and the developer binaries are gated
  behind the optional `tools` feature. `Cargo.lock` regenerated against
  the new rev: it pins `13a0c1d5` and no longer contains
  `serde_yaml_ng` or `unsafe-libyaml` (the fresh resolution also moves
  `precono` 0.1.9 → 0.1.10 and `rhoella` 0.3.81 → 0.3.82). No Python API
  or engine behavior changes.
- `TESTSUITE_REF` moves to kaleidl-testsuite v0.1.17 (vector content
  unchanged; the snapshot adds the `kaleidl-profile-compiled/1` schema
  and its fixtures, and the testsuite's release-notes workflow).

## [0.1.34] - 2027-01-01

### Added

- Signed release attestations (kaleidl/kaleidl-py#141): the publish job
  generates a CycloneDX SBOM of the installed environment and records
  GitHub artifact attestations — SLSA build provenance and the SBOM —
  for every distribution in `dist/` with `actions/attest` before the
  PyPI Trusted Publishing upload (alongside PyPI's PEP 740
  attestations); `README.md` documents the `gh attestation verify`
  commands.

### Changed

- Dependency floors refreshed (kaleidl/kaleidl-py#141): `rhoella>=0.3.78`
  (was 0.3.58), `rhoella-cldr>=0.2.57` (was 0.2.44), and `parsanol` to
  `~=1.8.35.0` — the last parsanol release with free-threaded-compatible
  wheels (1.8.36+ ships `cp39-abi3` wheels that free-threaded Python
  3.14t cannot load, so a higher floor breaks the cp314t wheels).
  `PyYAML>=6.0.5` and `pyo3 0.30.1` are already current; `Cargo.lock`
  refreshed.
- The core pin moves to kaleidl-rs 0.1.34 (`b93663f9`); `TESTSUITE_REF`
  stays `v0.1.16`.
- The qemu wheel-smoke legs without a precono wheel (i686, manylinux
  armv7l) pre-install the pure-Python precono 0.1.5 until precono
  publishes wheels for those platforms (kaleidl/kaleidl-py#141).

## [0.1.33] - 2027-01-01

- Changed: the core pin moves to kaleidl-rs 0.1.33 (`9ba2802`, the
  wave-8 core); no Python API or engine changes. `TESTSUITE_REF` moves to
  kaleidl-testsuite v0.1.16 (vector content unchanged; the snapshot adds
  the SMART Information Model 2.1 crosswalk documentation).

## [0.1.32] - 2027-01-01

- Added: repository guide `AGENTS.md` (kaleidl/kaleidl-py#135).

- Changed: the core pin moves to kaleidl-rs 0.1.32 (`f946b959`, the
  wave-7 core carrying `AGENTS.md`); the testsuite snapshot pin
  `TESTSUITE_REF` moves to kaleidl-testsuite v0.1.15 (vector content
  unchanged from v0.1.14; the snapshot adds the JSON-LD
  conformance-kit mode and the canonical schema `$id` catalogue).

## [0.1.31] - 2026-12-31

- Added: JSON-LD label manifest export (kaleidl/kaleidl-py#130):
  `Result.manifest_jsonld()` projects the label manifest as the
  `kaleidl-label-manifest-jsonld/1` `LabelManifest` envelope — keys in
  the fixed serialization order `@context`, `@type`, `schema`, `labels`,
  each entry an `ElementLabel` carrying `@type`, `element`, then the
  manifest record's `assignment`, `reference`, `hierarchical`,
  `sequence_value`, `position`, `labeller_id` and `anchor` — in the
  manifest's own order and under its rules (idless elements omitted; a
  repeated id keeps its first position and takes the last label); it is
  derived only from `manifest()` and adds no labeling semantics.
  `Result.manifest_jsonld_json()` serializes it as 2-space pretty JSON
  with a trailing newline (`ensure_ascii=False`), mirroring
  `manifest_json()`. CLI: `kaleidl label --format jsonld` prints the
  JSON-LD manifest.

- Changed: `label_report` message quoting is aligned with the Rust core
  (kaleidl/kaleidl-py#132): the values interpolated into reachable
  error messages — render `%pn`/`%parent`/`%self` and `{key}` template
  messages, resolver messages (label style, labeller context, undefined
  sequence, undefined parent labeller, no label template), sequence
  messages (undefined base sequence, unknown labeling format, unknown
  expansion_rule, unsupported sequence), catalog message references,
  undefined instance references, and the unknown label context condition
  type — use the core's double-quoted `{:?}` style instead of Python's
  single-quoted `repr`, and a missing or non-string condition type
  normalizes to the empty string, so both backends emit the same
  message.

- Changed: the native core is re-pinned to kaleidl-rs 0.1.31 (591206d);
  vectors at kaleidl-testsuite v0.1.14 (the clause-prefixed profile
  `iso_iec_clause_prefixed_label_style`, the JSON-LD label manifest
  expected maps and the render-error report vector); CI pins
  `TESTSUITE_REF` v0.1.14.

## [0.1.30] - 2026-12-31

- Added: CLI `kaleidl label-report [--catalog FILE] [--format json|text]
  [--json] [--compiled] PROFILE DOCUMENT` (also `python -m kaleidl
  label-report`, kaleidl/kaleidl-py#125): error-tolerant labeling
  through `Engine.label_report` — prints the conformance report shape
  `{"labels": {id: {assignment, reference}}, "anchors": {id: anchor},
  "errors": [{element, code, message}]}` as pretty JSON with a trailing
  newline (labels and anchors keyed by element id in document order,
  errors in document/plan order, `element` null when the failure names
  none), or one `kind<TAB>…` line per item with `--format text`
  (`label`/`anchor` lines for the rendered elements, then `error` lines);
  `--catalog FILE` passes a host label vocabulary and `--compiled` reads
  a compiled profile as for `label`. Exits 0 even when `errors` is
  non-empty; usage errors exit 2 and profile/document load failures exit
  1 like `label`.

- Added: the Metanorma flavor profile corpus (kaleidl/kaleidl-testsuite#133,
  kaleidl/kaleidl-py#121): `flavors()` returns the 36 real flavor
  profiles embedded verbatim from the testsuite's `data/flavors.json`
  (schema `kaleidl-flavors/1`) as frozen `Flavor` records (`id`,
  `title`, `description`, `lml`, `yaml`, with `to_dict()` for the
  listing fields), and `flavor(id)` looks one up. CLI: `kaleidl profile
  list --flavors [--json]` lists the flavor catalogue (one
  `id<TAB>title<TAB>description` line each, whitespace runs in the
  multi-line descriptions collapsed to single spaces, or a JSON array
  of `{id, title, description}` entries with raw descriptions);
  `--conventions` selects the convention catalogue explicitly and
  `--conventions`/`--flavors` are mutually exclusive; `kaleidl init
  --flavor <id> [--format lml|yaml] [--out FILE]` writes the flavor's
  profile source (LML by default, the YAML realization with `--format
  yaml`); an unknown flavor exits 2 naming the valid ids. Conventions
  are unchanged.

- Changed: vectors at kaleidl-testsuite v0.1.12 (the Metanorma flavor
  profile corpus: 36 real flavor profiles with probe trees and expected
  maps); CI pins `TESTSUITE_REF` v0.1.12.

## [0.1.29] - 2026-12-31

- Added: the convention profile library (kaleidl/kaleidl-testsuite#121,
  kaleidl/kaleidl-py#113): `conventions()` returns the seven built-in
  convention profiles — `ietf-rfc`, `ieee-sa`, `legal`, `patents`,
  `academic`, `book` and `markdown-docs` — as frozen `Convention`
  records (`id`, `title`, `description`, `lml`, `yaml`, with
  `to_dict()` for the listing fields), embedded verbatim from the
  testsuite's `data/conventions.json` (schema `kaleidl-conventions/1`,
  testsuite commit 179e45f), and `convention(id)` looks one up. CLI:
  `kaleidl profile list [--json]` lists the catalogue (one
  `id<TAB>title<TAB>description` line each, or a JSON array of
  `{id, title, description}` entries) and `kaleidl init <convention>
  [--format lml|yaml] [--out FILE]` writes the convention's profile
  source (LML by default, the YAML realization with `--format yaml`) to
  stdout or `--out FILE`; an unknown convention exits 2 naming the valid
  ids.

- Added: engine parity with the core (kaleidl/kaleidl-rs#136,
  kaleidl/kaleidl-py#112):
  - Anchors: a `Labeller`'s optional `anchor` inline template pattern
    renders with the local template's bindings (`%self` = the rendered
    local label, `%target*` resolved after the walk); empty renders no
    anchor; anchors are unique per document in plan order with `base-2`,
    `base-3`, … suffixes; `Label.anchor` and the manifest's `anchor`
    field carry them; `Result.anchors_by_element_id()` exposes them
    keyed like `labels_by_element_id()`; `relabel` recomputes anchors to
    match a fresh label. LML/YAML/compiled loaders and `to_lml` preserve
    the property.
  - Document lint: `lint_document(tree) -> list[DocumentFinding]`
    (`missing_element_id` warning, `duplicate_element_id`,
    `self_target`, `dangling_target` errors) in depth-first pre-order
    with `DocumentFinding.to_dict()`.
  - Error-tolerant labeling: `Engine.label_report(tree) -> LabelReport`
    with `.result` and per-element `.errors` (`LabelError.element`,
    `.code`, `.message`, `.diagnostic()`); a planning failure returns an
    empty result and one error; render/target failures omit that element
    and its dependents while the rest keep their planned labels.
  - Precono: the four document-lint codes, the `kaleidl.element`
    (public) extension, `document_lint_diagnostics(findings)` and
    `diagnostic_for_label_error(error)`; `diagnostics_sarif` projects
    the new diagnostics unchanged.
  - CLI: `kaleidl diff OLD_PROFILE NEW_PROFILE DOCUMENT [--format
    text|json]` (assignment, reference, hierarchical and anchor changes
    per element id) and `kaleidl lint-document DOCUMENT [--format
    text|json|sarif]`; `label --format manifest` includes `anchor`.

- Added: trust artifacts: `CITATION.cff` (CFF 1.2.0), CI coverage
  reporting (a `coverage` job running both the native and
  `KALEIDL_PURE=1` suites into one report published to the job
  summary) and the CI check that `CITATION.cff` parses as YAML.

- Changed: the native engine core is re-pinned to kaleidl-rs 375fa10
  (anchors, document lint and error-tolerant labeling,
  kaleidl/kaleidl-rs#136; and the `resolve_targets` marker check now
  includes the anchor, kaleidl/kaleidl-rs#145). The PyO3 binding's
  label map carries `anchor`, so the native backend now serves anchor
  profiles — `Label.anchor`, `Result.anchors_by_element_id()` and
  relabel parity all come from the core — instead of falling back to
  the pure walk. An anchor pattern that names `%target*` directly is
  served by the native core too: its markers resolve, and a dangling
  target errors with the same diagnostic as the pure walk (the narrow
  pure-walk fallback from the last pin bump is gone).
- Changed: vectors at kaleidl-testsuite v0.1.11 (the convention
  profiles, anchors/document-lint/label-report engine-feature vectors
  and the conformance kit; no vectors removed); CI pins
  `TESTSUITE_REF` v0.1.11.

## [0.1.28] - 2026-12-30

- Added: profile lint (kaleidl/kaleidl-rs#101,
  kaleidl/kaleidl-py#103): `lint(profile)` / `Profile.lint()` return the
  five findings — `unreachable_instance`, `context_without_labeller`,
  `labeller_without_template`, `duplicate_labeller_id` and
  `sequence_shadows_builtin` — with the same codes, severities, messages
  and ordering as the Rust core's `kaleidl::lint`, computed from the
  profile alone; pure Python on both backends (no core pin bump).
- Added: Precono 0.1.2 (schema 0.3.0) support (kaleidl/kaleidl-py#103):
  the profile fragment declares the five lint codes, the
  `kaleidl.instance` (public) and `kaleidl.path` (internal) extensions
  and the `kaleidl.profile` channel as `internal`; every diagnostic and
  log event carries its data classification (`public`, or `internal`
  when it names the profile path); `diagnostic_for_finding` /
  `lint_diagnostics` map each finding to its `KALEIDL_*` diagnostic
  (the instance as `kaleidl.instance` metadata) and attach a validated
  `fix` to `unreachable_instance` findings (a safe deletion anchored on
  an abstract `Location` `symbol`); `diagnostics_sarif` / `lint_sarif`
  project through Precono's `to_sarif`.
- Added: the `kaleidl` command line (kaleidl/kaleidl-py#104): the
  `kaleidl` console script (`[project.scripts]`, `kaleidl.cli:main`) and
  `python -m kaleidl`, mirroring the Ruby CLI — `label` (JSON, text or
  manifest, with `--catalog` and `--compiled`), `verify` (carried labels
  or a `--labels` map, JSON output, exit 1 on drift), `compile`,
  `to-lml`, `validate`, `lint` (text, `--format json` / `--json`, and
  the SARIF 2.1.0 log with `--format sarif` / `--sarif`), `version` and
  `help`.

## [0.1.27] - 2026-12-30

- Added: Precono diagnostics and channels (Precono P4,
  kaleidl/kaleidl-py#100): the `precono` (`~=0.1.1`, stdlib only)
  dependency; the `kaleidl` profile fragment
  (`precono_profile()` / `precono_channels()` / `PRECONO_PROFILE`,
  source `kaleidl`, the `KALEIDL_ERROR`, `KALEIDL_PARSE_ERROR`,
  `KALEIDL_RESOLUTION_ERROR` and `KALEIDL_SEQUENCE_EXHAUSTED` codes and
  the declared `kaleidl.profile` channel — the port emits no lint
  findings, so the Ruby runtimes' lint codes are not declared);
  `diagnostic_for(error)` / `KaleidlError.diagnostic` returning a
  `precono.Diagnostic` (code by error kind, severity `"error"`, source
  `"kaleidl"`, message the exception message); the declared-channel
  `ChannelLogger` (`log`, `channel_logger`, `set_channel_handler`,
  `with_channel_handler`) with a `NullHandler` by default — the library
  prints nothing unless a host installs a handler — and `load_profile`
  emitting the `kaleidl.profile` event (attributes: the path).
- Changed: vectors at kaleidl-testsuite v0.1.10 (the LML modules,
  collection cross-references and label manifest tranche); CI pins
  `TESTSUITE_REF` v0.1.10.

## [0.1.26] - 2026-12-28

- Changed: the vendored `ladl` artifact follows parsanol/grammars'
  re-baked capture-token seal (`sha256:8589c19b…`, parsanol 1.8.18.3);
  the LML tree mapper strips the grammar's lexical-token captures
  (`_decapture`) so the profile model and labels are unchanged.
- Added: cross-references (kaleidl/kaleidl-rs#103) — `Element.target`
  names another element of the same content tree, and a label template
  reads that target's rendered label through the `%target` placeholders:
  `%target` (the target's reference form), `%target_assignment` (its
  assignment form), `%target_h` (its hierarchical path) and
  `%target_parent` (the global label of the target's carrier). The
  tokens render to internal markers during the walk and resolve after
  every entry is rendered from the id-keyed label map, so forward
  references, chains and references across a collection's parts work
  alike; an unknown target id, a `%target` on an element with no
  target, a cycle, or `%target_h` on a target with no hierarchical
  label raises `ResolutionError`. `Engine.relabel` re-renders the whole
  plan when any entry carries a target, so a citation follows its
  target's moved label. Both backends: the pure walk ports the core's
  resolution, and the native extension's binding forwards `target` to
  the core. The pinned core moves to abc2d07 (cross-references, bare
  kaleidl wasm).
- Added: LML modules (kaleidl/kaleidl-rs#87) — the top-level
  `import "path"` directive adopts another LML file's instances (paths
  resolve relative to the importing file's directory, depth-first in
  file order; diamond imports load once; cycles and unreadable files
  are `LmlError`s), and the `override` keyword on an instance replaces
  the same-named imported instance at its position (same instance type
  required; an unmarked duplicate is refused). `load_lml_file`,
  `load_profile` and `ProfileLoader.load_file` resolve imports;
  `load_lml_with_base(source, base_path)` is the string API with a base
  directory, and `load_lml_file_with_imports(path)` returns
  `(profile, composed_files)`. The sealed `ladl` grammar artifact is
  re-vendored with the module syntax
  (`sha256:1b1e67d30004c56b6dffc487ba901b95e9629a3d840c695462ec5ce4ba48e018`).
- Changed: a document of blank lines is the empty profile — `load_lml("")`,
  `load_lml("\n")` and `load_lml("  \n\n")` all load, as the pure-Ruby
  reference reads them; the LML tree mapper skipped comment nodes but
  refused the parse tree's bare whitespace span, so the canonical LML of
  the empty profile (a single newline) did not read back (the core's LML
  fuzz target found it, kaleidl/kaleidl-rs#113; the port mirrors the fix).
  The pinned core moves to d034d21 (the fix and the cargo-fuzz crate).
- Added: `Engine.relabel(path, subtree)` — the incremental relabel
  (kaleidl/kaleidl-rs#91). After `label`, the engine mirrors the
  labeled tree; `relabel` re-labels one replaced subtree (`path` is its
  child-index path from the root) from the checkpoint the last run left
  — the subtree is planned from the counters as they stood at its
  entry, the counters are replayed over the entries after it, and only
  the labels that moved are rendered again — and `labels` / `result`
  then equal a full `label` of the edited tree. Both backends: the pure
  walk ports the core's algorithm, and the native extension exposes the
  core's `Session` (`kaleidl._native.Session`) so a native-served run
  relabels in the core. `tests/test_relabel.py`: every subtree of the
  15 vector documents, three edits each, chained, on both backends. The
  pinned core moves to 5e7bf9a (the `Session`).
- Added: CI builds and smokes the free-threaded `cp314t` wheels
  (`freethreaded-linux` manylinux_2_28 x86_64/aarch64, `freethreaded-desktop`
  Windows x64 + macOS arm64/x86_64, `smoke-freethreaded` under 3.14t) —
  `wheels-*` artifacts the release workflow publishes with the abi3 set.
- Added: free-threaded CPython support (kaleidl/kaleidl-py#77). The
  `abi3` Cargo feature (`abi3-py310`) is now optional — the default
  `abi3` wheel is unchanged; with `--no-default-features` PyO3 builds a
  free-threaded extension (`cp314t`), which is the only kind a
  free-threaded interpreter (PEP 703) can load. Verified under CPython
  3.14.11 free-threaded: `NATIVE True`, the full suite passes (844),
  and `tests/test_threads.py` labels concurrently from one shared
  profile.
- Changed: dependency floors raised — `PyYAML>=6.0.5`, `rhoella>=0.3.58`,
  `rhoella-cldr>=0.2.44` (and the `pyo3` build floor 0.30.1). `parsanol`
  stays `~=1.8.19.1`: that is the newest release on PyPI (the 1.8.20.x
  line exists only on npm/crates), so the floor cannot rise further.
- Added: `profile_to_lml(profile)` and `Profile.to_lml()` — the canonical
  LML serializer (the inverse of `load_lml`), matching kaleidl-ts
  `profileToLml` and the Ruby `Kaleidl::Profile#to_lml`. The native
  extension (`kaleidl._native.profile_to_lml`) and the pure-Python
  fallback agree; the pinned core rev carries the Rust writer.
- Added: compiled profiles (kaleidl/kaleidl-rs#86, kaleidl/kaleidl-rs#92) —
  `profile_to_compiled(profile)` / `Profile.to_compiled()` write the core's
  `kaleidl-profile-compiled/1` envelope (byte-identical to the TypeScript
  and Rust output for the same profile) and `load_profile_compiled(source)`
  restores the Profile with the loaders' validation (a foreign schema tag
  is a `ParseError`, an unresolved `{ref:}` a `ResolutionError`); works on
  both the native and the pure backend.
- Added: explainable labels (kaleidl/kaleidl-rs#85) — `Label.manifest()`
  returns a label's full record as a dict (`assignment`, `reference`,
  `hierarchical` (the ancestor-chain path), `sequence_value`, `position`,
  `labeller_id`); `Result.manifest()` keys every labeled element's record
  by element id in document order, and `Result.manifest_json()` is the
  same map as pretty JSON — byte-identical to the core's `manifest` bin
  on the golden tree, on both the native and the pure backend.
- Changed: CI covers Python 3.10 / 3.12 / 3.14 on ubuntu (macos and
  windows keep the build-proof legs on 3.12); the classifiers carry 3.14
  (3.15 is blocked by the pinned `parsanol~=1.8.19.1` — its
  `_Context.array_hook` breaks on 3.15; see #68). The wheels smoke matrix
  adds `win-x86` on a hosted runner and `manylinux-ppc64le` /
  `manylinux-s390x` under QEMU.
- Changed: CI/release hygiene — least-privilege `permissions`, per-PR
  concurrency, a serialized release group and a Dependabot config
  (github-actions + pip + cargo).

## [0.1.25] - 2026-12-22

- Added: QEMU smoke legs for the 32-bit wheels (`manylinux2014_i686`,
  `manylinux2014_armv7l`, `musllinux_1_2_i686`, `musllinux_1_2_armv7l`)
  in the reusable `wheels` workflow. Version aligned to the fleet-wide
  0.1.25 line (no functional change).

## [0.1.24] - 2026-12-22

- Changed: the `parsanol` requirement is raised from `~=1.8.18.0` to
  `~=1.8.19.1` — parsanol 1.8.19.1 ships the 14-wheel matrix
  (manylinux2014 x86_64/i686/aarch64/armv7l/ppc64le/s390x,
  musllinux_1_2 x86_64/i686/aarch64/armv7l, macOS universal2,
  win32/win_amd64/win_arm64), making the `musllinux_1_2_x86_64`/`i686`
  and `manylinux2014_armv7l`/`i686` wheels pip-installable and lowering
  the manylinux floor from glibc 2.35 to 2.17.
- Added: the `musllinux-x86_64` Alpine smoke leg in `wheels.yml`,
  alongside `musllinux-aarch64`.

## [0.1.23] - 2026-12-22

- Version aligned to the fleet-wide 0.1.23 line (no functional change;
  the LML profile serializer shipped in the TypeScript port and the Ruby
  reference).

## [0.1.22] - 2026-12-20

- Changed: the sealed LML grammar artifact is re-vendored from the
  parsanol/grammars `ladl` flavor (the MN 112 LADL labeling-profile
  realization; the old `lml` flavor name collided with LutaML): grammar
  `Ladl`, compiled with parsanol 1.8.18.2, artifact
  `sha256:96883b51d784aafc914a7cc1cfe0e5635382946a8ad27c972eb4370e5cb1d479`.
  The LML tree mapper reads the `definition_text` body of definition prose
  blocks and skips the comment captures the artifact now carries; the
  native extension pins kaleidl-rs `decd268` and `parsanol~=1.8.18.0` is
  required.

## [0.1.21] - 2026-12-19

- Changed: vectors at kaleidl-testsuite v0.1.9 (the
  `isa_syntax_label_style` profile pair); CI pins `TESTSUITE_REF` v0.1.9.
- Added: `Labeller.parent_separator` (MN 112 "Hierarchical paths") — the
  separator joining a labeller's value to its parent's hierarchical path,
  overriding the parent's `hierarchical_separator` (e.g. subfigures
  "1-1"); vectors synced to kaleidl-testsuite v0.1.8.
- Added: the sealed LML grammar allows whitespace and comments around
  the `ref:` reference tokens (`ref : (Name)`), matching the pure-Ruby
  parser; the artifact is re-vendored from parsanol/grammars
  (`sha256:7d625758c84aee2c7357db189153961b60463e6bbb96d52124f1c88cf4883120`).
- Added: the sealed LML grammar accepts integer array items
  (`values = [1, -2]`), matching the pure-Ruby parser; the artifact is
  re-vendored from parsanol/grammars
  (`sha256:da23b858e9fca5c71f1a949d25e6aa19e1d80625d380d7e14a60b2f58a14fa7e`).
- Added: the sealed LML grammar restricts the `definition` shorthand to
  the `definition` key and accepts `definition = "..."` as an ordinary
  assignment; the artifact is re-vendored from parsanol/grammars
  (`sha256:9ee1ece53ac8b405c6f21fa2c801a976ebcfefbbb46003a2ffbab5cb5d4c9048`).
- Added: the sealed LML grammar accepts negative integers (descending
  sequence `increment`, negative condition thresholds), matching the
  pure-Ruby parser; the artifact is re-vendored from parsanol/grammars
  (`sha256:372daf421d08a663a0e987578ef1c80b8b0f44b7553a119aa27f568b7f89c583`).
- Added: the LML loader (pure Python and native core) accepts the
  lutaml-lml `isa Type;` body statement form alongside the MN 112
  `instance Name < Type` and `Type "Name"` headers, through the unified
  parsanol `lml` grammar artifact.
- Fixed: the native path resolves `RHOELLA_CLDR_DATA` from the installed
  `rhoella-cldr` package before delegating to the core (the pure path
  already did), so a CLDR plural catalog works with the extension
  installed and no environment configuration.
- Fixed: the golden parity loop runs the newest vector sets —
  ledger-financial, i18n-sota and cldr-plurals — and a dedicated
  CLDR-plurals suite mirrors the core's tests/cldr_plurals.rs.
- Added: the pure and native loaders enforce the MN 112 "Validation"
  rejection list — wrong schema or missing/extra keys, duplicate
  instance names, unknown model types, malformed or unresolved
  `{ref:}` references, YAML aliases/custom tags and repeated mapping
  keys.
- Added: `Profile.element` and `Profile.label` typed lookups (the gem's
  Profile tables; `style` already existed).
- Added: `Resolver` parity with the gem — LabelStyle reference and
  labeller-context validation at construction, plus `context_name`,
  `contexts_with_parent`, `contexts_named`, `lookup_sequence`,
  `sequence_value`, `descendant_labeller` and `parent_labeller_name`.
- Added: `Engine` accepts a `Profile` or an existing `Resolver`, and
  `Element.label_context` aliases `context`.
- Changed: built-in sequences, labeling formats and the default label
  vocabulary load from the shared `builtins.json` SSOT
  (mn112-builtins/1); no sequence or format tables are hard-coded.
- Added: `Labeller.hierarchical_separator` and the `%h` hierarchical-path
  placeholder (MN 112 "Hierarchical paths") — the mixed ancestor join
  "A 1", "A 1.1"; the native engine follows the core re-pinned to
  kaleidl-rs a8be967.

- Changed: the engine core is re-pinned to kaleidl-rs ca9db5a (the MN 112
  "Validation" enforcement and the shared builtins.json definitions), and
  the native loader errors map through the port's ParseError/
  ResolutionError taxonomy.
- Changed: the engine core is re-pinned to kaleidl-rs 9078f49 (the
  unified LML grammar with `isa` body statements).
- Changed: the engine core is re-pinned to kaleidl-rs 4b0a42e (the
  LML grammar accepting negative integers).
- Changed: the engine core is re-pinned to kaleidl-rs b81782c (the
  LML grammar with definition-only attribute shorthand).
- Changed: the engine core is re-pinned to kaleidl-rs 12600bd (the
  LML grammar accepting integer array items).
- Changed: the engine core is re-pinned to kaleidl-rs 958b253 (the
  LML grammar allowing whitespace and comments around `ref:` tokens).
- Changed: the engine core is re-pinned to kaleidl-rs f4194ae (the
  `Labeller.parent_separator` tranche, testsuite v0.1.8).

## [0.1.18] - 2026-12-15

- Changed: the pure-Python Fluent catalog layer is the **rhoella engine**
  (the PyPI `rhoella` package): selectors resolve exact matches first,
  then the CLDR cardinal plural category of an integer value under the
  catalog's `_locale` (metanorma/docs#28), then the default arm; the
  hand-rolled tables and scanners are deleted, and the contract's
  profile errors read rhoella's parse. `rhoella-cldr` rides along for
  the sealed plural tables; the native path carries the same engine
  through the re-pinned kaleidl-rs core.
- Changed: the catalog nesting bound counts from the entry pattern —
  a six-message chain renders, a seventh refuses.
- Changed: vectors at kaleidl/kaleidl-testsuite v0.1.6 (the
  cldr-plurals-tree set); the native engine pinned to kaleidl-rs
  8d11f50.

## [0.1.15] - 2026-12-13

- Changed: the Fluent catalog semantics aligned with the core
  (metanorma/docs#25) — an unknown variable renders the sigil literal
  `{$name}`, the labeller bindings (`n`, `pn`, `parent`, `self`) render
  empty when unbound — in the pure engine, and natively through the
  re-pinned kaleidl-rs `c81f3f7` (0.1.15).

## [0.1.14] - 2026-12-12

- Added: `ChineseLedgerFinancialNumericSequence` (metanorma/docs#23), the
  financial-instrument form of the Chinese ledger numerals — 10 壹拾,
  11 壹拾壹, 105 壹佰零伍, 1010 壹仟零壹拾 — pure and native, over the
  10^4-group CJK composer with the `mandatory_unit_on_tens` and
  `zero_on_empty_position` flags; the 万/亿 group lift also fixes a
  latent panic every CJK form had at ≥ 10000.
- Changed: vectors at v0.1.4 (the ledger-financial set); the native
  engine pinned to kaleidl-rs bdcf7b4.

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
