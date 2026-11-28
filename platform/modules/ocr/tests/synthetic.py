"""Fictitious scans for the OCR tests. Every text here is invented and says so; no real document,
name or figure. Pages are made by code, in memory, and written only where a test puts them (tmp_path)."""
import io
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features
from PIL.PngImagePlugin import PngInfo

FICTITIOUS_FR = "Document fictif pour les tests. Ce texte est inventé et ne décrit aucun dossier réel."
FICTITIOUS_AR = "وثيقة وهمية للاختبار فقط. هذا النص مخترع ولا يصف أي ملف حقيقي."

PNG_CHUNK_KEY = "afi-synthetic"
PNG_CHUNK_VALUE = "fictitious"

ARABIC_FONT_PATHS = (
    "/usr/share/fonts/truetype/amiri/Amiri-Regular.ttf",
    "/usr/share/fonts/opentype/amiri/Amiri-Regular.ttf",
    "/usr/share/fonts/truetype/fonts-hosny-amiri/Amiri-Regular.ttf",
    "/usr/share/fonts/opentype/fonts-hosny-amiri/Amiri-Regular.ttf",
)
LATIN_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)


def _first_existing(paths: tuple[str, ...]) -> str | None:
    return next((p for p in paths if Path(p).is_file()), None)


def require_system(*, tools: tuple[str, ...] = (), languages: tuple[str, ...] = (), raqm: bool = False,
                   fonts: bool = False) -> None:
    """Skip the calling test, naming what is missing, when a system package is absent."""
    missing: list[str] = []
    for tool in tools:
        if shutil.which(tool) is None:
            missing.append(f"tool {tool}")
    if languages:
        tesseract = shutil.which("tesseract")
        if tesseract is None:
            missing.append("tool tesseract (needed for languages)")
        else:
            listing = subprocess.run([tesseract, "--list-langs"], capture_output=True, text=True, timeout=30)
            installed = set((listing.stdout + listing.stderr).split())
            missing.extend(f"tesseract language {lang}" for lang in languages if lang not in installed)
    if raqm and not features.check("raqm"):
        missing.append("Pillow raqm layout")
    if fonts:
        if _first_existing(ARABIC_FONT_PATHS) is None:
            missing.append("font Amiri")
        if _first_existing(LATIN_FONT_PATHS) is None:
            missing.append("font DejaVu Sans")
    if missing:
        pytest.skip("system package missing: " + ", ".join(missing))


def blank_page(size: tuple[int, int] = (600, 800)) -> Image.Image:
    return Image.new("L", size, 255)


def pattern_page(size: tuple[int, int] = (600, 800), seed: int = 0) -> Image.Image:
    """Shapes only, no text and no font."""
    rng = np.random.default_rng(seed)
    page = Image.new("L", size, 255)
    draw = ImageDraw.Draw(page)
    width, height = size
    for _ in range(12):
        x0, x1 = sorted(int(v) for v in rng.integers(0, width, 2))
        y0, y1 = sorted(int(v) for v in rng.integers(0, height, 2))
        shade = int(rng.integers(0, 200))
        if rng.integers(0, 2):
            draw.rectangle((x0, y0, x1 + 1, y1 + 1), outline=shade, width=3)
        else:
            draw.ellipse((x0, y0, x1 + 1, y1 + 1), fill=shade)
    return page


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int, **kw) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if current and draw.textlength(trial, font=font, **kw) > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def render_page(text: str, script: str, *, size: tuple[int, int] = (2480, 3508), font_px: int = 48,
                blur: float = 0.0, noise: float = 0.0, rotate_deg: float = 0.0, seed: int = 0) -> Image.Image:
    """Text on a white page. `script` is "ara" (Amiri, right-aligned, raqm) or "fra" (DejaVu Sans).
    Degradation (blur radius, noise standard deviation in grey levels, rotation) is seeded."""
    if script not in ("ara", "fra"):
        raise ValueError(f"unknown script: {script}")
    arabic = script == "ara"
    path = _first_existing(ARABIC_FONT_PATHS if arabic else LATIN_FONT_PATHS)
    if path is None:
        raise RuntimeError("fonts missing: call require_system(fonts=True) first")
    font = ImageFont.truetype(path, font_px, layout_engine=ImageFont.Layout.RAQM)
    page = Image.new("L", size, 255)
    draw = ImageDraw.Draw(page)
    margin = font_px * 2
    kw = {"direction": "rtl", "language": "ar"} if arabic else {"language": "fr"}
    y = margin
    for line in _wrap(draw, text, font, size[0] - 2 * margin, **kw):
        if arabic:
            draw.text((size[0] - margin, y), line, font=font, fill=0, anchor="ra", **kw)
        else:
            draw.text((margin, y), line, font=font, fill=0, anchor="la", **kw)
        y += int(font_px * 1.6)
    if rotate_deg:
        page = page.rotate(rotate_deg, resample=Image.Resampling.BICUBIC, fillcolor=255)
    if blur:
        page = page.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        rng = np.random.default_rng(seed)
        grey = np.asarray(page, dtype=np.float32) + rng.normal(0.0, noise, (size[1], size[0]))
        page = Image.fromarray(np.clip(grey, 0, 255).astype(np.uint8), "L")
    return page


def _png_info(extra: PngInfo | None = None) -> PngInfo:
    info = extra if extra is not None else PngInfo()
    info.add_text(PNG_CHUNK_KEY, PNG_CHUNK_VALUE)
    return info


def as_png(page: Image.Image) -> bytes:
    out = io.BytesIO()
    page.save(out, format="PNG", pnginfo=_png_info())
    return out.getvalue()


def as_jpeg(page: Image.Image) -> bytes:
    out = io.BytesIO()
    page.convert("L").save(out, format="JPEG", quality=90)
    return out.getvalue()


def as_tiff(pages: list[Image.Image]) -> bytes:
    out = io.BytesIO()
    pages[0].save(out, format="TIFF", save_all=True, append_images=pages[1:], compression="tiff_lzw")
    return out.getvalue()


def as_pdf(pages: list[Image.Image], *, title: str | None = None, author: str | None = None,
           subject: str | None = None) -> bytes:
    out = io.BytesIO()
    extra = {k: v for k, v in (("title", title), ("author", author), ("subject", subject)) if v is not None}
    pages[0].convert("L").save(out, format="PDF", save_all=True,
                               append_images=[p.convert("L") for p in pages[1:]], **extra)
    return out.getvalue()


def with_metadata_marker(fmt: str, marker: str) -> bytes:
    """A `pattern_page` whose metadata carries `marker` in every text-bearing place of the format.
    fmt: "tiff", "png", "jpeg" or "pdf"."""
    page = pattern_page()
    out = io.BytesIO()
    if fmt == "tiff":
        from PIL import TiffImagePlugin
        ifd = TiffImagePlugin.ImageFileDirectory_v2()
        ifd[315] = marker  # Artist
        ifd[270] = marker  # ImageDescription
        page.save(out, format="TIFF", tiffinfo=ifd)
    elif fmt == "png":
        xmp = (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
               f'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description>{marker}</dc:description>'
               f"</rdf:Description></rdf:RDF></x:xmpmeta>")
        info = PngInfo()
        info.add_text("Comment", marker)  # tEXt
        info.add_itxt("Description", marker)  # iTXt
        info.add_itxt("XML:com.adobe.xmp", xmp)  # XMP
        page.save(out, format="PNG", pnginfo=_png_info(info))
    elif fmt == "jpeg":
        exif = Image.Exif()
        exif[315] = marker  # Artist
        page.save(out, format="JPEG", exif=exif, comment=marker.encode("utf-8"))  # COM segment
    elif fmt == "pdf":
        return as_pdf([page], title=marker, author=marker, subject=marker)
    else:
        raise ValueError(f"unknown format: {fmt}")
    return out.getvalue()
