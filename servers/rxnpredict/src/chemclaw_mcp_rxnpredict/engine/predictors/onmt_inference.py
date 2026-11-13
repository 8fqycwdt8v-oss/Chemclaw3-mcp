"""Run an OpenNMT-py 3.x checkpoint on one source string.

Shared by the two adapters that serve an OpenNMT model (`forward.molecular_transformer`,
`conditions.reagents_mt`), so the version-specific calls live in one place. Imported only inside an
adapter's `load()`, where `onmt` is already required.

OpenNMT-py 3 replaced the 2.x `Translator.translate(src, n_best=...)` with `InferenceEnginePY`, and
its checkpoints pickle their training options as `argparse.Namespace`, which `torch >= 2.6` refuses
to load unless that one harmless class is allowed.
"""

from __future__ import annotations

import argparse
from typing import Any

#: OpenNMT's own default beam, which `translate` widens only when `top_k` asks for more hypotheses.
BEAM_SIZE = 5


def load_engine(model_path: str, *, gpu: str) -> Any:
    """An OpenNMT `InferenceEnginePY` over `model_path`, one sentence at a time (`gpu` -1 = CPU)."""
    import torch

    torch.serialization.add_safe_globals([argparse.Namespace])
    from onmt.inference_engine import InferenceEnginePY
    from onmt.opts import translate_opts
    from onmt.utils.parse import ArgumentParser

    parser = ArgumentParser()
    translate_opts(parser)
    opt = parser.parse_args(
        [
            "-model",
            model_path,
            "-src",
            "/dev/null",
            "-output",
            "/dev/null",
            "-batch_size",
            "1",
            "-max_length",
            "256",
            "-beam_size",
            str(BEAM_SIZE),
            "-gpu",
            gpu,
        ]
    )
    ArgumentParser.validate_translate_opts(opt)
    ArgumentParser._get_all_transform_translate(opt)
    ArgumentParser._validate_transforms_opts(opt)
    ArgumentParser.validate_translate_opts_dynamic(opt)
    return InferenceEnginePY(opt)


def translate(engine: Any, source: str, top_k: int) -> tuple[list[float], list[str]]:
    """The `top_k` best translations of `source` and their total log-likelihoods, best first."""
    # `n_best` may not exceed the beam, so the beam grows with the request and no further.
    engine.translator.beam_size = max(BEAM_SIZE, top_k)
    engine.translator.n_best = top_k
    scores, predictions = engine.infer_list([source])
    return list(scores[0]), list(predictions[0])
