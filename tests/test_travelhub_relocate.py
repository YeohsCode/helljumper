"""Pixel arithmetic only. These inputs do not test model or desktop behavior."""

import pytest

pytest.importorskip("cv2")
import numpy as np
from PIL import Image

from research.travelhub_relocate import VerifiedTarget, agrees, translation


def test_brightness_check_does_not_wrap_unsigned_differences():
    black = np.zeros((2, 2), dtype=np.uint8)
    white = np.full_like(black, 255)
    assert not agrees(black, white)
    assert not agrees(white, black)
    assert not agrees(black, black[:1])
    assert agrees(black, black + 40)
    assert not agrees(black, black + 41)


def test_translation_rejects_an_identical_duplicate():
    matrix = np.random.default_rng(5).integers(0, 256, (160, 240), dtype=np.uint8)
    patch = matrix[35:65, 50:110].copy()
    assert translation(matrix, patch, (50, 40)) == (30, 10)
    matrix[90:120, 140:200] = patch
    assert translation(matrix, patch, (50, 40)) is None


def test_target_and_anchor_must_move_together():
    matrix = np.random.default_rng(8).integers(0, 256, (260, 400), dtype=np.uint8)
    pixels = Image.fromarray(matrix)
    seed = VerifiedTarget(pixels, [110, 90], [280, 160])
    assert seed.check(pixels) == ([110, 90], "stationary")
    assert seed.check(pixels.crop((0, 0, 390, 260))) == (None, "resized")
    assert seed.check(Image.fromarray(np.roll(matrix, 24, axis=0))) == (
        None,
        "large_shift",
    )
    moved = np.roll(matrix, 8, axis=0)
    assert seed.check(Image.fromarray(moved)) == ([110, 98], "translated")
    moved[:, :200] = matrix[:, :200]
    assert seed.check(Image.fromarray(moved)) == (None, "different_motion")
    with pytest.raises(ValueError, match="Anchor includes"):
        VerifiedTarget(pixels, [110, 90], [120, 90])


def test_recovery_requires_both_neighborhoods_and_same_target():
    from research.travelhub_relocate import TargetCache

    matrix = np.random.default_rng(42).integers(0, 256, (260, 480), dtype=np.uint8)
    pixels = Image.fromarray(matrix)
    cache = TargetCache(recent=True)
    assert cache.match(pixels, "a") == (None, "initial")
    assert cache.remember(pixels, [110, 90], [350, 160]) is None
    cache.remember(pixels, None, None)
    for x, y in [(190, 110), (430, 170)]:
        other = matrix.copy()
        other[y, x] = 255 - (255 if matrix[y, x] > 127 else 0)
        assert cache.match(Image.fromarray(other), "a")[0] is None
    assert cache.match(pixels, "a") == ([110, 90], "restored")
    assert cache.match(pixels, "b")[0] is None
    assert cache.match(pixels, "a")[0] is None
    assert not cache.history
