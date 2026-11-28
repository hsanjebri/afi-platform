"""Container tests: need Pillow with raqm and the Arabic and Latin fonts."""
import numpy as np
from PIL import ImageFont

from modules.ocr.tests import synthetic


def test_render_is_deterministic():
    synthetic.require_system(raqm=True, fonts=True)
    kwargs = dict(size=(900, 400), font_px=32, blur=0.8, noise=6.0, rotate_deg=0.7, seed=5)
    one = synthetic.render_page(synthetic.FICTITIOUS_AR, "ara", **kwargs)
    two = synthetic.render_page(synthetic.FICTITIOUS_AR, "ara", **kwargs)
    assert one.tobytes() == two.tobytes()
    other = synthetic.render_page(synthetic.FICTITIOUS_AR, "ara", **{**kwargs, "seed": 6})
    assert one.tobytes() != other.tobytes()
    french = synthetic.render_page(synthetic.FICTITIOUS_FR, "fra", size=(900, 400), font_px=32)
    assert np.asarray(french).min() == 0


def test_arabic_layout_uses_raqm():
    synthetic.require_system(raqm=True, fonts=True)
    path = synthetic._first_existing(synthetic.ARABIC_FONT_PATHS)
    raqm = ImageFont.truetype(path, 48, layout_engine=ImageFont.Layout.RAQM)
    basic = ImageFont.truetype(path, 48, layout_engine=ImageFont.Layout.BASIC)
    # Shaping joins letters: the shaped line differs in width from unshaped glyph-by-glyph layout.
    assert raqm.getlength(synthetic.FICTITIOUS_AR, direction="rtl", language="ar") != basic.getlength(
        synthetic.FICTITIOUS_AR)
    # Right-aligned: ink sits toward the right edge on the first line.
    page = np.asarray(synthetic.render_page(synthetic.FICTITIOUS_AR, "ara", size=(1200, 300), font_px=40))
    columns = np.where((page < 128).any(axis=0))[0]
    assert columns.max() > 1200 - 120
