# Fuzzing

`fuzz_lml.py` is an [Atheris](https://github.com/google/atheris)
coverage-guided fuzz target for kaleidl's pure-Python profile loaders
(kaleidl/kaleidl-py#151). Every input is fed to:

- the LML parser and instance mapper (`kaleidl.load_lml`),
- the YAML realization loader (`kaleidl.ProfileLoader.load_yaml`), and
- the compiled-profile loader (`kaleidl.load_profile_compiled`),

and each profile that loads is passed to the profile linter
(`kaleidl.lint`). Only the library's own parse/validation rejections
(`KaleidlError` — `ParseError`, `ResolutionError`, `LmlError` —
parsanol's `ParseFailed`, and Python's recursion limit on
pathologically nested input) are caught: any other exception is a
finding and fails the run.

The nightly `fuzz` workflow (`.github/workflows/fuzz.yml`) runs the
target for 60 seconds on `fuzz/corpus` and uploads `crash-*` /
`timeout-*` / `oom-*` artifacts on failure.

## Running locally

Atheris publishes Linux x86_64 wheels only (CPython 3.12–3.14), so run
it on Linux — a container is fine on macOS. The pinned dependencies in
`fuzz/requirements.txt` carry hashes:

```sh
python -m venv .venv-fuzz && . .venv-fuzz/bin/activate
pip install --require-hashes -r fuzz/requirements.txt

# A quick smoke run, then a timed run over the seed corpus.
KALEIDL_PURE=1 python fuzz/fuzz_lml.py -runs=200 fuzz/corpus
KALEIDL_PURE=1 python fuzz/fuzz_lml.py -max_total_time=60 -rss_limit_mb=2048 fuzz/corpus
```

The target adds this checkout's `python/` directory to `sys.path`, so
it runs from the source tree without building the extension, and
imports kaleidl under `atheris.instrument_imports(include=["kaleidl"])`
so libFuzzer steers on coverage from the pure-Python code rather than
only on native extensions. `KALEIDL_PURE=1` makes the pure-Python
engine explicit (the fuzzed loaders are pure Python either way).
LibFuzzer writes a crashing input to `crash-<hash>` in the working
directory; replay it with:

```sh
KALEIDL_PURE=1 python fuzz/fuzz_lml.py crash-<hash>
```

Add interesting inputs to `fuzz/corpus/` (a small valid LML profile, a
valid YAML realization, a compiled profile and a few malformed inputs
live there already) to steer the fuzzer from useful coverage.
