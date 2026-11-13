# D-2026-11-13-opennmt-py-3-runs-on-the-locked-torch — OpenNMT-py 3 runs on the locked torch, so its torch cap is overridden

**Status:** accepted · **Date:** 2026-11-13

## Context

Renovate proposed OpenNMT-py 3 for `servers/rxnpredict`'s `molecular_transformer` and `reagents_mt`
extras. OpenNMT-py 3.5.1 (the newest) declares `torch<2.3,>=2.1`; the workspace locks torch 2.14.1,
and the owner's rule is to make a new version work in our code and never to lower another package.
Lowering torch to 2.2 was therefore not an option (it is also the 24-CVE torch the hold in
`renovate-runner/config.js` cites). Neither adapter ships in an image and neither has a checkpoint
here (`servers/rxnpredict/README.md`), so a plain import proves nothing.

Measured 2026-11-13 in `python:3.11-slim` (Linux, arm64, CPU) with OpenNMT-py 3.5.1 and torch 2.15.0
(no downgrade): a small transformer trained for 30 steps with `onmt_train`, then loaded and
translated through the adapters' own helper (`engine/predictors/onmt_inference.py`) for `top_k` 1 and
3; scores and hypotheses came back in the shape the adapters read. Two things broke and are fixed in
our code: `torch.load` (default `weights_only=True` since torch 2.6) refused the checkpoint's pickled
`argparse.Namespace`, and 3.x has no `Translator.translate(src, n_best=...)` (it is
`InferenceEnginePY.infer_list`). The lock diff of the change is OpenNMT-py 2.3.0 to 3.5.1 plus its
new dependencies (spacy, ctranslate2, pyonmttok and others added, `torchtext` dropped); no package
goes down and torch stays 2.14.1.

## Options

1. **Hold OpenNMT-py below 3** — no risk; the adapters stay on a library whose last release was 2022.
2. **Override the torch cap and adapt our calls** — the lock keeps torch; "OpenNMT-py works with this
   torch" becomes our claim, backed by the measurement above.
3. **Run OpenNMT in its own environment as a subprocess worker** — the adapter docstring's idea; a
   second environment to build, lock and audit for two dormant adapters.
4. **Drop the two dormant extras** — less surface; loses the Molecular Transformer baseline.

## Decision

Option 2. The cap is the author's declaration; the measurement shows a trained model translating on a
newer torch, and the cost is one helper module and a global `torch>=2.1` override in `[tool.uv]`.

## Consequences

- **Not measured:** a third-party Molecular Transformer or Reagents checkpoint trained with
  OpenNMT-py 2.x or earlier. OpenNMT-py 3 changed its vocabulary and option formats, so such a
  checkpoint may need conversion; the adapter reports `FileNotFoundError` when none is installed.
- `-replace_unk` is no longer passed (it needs attention output that 3.x requests differently); a
  rare unknown token is decoded as `<unk>` in the hypothesis.
- The override is workspace-wide for torch's upper bound; `torch` stays bound to the CPU index on
  Linux through `[tool.uv.sources]`.

**Revisit when:** OpenNMT-py releases a version whose `torch` cap admits the locked torch (delete the
override), or a real checkpoint is installed and its translations differ from the reference.

## What keeps it true

- `tests/test_dependency_overrides.py::test_every_override_is_argued_in_a_record`
- `tests/test_dependency_overrides.py::test_the_lock_holds_what_the_override_allows`
- `servers/rxnpredict/tests/test_onmt_inference.py` (the helper's calls, against a stand-in engine)
