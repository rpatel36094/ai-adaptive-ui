from __future__ import annotations

from dataclasses import replace
from typing import Any

"""
Optional ML refinement for the adaptive UI demo.

This module is intentionally small and interpretable:
- A short feature vector is clustered with KMeans into 3 archetypes
  (comfort/night, accessibility, neutral/efficiency).
- The cluster is used only to slightly refine preferences; it never overrides
  the UI entirely.

If scikit-learn/numpy are not installed, the app still runs (the import will fail
and the caller will fall back to the heuristic model).
"""


def refine_with_kmeans(base_prefs: Any) -> Any:
    try:
        import numpy as np  # type: ignore
        from sklearn.cluster import KMeans  # type: ignore
    except Exception:
        return base_prefs

    dark = 1.0 if getattr(base_prefs, "dark_mode", False) else 0.0
    scale = float(getattr(base_prefs, "button_scale", 1.0))
    scale_norm = max(0.0, min(1.25, (scale - 1.0) / 0.25))
    has_suggestion = 1.0 if getattr(base_prefs, "suggested_category", None) else 0.0

    # Feature vector
    x = np.array([[dark, scale_norm, has_suggestion]], dtype=float)

    # Synthetic archetypes (small demo)
    # 0: neutral/efficiency
    # 1: comfort/night (dark)
    # 2: accessibility (larger targets)
    X_train = np.array(
        [
            [0.0, 0.0, 0.0],
            [0.0, 0.2, 1.0],
            [1.0, 0.0, 0.0],
            [1.0, 0.2, 1.0],
            [0.0, 0.8, 0.0],
            [0.0, 1.0, 1.0],
        ],
        dtype=float,
    )

    km = KMeans(n_clusters=3, random_state=42, n_init="auto")
    km.fit(X_train)
    cluster = int(km.predict(x)[0])

    # Gentle refinements
    if cluster == 1:
        # comfort/night: bias to dark mode and small scale bump
        return replace(base_prefs, dark_mode=True, button_scale=max(scale, 1.05))
    if cluster == 2:
        # accessibility: stronger scaling
        return replace(base_prefs, button_scale=max(scale, 1.15))
    return base_prefs
