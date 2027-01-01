# Heightfield Ray Casting

Exact ray casting of a grid of columns, by walking from cell border to cell border (DDA, Amanatides-Woo).

```bash
uv run python src/logic_lab/three_dimensional/heightfield_ray_casting/heightfield_ray_casting.py
```

Press `r` for a new field, `s` to save a screenshot.

Each ray jumps straight to the next cell border, so it needs one step per cell and never misses a thin wall, unlike fixed-step ray marching. A second ray toward the sun gives hard shadows. The same loop runs well in a fragment shader with the heights in a texture.
