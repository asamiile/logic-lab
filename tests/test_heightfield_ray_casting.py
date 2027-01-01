"""Tests for heightfield ray casting."""

import numpy as np
import pytest

from logic_lab.three_dimensional.heightfield_ray_casting.heightfield_ray_casting import (
    MISS,
    TOP,
    X_WALL,
    cast_rays,
)


def cast_one(heights, origin, direction):
    distance, face, index = cast_rays(
        heights, np.array([origin], float), np.array([direction], float)
    )
    return distance[0], face[0], index[0]


def test_vertical_ray_hits_the_top() -> None:
    heights = np.array([[1.0, 2.0], [3.0, 4.0]])
    assert cast_one(heights, (0.5, 1.5, 10), (0, 0, -1)) == (7.0, TOP, 2)


def test_level_ray_hits_a_thin_wall() -> None:
    heights = np.zeros((1, 50))
    heights[0, 40] = 5.0
    distance, face, index = cast_one(heights, (0.5, 0.5, 2), (1, 0, 0))
    assert np.isclose(distance, 39.5) and face == X_WALL and index == 40


def test_ray_from_outside_and_ray_that_misses() -> None:
    heights = np.full((3, 3), 2.0)
    distance, face, _ = cast_one(heights, (-4, 1.5, 1), (1, 0, 0))
    assert np.isclose(distance, 4.0) and face == X_WALL
    assert cast_one(heights, (1.5, 1.5, 3), (0, 0, 1))[1] == MISS
    assert cast_one(heights, (-4, 9, 1), (1, 0, 0))[1] == MISS


def test_flat_and_negative_fields() -> None:
    assert cast_one(np.zeros((1, 1)), (0.5, 0.5, 2), (0, 0, -1)) == (2.0, TOP, 0)
    assert cast_one(np.full((2, 2), -3.0), (0.5, 0.5, 1), (0, 0, -1)) == (4.0, TOP, 0)
    distance, face, index = cast_one(np.array([[-1.0, 1.0]]), (0.5, 0.5, 0.4), (1, 0, -1))
    assert np.isclose(distance, 0.5) and face == X_WALL and index == 1


def test_columns_have_no_bottom() -> None:
    heights = np.full((3, 3), 2.0)
    distance, face, _ = cast_one(heights, (-4, 1.5, -50), (1, 0, 0))
    assert np.isclose(distance, 4.0) and face == X_WALL
    distance, face, _ = cast_one(heights, (-1, 1.5, 3), (1, 0, -3))
    assert np.isclose(distance, 1.0) and face == X_WALL
    assert cast_one(heights, (1.5, 1.5, -5), (0, 0, 1))[0] == 0.0


@pytest.mark.parametrize("lowest", [0.0, -4.0])
def test_matches_brute_force_marching(lowest: float) -> None:
    rng = np.random.default_rng(3)
    heights = rng.uniform(lowest, 5, (8, 9))
    origins = np.column_stack(
        [rng.uniform(-3, 12, 900), rng.uniform(-3, 11, 900), np.full(900, 6.0)]
    )
    directions = rng.normal(size=(900, 3))
    directions[:, 2] = -np.abs(directions[:, 2]) - 0.05
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    distance, _, _ = cast_rays(heights, origins, directions)

    step = 0.002
    marched = np.full(900, np.inf)
    for t in np.arange(0, 16, step):
        p = origins + directions * t
        x, y = np.floor(p[:, 0]).astype(int), np.floor(p[:, 1]).astype(int)
        inside = (x >= 0) & (x < 9) & (y >= 0) & (y < 8)
        below = np.zeros(900, bool)
        below[inside] = p[inside, 2] < heights[y[inside], x[inside]]
        marched[below & np.isinf(marched)] = t
    both = np.isfinite(marched)
    assert both.sum() > 100
    # Marching may step over a clipped corner, never the other way round.
    assert np.all(distance[both] <= marched[both] + 1e-9)
    assert np.mean(np.abs(distance[both] - marched[both]) < 2 * step) > 0.97
