"""Tiny stdlib-only SVG helper for the wiring diagrams. See make_diagrams.py."""

import os
import textwrap
from xml.sax.saxutils import escape

FONT = "Helvetica, Arial, sans-serif"

# Wire colours (also used for the matching jumper colours on the bench).
V33 = "#d62728"    # 3.3 V
GND = "#222222"    # Teensy board ground
BCLK = "#ff7f0e"   # I2S2 bit clock, pin 4
WS = "#1f77b4"     # I2S2 word select / LRCLK, pin 3
DATA = "#2ca02c"   # I2S2 shared data, pin 5
WIPER = "#9467bd"  # slider wiper (analog)
AUDR = "#e7298a"   # right-channel headphone signal
AUDL = "#a0a0a0"   # left-channel headphone signal (left disconnected)
VGND = "#8c564b"   # SGTL5000 headphone return HP_VGND (NOT board ground)
UART = "#17becf"   # serial / BLE UART
ELEC = "#008080"   # electret reference mic signal
USB = "#7f7f7f"    # USB cables
ACOU = "#555555"   # acoustic paths (dashed)

# Box fills
F_TEENSY = "#e3efe0"
F_ADAPT = "#dde7f3"
F_MIC = "#f4e6f6"
F_PART = "#fdf6e3"
F_PC = "#eeeeee"
F_FIXT = "#e8e4f3"
F_ENCL = "#fbfbfb"


class Svg:
    def __init__(self, name, w, h, title, subtitle=""):
        self.name, self.w, self.h = name, w, h
        self.items = []
        self.rect(0, 0, w, h, fill="#ffffff", stroke="none", rx=0)
        self.text(24, 36, title, size=21, weight="bold")
        if subtitle:
            self.text(24, 60, subtitle, size=13.5, color="#555")

    # -- primitives -------------------------------------------------------
    def add(self, s):
        self.items.append(s)

    def rect(self, x, y, w, h, fill="#fff", stroke="#333", rx=6, dash=None,
             sw=1.5, opacity=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}{o}/>')

    def circle(self, x, y, r, fill="#fff", stroke="#333", sw=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def ellipse(self, x, y, rx, ry, fill="#fff", stroke="#333", sw=1.5,
                dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="{ry}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def poly(self, pts, fill="#fff", stroke="#333", sw=1.5):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.add(f'<polygon points="{p}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"/>')

    def text(self, x, y, s, size=13, anchor="start", weight="normal",
             color="#111", italic=False, rotate=None):
        st = ' font-style="italic"' if italic else ""
        rot = f' transform="rotate({rotate} {x} {y})"' if rotate else ""
        self.add(f'<text x="{x}" y="{y}" font-family="{FONT}" '
                 f'font-size="{size}" text-anchor="{anchor}" '
                 f'font-weight="{weight}" fill="{color}"{st}{rot}>'
                 f'{escape(s)}</text>')

    def lines(self, x, y, rows, size=13, lh=None, **kw):
        lh = lh or size * 1.35
        for i, row in enumerate(rows):
            self.text(x, y + i * lh, row, size=size, **kw)

    def wire(self, pts, color, width=2.6, dash=None, arrow=False):
        p = " ".join(f"{x},{y}" for x, y in pts)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = ' marker-end="url(#arrow)"' if arrow else ""
        self.add(f'<polyline points="{p}" fill="none" stroke="{color}" '
                 f'stroke-width="{width}" stroke-linejoin="round" '
                 f'stroke-linecap="round"{d}{m}/>')

    def dot(self, x, y, color="#222", r=4.5):
        self.circle(x, y, r, fill=color, stroke=color, sw=1)

    # -- components -------------------------------------------------------
    def box(self, x, y, w, h, title, fill, sub=None, title_size=14.5,
            dash=None, sub_size=11.5, sub_at="top"):
        self.rect(x, y, w, h, fill=fill, dash=dash)
        self.text(x + w / 2, y + 21, title, size=title_size, anchor="middle",
                  weight="bold")
        if sub:
            rows = [sub] if isinstance(sub, str) else sub
            lh = sub_size * 1.35
            sy = y + 39 if sub_at == "top" else y + h - 12 - lh * (len(rows) - 1)
            self.lines(x + w / 2, sy, rows, size=sub_size, anchor="middle",
                       color="#444", lh=lh)

    def pin(self, x, y, label, side, color="#333", size=11.5):
        self.rect(x - 4, y - 4, 8, 8, fill=color, stroke=color, rx=1, sw=1)
        if side == "right":
            self.text(x - 10, y + 4, label, size=size, anchor="end")
        elif side == "left":
            self.text(x + 10, y + 4, label, size=size)
        elif side == "bottom":
            self.text(x, y - 10, label, size=size - 1, anchor="middle")
        elif side == "top":
            self.text(x, y + 19, label, size=size - 1, anchor="middle")

    def resistor(self, x1, y1, x2, y2, label="", color="#333", lside=None,
                 width=2.2, lsize=12):
        horiz = y1 == y2
        length = abs(x2 - x1) if horiz else abs(y2 - y1)
        body = min(54, length * 0.7)
        ux = (1 if x2 > x1 else -1) if horiz else 0
        uy = 0 if horiz else (1 if y2 > y1 else -1)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        sx, sy = mx - ux * body / 2, my - uy * body / 2
        ex, ey = mx + ux * body / 2, my + uy * body / 2
        pts = [(x1, y1), (sx, sy)]
        n = 6
        for i in range(1, n + 1):
            t = (i - 0.5) / n
            px, py = sx + ux * body * t, sy + uy * body * t
            amp = 7 if i % 2 else -7
            pts.append((px + (0 if horiz else amp), py + (amp if horiz else 0)))
        pts += [(ex, ey), (x2, y2)]
        self.wire(pts, color, width=width)
        if label:
            lside = lside or ("above" if horiz else "right")
            if lside == "above":
                self.text(mx, my - 14, label, size=lsize, anchor="middle")
            elif lside == "below":
                self.text(mx, my + 24, label, size=lsize, anchor="middle")
            elif lside == "right":
                self.text(mx + 15, my + 4, label, size=lsize)
            else:
                self.text(mx - 15, my + 4, label, size=lsize, anchor="end")

    def gnd(self, x, y, color=GND):
        """Ground symbol whose top touches (x, y)."""
        for i, half in enumerate((11, 7, 3)):
            yy = y + i * 5
            self.wire([(x - half, yy), (x + half, yy)], color, width=2.2)

    def flag(self, x, y, label, color, side="right"):
        """Net label tag: a named connection instead of a long wire."""
        w = 9 + len(label) * 7.3
        if side == "right":
            self.poly([(x, y), (x + 8, y - 9), (x + 8 + w, y - 9),
                       (x + 8 + w, y + 9), (x + 8, y + 9)], fill="#fff",
                      stroke=color, sw=1.8)
            self.text(x + 12, y + 4, label, size=11.5, color=color,
                      weight="bold")
        else:
            self.poly([(x, y), (x - 8, y - 9), (x - 8 - w, y - 9),
                       (x - 8 - w, y + 9), (x - 8, y + 9)], fill="#fff",
                      stroke=color, sw=1.8)
            self.text(x - 12, y + 4, label, size=11.5, color=color,
                      weight="bold", anchor="end")

    def cap(self, x, y, color="#666"):
        """Insulated wire end (heat-shrink / tape)."""
        self.rect(x - 2, y - 7, 16, 14, fill="#444", stroke="#444", rx=3, sw=1)
        self.text(x + 6, y - 13, "insulate", size=11, color="#666",
                  italic=True, anchor="middle")

    def speaker(self, x, y, facing="right", label=None):
        s = 1 if facing == "right" else -1
        self.poly([(x - s * 14, y - 9), (x - s * 4, y - 9), (x + s * 10, y - 22),
                   (x + s * 10, y + 22), (x - s * 4, y + 9),
                   (x - s * 14, y + 9)], fill="#ddd")
        for r in (18, 28):
            cx = x + s * 10
            self.add(f'<path d="M {cx + s * r * 0.5} {y - r * 0.8} Q '
                     f'{cx + s * r * 1.1} {y} {cx + s * r * 0.5} {y + r * 0.8}"'
                     f' fill="none" stroke="#888" stroke-width="1.6"/>')
        if label:
            rows = [label] if isinstance(label, str) else label
            self.lines(x, y + 42, rows, size=11.5, anchor="middle")

    def note(self, x, y, w, title, paras, kind="info", size=12.5):
        fill, stroke, tcol = {
            "info": ("#f7f7f7", "#bbbbbb", "#111"),
            "warn": ("#fff1e6", "#d9480f", "#b02a00"),
            "check": ("#eef6ee", "#5a9e5a", "#1e5e1e"),
        }[kind]
        chars = max(20, int((w - 24) / (size * 0.53)))
        rows = []
        for p in paras:
            if p == "":
                rows.append("")
                continue
            bullet = p[:2] in ("• ", "1.", "2.", "3.", "4.", "5.", "6.", "7.",
                               "8.", "9.")
            ind = "    " if bullet else ""
            rows += textwrap.wrap(p, chars, subsequent_indent=ind) or [""]
        lh = size * 1.38
        h = 22 + (lh * len(rows)) + (24 if title else 4)
        self.rect(x, y, w, h, fill=fill, stroke=stroke, rx=6, sw=1.5)
        ty = y + 22
        if title:
            self.text(x + 12, ty, title, size=size + 1, weight="bold",
                      color=tcol)
            ty += 24
        self.lines(x + 12, ty, rows, size=size, lh=lh)
        return y + h

    def legend(self, x, y, items, title="Legend", cols=1, colw=250):
        rows = (len(items) + cols - 1) // cols
        h = 34 + rows * 22
        self.rect(x, y, cols * colw + 20, h, fill="#fff", stroke="#bbb")
        self.text(x + 12, y + 20, title, size=13, weight="bold")
        for i, it in enumerate(items):
            color, label = it[0], it[1]
            dash = it[2] if len(it) > 2 else None
            c, r = divmod(i, rows)
            yy = y + 40 + r * 22
            xx = x + 12 + c * colw
            if color == "dot":
                self.wire([(xx, yy), (xx + 30, yy)], "#333")
                self.dot(xx + 15, yy)
            elif color == "cross":
                self.wire([(xx, yy), (xx + 30, yy)], "#333")
                self.wire([(xx + 15, yy - 8), (xx + 15, yy + 8)], "#333")
            elif color == "gnd":
                self.gnd(xx + 15, yy - 6)
            else:
                self.wire([(xx, yy), (xx + 30, yy)], color, width=3.2,
                          dash=dash)
            self.text(xx + 40, yy + 4, label, size=12)
        return y + h

    def save(self, outdir):
        defs = ('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" '
                'refY="5" markerWidth="7" markerHeight="7" '
                'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" '
                'fill="#444"/></marker></defs>')
        body = "\n".join(self.items)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" '
               f'height="{self.h}" viewBox="0 0 {self.w} {self.h}">\n{defs}\n'
               f'{body}\n</svg>\n')
        path = os.path.join(outdir, self.name + ".svg")
        with open(path, "w") as f:
            f.write(svg)
        return path


# Legends reused across diagrams
LEG_BUS = [
    (V33, "3.3 V"), (GND, "GND (Teensy board ground)"),
    (BCLK, "BCLK · pin 4"), (WS, "WS / LRCLK · pin 3"),
    (DATA, "DATA · pin 5"), ("dot", "dot = joined"),
    ("cross", "crossing, no dot = NOT joined"),
    ("gnd", "ground symbol = Teensy GND"),
]
