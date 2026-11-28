"""Generate transparent circular Gazi MTAL logo PNG and multi-size Windows .ico."""

import os
from PIL import Image, ImageDraw


def _find_source_logo() -> str | None:
    app_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(app_dir, "assets", "images.jpeg"),
        os.path.join(os.path.dirname(app_dir), "images.jpeg"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def create_circular_logo_from_image(src_path: str, out_dir: str) -> tuple[str, str, str]:
    """Create crisp anti-aliased circular RGBA logo PNG + multi-resolution .ico."""
    os.makedirs(out_dir, exist_ok=True)
    with Image.open(src_path) as raw:
        rgb = raw.convert("RGB")
        # Ensure centered square crop
        side = min(rgb.width, rgb.height)
        left = (rgb.width - side) // 2
        top = (rgb.height - side) // 2
        sq = rgb.crop((left, top, left + side, top + side))

    # Supersample to 512x512 for razor-sharp circular edge anti-aliasing
    hi_size = 512
    sq_hi = sq.resize((hi_size, hi_size), Image.Resampling.LANCZOS).convert("RGBA")

    # Slight inset (4px) trims any outer JPEG white fringe cleanly
    inset = 4
    mask = Image.new("L", (hi_size, hi_size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.ellipse((inset, inset, hi_size - inset - 1, hi_size - inset - 1), fill=255)

    transparent = Image.new("RGBA", (hi_size, hi_size), (0, 0, 0, 0))
    circular_hi = Image.composite(sq_hi, transparent, mask)

    final_256 = circular_hi.resize((256, 256), Image.Resampling.LANCZOS)

    logo_png = os.path.join(out_dir, "gazimtal_logo.png")
    icon_png = os.path.join(out_dir, "app_icon.png")
    icon_ico = os.path.join(out_dir, "app_icon.ico")

    final_256.save(logo_png, format="PNG")
    final_256.save(icon_png, format="PNG")
    final_256.save(
        icon_ico,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("Gazi MTAL logo & icon generated:", logo_png, icon_ico)
    return logo_png, icon_png, icon_ico


def create_app_icon(out_path: str, source_logo: str | None = None) -> None:
    out_dir = os.path.dirname(os.path.abspath(out_path))
    src = source_logo or _find_source_logo()
    if src and os.path.isfile(src):
        create_circular_logo_from_image(src, out_dir)
        return
    raise FileNotFoundError(
        "Logo dosyası (images.jpeg) bulunamadı. Lütfen assets/images.jpeg veya üst klasöre ekleyin."
    )


if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    create_app_icon(os.path.join(base, "assets", "app_icon.ico"))
