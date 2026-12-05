"""Runtime shims for running OpenCOOD on Windows with NumPy 2.x and Matplotlib 3.9+."""

from __future__ import annotations

import sys
from pathlib import Path


def apply_opencood_shims(opencood_root: Path | None = None) -> None:
    """Register sys.path and compatibility shims for OpenCOOD on Windows."""
    import matplotlib
    import matplotlib.cm
    import numpy as np

    matplotlib.use("Agg")

    if not hasattr(np, "core"):
        sys.modules.setdefault("numpy.core", np._core)
        sys.modules.setdefault("numpy.core.multiarray", np._core.multiarray)

    if not hasattr(matplotlib.cm, "get_cmap"):
        def _get_cmap(name: str | None = None):
            return matplotlib.colormaps[name or "viridis"]

        matplotlib.cm.get_cmap = _get_cmap  # type: ignore[attr-defined]

    root = opencood_root or (Path(__file__).resolve().parents[2] / "third_party" / "OpenCOOD")
    root_str = str(root.resolve())
    if root.exists() and root_str not in sys.path:
        sys.path.insert(0, root_str)
