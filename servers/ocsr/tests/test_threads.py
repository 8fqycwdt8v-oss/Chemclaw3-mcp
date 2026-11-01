"""TensorFlow's thread pools are pinned to the pod's CPU limit, in the image and in the code.

TensorFlow sizes its pools from the node's cores, not the container's quota; unpinned, the
admission ceiling would count readings while the process ran a node's worth of threads.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from chemclaw_mcp_ocsr.engine.backend import TENSORFLOW_THREADS

ROOT = Path(__file__).resolve().parents[3]
CONTAINERFILE = ROOT / "servers" / "ocsr" / "Containerfile"
VALUES = ROOT / "deploy" / "helm" / "chemclaw-fleet" / "values.yaml"


def _image_env(name: str) -> str:
    """The value the runtime stage's `ENV` gives `name`."""
    found = re.search(rf"\b{name}=(\S+)", CONTAINERFILE.read_text(encoding="utf-8"))
    assert found, f"servers/ocsr/Containerfile does not set {name}"
    return found.group(1).rstrip("\\").strip()


def test_the_intra_op_pool_is_the_pod_s_cpu_limit() -> None:
    """Image, code default and chart agree, so one move without the others fails here."""
    limits = yaml.safe_load(VALUES.read_text(encoding="utf-8"))["servers"]["ocsr"]["resources"]
    cpu = float(str(limits["limits"]["cpu"]))
    assert float(TENSORFLOW_THREADS) == cpu
    assert _image_env("TF_NUM_INTRAOP_THREADS") == str(TENSORFLOW_THREADS)
    assert _image_env("OMP_NUM_THREADS") == str(TENSORFLOW_THREADS)


def test_one_inter_op_thread_so_concurrent_readings_share_the_pool() -> None:
    """More inter-op threads would run several readings' ops at once on top of the intra pool."""
    assert _image_env("TF_NUM_INTEROP_THREADS") == "1"
