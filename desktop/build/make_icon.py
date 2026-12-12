"""Generate FORGE's app icon from the design tokens (DESIGN.md): the steel bar in its five temper colours on an
iron tile, the same mark as the UI's ForgeMark and the favicon.

Each Windows icon size is drawn on its own pixel grid (band edges snapped to whole pixels, corners
anti-aliased by 4x supersampling), so the bands stay distinct at 16 px instead of blurring together.

    python desktop/build/make_icon.py     ->  desktop/build/icon.png (1024) and icon.ico (16-256)

Needs Pillow. electron-builder picks both up from desktop/build (its default build-resources folder).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent
# DESIGN.md colours
IRON_950 = (0x0A, 0x0D, 0x12)
SEAM = (0x22, 0x2B, 0x38)
BANDS = [  # (colour, relative width) as in ForgeMark: viewBox 26 wide = 5 + 5.5 + 5.5 + 5 + 5
    ((0xFF, 0x7A, 0x2F), 5.0),   # forge   - being worked
    ((0xD4, 0xB3, 0x5F), 5.5),   # straw
    ((0xC5, 0x8F, 0x58), 5.5),   # bronze
    ((0xA0, 0x88, 0xDB), 5.0),   # violet
    ((0x63, 0x99, 0xE8), 5.0),   # temper  - verified
]
SS = 4  # supersampling factor for anti-aliased corners


def bar_box(size: int) -> tuple[int, int, int, int]:
    """Bar rectangle in native pixels. Small sizes get a taller, wider bar so it stays legible."""
    if size <= 24:
        width, height = round(size * 0.78), max(4, round(size * 0.38))
    elif size <= 64:
        width, height = round(size * 0.74), round(size * 0.32)
    else:
        width, height = round(size * 0.70), round(size * 0.26)
    x0, y0 = (size - width) // 2, (size - height) // 2
    return x0, y0, x0 + width, y0 + height


def render(size: int) -> Image.Image:
    big = size * SS
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = round(size * 0.18) * SS
    border = max(1, round(size / 64)) * SS if size >= 32 else 0
    if border:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=radius, fill=SEAM)
    draw.rounded_rectangle((border, border, big - 1 - border, big - 1 - border), radius=max(0, radius - border), fill=IRON_950)

    x0, y0, x1, y1 = bar_box(size)
    total = sum(w for _, w in BANDS)
    edges = [x0]
    acc = 0.0
    for _, w in BANDS:
        acc += w
        edges.append(round(x0 + (x1 - x0) * acc / total))  # whole native pixels: crisp band edges
    for (colour, _), left, right in zip(BANDS, edges, edges[1:]):
        draw.rectangle((left * SS, y0 * SS, right * SS - 1, y1 * SS - 1), fill=colour)
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    render(1024).save(OUT / "icon.png", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [render(s) for s in sizes]
    frames[-1].save(OUT / "icon.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    print(f"wrote {OUT / 'icon.png'} and {OUT / 'icon.ico'} ({', '.join(map(str, sizes))} px)")


if __name__ == "__main__":
    main()
