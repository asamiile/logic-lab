"""Visual adaptation: every pixel tires of the light it sees and leaves a negative afterimage."""

from pathlib import Path

import numpy as np
import py5

SCREENSHOT_DIR = Path(__file__).parent / "screenshots"
SIZE = (640, 360)
GRAY = 0.5
SHOW_SECONDS, REST_SECONDS = 4.0, 4.0


def adapt(state: np.ndarray, light: np.ndarray, dt: float, tire: float, recover: float):
    """
    Move the adaptation ``state`` towards ``light`` and return the new state.

    ``tire`` is the time constant in seconds where the light is brighter than the state, ``recover``
    where it is darker; 0 follows at once. The step is the exact solution for constant light, so it
    never overshoots and two half steps equal one full step.
    """
    if dt < 0 or tire < 0 or recover < 0:
        raise ValueError("dt, tire and recover must not be negative")
    if dt == 0:
        return np.array(state, dtype=float)
    follow = [1.0 if tau == 0 else -np.expm1(-dt / tau) for tau in (tire, recover)]
    return state + (light - state) * np.where(light > state, *follow)


def perceive(light: np.ndarray, state: np.ndarray, rest: float = GRAY, floor: float = 0.15):
    """
    Light as it looks to an eye adapted to ``state`` (von Kries gain control, one gain per channel).

    An eye adapted to ``rest`` sees the light unchanged. Tired channels see less and rested ones
    more, so a gray field looks teal where the eye has adapted to red. ``floor`` limits the gain in
    the dark: smaller values give stronger afterimages.
    """
    if floor <= 0:
        raise ValueError("floor must be positive")
    return np.clip(light * (floor + rest) / (floor + np.maximum(state, 0.0)), 0.0, 1.0)


def scene(seconds: float) -> np.ndarray:
    """Three colored discs that turn slowly, then a plain gray screen."""
    width, height = SIZE[0] // 2, SIZE[1] // 2
    image = np.full((height, width, 3), GRAY)
    if seconds % (SHOW_SECONDS + REST_SECONDS) < SHOW_SECONDS:
        y, x = np.mgrid[:height, :width]
        for i, color in enumerate([(0.95, 0.35, 0.2), (0.95, 0.8, 0.2), (0.3, 0.45, 0.95)]):
            angle = seconds * 0.15 + i * 2 * np.pi / 3
            cx, cy = width / 2 + np.cos(angle) * 48, height / 2 + np.sin(angle) * 48
            image[np.hypot(x - cx, y - cy) < 30] = color
    return image


def setup() -> None:
    global state
    py5.size(*SIZE)
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    state = np.full((SIZE[1] // 2, SIZE[0] // 2, 3), GRAY)


def draw() -> None:
    global state
    light = scene(py5.frame_count / 60)
    state = adapt(state, light, 1 / 60, tire=1.5, recover=2.5)
    seen = (perceive(light, state) * 255).astype(np.uint8)
    py5.image(py5.create_image_from_numpy(seen, bands="RGB"), 0, 0, *SIZE)


def key_pressed() -> None:
    if py5.key == "s":
        py5.save_frame(str(SCREENSHOT_DIR / "screenshot_####.png"))


if __name__ == "__main__":
    py5.run_sketch()
