# D-2026-11-13-a-library-s-version-cap-is-overridden-only-on-a-passing-measurement — A library's version cap is overridden only on a passing measurement

**Status:** accepted · **Date:** 2026-11-13

## Context

`decimer` 2.8.1 (the newest release) declares `tensorflow<=2.20.0`, and TensorFlow 2.21.0 declares
`h5py<3.15`, which would lower the locked h5py 3.16.0. Renovate proposed TensorFlow 2.21 and the
resolver failed. The owner's rule is to make a new version work in our code and never to lower
another package to get there.

Measured 2026-11-13 with `tensorflow` 2.21.0, `keras` 3.15.1, `h5py` 3.16.0 and `decimer` 2.8.1 on
Python 3.11 (macOS arm64, CPU): `servers/ocsr/tests/test_decimer_model.py` 5 passed (none skipped,
both SHA-256-pinned models loaded); `servers/ocsr/scripts/evaluate.py` read 86 of 90 depictions
exactly and 88 with the right skeleton, the numbers recorded for TensorFlow 2.20, with the same four
misreadings flagged below the 0.7 review threshold. The lock diff of the change is one package
(tensorflow 2.20.0 to 2.21.0). Not covered: the x86-64 wheel production runs (this was arm64) and
real scans.

## Options

1. **Hold TensorFlow at 2.20** — the Renovate hold stays; no risk, no newer TensorFlow.
2. **Override both caps in `[tool.uv] override-dependencies`** — the lock takes 2.21 and keeps h5py
   3.16; the claim "these work together" becomes ours, backed by the measurement above.
3. **Fork or git-pin `decimer` with a wider cap** — a copy of third-party code to maintain.

## Decision

Option 2. The caps are the authors' declarations, not a measured break, and the measurement above
passes. The image's first `pip wheel` pass therefore runs `--no-deps` (`servers/ocsr/Containerfile`):
the exported lock already names every package of the closure, and pip's own resolver would refuse the
override (`ResolutionImpossible`, measured with the exported requirements).

## Consequences

- When TensorFlow 2.22 or a new `decimer` arrives, the override is re-measured, not assumed:
  the same two commands decide it.
- `pip check` on an installed image reports decimer's cap as violated; that is the override.
- The override is global to the workspace: any other package that depends on `h5py` or `tensorflow`
  sees the wider range.

**Revisit when:** `decimer` releases a version past 2.8.1 whose `tensorflow` cap admits 2.21 (delete
the override and `--no-deps`), or `evaluate.py` on a newer TensorFlow reads fewer than 84 of 90
exactly (hold that TensorFlow).

## What keeps it true

- `tests/test_dependency_overrides.py::test_every_override_is_argued_in_a_record`
- `tests/test_dependency_overrides.py::test_the_lock_holds_what_the_override_allows`
- `tests/test_dependency_overrides.py::test_the_ocsr_image_does_not_let_pip_resolve_the_override`
- `servers/ocsr/tests/test_decimer_model.py` (needs the weights; skipped in CI and named as skipped)
