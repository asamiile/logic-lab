# Visual Adaptation

Light adaptation per pixel and color channel, which leaves complementary afterimages of what was shown.

```bash
uv run python src/logic_lab/optical/visual_adaptation/visual_adaptation.py
```

Press `s` to save a screenshot.

A leaky integrator with separate tiring and recovery times remembers the light, and a von Kries gain divides the picture by that memory. Colored discs fade while they are shown, and their opposite colors appear when the screen turns gray.
