"""Share images (1200x630 PNG) for social posts, drawn with Pillow. Optional: the build skips them if Pillow is missing."""
import os

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    Image = None

BG, INK, MUTE, VIOLET, LAV, CORAL, GREY = "#F3F1FB", "#14112A", "#585B6E", "#5B3DF5", "#DCD3FF", "#D9481E", "#C9C4E0"
FONT = os.environ.get("DENSABLE_FONT", "")


def _font(size, weight=700):
    for path in (FONT, "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if weight >= 600 else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if path and os.path.exists(path):
            f = ImageFont.truetype(path, size)
            try: f.set_variation_by_axes([weight])
            except Exception: pass
            return f
    return ImageFont.load_default(size)


def _fit(d, text, size, maxw, weight=700):
    while size > 20:
        f = _font(size, weight)
        if d.textlength(text, font=f) <= maxw: return f
        size -= 4
    return _font(size, weight)


def _short(n):
    if n >= 1e6: return f"{n / 1e6:.1f}M".replace(".0M", "M")
    if n >= 1e4: return f"{n / 1e3:.0f}K"
    return f"{n:,.0f}"


def card(path, kicker, title, room, today, line, foot="densable.pages.dev", known=True):
    """kicker: small label; title: place name; room/today: homes; line: one sentence under the number."""
    if Image is None: return False
    W, H, P = 1200, 630, 72
    im = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(im)
    # brand: a folded-map mark and the wordmark
    d.polygon([(P, 74), (P + 16, 66), (P + 32, 74), (P + 48, 66), (P + 48, 102), (P + 32, 110), (P + 16, 102), (P, 110)], fill=VIOLET)
    d.rectangle([P + 18, 52, P + 30, 84], fill=INK)
    d.text((P + 64, 70), "Densable", font=_font(34, 700), fill=INK)
    kf = _font(22, 500); d.text((W - P - d.textlength(kicker.upper(), font=kf), 78), kicker.upper(), font=kf, fill=MUTE)
    d.text((P, 150), title, font=_fit(d, title, 76, W - 2 * P), fill=INK)
    big = _short(room); bf = _font(150, 800)
    d.text((P, 250), big, font=bf, fill=CORAL)
    bw = d.textlength(big, font=bf)
    hf = _font(40, 600); d.text((P + bw + 24, 340), "homes of room", font=hf, fill=INK)
    d.text((P, 430), line, font=_fit(d, line, 30, W - 2 * P, 500), fill=MUTE)
    # bar: room vs today
    y, bh, maxw = 492, 26, W - 2 * P
    if not known:
        d.text((P, y), "Homes there today are not in the county's public records.", font=_font(22, 500), fill=MUTE)
        d.text((P, H - 46), foot, font=_font(20, 500), fill=VIOLET)
        os.makedirs(os.path.dirname(path), exist_ok=True); im.save(path, "PNG"); return True
    d.rounded_rectangle([P, y, P + maxw, y + bh], 6, fill=LAV)
    tw = max(6, int(maxw * min(1, today / room))) if room else 6
    d.rounded_rectangle([P, y, P + tw, y + bh], 6, fill=GREY)
    lf = _font(22, 500)
    d.text((P, y + bh + 12), f"Homes there today: {_short(today)}", font=lf, fill=MUTE)
    rt = "Room under SB 79's minimum standards"; d.text((W - P - d.textlength(rt, font=lf), y + bh + 12), rt, font=lf, fill=MUTE)
    d.text((P, H - 46), foot, font=_font(20, 500), fill=VIOLET)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "PNG")
    return True
