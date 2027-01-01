"""Heightfield ray casting by grid traversal (DDA, Amanatides-Woo)."""

from pathlib import Path

import numpy as np
import py5

SCREENSHOT_DIR = Path(__file__).parent / "screenshots"
SIZE = (640, 360)
GRID = 28
MISS, X_WALL, Y_WALL, TOP = -1, 0, 1, 2


def cast_rays(heights: np.ndarray, origins: np.ndarray, directions: np.ndarray):
    """
    Find where rays first meet a field of square columns.

    ``heights[y, x]`` is the height of the column on [x, x+1] x [y, y+1]; it may be negative.
    Columns are solid and have no bottom: a ray that starts inside one hits it at distance 0.
    Returns (distance, face, cell index); distance is inf and face is MISS for rays that hit nothing.
    Each step moves a ray exactly to the next cell border, so thin columns are never skipped.
    """
    rows, cols = heights.shape
    flat = heights.ravel()
    d = np.where(np.abs(directions) < 1e-12, 1e-12, directions)
    low = np.array([0, 0, -np.inf])  # columns have no bottom
    high = np.array([cols, rows, flat.max()], dtype=float)

    # Start where the ray enters the bounding box of the field.
    t0, t1 = (low - origins) / d, (high - origins) / d
    near, far = np.minimum(t0, t1), np.maximum(t0, t1)
    entry_axis = near.argmax(axis=1)
    t = np.maximum(near.max(axis=1), 0.0)
    alive = np.flatnonzero(t < far.min(axis=1))

    distance = np.full(len(d), np.inf)
    face = np.full(len(d), MISS)
    index = np.zeros(len(d), dtype=int)

    step = np.where(d[:, :2] > 0, 1, -1)
    start = origins[:, :2] + d[:, :2] * t[:, None]
    cell = np.clip(np.floor(start), 0, [cols - 1, rows - 1]).astype(int)
    per_cell = 1.0 / np.abs(d[:, :2])  # distance along the ray between two borders
    border = (cell + (step > 0) - origins[:, :2]) / d[:, :2]  # distance to the next border
    wall = np.where(entry_axis < 2, entry_axis, TOP)

    while alive.size:
        a = alive
        i = cell[a, 1] * cols + cell[a, 0]
        h, z, dz = flat[i], origins[a, 2] + d[a, 2] * t[a], d[a, 2]
        leave = border[a].min(axis=1)
        into_wall = z < h - 1e-9
        t_top = (h - origins[a, 2]) / dz
        onto_top = ~into_wall & (dz < 0) & (t_top <= leave)
        hit = into_wall | onto_top
        distance[a[hit]] = np.where(into_wall, t[a], t_top)[hit]
        face[a[hit]] = np.where(into_wall, wall[a], TOP)[hit]
        index[a[hit]] = i[hit]

        a = a[~hit]
        axis = border[a].argmin(axis=1)
        t[a] = border[a, axis]
        border[a, axis] += per_cell[a, axis]
        cell[a, axis] += step[a, axis]
        wall[a] = axis
        inside = (cell[a] >= 0).all(axis=1) & (cell[a] < [cols, rows]).all(axis=1)
        alive = a[inside & (t[a] < far[a, 2])]
    return distance, face, index


def camera_rays(angle: float, width: int, height: int):
    """Perspective rays from a camera that orbits the middle of the field."""
    target = np.array([GRID / 2, GRID / 2, 1.0])
    offset = np.array([np.cos(angle) * 30, np.sin(angle) * 30, 24.0])
    forward = -offset / np.linalg.norm(offset)
    right = np.cross(forward, [0, 0, 1])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    u, v = np.meshgrid(
        (np.arange(width) + 0.5 - width / 2) / height,
        (height / 2 - np.arange(height) - 0.5) / height,
    )
    rays = forward * 1.5 + u[..., None] * right + v[..., None] * up
    rays = (rays / np.linalg.norm(rays, axis=-1, keepdims=True)).reshape(-1, 3)
    return np.broadcast_to(target + offset, rays.shape), rays


def render(heights: np.ndarray, angle: float, width: int, height: int) -> np.ndarray:
    """Shade the first hit, and cast a second ray to the sun for the shadow."""
    origins, rays = camera_rays(angle, width, height)
    distance, face, _ = cast_rays(heights, origins, rays)
    image = np.full((len(rays), 3), 232.0)
    hit = np.flatnonzero(face != MISS)
    normals = np.zeros((len(hit), 3))
    axis = face[hit]
    normals[np.arange(len(hit)), axis] = np.where(axis == TOP, 1.0, -np.sign(rays[hit, axis]))
    points = origins[hit] + rays[hit] * distance[hit, None] + normals * 1e-4
    sun = np.array([0.55, -0.35, 0.62])
    sun /= np.linalg.norm(sun)
    _, blocked, _ = cast_rays(heights, points, np.broadcast_to(sun, points.shape))
    light = 0.35 + 0.65 * np.clip(normals @ sun, 0, None) * (blocked == MISS)
    tint = np.clip(points[:, 2:3] / 7, 0, 1)
    image[hit] = (np.array([96, 120, 140]) * (1 - tint) + np.array([250, 226, 190]) * tint) * light[
        :, None
    ]
    return image.reshape(height, width, 3).clip(0, 255).astype(np.uint8)


def new_heights() -> np.ndarray:
    heights = np.random.default_rng().integers(0, 4, (GRID, GRID)).astype(float) * 0.6 + 0.3
    for _ in range(14):
        x, y = np.random.default_rng().integers(1, GRID - 4, 2)
        heights[y : y + 3, x : x + 2] = np.random.default_rng().uniform(3, 7)
    return heights


def setup() -> None:
    global field
    py5.size(*SIZE)
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    field = new_heights()


def draw() -> None:
    small = render(field, py5.frame_count * 0.01, SIZE[0] // 2, SIZE[1] // 2)
    py5.image(py5.create_image_from_numpy(small, bands="RGB"), 0, 0, *SIZE)


def key_pressed() -> None:
    global field
    if py5.key == "r":
        field = new_heights()
    if py5.key == "s":
        py5.save_frame(str(SCREENSHOT_DIR / "screenshot_####.png"))


if __name__ == "__main__":
    py5.run_sketch()
