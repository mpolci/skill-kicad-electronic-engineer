# Embedded-symbol coordinate guardrails

Use this fallback only when Mixelpixx cannot provide usable absolute pin
coordinates and the task can safely interpret the instantiated embedded symbol.

KiCad uses different Y-axis conventions:

- Schematic sheet coordinates: +X right, +Y down.
- Symbol library local coordinates: +X right, +Y up.

Transform an embedded pin as follows:

1. Read the placed symbol `(at x y rotation)`.
2. Read the embedded pin-local `(at x y rotation)`.
3. Negate the pin-local Y coordinate.
4. Apply the symbol instance rotation.
5. Add the placed symbol origin.

```python
def transform_pin(symbol_at, pin_at):
    cx, cy, rotation = symbol_at
    x, y, _ = pin_at
    y = -y

    r = math.radians(rotation)
    c = round(math.cos(r))
    s = round(math.sin(r))

    return (
        round(cx + x * c - y * s, 3),
        round(cy + x * s + y * c, 3),
    )
```

After using raw coordinates, validate at least one pin on each side of every
dense affected symbol, especially MCUs, connectors, and ICs. Labels mirrored
vertically around the symbol origin indicate that the Y conversion was missed
or applied twice.

Treat the embedded symbol as authority only for interpreting the current KiCad
artifact. Do not use it to override the project's intended pin mapping.
