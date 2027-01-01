"""Tests for visual adaptation and its afterimages."""

import numpy as np
import pytest

from logic_lab.optical.visual_adaptation.visual_adaptation import GRAY, adapt, perceive, scene


def test_matches_the_exponential_solution():
    state = adapt(np.zeros(3), np.ones(3), dt=2.0, tire=4.0, recover=1.0)
    assert np.allclose(state, 1 - np.exp(-0.5))


def test_tires_and_recovers_at_different_speeds():
    state = adapt(np.array([0.0, 1.0]), np.array([1.0, 0.0]), dt=1.0, tire=1.0, recover=10.0)
    assert np.allclose(state, [1 - np.exp(-1.0), np.exp(-0.1)])


def test_two_half_steps_equal_one_step():
    rng = np.random.default_rng(3)
    state, light = rng.random((8, 8, 3)), rng.random((8, 8, 3))
    once = adapt(state, light, 1.0, 0.7, 2.0)
    twice = adapt(adapt(state, light, 0.5, 0.7, 2.0), light, 0.5, 0.7, 2.0)
    assert np.allclose(once, twice)


def test_never_overshoots_even_with_a_huge_step():
    state = adapt(np.array([0.2, 0.9]), np.array([0.6, 0.1]), dt=1e6, tire=0.1, recover=0.1)
    assert np.allclose(state, [0.6, 0.1])


def test_zero_times():
    state, light = np.array([0.2, 0.8]), np.array([0.9, 0.1])
    assert np.allclose(adapt(state, light, 0.0, 0.0, 0.0), state)
    assert np.allclose(adapt(state, light, 0.1, 0.0, 0.0), light)


def test_does_not_change_its_inputs():
    state, light = np.zeros(3), np.ones(3)
    assert adapt(state, light, 0.0, 1.0, 1.0) is not state
    adapt(state, light, 1.0, 1.0, 1.0)
    assert not state.any() and light.all()


def test_rested_eye_sees_the_light_unchanged():
    light = np.random.default_rng(1).random((4, 4, 3))
    assert np.allclose(perceive(light, np.full_like(light, GRAY)), light)


def test_afterimage_has_the_opposite_color():
    red, green, blue = perceive(np.full(3, GRAY), np.array([0.95, 0.35, 0.2]))
    assert red < GRAY < green < blue


def test_output_stays_in_range():
    seen = perceive(np.array([0.0, 1.0, 1.0]), np.array([0.0, 0.0, 5.0]))
    assert seen.min() >= 0 and seen.max() <= 1


def test_discs_leave_an_afterimage_that_fades():
    state = np.full_like(scene(0.0), GRAY)
    for frame in range(8 * 20):
        light = scene(frame / 20)
        state = adapt(state, light, 1 / 20, 0.6, 0.6)
        if frame == 4 * 20:
            fresh = np.abs(perceive(light, state) - GRAY).max()
    assert fresh > 0.1
    assert np.abs(perceive(light, state) - GRAY).max() < 0.01


@pytest.mark.parametrize("arguments", [(-1, 1, 1), (1, -1, 1), (1, 1, -1)])
def test_rejects_negative_times(arguments):
    with pytest.raises(ValueError):
        adapt(np.zeros(3), np.ones(3), *arguments)


def test_rejects_a_floor_that_is_not_positive():
    with pytest.raises(ValueError):
        perceive(np.ones(3), np.zeros(3), floor=0.0)
