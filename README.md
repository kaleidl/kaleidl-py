# kaleidl (Python)

[![ci](https://github.com/kaleidl/kaleidl-py/actions/workflows/ci.yml/badge.svg)](https://github.com/kaleidl/kaleidl-py/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kaleidl)](https://pypi.org/project/kaleidl/)
[![license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Kaleidl computes every clause, annex, figure, table, note and list label
of your document from one declarative profile: describe once how your
document family counts, walk your content tree through the engine, and
read back every label and cross-reference string. The same profile gives
the same labels in Ruby, Python, Rust and TypeScript.

This package implements MN 112, the published specification for document
labeling (LADL). It ships native wheels (a PyO3 extension over the Rust
core in [kaleidl-rs](https://github.com/kaleidl/kaleidl-rs)) and always
includes a pure-Python engine as the fallback — the labels are identical
either way.

## Installation

```sh
pip install kaleidl
```

Set `KALEIDL_PURE=1` to force the pure-Python engine.

Free-threaded CPython (3.14t, PEP 703) is supported: a loaded profile is
read-only shared state, and each `Engine(...).label(tree)` run builds its
own state, so threads label concurrently with no lock — the binding
keeps no Python state between calls. The `abi3` wheel (cp310+) cannot
load in a free-threaded interpreter, so a free-threaded (`cp314t`) wheel
is built separately with the `abi3` Cargo feature off
(`maturin build --no-default-features`). See `tests/test_threads.py`.

## Usage

```python
from kaleidl import load_profile, Engine, Element

# A profile says how your documents count (write your own — see the
# guide — or start from one of the built-in convention profiles
# (`kaleidl.conventions()`, `kaleidl init <convention>`) or Metanorma
# flavor profiles (`kaleidl.flavors()`, `kaleidl init --flavor <id>`)).
profile = load_profile("iso_iec_label_style.yaml")

# Your content tree: an element carrying a `context` declares where a
# labeling scope starts; descendants inherit the nearest one.
tree = Element(
    type="document", id="doc", context="DocumentContext",
    children=[
        Element(
            type="clause", id="scope", context="ClauseContext",
            children=[
                Element(type="subclause", id="general", context="ClauseContext"),
            ],
        ),
    ],
)

labels = Engine(profile).label(tree).result.labels_by_element_id()
labels["scope"].value       # "1"
labels["scope"].reference   # "Clause 1"
labels["general"].value     # "1.1"
```

`value` is the label on the element; `reference` is how other elements
cite it. Nested sections chain through their parents (`1.1`, `A.1.2`, …),
and the label words switch language with a dictionary you pass to `Engine`.

Every label is a full record — `value`, `reference`, `hierarchical` (the
ancestor-chain path), `sequence_value`, `position` and `labeller_id` —
and the result can print the provenance behind each label
(kaleidl/kaleidl-rs#85):

```python
result = Engine(profile).label(tree).result

result.manifest()["scope"]
# {"assignment": "1", "reference": "Clause 1", "hierarchical": "1",
#  "sequence_value": "1", "position": 1, "labeller_id": "clause_labeller"}
result.manifest_json()   # the same map as pretty JSON, keyed by element
                         # id in document order — byte-identical to the
                         # core's `manifest` bin
labels["scope"].manifest()   # one label's record
```

`result.manifest()` keys the entries by element id in document order
(the same entries and order as the Rust `manifest` bin, the Ruby CLI's
`kaleidl label --format manifest` and the wasm `manifest()`), so a
reviewer, a validation tool or an audit log can read why an element
reads "Figure A.1": which labeller assigned it, from which sequence, at
which position, under which context path.

After `label`, an edit to one subtree is `relabel(path, subtree)` —
`path` is the child-index path of the replaced element from the root —
which re-labels only what moved (kaleidl/kaleidl-rs#91):

```python
engine = Engine(profile).label(tree)
engine.relabel([0, 0], Element(type="subclause", id="general", context="ClauseContext"))
engine.labels["general"].value   # the edited document's label
```

A runnable quickstart lives in [`examples/quickstart.py`](examples/quickstart.py).

The same worked documents are run against every runtime on every change —
the labels are identical across platforms.

`profile.to_lml()` (or `profile_to_lml(profile)`) writes a loaded profile
back to canonical LML — `instance Name < Type { ... }` headers,
`ref:(Name)` references, quoted strings and prose definitions; the output
parses back to the same instance data.

Parsing the LML realization runs the grammar; a profile that does not
change between runs is compiled once and loaded without it
(kaleidl/kaleidl-rs#86): `profile_to_compiled(profile)` /
`Profile.to_compiled()` write the core's `kaleidl-profile-compiled/1`
envelope (the same bytes the other runtimes write) and
`load_profile_compiled(source)` restores the identical `Profile`,
refusing a foreign schema tag or an invalid cache.

## Profile validation

`ProfileLoader.load_yaml` and `load_lml` enforce the MN 112 "Validation"
clause: a realization is rejected at load for invalid syntax, a wrong or
missing `schema` or required key, duplicate instance names, unknown model
types, malformed or unresolved `{ref:}` references, YAML aliases or
custom tags, and repeated mapping keys. Failures raise `ParseError` for
shape rejections or `ResolutionError` for an undefined reference.

## Profile lint

`lint(profile)` (or `profile.lint()`) reports the findings a reviewer
wants before a profile ships, computed from the profile alone:

- `unreachable_instance` (warning) — no path from the `LabelStyle`
  reaches the instance (`{ref:}` objects at any depth and the plain-string
  reference properties are followed, including the `id:<labeller_id>`
  form);
- `context_without_labeller` (warning) — a `LabelContext` no labeller is
  bound to;
- `labeller_without_template` (error) — a `Labeller` with no template;
- `duplicate_labeller_id` (warning) — a labeller id declared by more
  than one labeller;
- `sequence_shadows_builtin` (warning) — a profile sequence named like a
  built-in MN 112 sequence.

Findings are `Finding(code, severity, instance, message)` records
ordered most severe first, then by instance and code — the same codes,
severities, messages and order as the Rust core's `kaleidl::lint`.

```python
from kaleidl import load_profile

for finding in load_profile("my-style.yaml").lint():
    print(finding.severity, finding.code, finding.instance, finding.message)
```

`lint_diagnostics(profile)` maps the findings to the declared `KALEIDL_*`
Precono diagnostics (with a validated `fix` — a safe delete anchored on
an abstract `Location` `symbol` — on `unreachable_instance` findings),
and `lint_sarif(profile)` projects them through Precono's `to_sarif` to
a SARIF 2.1.0 document.

## Anchors, document lint and error-tolerant labeling

A `Labeller` may carry an optional `anchor` inline template pattern
(e.g. `anchor = "clause-%h"`): it renders with the same placeholders as
a label template (`%n`, `%pn`, `%h`, `%parent`, `%self`, `%target*`,
`{key}`), with `%self` the element's rendered local (assignment) label.
The rendered string is the element's anchor; an empty render assigns
none. Anchors are unique per document — assigned in document order with
`base-2`, `base-3`, … collision suffixes:

```python
engine = Engine(profile).label(tree)
engine.result.anchors_by_element_id()   # {"scope": "clause-1", ...}
engine.result.manifest()["scope"]["anchor"]
```

`Label.anchor` carries the anchor (None when absent) and the manifest
includes it. Relabeling recomputes anchors so a relabel result equals a
fresh label of the edited tree.

`lint_document(tree)` reports structural findings over a content tree
without a profile — `missing_element_id` (warning),
`duplicate_element_id`, `self_target` and `dangling_target` (errors) —
as `DocumentFinding(code, severity, element, message)` records in
depth-first pre-order (`to_dict()` emits the JSON shape). Its Precono
codes (`KALEIDL_MISSING_ELEMENT_ID`, `KALEIDL_DUPLICATE_ELEMENT_ID`,
`KALEIDL_SELF_TARGET`, `KALEIDL_DANGLING_TARGET`) map through
`document_lint_diagnostics(findings)` with the `kaleidl.element`
extension attribute; `diagnostics_sarif` projects them unchanged.

`Engine.label_report(tree)` labels error-tolerantly: a planning failure
returns an empty `Result` and one `LabelError` (element None); otherwise
each element renders independently and a failed element (missing target,
unresolved target, `%target_h` on a target without a hierarchical label,
a target cycle, or one depending on a failed element's target) is
recorded as a `LabelError(element, code, message)` and omitted from the
result while the rest keep their planned labels. Errors are in
document/plan order; an empty error list makes the result identical to
`label()`. `LabelError.diagnostic()` (or `diagnostic_for_label_error`)
maps one to a `KALEIDL_*` Precono diagnostic.

## Command line

The package installs a `kaleidl` console script (also runnable as
`python -m kaleidl`), mirroring the Ruby CLI:

```sh
kaleidl label PROFILE DOCUMENT                     # labels keyed by element id
kaleidl label --format manifest PROFILE DOCUMENT   # with provenance
kaleidl label-report [--format json|text] PROFILE DOCUMENT  # error-tolerant label report
kaleidl verify PROFILE DOCUMENT                    # check carried labels
kaleidl compile PROFILE [OUT]                      # compiled profile form
kaleidl to-lml PROFILE                             # canonical LML
kaleidl validate PROFILE...                        # load each profile
kaleidl lint [--format text|json|sarif] [--json] [--sarif] PROFILE...
kaleidl diff OLD_PROFILE NEW_PROFILE DOCUMENT      # label changes between profiles
kaleidl lint-document [--format text|json|sarif] DOCUMENT  # document lint
kaleidl profile list [--conventions|--flavors] [--json]    # profile catalogues
kaleidl init CONVENTION [--format lml|yaml] [--out FILE]   # convention profile source
kaleidl init --flavor ID [--format lml|yaml] [--out FILE]  # Metanorma flavor source
```

`label` prints `{element_id: {assignment, reference}}` JSON by default
(`--format text` prints `id<TAB>value<TAB>reference` lines, `--format
manifest` adds each label's provenance, including `anchor`); `--catalog
FILE` passes a host label catalog (JSON message id to Fluent pattern)
and `--compiled` reads a compiled profile. `label-report` labels the
document error-tolerantly (`Engine.label_report`) and prints the
conformance report shape as pretty JSON: `{"labels": {id: {assignment,
reference}}, "anchors": {id: anchor}, "errors": [{element, code,
message}]}` — labels and anchors keyed by element id in document order,
errors in document/plan order (`element` null when the failure names no
element) — with `--format json` (the default, or `--json`); `--format
text` prints one `kind<TAB>…` line per item: `label<TAB>id<TAB>
assignment<TAB>reference` for each labeled element, `anchor<TAB>id<TAB>
anchor` for each anchor, then `error<TAB>element<TAB>code<TAB>message`
for each error (`element` empty when null). `--catalog FILE` and
`--compiled` work as for `label`, and the command exits 0 even when
`errors` is non-empty (the report is the result). `verify` compares the
labels a document carries — each element's `label` (or
`kaleidl-assignment` / `kaleidl-reference`) field, or a `{id: label}` map
given with `--labels` — against the profile and exits 1 on any drift.
`lint`
prints one finding per line, a `{path: [findings]}` JSON object with
`--format json` (or `--json`), or the SARIF 2.1.0 log with `--format
sarif` (or `--sarif`), and exits 1 on any `error` finding. `diff`
labels the document under both profiles and compares assignment,
reference, hierarchical label and anchor per element id: JSON
`{"changes": [{"element": id, "field": …, "old": …, "new": …}]}` with
`--format json`, or `element<TAB>field<TAB>old<TAB>new` lines with
`--format text` (the default); elements labeled under only one profile
report null on the missing side. `lint-document` prints
`code<TAB>severity<TAB>element<TAB>message` lines, a JSON array of
findings with `--format json`, or the SARIF 2.1.0 log with `--format
sarif`. A usage error exits 2, a failed run 1.

The convention profile library (kaleidl/kaleidl-testsuite#121) ships
seven ready-made profiles — `ietf-rfc`, `ieee-sa`, `legal`, `patents`,
`academic`, `book` and `markdown-docs` — embedded from the testsuite's
`data/conventions.json` (schema `kaleidl-conventions/1`). `profile list`
prints one `id<TAB>title<TAB>description` line per convention in
catalogue order, or a JSON array of `{id, title, description}` entries
with `--json`. `init` writes a convention's LML source (the YAML
realization with `--format yaml`) to stdout, or to `--out FILE`; an
unknown convention exits 2 naming the valid ids. The same catalogue is
on the Python API: `kaleidl.conventions()` returns the entries as
`Convention` records (`id`, `title`, `description`, `lml`, `yaml`) and
`kaleidl.convention(id)` looks one up.

The Metanorma flavor profile corpus (kaleidl/kaleidl-testsuite#133)
ships the 36 real flavor profiles — `bipm` through `wmo` — embedded
verbatim from the testsuite's `data/flavors.json` (schema
`kaleidl-flavors/1`). `profile list --flavors` prints them in catalogue
order, one `id<TAB>title<TAB>description` line each (whitespace runs in
the multi-line descriptions collapsed to single spaces), or a JSON
array of `{id, title, description}` entries with `--json` (keeping the
raw descriptions). `profile list` without the flag (or with
`--conventions`) stays the conventions, and `--conventions`/`--flavors`
are mutually exclusive. `init --flavor <id>` writes a flavor's LML
source (the YAML realization with `--format yaml`) to stdout, or to
`--out FILE`; an unknown flavor exits 2 naming the valid ids. The same
catalogue is on the Python API: `kaleidl.flavors()` returns the entries
as `Flavor` records (`id`, `title`, `description`, `lml`, `yaml`) and
`kaleidl.flavor(id)` looks one up.

A profile path ending in `.yaml` or `.yml` parses as YAML, anything else
as LML. A document is JSON in the testsuite vectors' shape: a `root`
element (or the bare element) carrying id, type, context, definition,
number, target and children.

## Diagnostics and channels (Precono)

Failures are also exposed as [Precono](https://www.precono.org/)
diagnostics: a rescued `KaleidlError` carries its `precono.Diagnostic`
record — `error.diagnostic` (or `diagnostic_for(error)`) — with the code
`KALEIDL_PARSE_ERROR` (for `ParseError` and `LmlError`),
`KALEIDL_RESOLUTION_ERROR` or `KALEIDL_SEQUENCE_EXHAUSTED`
(`KALEIDL_ERROR` otherwise), severity `"error"`, the exception message,
source `"kaleidl"` and classification `"public"`. The library prints
nothing.

`precono_profile()` is the library's Precono profile fragment (source
`kaleidl`, its code dictionary — the failure codes, the five lint codes
and the four document-lint codes — the `kaleidl.instance` (public),
`kaleidl.element` (public) and `kaleidl.path` (internal) extension
declarations, and the declared channel `kaleidl.profile`, classified
`internal`); `precono_channels()` lists the declared channels, and
`precono.validate_profile(precono_profile())` returns no violations.

Profile-load telemetry goes through the declared `kaleidl.profile`
channel: a host installs a handler (`kaleidl.set_channel_handler(handler)`
or `kaleidl.channel_handler = handler`, an object whose `handle` takes a
`precono.LogEvent`), and the default `NullHandler` drops every event.
Every event carries its data classification: the most restrictive of the
channel's declared classification and those of the profile extension
attributes it names (`internal` for the `kaleidl.profile` channel, so a
profile-load event is `internal`).

```python
import kaleidl

class Handler:
    def __init__(self):
        self.events = []
    def handle(self, event):
        self.events.append(event)

handler = Handler()
kaleidl.set_channel_handler(handler)
kaleidl.load_profile("iso_iec_label_style.lml")   # emits kaleidl.profile
```

## Verifying releases

Every release is published through Trusted Publishing and is attested.
The published commit is tagged `v<version>` and recorded as a GitHub
Release with that version's changelog notes
(`https://github.com/kaleidl/kaleidl-py/releases/tag/v<version>`):

- **PyPI attestations**: each distribution carries a PEP 740 attestation
  (the Integrity API at `https://pypi.org/integrity/<project>/<version>/<filename>/provenance`).
- **GitHub artifact attestations**: every wheel and the sdist, plus a
  CycloneDX SBOM, carry build-provenance and SBOM attestations signed by
  GitHub Actions:

  ```sh
  gh attestation verify kaleidl-<version>-<platform>.whl --repo kaleidl/kaleidl-py
  gh attestation verify kaleidl-<version>-<platform>.whl --repo kaleidl/kaleidl-py \
    --predicate-type https://cyclonedx.org/bom
  ```

  Every release also attaches `kaleidl-<version>.intoto.jsonl` — the
  concatenated JSONL attestation bundles downloaded from GitHub for each
  PyPI distribution — for offline verification:

  ```sh
  gh release download v<version> -p 'kaleidl-<version>.intoto.jsonl'
  gh attestation verify kaleidl-<version>-<platform>.whl --repo kaleidl/kaleidl-py \
    --bundle kaleidl-<version>.intoto.jsonl
  ```
- **Signed checksums**: every release attaches `SHA256SUMS` — one
  `<sha256>  <filename>` line for each file published on PyPI — and its
  keyless Sigstore signature `SHA256SUMS.sigstore.json`. Download both
  from the release page (or `gh release download v<version> -p
  'SHA256SUMS*'`), verify the signature, and check that each wheel or
  sdist you downloaded matches its line and the digest on the PyPI
  release page:

  ```sh
  cosign verify-blob SHA256SUMS \
    --bundle SHA256SUMS.sigstore.json \
    --certificate-identity-regexp '^https://github.com/kaleidl/kaleidl-py/' \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com
  sha256sum -c --ignore-missing SHA256SUMS      # macOS: shasum -a 256 -c --ignore-missing SHA256SUMS
  ```

  The signature is made by the `sign-release.yml` workflow through
  GitHub Actions' OIDC identity; there is no long-lived signing key.

## Links

- [Playground](https://www.kaleidl.org/playground) — try a profile in the browser
- [Performance](https://www.kaleidl.org/performance) — cross-runtime timings over the testsuite vectors
- [Explainable labels](https://www.kaleidl.org/labels/explained) — the provenance behind every label
- [Guide](https://www.kaleidl.org/guide) — write your first profile
- [Examples](https://github.com/kaleidl/kaleidl-testsuite) — shared profiles and worked documents

## License

MIT.
