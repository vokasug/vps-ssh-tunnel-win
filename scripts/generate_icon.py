from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
PNG_SIZES = [44, 55, 66, 77, 88, 99, 110, 121, 132, 154, 176, 198, 220, 242, 264]


def bezier(p0, p1, p2, p3, steps=36):
    points = []
    for index in range(1, steps + 1):
        t = index / steps
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        points.append((round(x), round(y)))
    return points


def shield_points(scale=1.0, center=(512, 520)):
    raw = [(512, 180)]
    raw += bezier((512, 180), (620, 222), (714, 250), (780, 278))
    raw += bezier((780, 278), (790, 520), (716, 712), (512, 856))
    raw += bezier((512, 856), (308, 712), (234, 520), (244, 278))
    raw += bezier((244, 278), (310, 250), (404, 222), (512, 180))
    result = []
    for x, y in raw:
        result.append(
            (
                round(center[0] + (x - center[0]) * scale),
                round(center[1] + (y - center[1]) * scale),
            )
        )
    return result


def gradient_square(size: int) -> Image.Image:
    low_size = 256
    low = Image.new("RGBA", (low_size, low_size))
    pixels = []
    start = (45, 84, 246)
    end = (122, 56, 238)
    for y in range(low_size):
        for x in range(low_size):
            t = (x / (low_size - 1) + y / (low_size - 1)) / 2
            pixels.append(
                (
                    round(start[0] + (end[0] - start[0]) * t),
                    round(start[1] + (end[1] - start[1]) * t),
                    round(start[2] + (end[2] - start[2]) * t),
                    255,
                )
            )
    low.putdata(pixels)
    return low.resize((size, size), Image.Resampling.BICUBIC)


def render_icon() -> Image.Image:
    gradient = gradient_square(SIZE)
    rounded_mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(rounded_mask).rounded_rectangle(
        (40, 40, SIZE - 40, SIZE - 40), radius=236, fill=255
    )
    icon = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    icon.paste(gradient, mask=rounded_mask)

    shield_mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(shield_mask).polygon(shield_points(), fill=255)
    icon.paste((255, 255, 255, 244), mask=shield_mask)

    inner_mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(inner_mask).polygon(shield_points(0.855), fill=255)
    inner_mask = Image.composite(inner_mask, Image.new("L", (SIZE, SIZE), 0), shield_mask)
    icon.paste(gradient, mask=inner_mask)

    draw = ImageDraw.Draw(icon)
    white = (255, 255, 255, 255)
    draw.arc((438, 346, 586, 552), start=180, end=360, fill=white, width=56)
    draw.line((466, 448, 466, 532), fill=white, width=56)
    draw.line((558, 448, 558, 532), fill=white, width=56)
    draw.rounded_rectangle((413, 506, 611, 690), radius=58, fill=white)
    draw.ellipse((484, 554, 540, 610), fill=(44, 53, 192, 255))
    draw.polygon([(497, 593), (527, 593), (539, 646), (485, 646)], fill=(44, 53, 192, 255))
    return icon


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the VPS SSH Tunnel icon assets")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "vps_ssh_tunnel" / "assets",
    )
    args = parser.parse_args()
    output: Path = args.output
    output.mkdir(parents=True, exist_ok=True)
    icon = render_icon()
    icon.save(output / "app.ico", format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    for size in PNG_SIZES:
        icon.resize((size, size), Image.Resampling.LANCZOS).save(
            output / f"app_{size}.png"
        )
    print(f"Icon assets generated in {output}")


if __name__ == "__main__":
    main()
