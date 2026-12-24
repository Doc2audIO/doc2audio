#!/usr/bin/env python3
"""Erzeugt die Logo- und Symboldateien in assets/ (Entwicklerwerkzeug, zur Laufzeit nicht noetig).

Aus dem Zeichen (Dokument mit Klangwellen) und der Wortmarke "Doc2AudIO" entstehen:
  SVG: logo.svg, logo-dark.svg, logo-horizontal.svg, logo-horizontal-dark.svg, icon.svg
  PNG: apple-touch-icon.png (180, deckend), icon-192.png, icon-512.png, icon-maskable-512.png,
       favicon-16.png, favicon-32.png, social-preview.png (1280 x 640), dazu favicon.ico
Die Buchstaben der Wortmarke werden aus der Schrift in Umrisse (Pfade) umgewandelt, damit sie ueberall gleich
aussehen. Schrift: Liberation Sans Bold (SIL Open Font License 1.1).
Benoetigt: pip install fonttools cairosvg pillow
Aufruf:  python3 tools/make-assets.py [--font /pfad/LiberationSans-Bold.ttf]
"""
import argparse
import io
import json
import os
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

RED, GREEN, DARK, LIGHT, WHITE = "#E53935", "#239B56", "#202B32", "#F4F7F9", "#FFFFFF"
FONTS = ["/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
         "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
         "/Library/Fonts/LiberationSans-Bold.ttf"]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
SYM_W, SYM_H, SYM_CX = 376.0, 312.0, 7.0     # Ausdehnung des Zeichens (inkl. Strichstaerke) und Mitte in x


def symbol(scale, cx, cy):
    """Das Zeichen: rotes Dokument mit Play-Dreieck, gruene Klangbalken. (cx, cy) = Mitte des Zeichens."""
    return (f'<g transform="translate({cx:.1f} {cy:.1f}) scale({scale:.4f}) translate({-SYM_CX} 0)">'
            f'<path d="M-170 -145 H-55 L-5 -95 V145 H-170 Z M-55 -145 V-95 H-5" fill="none" stroke="{RED}" '
            f'stroke-width="22" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<path d="M35 -80 V80 M85 -120 V120 M135 -65 V65 M185 -35 V35" fill="none" stroke="{GREEN}" '
            f'stroke-width="20" stroke-linecap="round"/>'
            f'<path d="M-115 -15 L-65 15 L-115 45 Z" fill="{GREEN}"/></g>')


class Font:
    def __init__(self, path):
        self.f = TTFont(path)
        self.gs, self.cmap, self.upm = self.f.getGlyphSet(), self.f.getBestCmap(), self.f["head"].unitsPerEm
        self.cap = self.f["OS/2"].sCapHeight / self.upm

    def width(self, text, size, tracking):
        s = size / self.upm
        return sum(self.f["hmtx"][self.cmap[ord(c)]][0] * s + tracking for c in text) - tracking

    def paths(self, text, size, x, baseline, tracking):
        """Pfad-Daten (SVG-Attribut d) fuer den Text, Buchstabe fuer Buchstabe."""
        s, cx, out = size / self.upm, x, []
        for ch in text:
            g = self.cmap[ord(ch)]
            pen = SVGPathPen(self.gs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
            self.gs[g].draw(TransformPen(pen, (s, 0, 0, -s, cx, baseline)))
            out.append(pen.getCommands())
            cx += self.f["hmtx"][g][0] * s + tracking
        return " ".join(p for p in out if p)


def wordmark(font, size, x, baseline, dark=False):
    """Doc2AudIO dreifarbig: Doc2 dunkel/hell, Aud gruen, IO rot."""
    tr, parts, cx, out = -0.03 * size, [("Doc2", LIGHT if dark else DARK), ("Aud", GREEN), ("IO", RED)], x, []
    for text, color in parts:
        out.append(f'<path fill="{color}" d="{font.paths(text, size, cx, baseline, tr)}"/>')
        cx += font.width(text, size, tr) + tr
    return "".join(out)


def svg(w, h, body, bg=None, title="Doc2AudIO"):
    rect = f'<rect width="{w}" height="{h}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
            f'aria-label="{title}"><title>{title}</title>{rect}{body}</svg>\n')


def stacked(font, dark=False):
    size = 100
    w_text = font.width("Doc2AudIO", size, -0.03 * size)
    W, top = 640, 24
    cy = top + SYM_H / 2
    base = top + SYM_H + 34 + font.cap * size
    H = int(base + 26)
    return W, H, symbol(1.0, W / 2, cy) + wordmark(font, size, (W - w_text) / 2, base, dark)


def horizontal(font, dark=False):
    size, scale, m = 76, 0.5, 12
    sw, sh = SYM_W * scale, SYM_H * scale
    w_text = font.width("Doc2AudIO", size, -0.03 * size)
    H = int(sh + 2 * m)
    W = int(m + sw + 22 + w_text + m)
    base = H / 2 + font.cap * size / 2
    return W, H, symbol(scale, m + sw / 2, H / 2) + wordmark(font, size, m + sw + 22, base, dark)


def icon_svg(size, fill_ratio, bg=WHITE):
    """Quadratisches Symbol: Zeichen mittig, fill_ratio = Anteil der Breite, bg=None fuer transparent."""
    s = fill_ratio * size / SYM_W
    return svg(size, size, symbol(s, size / 2, size / 2), bg)


def main():
    import cairosvg
    from PIL import Image
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", default=next((p for p in FONTS if os.path.exists(p)), None))
    args = ap.parse_args()
    if not args.font:
        sys.exit("Schrift nicht gefunden: --font /pfad/LiberationSans-Bold.ttf angeben")
    font = Font(args.font)
    os.makedirs(OUT, exist_ok=True)

    def write(name, text):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            f.write(text)

    def png(name, svg_text, size=None, opaque=False, w=None, h=None):
        data = cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), output_width=w or size, output_height=h or size)
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        if opaque:                                   # deckend (RGB ohne Transparenz), z. B. fuer iPhone-Symbole
            bg = Image.new("RGB", img.size, WHITE)
            bg.paste(img, mask=img.getchannel("A"))
            img = bg
        img.save(os.path.join(OUT, name), optimize=True)
        return img

    for dark, suffix, bg in ((False, "", None), (True, "-dark", None)):
        W, H, body = stacked(font, dark)
        write(f"logo{suffix}.svg", svg(W, H, body))
        W, H, body = horizontal(font, dark)
        write(f"logo-horizontal{suffix}.svg", svg(W, H, body))
    write("icon.svg", icon_svg(400, 0.94, bg=None))

    png("apple-touch-icon.png", icon_svg(180, 0.70), 180, opaque=True)
    png("icon-192.png", icon_svg(192, 0.72), 192, opaque=True)
    png("icon-512.png", icon_svg(512, 0.72), 512, opaque=True)
    png("icon-maskable-512.png", icon_svg(512, 0.60), 512, opaque=True)   # Sicherheitszone: Zeichen im inneren Kreis
    f16 = png("favicon-16.png", icon_svg(16, 0.96, bg=None), 16)
    f32 = png("favicon-32.png", icon_svg(32, 0.96, bg=None), 32)
    f48 = Image.open(io.BytesIO(cairosvg.svg2png(bytestring=icon_svg(48, 0.96, bg=None).encode(), output_width=48, output_height=48)))
    f48.save(os.path.join(OUT, "favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48)])

    W, H, body = stacked(font)
    s = 400 / H
    social = svg(1280, 640, f'<g transform="translate({(1280 - W * s) / 2:.1f} {(640 - H * s) / 2:.1f}) scale({s:.4f})">{body}</g>', WHITE)
    png("social-preview.png", social, w=1280, h=640, opaque=True)

    manifest = {
        "name": "Doc2AudIO", "short_name": "Doc2AudIO", "lang": "de",
        "description": "Dokumente als Hörbuch: PDF, EPUB, DOCX und mehr mit KI-Stimmen vorlesen lassen",
        "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": WHITE, "theme_color": GREEN,
        "icons": [
            {"src": "/brand/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/brand/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/brand/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            {"src": "/brand/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
        ],
    }
    write("manifest.webmanifest", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print("Fertig:", ", ".join(sorted(os.listdir(OUT))))


if __name__ == "__main__":
    main()
