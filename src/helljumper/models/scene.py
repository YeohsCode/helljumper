"""Small RGB previews for detecting changes between desktop frames."""

import numpy as np
from PIL import Image


def preview(frame):
    return np.asarray(
        frame.pixels.resize((160, 90), Image.Resampling.BOX).convert("RGB"),
        dtype=np.int16,
    )


def changed(a, b):
    # A small moving cursor or spinner should not invalidate an entire page.
    delta = np.max(np.abs(a - b), axis=2) >= 32
    # Also detect a compact control changing on an otherwise static desktop.
    return (
        delta.mean() >= 0.01
        or delta.reshape(9, 10, 16, 10).sum(axis=(1, 3)).max() >= 40
    )
