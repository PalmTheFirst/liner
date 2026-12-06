"""Uiterlijk dat van de albumhoes komt: een wazige achtergrond en een accentkleur.

De wazige versie wordt één keer vooraf berekend (sterk verkleinen en vloeiend vergroten);
dat ziet er net zo uit als een echte blur maar kost bij het tekenen niets, ook zonder GPU.
Overgenomen uit Gelei (images.py en widgets.BlurBin) en uitgebreid met een accentkleur.
"""

import colorsys

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk

# ------------------------------------------------------------------- berekenen


def _smooth_resize_row(values, n_out):
    n_in = len(values)
    out = []
    for i in range(n_out):
        pos = (i + 0.5) * n_in / n_out - 0.5
        left = min(max(int(pos // 1), 0), n_in - 1)
        right = min(left + 1, n_in - 1)
        t = min(max(pos - left, 0.0), 1.0)
        t = t * t * (3 - 2 * t)
        a, b = values[left], values[right]
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
    return out


def _grid(texture, small_w=14, samples=6):
    """De hoes verkleind tot een raster van ~14 cellen breed (gemiddelde kleur per cel, 0..255)."""
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    buf = data.get_data()
    w, h = texture.get_width(), texture.get_height()
    small_h = max(4, round(small_w * h / w))
    xs = [[min(w - 1, int((i + (k + 0.5) / samples) * w / small_w)) * 4 for k in range(samples)]
          for i in range(small_w)]
    rows = []
    for j in range(small_h):
        ys = [min(h - 1, int((j + (k + 0.5) / samples) * h / small_h)) * stride for k in range(samples)]
        row = []
        for i in range(small_w):
            r = g = b = 0
            for y in ys:
                for x in xs[i]:
                    o = y + x
                    r += buf[o]
                    g += buf[o + 1]
                    b += buf[o + 2]
            n = samples * samples
            row.append((r / n, g / n, b / n))
        rows.append(row)
    return rows


def _soften(grid):
    hgt, wid = len(grid), len(grid[0])
    result = []
    for j in range(hgt):
        row = []
        for i in range(wid):
            acc = [0.0, 0.0, 0.0]
            weight = 0
            for dj, wj in ((-1, 1), (0, 2), (1, 1)):
                for di, wi in ((-1, 1), (0, 2), (1, 1)):
                    px = grid[min(max(j + dj, 0), hgt - 1)][min(max(i + di, 0), wid - 1)]
                    f = wj * wi
                    acc[0] += px[0] * f
                    acc[1] += px[1] * f
                    acc[2] += px[2] * f
                    weight += f
            row.append((acc[0] / weight, acc[1] / weight, acc[2] / weight))
        result.append(row)
    return result


def _blurred(rows):
    rows = _soften(rows)
    small_w, small_h = len(rows[0]), len(rows)
    big_w, big_h = small_w * 16, small_h * 16
    wide = [_smooth_resize_row(row, big_w) for row in rows]
    out = bytearray(big_w * big_h * 3)
    for x in range(big_w):
        column = _smooth_resize_row([wide[j][x] for j in range(small_h)], big_h)
        o = x * 3
        for r, g, b in column:
            out[o] = int(r)
            out[o + 1] = int(g)
            out[o + 2] = int(b)
            o += big_w * 3
    return Gdk.MemoryTexture.new(big_w, big_h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(bytes(out)), big_w * 3)


def _accent(rows):
    """De meest sprekende kleur van de hoes (0..1), of None bij een grijze hoes."""
    cells = []
    for row in rows:
        for r, g, b in row:
            h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            # Verzadigd en niet te donker/licht telt het zwaarst.
            score = s * max(0.0, 1 - abs(l - 0.5) * 1.6)
            cells.append((score, h, l, s))
    best = max(cells)
    if best[0] < 0.12:
        return None
    hue = best[1]
    near = [c for c in cells if c[0] >= best[0] * 0.5 and min(abs(c[1] - hue), 1 - abs(c[1] - hue)) < 0.06]
    weight = sum(c[0] for c in near)
    l = sum(c[0] * c[2] for c in near) / weight
    s = sum(c[0] * c[3] for c in near) / weight
    return hue, l, s


def analyse(path):
    """Blokkerend: (wazige texture, accent (h, l, s) of None) voor een hoes op schijf."""
    texture = Gdk.Texture.new_from_filename(path)
    rows = _grid(texture)
    return _blurred(rows), _accent(rows)


# ------------------------------------------------------------- accentkleur


_provider = None
_accents = {}   # klassenaam -> (h, l, s)


def _hex(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def _reload(*_args):
    """Alle accentregels opnieuw, voor het huidige thema (licht of donker)."""
    if _provider is None:
        return
    dark = Adw.StyleManager.get_default().get_dark()
    css = []
    for name, (h, _l, s) in _accents.items():
        bg = _hex(h, 0.42, min(s, 0.75))
        text = _hex(h, 0.74, min(s, 0.85)) if dark else _hex(h, 0.34, min(s, 0.8))
        css.append(f".{name} {{ --accent-bg-color: {bg}; --accent-fg-color: #ffffff; --accent-color: {text}; }}")
    _provider.load_from_string("\n".join(css))


def accent_class(accent):
    """CSS-klasse die de accentkleur van libadwaita vervangt door die van de hoes.

    Knoppen, schuifbalken en accenttekst binnen een widget met deze klasse krijgen de kleur van
    de hoes; de lichtheid wordt bijgesteld zodat tekst goed leesbaar blijft, ook in donkere modus.
    """
    global _provider
    if accent is None:
        return None
    h, l, s = accent
    s = max(s, 0.35)
    name = f"hoes-{round(h * 360):03d}-{round(s * 100):02d}"
    if name not in _accents:
        _accents[name] = (h, l, s)
        if _provider is None:
            _provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), _provider,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            Adw.StyleManager.get_default().connect("notify::dark", _reload)
        _reload()
    return name


def set_accent(widget, accent):
    """Geef een widget (en alles erin) de accentkleur van een hoes; None = standaard."""
    old = getattr(widget, "_accent_class", None)
    if old:
        widget.remove_css_class(old)
    name = accent_class(accent)
    widget._accent_class = name
    if name:
        widget.add_css_class(name)


# ------------------------------------------------------------------ BlurBin


def _cover_rect(tw, th, w, h):
    scale = max(w / tw, h / th)
    dw, dh = tw * scale, th * scale
    return Graphene.Rect().init((w - dw) / 2, (h - dh) / 2, dw, dh)


def _rgba(r, g, b, a):
    color = Gdk.RGBA()
    color.red, color.green, color.blue, color.alpha = r, g, b, a
    return color


def _stop(offset, color):
    stop = Gsk.ColorStop()
    stop.offset = offset
    stop.color = color
    return stop


class BlurBin(Adw.Bin):
    """Wazige, gedempte versie van een hoes als achtergrond.

    height: alleen de bovenste zoveel pixels, die onderaan overlopen in de achtergrondkleur;
    None: de hele widget. De achtergrondkleur komt uit CSS (.blur-bin { color: … }).
    """

    __gtype_name__ = "LinerBlurBin"

    def __init__(self, child=None, height=None, strength=None):
        super().__init__(child=child)
        self._height = height
        self._strength = strength
        self._texture = self._previous = None
        self._fade = 1.0
        self.add_css_class("blur-bin")
        target = Adw.CallbackAnimationTarget.new(self._on_animate)
        self._animation = Adw.TimedAnimation(widget=self, value_from=0, value_to=1, duration=450, target=target)

    def _on_animate(self, value):
        self._fade = value
        self.queue_draw()

    def set_texture(self, texture):
        if texture is self._texture:
            return
        self._previous, self._texture = self._texture, texture
        self._animation.reset()
        self._animation.play()

    def _draw(self, snapshot, texture, alpha, w, h):
        if not texture or alpha <= 0:
            return
        snapshot.push_opacity(alpha)
        snapshot.append_scaled_texture(texture, Gsk.ScalingFilter.LINEAR,
                                       _cover_rect(texture.get_width(), texture.get_height(), w, h))
        snapshot.pop()

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        bg = self.get_color()
        snapshot.append_color(bg, Graphene.Rect().init(0, 0, w, h))
        region = h if self._height is None else min(h, self._height)
        dark = Adw.StyleManager.get_default().get_dark()
        strength = self._strength or ((0.62 if dark else 0.42) if self._height else (0.5 if dark else 0.34))
        snapshot.push_clip(Graphene.Rect().init(0, 0, w, region))
        self._draw(snapshot, self._previous, strength * (1 - self._fade), w, region)
        self._draw(snapshot, self._texture, strength * self._fade, w, region)
        snapshot.pop()
        if self._height is not None:
            start = region * 0.25
            snapshot.append_linear_gradient(
                Graphene.Rect().init(0, start, w, region - start + 1),
                Graphene.Point().init(0, start), Graphene.Point().init(0, region),
                [_stop(0, _rgba(bg.red, bg.green, bg.blue, 0)), _stop(1, bg)])
        child = self.get_child()
        if child:
            self.snapshot_child(child, snapshot)
