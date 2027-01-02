"""Atheris coverage-guided fuzz target for kaleidl's pure-Python profile
loaders (kaleidl/kaleidl-py#151).

Every input is fed, in turn, to the LML parser (`load_lml`), the YAML
realization loader (`ProfileLoader.load_yaml`) and the compiled-profile
loader (`load_profile_compiled`); a profile that loads is then passed to
the profile linter (`lint`). Only the library's own parse/validation
errors — `KaleidlError` (ParseError, ResolutionError, LmlError),
parsanol's `ParseFailed`, and Python's recursion limit on pathologically
nested input — are caught; any other exception is a finding and crashes
the fuzzer with its input saved.

Run locally (see fuzz/README.md):

    KALEIDL_PURE=1 python fuzz/fuzz_lml.py -max_total_time=60 fuzz/corpus
"""

import os
import sys

import atheris

# Import kaleidl from this checkout's python/ directory when it is not
# installed (the workflow also sets PYTHONPATH=python).
_REPO_PYTHON = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python"
)
if _REPO_PYTHON not in sys.path:
    sys.path.insert(0, _REPO_PYTHON)

from parsanol import ParseFailed

# Instrument kaleidl's pure-Python modules for coverage so libFuzzer
# steers mutations by the code paths they reach (atheris traces only
# native extensions by default).
with atheris.instrument_imports(include=["kaleidl"]):
    import kaleidl
    from kaleidl import ProfileLoader, load_lml, load_profile_compiled

# Expected rejections of untrusted input: a parse or validation failure
# from either realization loader, or a recursion-limit rejection from
# the YAML/JSON stacks on deeply nested input.
_EXPECTED = (kaleidl.KaleidlError, ParseFailed, RecursionError)


def TestOneInput(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")

    # The LML realization: grammar parse, tree mapping and validation.
    try:
        profile = load_lml(text)
    except _EXPECTED:
        pass
    else:
        kaleidl.lint(profile)

    # The YAML realization: strict safe loader and validation.
    try:
        profile = ProfileLoader.load_yaml(text)
    except _EXPECTED:
        pass
    else:
        kaleidl.lint(profile)

    # The compiled-profile envelope: JSON parse and validation of the
    # raw bytes, as `load_profile_compiled` reads them.
    try:
        profile = load_profile_compiled(data)
    except _EXPECTED:
        pass
    else:
        kaleidl.lint(profile)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
