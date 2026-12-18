#!/usr/bin/env python3
"""Generate the wiring diagrams linked from PLAN.md and smart-glasses-cros/prototype-plan.md.

Stdlib only. Run from anywhere:
    python3 docs/wiring/make_diagrams.py
Optional PNG previews (needs librsvg):
    for f in docs/wiring/*.svg; do rsvg-convert "$f" -o "${f%.svg}.png"; done
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svglib import *  # noqa: E402,F401,F403

OUT = os.path.dirname(os.path.abspath(__file__))
DIAGRAMS = []


def diagram(fn):
    DIAGRAMS.append(fn)
    return fn


# ---------------------------------------------------------------------------
# Shared drawing pieces
# ---------------------------------------------------------------------------

# Pin order along the Adafruit SPH0645LM4H breakout's edge, as printed on
# its silkscreen. (The ICS-43434 breakout puts LRCL before DOUT.)
MIC_PINS = ["3V", "GND", "BCLK", "DOUT", "LRCL", "SEL"]


def mic_board(s, x, y, label, sub, dash=None, pins_on="bottom", w=200):
    """Adafruit SPH0645LM4H breakout with 6 pins on the bottom (or top)
    edge, in silkscreen order. Returns {pin_name: (x, y)}."""
    h = 92
    if pins_on == "bottom":
        s.box(x, y, w, h, label, F_MIC if not dash else "#f6f6f6", sub=sub,
              dash=dash, title_size=13.5, sub_size=11)
    else:  # title at the bottom so the pin labels fit along the top
        s.rect(x, y, w, h, fill=F_MIC)
        s.text(x + w / 2, y + h - 30, label, size=13.5, anchor="middle",
               weight="bold")
        s.text(x + w / 2, y + h - 12, sub, size=11, anchor="middle",
               color="#444")
    names = MIC_PINS
    step = (w - 30) / 5
    out = {}
    for i, n in enumerate(names):
        px = x + 15 + i * step
        py = y + h if pins_on == "bottom" else y
        if not dash:
            s.pin(px, py, n, pins_on, "#555", size=11)
        out[n] = (px, py)
    return out


def bus_drop(s, pt, bus_y, color):
    x, y = pt
    s.wire([(x, y), (x, bus_y)], color)
    s.dot(x, bus_y, color)


# ---------------------------------------------------------------------------
# Phase 1
# ---------------------------------------------------------------------------

@diagram
def p1_00_stack():
    s = Svg("p1-00-stack", 1060, 900,
            "Phase 1 · W0 — Stack the Teensy on the audio adaptor",
            "Top view of Teensy 4.1 (component side up, USB at left). "
            "The Rev D adaptor sits underneath the first 14 pins of each row.")
    top = ["VIN", "GND", "3.3V", "23", "22", "21", "20", "19", "18", "17",
           "16", "15", "14", "13", "GND", "41", "40", "39", "38", "37", "36",
           "35", "34", "33"]
    bot = ["GND", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
           "11", "12", "3.3V", "24", "25", "26", "27", "28", "29", "30", "31",
           "32"]
    adaptor = {"VIN", "GND", "3.3V", "23", "21", "20", "19", "18", "15", "13",
               "12", "11", "10", "8", "7", "6"}
    cros = {"3": WS, "4": BCLK, "5": DATA, "24": WIPER, "28": UART,
            "29": UART}
    x0, pitch = 200, 30
    bx, by, bw, bh = x0 - 30, 130, 24 * pitch + 40, 160
    s.rect(bx, by, bw, bh, fill="#2f6d3a", stroke="#1d4424", rx=8)
    s.rect(bx - 42, by + 52, 54, 56, fill="#c9c9c9", stroke="#666", rx=4)
    s.text(bx - 15, by + 85, "USB", size=12, anchor="middle", weight="bold")
    s.text(bx + bw - 170, by + bh / 2 + 5, "Teensy 4.1 (top side)",
           size=15, anchor="middle", color="#fff", weight="bold")
    # adaptor footprint
    s.rect(x0 - 20, by - 18, 13 * pitch + 40, bh + 36, fill="#9cc3ef",
           stroke="#1f5fa8", dash="7 5", rx=6, opacity=0.35)
    s.text(x0 + 6.5 * pitch, by + bh / 2 + 5,
           "Rev D adaptor underneath (pins 0–23)", size=13, anchor="middle",
           color="#fff", weight="bold")

    def pin_fill(lbl, i):
        if lbl in cros:
            return cros[lbl]
        if i == 14 and lbl == "3.3V":
            return V33
        if i == 14 and lbl == "GND":
            return GND
        if i < 14 and lbl in adaptor:
            return "#9aa5b1"
        return "#ffffff"

    for i in range(24):
        px = x0 + i * pitch
        for row, py, ly in ((top, by + 26, by - 26), (bot, by + bh - 26,
                                                      by + bh + 38)):
            lbl = row[i]
            f = pin_fill(lbl, i)
            s.circle(px, py, 9, fill=f, stroke="#e8d27a", sw=2.5)
            s.text(px, ly, lbl, size=11.5, anchor="middle",
                   weight="bold" if f not in ("#ffffff", "#9aa5b1") else
                   "normal")
    s.text(x0 - 60, by + 30, "row A", size=11, anchor="end", color="#555")
    s.text(x0 - 60, by + bh - 22, "row B", size=11, anchor="end",
           color="#555")

    s.legend(40, 380, [
        ("#9aa5b1", "used by the audio adaptor — don't wire"),
        (WS, "pin 3 · I²S2 WS (mic LRCL)"),
        (BCLK, "pin 4 · I²S2 BCLK (mic BCLK)"),
        (DATA, "pin 5 · I²S2 data in (mic DOUT)"),
        (V33, "3.3 V on the overhang (mics, slider)"),
        (GND, "GND on the overhang"),
        (WIPER, "pin 24 / A10 · slider wiper (W4)"),
        (UART, "pins 28/29 · Serial7 for BLE (Phase 2)"),
        ("#e0e0e0", "white = free"),
    ], title="Pin colours", cols=1, colw=330)

    # side view
    sx, sy = 440, 410
    s.text(sx, sy, "Side view", size=14, weight="bold")
    s.rect(sx + 10, sy + 120, 260, 12, fill=F_ADAPT, stroke="#1f5fa8")
    s.text(sx + 140, sy + 152, "Rev D audio adaptor", size=12,
           anchor="middle")
    s.rect(sx + 20, sy + 82, 240, 38, fill="#222", stroke="#222", rx=2)
    s.text(sx + 140, sy + 106, "14-pin sockets (on adaptor top)", size=11.5,
           anchor="middle", color="#fff")
    s.rect(sx, sy + 66, 560, 12, fill="#2f6d3a", stroke="#1d4424")
    s.rect(sx - 30, sy + 50, 40, 16, fill="#c9c9c9", stroke="#666", rx=2)
    s.text(sx + 420, sy + 60, "Teensy 4.1 (pins point down)", size=12,
           anchor="middle")
    for i in range(9):
        px = sx + 290 + i * 30
        s.wire([(px, sy + 78), (px, sy + 112)], "#b8a040", width=3)
    s.text(sx + 410, sy + 134, "overhang pins (3.3V, GND, 24…) —",
           size=11.5, anchor="middle")
    s.text(sx + 410, sy + 149, "use female jumper leads here", size=11.5,
           anchor="middle")
    for k, col in enumerate((WS, BCLK, DATA)):
        px = sx + 100 + k * 14
        s.wire([(px, sy + 66), (px, sy + 30 - k * 4), (sx + 250, sy + 30 - k * 4)],
               col, width=2.4)
    s.text(sx + 258, sy + 26, "short leads soldered to the TOP of pins 3, 4, 5",
           size=11.5)
    s.text(sx + 258, sy + 41, "(pins 3–5 are buried in the socket)", size=11.5,
           color="#555")

    s.note(440, 600, 590, "Do this (USB unplugged)", [
        "1. Solder the two 14-pin sockets to the TOP of the adaptor, in the "
        "two 14-hole rows (Teensy GND/0–12 and VIN/GND/3.3V/23–13).",
        "2. Pins 3, 4, 5 end up inside the socket. Before stacking, tack a "
        "short coloured lead (orange 4, blue 3, green 5) to the top of each "
        "pin's solder joint on the Teensy and end them in a 3-pin header for "
        "the breadboard. (Alternative: solder to the socket tails under the "
        "adaptor.)",
        "3. Press the Teensy into the sockets so Teensy pin 0 lands on the "
        "adaptor's pin-0 hole. Turning it 180° is the usual mistake: check "
        "the silkscreen.",
        "4. Meter check: leads 3/4/5 not shorted to each other or GND; "
        "3.3V-to-GND is not a dead short.",
        "5. Micro-USB data cable to the computer. Upload the Prompt 1 "
        "firmware and confirm the boot banner over serial.",
    ], kind="check")
    s.note(40, 640, 370, "Keep unplugged for now", [
        "EarPods, extension cable, slider. The headphone output is not "
        "instantiated by the Prompt 1 build.",
    ])
    return s

# Breadboard geometry (full-size 830-point board, 63 columns, 0.1" pitch)
BB_P = 18
BB_X0 = 80


def bb_col(c):
    return BB_X0 + (c - 1) * BB_P


def bb_rows(y0):
    r = {"T+": 0, "T-": 18, "a": 58, "b": 76, "c": 94, "d": 112, "e": 130,
         "f": 184, "g": 202, "h": 220, "i": 238, "j": 256, "B-": 296,
         "B+": 314}
    return {k: y0 + v for k, v in r.items()}


def bb_jumper(s, c1, y1, c2, y2, color, h, width=3.4):
    x1, x2 = bb_col(c1), bb_col(c2)
    s.add(f'<path d="M {x1} {y1} C {x1} {y1 - h}, {x2} {y2 - h}, {x2} {y2}" '
          f'fill="none" stroke="{color}" stroke-width="{width}" '
          f'stroke-linecap="round" stroke-opacity="0.92"/>')
    for x, y in ((x1, y1), (x2, y2)):
        s.circle(x, y, 4, fill=color, stroke="#222", sw=1)


@diagram
def p1_00b_breadboard():
    s = Svg("p1-00b-breadboard", 1300, 1405,
            "Phase 1 · W0, breadboard option — Teensy and adaptor side by "
            "side",
            "Top view of a full-size (830-point, 63-column) breadboard. "
            "Nothing is soldered to the Teensy. Mic positions (W1–W2) are "
            "shown so everything fits.")
    R = bb_rows(235)
    # board
    s.rect(BB_X0 - 26, R["T+"] - 22, 62 * BB_P + 52, R["B+"] - R["T+"] + 44,
           fill="#f4f1ea", stroke="#bbb", rx=10)
    s.rect(BB_X0 - 26, R["e"] + 16, 62 * BB_P + 52, R["f"] - R["e"] - 32,
           fill="#e6e1d6", stroke="none", rx=0)
    for k, col in (("T+", V33), ("T-", "#1f5fa8"), ("B-", "#1f5fa8"),
                   ("B+", V33)):
        s.wire([(BB_X0 - 14, R[k] + (-10 if k[1] == "+" and k[0] == "T"
                                      else 10 if k[0] == "B" and k[1] == "+"
                                      else 0)),
                (BB_X0 - 14, R[k])], col, width=0)
        yy = R[k] - 10 if k in ("T+", "B-") else R[k] + 10
        s.wire([(BB_X0 - 10, yy), (bb_col(63) + 10, yy)], col, width=1.6)
        s.text(BB_X0 - 34, R[k] + 4, k[1], size=13, anchor="middle",
               color=col, weight="bold")
    for k in "abcdefghij":
        s.text(BB_X0 - 34, R[k] + 4, k, size=11, anchor="middle",
               color="#888")
    for c in range(1, 64):
        x = bb_col(c)
        for k in R:
            s.circle(x, R[k], 2.6, fill="#bdb6a6", stroke="none")
        if c % 5 == 0 or c == 1:
            s.text(x, R["a"] - 12, str(c), size=9.5, anchor="middle",
                   color="#888")
    s.text(bb_col(63) + 32, R["T+"] + 12, "top rails", size=11,
           color="#888", rotate=90)

    # Teensy: row A in row d, row B in row h (0.6" apart), USB at column 1
    top = ["VIN", "GND", "3.3V", "23", "22", "21", "20", "19", "18", "17",
           "16", "15", "14", "13", "GND", "41", "40", "39", "38", "37", "36",
           "35", "34", "33"]
    bot = ["GND", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
           "11", "12", "3.3V", "24", "25", "26", "27", "28", "29", "30",
           "31", "32"]
    T0, A0 = 3, 29
    s.rect(bb_col(T0) - 14, R["d"] - 14, 23 * BB_P + 28, R["h"] - R["d"] + 28,
           fill="#2f6d3a", stroke="#1d4424", rx=6, opacity=0.93)
    s.rect(bb_col(T0) - 52, (R["d"] + R["h"]) / 2 - 18, 42, 36,
           fill="#c9c9c9", stroke="#666", rx=4)
    s.text(bb_col(T0) - 31, (R["d"] + R["h"]) / 2 + 4, "USB", size=11,
           anchor="middle", weight="bold")
    s.text(bb_col(T0 + 16), (R["d"] + R["h"]) / 2 + 5, "Teensy 4.1",
           size=15, anchor="middle", color="#fff", weight="bold")
    used_t = {"GND", "3.3V", "23", "21", "20", "19", "18", "7", "8", "3",
              "4", "5", "24"}
    for i in range(24):
        for row, rk, ly in ((top, "d", R["d"] + 21), (bot, "h", R["h"] - 13)):
            lbl = row[i]
            s.circle(bb_col(T0 + i), R[rk], 5.5, fill="#e8d27a",
                     stroke="#8a7a2a", sw=1.2)
            s.text(bb_col(T0 + i), ly, lbl, size=8.5, anchor="middle",
                   color="#fff" if lbl in used_t else "#9fc4a6",
                   weight="bold" if lbl in used_t else "normal")

    # Adaptor: same orientation, columns 29-42
    atop = top[:14]
    abot = bot[:14]
    s.rect(bb_col(A0) - 14, R["d"] - 14, 13 * BB_P + 28, R["h"] - R["d"] + 28,
           fill="#3d6fb0", stroke="#1f4a80", rx=6, opacity=0.93)
    s.text(bb_col(A0 + 6.5), (R["d"] + R["h"]) / 2 - 2, "Rev D adaptor",
           size=14, anchor="middle", color="#fff", weight="bold")
    s.text(bb_col(A0 + 6.5), (R["d"] + R["h"]) / 2 + 14,
           "male headers, component side up", size=10, anchor="middle",
           color="#dfe9f7")
    used_a = {"GND", "3.3V", "23", "21", "20", "19", "18", "7", "8"}
    for i in range(14):
        for row, rk, ly in ((atop, "d", R["d"] + 21), (abot, "h",
                                                       R["h"] - 13)):
            lbl = row[i]
            s.circle(bb_col(A0 + i), R[rk], 5.5, fill="#e8d27a",
                     stroke="#8a7a2a", sw=1.2)
            s.text(bb_col(A0 + i), ly, lbl, size=8.5, anchor="middle",
                   color="#fff" if lbl in used_a else "#a9c1e3",
                   weight="bold" if lbl in used_a else "normal")

    # Mics: pins in row f, boards over the channel
    names = MIC_PINS
    for m0, lab in ((47, "FRONT (W1)"), (55, "REAR (W2)")):
        s.rect(bb_col(m0) - 12, R["d"] + 4, 5 * BB_P + 24, R["f"] - R["d"] + 8,
               fill=F_MIC, stroke="#333", rx=4, opacity=0.95)
        s.text(bb_col(m0 + 2.5), R["d"] + 20, lab, size=11.5,
               anchor="middle", weight="bold")
        for i, n in enumerate(names):
            s.circle(bb_col(m0 + i), R["f"], 5, fill="#e8d27a",
                     stroke="#8a7a2a", sw=1.2)
            s.text(bb_col(m0 + i) + 3, R["f"] - 10, n, size=8.5,
                   rotate=-90)

    MCLK, BCLK1, LRCLK1 = "#b15928", "#e6ab02", "#66a61e"
    SCL, SDA, DIN, DOUT = "#7570b3", "#1b9e77", "#d95f02", "#666666"
    F, Rr = 47, 55  # first column of the front and rear mic pins
    # (step, from (row, col), to (row or rail, col), colour, arc height,
    #  from label, to label, note). One list drives drawing and table.
    J = [
        ("W0", ("a", 4), ("a", 30), GND, 60, "Teensy GND",
         "adaptor GND", "jumpers above the board"),
        ("W0", ("b", 5), ("b", 31), V33, 78, "Teensy 3.3V",
         "adaptor 3.3V", ""),
        ("W0", ("c", 6), ("c", 32), MCLK, 96, "Teensy 23",
         "adaptor MCLK", "most sensitive, keep it short and seated"),
        ("W0", ("a", 8), ("a", 34), BCLK1, 114, "Teensy 21",
         "adaptor BCLK", ""),
        ("W0", ("b", 9), ("b", 35), LRCLK1, 132, "Teensy 20",
         "adaptor LRCLK", ""),
        ("W0", ("c", 10), ("c", 36), SCL, 150, "Teensy 19",
         "adaptor SCL", ""),
        ("W0", ("a", 11), ("a", 37), SDA, 168, "Teensy 18",
         "adaptor SDA", ""),
        ("W0", ("i", 11), ("i", 37), DIN, -70, "Teensy 7",
         "adaptor DIN", "jumpers below the board"),
        ("W0", ("j", 12), ("j", 38), DOUT, -88, "Teensy 8",
         "adaptor DOUT", ""),
        ("W0", ("j", 3), ("B-", 3), GND, 0, "Teensy GND", "− rail",
         "bottom rails only"),
        ("W0", ("j", 17), ("B+", 17), V33, 0, "Teensy 3.3V", "+ rail", ""),
        ("W0", ("j", 29), ("B-", 29), GND, 0, "adaptor GND", "− rail",
         "second ground"),
        ("W1", ("i", 7), ("g", F + 4), WS, -225, "Teensy 3",
         "front LRCL", "≈10 cm; run the three together"),
        ("W1", ("i", 8), ("g", F + 2), BCLK, -185, "Teensy 4",
         "front BCLK", ""),
        ("W1", ("i", 9), ("g", F + 3), DATA, -205, "Teensy 5",
         "front DOUT", ""),
        ("W1", ("j", F), ("B+", F), V33, 0, "front 3V", "+ rail", ""),
        ("W1", ("j", F + 1), ("B-", F + 1), GND, 0, "front GND", "− rail",
         ""),
        ("W1", ("j", F + 5), ("B-", F + 5), GND, 0, "front SEL", "− rail",
         "front = left slot"),
        ("W2", ("h", F + 2), ("h", Rr + 2), BCLK, -30, "front BCLK",
         "rear BCLK", "short hops from the front mic"),
        ("W2", ("j", F + 3), ("j", Rr + 3), DATA, -42, "front DOUT",
         "rear DOUT", ""),
        ("W2", ("i", F + 4), ("i", Rr + 4), WS, -54, "front LRCL",
         "rear LRCL", ""),
        ("W2", ("j", Rr), ("B+", Rr), V33, 0, "rear 3V", "+ rail", ""),
        ("W2", ("j", Rr + 1), ("B-", Rr + 1), GND, 0, "rear GND", "− rail",
         ""),
        ("W2", ("j", Rr + 5), ("B+", Rr + 5), V33, 0, "rear SEL", "+ rail",
         "rear = right slot"),
    ]
    for _, (r1, c1), (r2, c2), col, h, *_ in J:
        bb_jumper(s, c1, R[r1], c2, R[r2], col, h)
    s.resistor(bb_col(9), R["j"], bb_col(9), R["B-"], "", DATA, width=2)

    def hole(r, c):
        return {"B-": "− rail", "B+": "+ rail"}.get(r, f"{r}{c}")

    def cell(label, h):
        return label if label == hole(*h) else f"{label} ({hole(*h)})"

    table = [(st, cell(fl, a), cell(tl, b), col, n)
             for st, a, b, col, _, fl, tl, n in J]
    table.insert(15, ("W1", "100 kΩ resistor (j9, Teensy 5)", "− rail",
                      DATA, "skip if the breakout has one"))
    x0, y0, widths = 40, 665, [60, 300, 300, 60, 500]
    s.rect(x0, y0, sum(widths), 30, fill="#e9e9e9", stroke="#bbb", rx=0)
    for i, h in enumerate(("Step", "From (hole)", "To (hole)", "Wire",
                           "Note")):
        s.text(x0 + sum(widths[:i]) + 10, y0 + 20, h, size=12.5,
               weight="bold")
    for r, (st, a, b, col, n) in enumerate(table):
        yy = y0 + 30 + r * 24
        s.rect(x0, yy, sum(widths), 24, fill="#fff" if r % 2 else "#fafafa",
               stroke="#e2e2e2", rx=0)
        for i, cell in enumerate((st, a, b, "", n)):
            s.text(x0 + sum(widths[:i]) + 10, yy + 17, cell, size=12,
                   weight="bold" if i == 0 else "normal")
        wx = x0 + sum(widths[:3]) + 12
        s.wire([(wx, yy + 12), (wx + 36, yy + 12)], col, width=4)
    ny = y0 + 30 + len(table) * 24 + 20
    s.note(40, ny, 590, None, [
        "Hole names assume the Teensy's USB end at column 3, with its pins "
        "in rows d and h. Mics are drawn as the Adafruit SPH0645 "
        "breakout (3V, GND, BCLK, DOUT, LRCL, SEL). Other breakouts order "
        "them differently: follow the silkscreen names. Adaptor VIN: leave "
        "unconnected.",
    ], kind="warn")
    s.note(650, ny, 610, None, [
        "Solder 14-pin male headers on the adaptor (long ends down). Check "
        "jumpers seat firmly: a loose MCLK or BCLK shows up as clicks, hiss "
        "or dropped blocks, not as a clean failure.",
    ], kind="check")
    return s


def mic_bus(s, rear, x_end=900, tx=40, ty=250, by0=330):
    """Teensy + front mic (+ rear mic) on the shared I2S2 bus."""
    ys = {"3V": by0, "GND": by0 + 30, "BCLK": by0 + 60, "LRCL": by0 + 90,
          "DOUT": by0 + 120}
    cols = {"3V": V33, "GND": GND, "BCLK": BCLK, "LRCL": WS, "DOUT": DATA}
    s.box(tx, ty, 270, 250, "Teensy 4.1 + Rev D", F_TEENSY,
          sub=["Micro-USB → computer", "(power + serial monitor)"])
    labels = {"3V": "3.3V", "GND": "GND",
              "BCLK": "pin 4 · BCLK2", "LRCL": "pin 3 · LRCLK2 (WS)",
              "DOUT": "pin 5 · IN2 data"}
    px = tx + 270
    for k in ys:
        s.pin(px, ys[k], labels[k], "right", cols[k])
        s.wire([(px, ys[k]), (x_end, ys[k])], cols[k])
    # pull-down on data
    pdx = px + 70
    s.dot(pdx, ys["DOUT"], DATA)
    s.resistor(pdx, ys["DOUT"], pdx, ys["DOUT"] + 90, "100 kΩ pull-down",
               color=DATA)
    s.gnd(pdx, ys["DOUT"] + 90)
    s.text(pdx + 15, ys["DOUT"] + 70, "(skip if the breakout already has one)",
           size=11, color="#555")

    f = mic_board(s, 440, 130, "FRONT mic · SPH0645",
                  "SEL → GND = left slot (ch 0)")
    for k in ys:
        bus_drop(s, f[k], ys[k], cols[k])
    bus_drop(s, f["SEL"], ys["GND"], GND)
    if rear:
        r = mic_board(s, 690, 130, "REAR mic · SPH0645",
                      "SEL → 3.3V = right slot (ch 1)")
        for k in ys:
            bus_drop(s, r[k], ys[k], cols[k])
        bus_drop(s, r["SEL"], ys["3V"], V33)
    else:
        mic_board(s, 690, 130, "REAR mic — not fitted yet",
                  "added in W2 (power off)", dash="6 5")
    return ys


@diagram
def p1_01_front_mic():
    s = Svg("p1-01-front-mic", 1000, 850,
            "Phase 1 · W1 — Front mic only (plan §2.2, Prompt 1 firmware)",
            "One SPH0645 on the I²S2 bus. Wire with USB unplugged. "
            "EarPods stay disconnected.")
    mic_bus(s, rear=False, x_end=640)
    s.legend(640, 560, LEG_BUS, cols=1, colw=310)
    y = s.note(24, 560, 590, "Wire it", [
        "1. Breadboard the front breakout. Short jumpers (≤10 cm).",
        "2. 3V → Teensy 3.3V, GND → Teensy GND (rails on a breadboard, overhang pins if stacked).",
        "3. BCLK → pin 4 lead, LRCL → pin 3 lead, DOUT → pin 5 lead.",
        "4. SEL → GND (front = left slot).",
        "5. 100 kΩ from the DOUT/pin-5 row to GND.",
    ], kind="info")
    s.note(24, y + 16, 590, "Check, then power up", [
        "• Meter, unpowered: DATA-to-GND ≈ 100 kΩ; 3.3V-to-GND is not a "
        "short.",
        "• Plug in USB, open the serial monitor. Snap your fingers near the "
        "front port: front peak dBFS rises. Rear reads 'unfitted'. If it "
        "reads noise instead, check the pull-down.",
    ], kind="check")
    return s


@diagram
def p1_02_rear_mic():
    s = Svg("p1-02-rear-mic", 1000, 870,
            "Phase 1 · W2 — Add the rear mic on the same bus",
            "Power off first. The rear breakout shares 3V, GND, BCLK, LRCL "
            "and DOUT. Only SEL differs.")
    mic_bus(s, rear=True)
    s.legend(640, 560, LEG_BUS, cols=1, colw=310)
    y = s.note(24, 560, 590, "Wire it (USB unplugged)", [
        "1. Place the rear breakout beside the front one.",
        "2. Join its 3V, GND, BCLK, LRCL and DOUT to the same rows as the "
        "front mic.",
        "3. Rear SEL → 3.3V (right slot). Front SEL stays on GND.",
        "4. Keep the single 100 kΩ pull-down. Don't add a second one.",
    ])
    s.note(24, y + 16, 590, "Check", [
        "• Power up. Make a sound at close range at each port in turn. The "
        "matching channel should read clearly higher.",
        "• Label the leads FRONT and REAR. If a channel is missing, check "
        "SEL, the clocks, the data line and the pull-down before touching "
        "firmware.",
        "• Later, on the glasses mount: ports exposed, 10–15 mm apart front "
        "to back. Record the real spacing and repeat this check on the "
        "final cable.",
    ], kind="check")
    return s


def lpad(s, x_jack, y_l, y_r, y_g, x_cut, x_node, x_sock, rs="1 kΩ",
         rsh="10 Ω", labels=True):
    """Cut extension cable with an L-pad in the right lead.
    Returns the x of the socket end."""
    s.wire([(x_jack, y_l), (x_cut, y_l)], AUDL)
    s.cap(x_cut, y_l)
    s.wire([(x_jack, y_r), (x_node - 150, y_r)], AUDR)
    s.resistor(x_node - 150, y_r, x_node - 30, y_r,
               f"R_series {rs}" if labels else rs, color=AUDR)
    s.wire([(x_node - 30, y_r), (x_sock, y_r)], AUDR)
    s.dot(x_node, y_r, AUDR)
    s.resistor(x_node, y_r, x_node, y_g, f"R_shunt {rsh}" if labels else rsh,
               color="#333")
    s.dot(x_node, y_g, VGND)
    s.wire([(x_jack, y_g), (x_sock, y_g)], VGND, width=3)
    s.wire([(x_node + 90, y_l), (x_sock, y_l)], AUDL)
    s.cap(x_node + 76, y_l)


@diagram
def p1_03_output_lead():
    s = Svg("p1-03-output-lead", 1100, 980,
            "Phase 1 · W3 — Build the attenuated right-ear output lead "
            "(plan §2.4)",
            "Cut the stereo extension cable and put an L-pad in the right "
            "lead. The left driver stays disconnected.")
    yl, yr, yg = 200, 290, 380
    s.box(40, 150, 170, 320, "Rev D", F_ADAPT, sub_at="bottom",
          sub=["headphone jack ←", "plug end of the", "extension cable"])
    s.pin(210, yl, "tip · HP_L", "right", AUDL)
    s.pin(210, yr, "ring · HP_R", "right", AUDR)
    s.pin(210, yg, "sleeve · HP_VGND", "right", VGND)
    lpad(s, 210, yl, yr, yg, x_cut=330, x_node=600, x_sock=800)
    # cut marker
    for x in (300, 312):
        s.wire([(x - 8, 160), (x + 8, 470)], "#999", width=1.5, dash="4 4")
    s.text(306, 490, "cut here", size=11.5, anchor="middle", color="#666")
    s.text(560, 450, "keep the resistors and splices in heat-shrink,",
           size=11.5, anchor="middle", color="#555")
    s.text(560, 466, "secured to this lead (it stays paired with these EarPods)",
           size=11.5, anchor="middle", color="#555")
    s.box(800, 150, 120, 320, "socket end", "#f0f0f0", sub_at="bottom",
          sub=["of the", "extension"])
    s.pin(800, yl, "tip", "left", AUDL)
    s.pin(800, yr, "ring", "left", AUDR)
    s.pin(800, yg, "sleeve*", "left", VGND)
    s.box(950, 150, 120, 320, "EarPods", F_PART, sub_at="bottom",
          sub=["3.5 mm TRRS,", "OFF-EAR on", "the bench"])
    for y, t in ((yl, "tip · L"), (yr, "ring 1 · R"), (yg, "ring 2 · return"),
                 (yg - 25, "sleeve · mic")):
        s.text(962, y + 4, t, size=11.5)
    s.wire([(920, yl), (950, yl)], AUDL)
    s.wire([(920, yr), (950, yr)], AUDR)
    s.wire([(920, yg), (950, yg)], VGND, width=3)

    s.legend(40, 540, [
        (AUDR, "right signal (ring)"), (AUDL, "left signal: insulate both ends"),
        (VGND, "HP_VGND return: NOT board ground"),
    ], title="Wires", cols=1, colw=330)
    s.note(40, 665, 370, "Never connect HP_VGND to ground", [
        "The adaptor's headphone return is a driven virtual ground (about "
        "half the supply). Don't connect it to Teensy GND, the breadboard GND "
        "rail, a grounded scope clip or a USB audio interface input. Measure "
        "this lead acoustically on EARS only.",
    ], kind="warn")
    s.note(440, 540, 630, "Meter first (no power, EarPods plugged into the "
           "socket end)", [
        "1. Find the three conductors on each half by continuity to the "
        "plug's tip, ring and sleeve.",
        "2. On the socket half, the ring wire to the sleeve wire should read "
        "the right driver's DC resistance (tens of ohms). Tip-to-sleeve reads "
        "the left driver.",
        "3. *A TRS socket's sleeve spring can land on the EarPod mic contact "
        "instead of ring 2. If ring-to-sleeve reads high or jumps when you "
        "twist the plug, use a TRRS extension or TRRS breakout and take the "
        "return from ring 2.",
        "4. After building: socket-half ring-to-sleeve ≈ R_shunt in parallel "
        "with the driver (a bit under 10 Ω). Plug-half ring-to-sleeve ≈ "
        "R_series + that.",
    ], kind="check")
    s.note(440, 810, 630, "Resistor values", [
        "The plan fixes the values by measurement, not in advance. 1 kΩ "
        "series with a 10 Ω shunt (about −40 dB) is a high-attenuation "
        "starting point. Adjust on EARS in W6 until the passive cap is "
        "≤90 dB SPL peak, then write the final values on the lead.",
    ])
    return s


def slider(s, tx, ty, pin_y, top_y, bot_y, pot_x, pd_x, compact=False):
    """Slide pot: flags for 3.3V/GND, wiper to pin_y on the Teensy edge."""
    s.wire([(pot_x, top_y - 80), (pot_x, top_y - 60)], V33)
    s.flag(pot_x, top_y - 80, "3.3V", V33)
    s.resistor(pot_x, top_y - 60, pot_x, top_y, "1 kΩ top-leg resistor",
               color=V33, lside="right")
    mid = (top_y + bot_y) / 2
    s.resistor(pot_x, top_y, pot_x, bot_y, "", color="#333")
    s.rect(pot_x - 13, top_y + 8, 26, bot_y - top_y - 16, fill="none",
           stroke="#333", rx=2, sw=1.2)
    s.text(pot_x + 22, mid - 6, "10 kΩ linear slide pot", size=12)
    s.text(pot_x + 22, mid + 10, "(Adafruit 4271)", size=12, color="#555")
    s.text(pot_x + 22, top_y + 14, "top = loudest step", size=11,
           color="#555")
    s.text(pot_x + 22, bot_y - 4, "bottom = MUTE", size=11, color="#555",
           weight="bold")
    s.wire([(pot_x, bot_y), (pot_x, bot_y + 20)], GND)
    s.gnd(pot_x, bot_y + 20)
    s.wire([(tx, pin_y), (pot_x - 16, pin_y)], WIPER, arrow=True)
    s.dot(pd_x, pin_y, WIPER)
    s.resistor(pd_x, pin_y, pd_x, pin_y + 90, "1 MΩ wiper pull-down",
               color=WIPER, lside="left")
    s.gnd(pd_x, pin_y + 90)


@diagram
def p1_04_slider():
    s = Svg("p1-04-slider", 1000, 770,
            "Phase 1 · W4 — Gain/mute slider (plan §2.5, Prompt 2 firmware)",
            "Soldered leads, not pushed into the breadboard. Every open lead "
            "reads as mute or as a fault.")
    s.box(40, 140, 250, 360, "Teensy 4.1 + Rev D", F_TEENSY, sub_at="bottom",
          sub=["pin 24 = A10, on the overhang,", "clear of the adaptor,",
               "I²S2 and SD pins"])
    s.pin(290, 290, "pin 24 · A10", "right", WIPER)
    s.pin(290, 190, "3.3V", "right", V33)
    s.pin(290, 400, "GND", "right", GND)
    s.flag(290, 190, "3.3V", V33)
    s.wire([(290, 400), (320, 400), (320, 420)], GND)
    s.gnd(320, 420)
    slider(s, 290, 140, 290, 210, 380, 500, 400)
    s.note(720, 120, 260, "What each fault reads", [
        "• Normal travel: 0 V (bottom) to ≈3.0 V (top), ≈0–93 % of the ADC.",
        "• Wiper lead open → 1 MΩ pulls it to 0 V → mute.",
        "• Top leg open → 0 V → mute.",
        "• Ground leg open → reads ≈3.3 V (at the rail) → out of range, "
        "firmware mutes and needs re-arming.",
    ], kind="check")
    s.note(40, 540, 470, "Wire it (USB unplugged)", [
        "1. Find the wiper with the meter: it's the leg whose resistance to "
        "the other two changes as you slide.",
        "2. Pick the end leg that's at the bottom of travel. Wire it to GND.",
        "3. Other end leg → 1 kΩ → 3.3V.",
        "4. Wiper → Teensy pin 24 (A10). 1 MΩ from the wiper to GND, at the "
        "Teensy end.",
        "5. Solder all three leads, heat-shrink them and strain-relieve the "
        "bundle.",
    ])
    s.note(530, 540, 450, "Before trusting it", [
        "• Unpowered: wiper-to-GND goes from ≈0 Ω to ≈9 kΩ over the travel.",
        "• Powered, Prompt 2 status line: raw reading follows the slider. "
        "Slider up at boot stays muted until pulled down and raised.",
        "• Pull each lead in turn and confirm mute or fault (W8).",
        "• Pin 24 is this guide's pick. Prompt 2's firmware must use the "
        "same pin, or update this diagram to match.",
    ], kind="check")
    return s


@diagram
def p1_05_complete():
    s = Svg("p1-05-complete", 1300, 1060,
            "Phase 1 — Complete bench rig (W1–W4 together)",
            "Front mic → I²S2 → fixed gain → limiter → codec (I²S1) → L-pad "
            "→ right EarPod. Rear mic for matching. Slider is the only "
            "control.")
    tx, ty, tw, th = 50, 200, 280, 560
    s.box(tx, ty, tw, th, "Teensy 4.1 + Rev D", F_TEENSY,
          sub=["Micro-USB → computer", "(power, serial, upload)"])
    by = {"3V": 260, "GND": 290, "BCLK": 320, "LRCL": 350, "DOUT": 380}
    cols = {"3V": V33, "GND": GND, "BCLK": BCLK, "LRCL": WS, "DOUT": DATA}
    labels = {"3V": "3.3V", "GND": "GND", "BCLK": "pin 4 · BCLK2",
              "LRCL": "pin 3 · WS", "DOUT": "pin 5 · data in"}
    px = tx + tw
    for k in by:
        s.pin(px, by[k], labels[k], "right", cols[k])
        s.wire([(px, by[k]), (1170, by[k])], cols[k])
    s.dot(px + 60, by["DOUT"], DATA)
    s.resistor(px + 60, by["DOUT"], px + 60, by["DOUT"] + 70, "100 kΩ",
               color=DATA)
    s.gnd(px + 60, by["DOUT"] + 70)
    f = mic_board(s, 640, 110, "FRONT mic", "SEL → GND · ch 0")
    r = mic_board(s, 940, 110, "REAR mic", "SEL → 3.3V · ch 1")
    for k in by:
        bus_drop(s, f[k], by[k], cols[k])
        bus_drop(s, r[k], by[k], cols[k])
    bus_drop(s, f["SEL"], by["GND"], GND)
    bus_drop(s, r["SEL"], by["3V"], V33)

    # slider
    s.pin(px, 560, "pin 24 · A10", "right", WIPER)
    slider(s, px, ty, 560, 500, 640, 700, 500)

    # output
    yl, yr, yg = 820, 890, 960
    s.box(tx, 790, tw, 200, "Rev D headphone jack", F_ADAPT, sub_at="bottom",
          sub=["(plug end of the cut", "extension cable)"])
    s.pin(px, yl, "tip · HP_L", "right", AUDL)
    s.pin(px, yr, "ring · HP_R", "right", AUDR)
    s.pin(px, yg, "sleeve · HP_VGND", "right", VGND)
    lpad(s, px, yl, yr, yg, x_cut=400, x_node=700, x_sock=920)
    s.box(920, 790, 110, 200, "socket", "#f0f0f0", sub="end", sub_at="bottom")
    s.box(1060, 790, 200, 200, "Right EarPod", F_PART, sub_at="bottom",
          sub=["OFF-EAR on the bench", "(on EARS for W6–W8)",
               "left driver unused"])
    for y, c in ((yl, AUDL), (yr, AUDR), (yg, VGND)):
        s.wire([(1030, y), (1060, y)], c)

    s.note(860, 420, 400, "Isolation rule", [
        "HP_VGND (brown) never touches GND (black) or any ground symbol. "
        "Mic and slider grounds are Teensy GND.",
    ], kind="warn")
    s.legend(860, 545, [
        (V33, "3.3 V"), (GND, "GND"), (BCLK, "BCLK"), (WS, "WS"),
        (DATA, "DATA"), (WIPER, "slider wiper"), (AUDR, "right audio"),
        (VGND, "HP_VGND return"),
    ], cols=2, colw=190)
    return s


@diagram
def p1_06_ears_output():
    s = Svg("p1-06-ears-output", 1060, 740,
            "Phase 1 · W6 — Output-level tests on EARS (plan §3, Prompts 3–4)",
            "Passive cap ≤90 dB SPL peak, then firmware limiter ≤85 dB SPL "
            "peak. The EarPod is the only link between the rig and EARS, "
            "and it's acoustic.")
    s.box(40, 110, 240, 150, "Computer", F_PC,
          sub=["REW: 2-ch, 48 kHz capture", "with RAW calibration files",
               "serial terminal: fixture", "commands (Prompt 3)"])
    s.box(380, 400, 260, 150, "Teensy + Rev D", F_TEENSY,
          sub=["fixture firmware", "mics may stay connected",
               "slider connected"])
    s.box(680, 110, 320, 230, "miniDSP EARS", F_FIXT,
          sub="input processing off, check for clipping")
    s.ellipse(760, 240, 46, 62, fill="#f2d9c9")
    s.ellipse(920, 240, 46, 62, fill="#f2d9c9")
    s.text(760, 320, "L ear (unused)", size=11.5, anchor="middle")
    s.text(920, 320, "R ear", size=11.5, anchor="middle", weight="bold")
    s.rect(908, 226, 24, 28, fill="#ffffff", stroke="#333", rx=8)
    s.wire([(280, 160), (680, 160)], USB, width=3)
    s.text(480, 152, "USB (EARS)", size=11.5, anchor="middle", color="#555")
    s.wire([(160, 260), (160, 475), (380, 475)], USB, width=3)
    s.text(170, 470, "Micro-USB (Teensy)", size=11.5, color="#555")
    s.wire([(640, 475), (920, 475), (920, 254)], AUDR, width=3)
    s.text(780, 466, "measured L-pad lead (W3)", size=12, anchor="middle")
    s.text(780, 495, "return on HP_VGND only", size=11, anchor="middle",
           color="#8c564b")
    s.note(40, 590, 480, "Passive cap test (first)", [
        "Fixture firmware injects after the limiter, codec at its highest "
        "gain. Ramp up from low. Stepped tones, noise, bursts. Reseat the "
        "EarPod several times and keep the highest peak. Change R_series / "
        "R_shunt until ≤90 dB SPL peak.",
    ])
    s.note(540, 590, 480, "Limiter test (second)", [
        "Same setup, injection before the normal gain and limiter at the "
        "maximum allowed settings. Set the limiter ceiling from the measured "
        "dBFS → dB SPL transfer plus margin. Verify ≤85 dB SPL peak across "
        "placements.",
    ])
    return s


@diagram
def p1_07_latency():
    s = Svg("p1-07-latency", 1060, 820,
            "Phase 1 · W7 — Latency, response and hiss on EARS (plan §3)",
            "Front mic beside the LEFT ear canal, EarPod in the RIGHT ear, "
            "both EARS channels recorded together.")
    s.box(300, 150, 440, 260, "miniDSP EARS (top view)", F_FIXT)
    s.ellipse(400, 290, 50, 66, fill="#f2d9c9")
    s.ellipse(640, 290, 50, 66, fill="#f2d9c9")
    s.text(420, 382, "L ear = source reference", size=11.5, anchor="middle")
    s.text(640, 382, "R ear = routed output", size=11.5, anchor="middle")
    s.rect(628, 276, 24, 28, fill="#fff", stroke="#333", rx=8)
    s.rect(352, 270, 18, 40, fill=F_MIC, stroke="#333", rx=2)
    s.text(346, 262, "front mic", size=11, anchor="end")
    s.rect(512, 185, 16, 215, fill="#9e9e9e", stroke="#555", rx=2)
    s.text(520, 440, "acoustic shield", size=11.5, anchor="middle")
    s.text(520, 455, "(foam board)", size=11, anchor="middle", color="#555")
    s.speaker(120, 290, "right", ["chirp speaker", "(stimulus)"])
    s.wire([(150, 280), (352, 280)], ACOU, dash="6 5", arrow=True)
    s.wire([(150, 300), (395, 300)], ACOU, dash="6 5", arrow=True)
    s.text(250, 268, "d_mic", size=11.5, anchor="middle")
    s.text(250, 320, "d_ear", size=11.5, anchor="middle")
    s.box(320, 520, 260, 110, "Teensy + Rev D", F_TEENSY,
          sub=["normal firmware", "build under test"])
    s.wire([(361, 310), (361, 520)], DATA, width=3)
    s.text(355, 470, "mic lead", size=11, anchor="end")
    s.wire([(580, 575), (640, 575), (640, 304)], AUDR, width=3)
    s.text(650, 470, "L-pad lead", size=11)
    s.box(800, 150, 220, 120, "Computer", F_PC,
          sub=["REW / recorder:", "both EARS ears together,",
               "48 kHz"])
    s.wire([(740, 210), (800, 210)], USB, width=3)
    s.note(40, 660, 480, "Runs", [
        "1. Routing muted: how much direct sound leaks to the R ear.",
        "2. Routing on: correlate L reference with the R arrival. Subtract "
        "the path difference (d_mic − d_ear: ≈0.29 ms per 10 cm). Repeat "
        "across restarts.",
    ])
    s.note(540, 660, 480, "Same layout, other checks", [
        "• Response: sweep with routing on vs muted.",
        "• Hiss: speaker silent, routed vs muted floor.",
        "• Faults (W8) and soak (W9) also use this layout.",
    ])
    return s


@diagram
def p1_08_faults():
    s = Svg("p1-08-faults", 1060, 700,
            "Phase 1 · W8–W9 — Fault captures and the one-hour soak",
            "Use the complete rig (W5) on EARS (W6 layout). Each row is a "
            "physical action. Capture each event on EARS.")
    rows = [
        ("Boot", "Plug in USB with the slider at the bottom",
         "silent; stays muted"),
        ("Boot, slider up", "Leave the slider up, then plug in USB",
         "stays muted until pulled down and raised"),
        ("Slider mute", "Pull the slider to the bottom while routing",
         "prompt mute"),
        ("Fast flick", "Slam the slider bottom → top", "fades in, no jump"),
        ("Open pot lead", "Unsolder or clip-break the wiper, then the top "
         "leg, then the ground leg", "mute / fault, re-arm needed"),
        ("Unplug / replug", "Pull the EarPod plug, reinsert it",
         "no transient above the passive cap"),
        ("Power loss", "Pull USB while routing, then replug",
         "silent restart, muted"),
        ("Bad settings", "Fixture command writes corrupt settings",
         "boots muted with defaults"),
        ("Forced hang", "Fixture trigger stalls loop(), then audio "
         "update, separately", "buzz ends at watchdog reset, codec muted"),
        ("Soak (W9)", "Known non-repeating input at the front mic for 1 h "
         "on the exact configuration", "zero dropouts; log CPU and memory"),
    ]
    x0, y0 = 40, 110
    widths = [170, 470, 340]
    s.rect(x0, y0, sum(widths), 34, fill="#e9e9e9", stroke="#bbb", rx=0)
    for i, h in enumerate(("Event", "What you physically do", "Pass if")):
        s.text(x0 + sum(widths[:i]) + 10, y0 + 22, h, size=13, weight="bold")
    for r, row in enumerate(rows):
        yy = y0 + 34 + r * 46
        s.rect(x0, yy, sum(widths), 46, fill="#fff" if r % 2 else "#fafafa",
               stroke="#ddd", rx=0)
        for i, cell in enumerate(row):
            import textwrap as _tw
            chars = int(widths[i] / 6.6)
            parts = _tw.wrap(cell, chars)[:2]
            for k, p in enumerate(parts):
                s.text(x0 + sum(widths[:i]) + 10, yy + 19 + k * 16, p,
                       size=12.5, weight="bold" if i == 0 else "normal")
    s.note(40, 620, 980, None, [
        "Keep the attenuated output lead within reach as the physical "
        "disconnect even if the firmware hangs. Open-lead tests are easiest "
        "with a small inline connector or clip in each slider lead.",
    ], kind="warn")
    return s


@diagram
def p1_09_mic_match():
    s = Svg("p1-09-mic-match", 1000, 640,
            "Phase 1 · W10 — Second-mic matching (plan §4, Prompt 5)",
            "Same wiring as W2. The fixture's USB-audio diagnostic build "
            "streams both mic channels to REW or Audacity.")
    for k, (ox, swap) in enumerate(((60, False), (520, True))):
        s.text(ox + 200, 120, "Run A" if not swap else
               "Run B: swap positions", size=14, anchor="middle",
               weight="bold")
        s.rect(ox + 80, 300, 240, 60, fill="#c9e0c3", stroke="#555")
        s.text(ox + 200, 384, "mount (perfboard)", size=11.5,
               anchor="middle")
        a, b = ("FRONT", "REAR") if not swap else ("REAR", "FRONT")
        for j, (lab, x) in enumerate(((a, ox + 160), (b, ox + 240))):
            s.rect(x - 22, 310, 44, 40, fill=F_MIC, stroke="#333", rx=3)
            s.circle(x, 330, 4, fill="#222")
            s.text(x, 296, lab, size=11.5, anchor="middle", weight="bold")
        s.speaker(ox + 200, 190, "right")
        s.wire([(ox + 200, 215), (ox + 160, 310)], ACOU, dash="6 5")
        s.wire([(ox + 200, 215), (ox + 240, 310)], ACOU, dash="6 5")
        s.text(ox + 232, 262, "equal distance", size=11.5)
        s.text(ox + 200, 420, "port spacing 10–15 mm (record it)",
               size=11.5, anchor="middle", color="#555")
    s.note(60, 470, 880, "Do this", [
        "1. Flash the fixture USB-audio diagnostic build (USB type Serial + "
        "MIDI + Audio). The Teensy appears as a 2-channel 44.1 kHz input: "
        "ch 1 = front (left slot), ch 2 = rear (right slot).",
        "2. Source on the perpendicular bisector of the two ports. Record "
        "relative level and phase vs frequency.",
        "3. Physically swap the two breakouts on the mount (leads stay "
        "labelled) and repeat. The difference between runs is placement, "
        "the rest is the mics.",
    ])
    return s


@diagram
def p1_10_self_fit():
    s = Svg("p1-10-self-fit", 1000, 650,
            "Phase 1 end — Self-fit layout (before any personal listening)",
            "Top view of a quiet room. Only after the W6 ceilings pass. "
            "Slider starts at the bottom.")
    cx, cy = 500, 260
    s.circle(cx, cy, 58, fill="#f2d9c9")
    s.poly([(cx - 12, cy - 56), (cx, cy - 78), (cx + 12, cy - 56)],
           fill="#f2d9c9")
    s.text(cx, cy + 5, "you", size=13, anchor="middle", weight="bold")
    s.rect(cx - 82, cy - 30, 22, 50, fill=F_MIC, stroke="#333", rx=3)
    s.text(cx - 92, cy - 40, "mics on the glasses mount,", size=11.5,
           anchor="end")
    s.text(cx - 92, cy - 25, "left temple", size=11.5, anchor="end")
    s.rect(cx + 56, cy - 12, 18, 24, fill="#fff", stroke="#333", rx=7)
    s.text(cx + 84, cy - 22, "right EarPod", size=11.5)
    s.text(cx + 84, cy - 7, "(measured L-pad lead)", size=11.5)
    s.speaker(150, cy, "right", ["LEFT speaker", "recorded talker,",
                                 "conversational level"])
    s.speaker(850, cy, "left", ["RIGHT speaker", "same talker,",
                                "for the loudness comparison"])
    s.wire([(185, cy), (cx - 85, cy)], ACOU, dash="6 5", arrow=True)
    s.text(300, cy + 22, "fixed position — record it", size=11.5,
           anchor="middle")
    s.box(380, 420, 240, 100, "Teensy rig on the table", F_TEENSY,
          sub=["slider within reach", "serial shows the gain step"])
    s.wire([(cx - 71, cy + 20), (cx - 71, 420)], DATA, width=3)
    s.wire([(cx + 65, cy + 12), (cx + 65, 420)], AUDR, width=3)
    s.note(40, 550, 920, None, [
        "Order: DIN baseline (Prompt 9, EarPod out, co-located speaker) → "
        "insert EarPod at mute → raise one step at a time until left speech "
        "is clearly audible but no louder than the right speaker → loud "
        "passage at the left mic, back off a step if uncomfortable → log "
        "step, build, attenuator, EarPod, date.",
    ], kind="check")
    return s

# ---------------------------------------------------------------------------
# Phase 2 — neck pod
# ---------------------------------------------------------------------------

@diagram
def p2_01_neck_pod():
    s = Svg("p2-01-neck-pod", 1300, 1160,
            "Phase 2 · N1 — Neck pod (spare Teensy + second Rev D, battery)",
            "Same circuit as Phase 1. New parts: power bank, enclosure, "
            "long mic cable with a ground beside BCLK, strain reliefs.")
    s.rect(300, 140, 580, 730, fill=F_ENCL, stroke="#777", dash="9 6", rx=14)
    s.text(316, 166, "Neck pod enclosure", size=14, weight="bold",
           color="#555")
    s.rect(990, 130, 280, 540, fill="#f8f8f8", stroke="#777", dash="9 6",
           rx=14)
    tx, ty, tw, th = 330, 200, 260, 640
    s.box(tx, ty, tw, th, "Teensy 4.1 #2", F_TEENSY,
          sub=["on Rev D adaptor #2", "(stacked as in W0)"])
    # power
    s.box(40, 230, 200, 100, "USB power bank", F_PART,
          sub=["Micro-USB to the Teensy", "(data cable for uploads)"])
    s.wire([(240, 280), (tx, 280)], USB, width=3.5)
    s.rect(293, 268, 14, 24, fill="#bbb", stroke="#777", rx=2)
    # mic bus with extra ground conductor
    ys = {"3V": 300, "GND": 330, "BCLK": 360, "G2": 390, "LRCL": 420,
          "DOUT": 450}
    cols = {"3V": V33, "GND": GND, "BCLK": BCLK, "G2": GND, "LRCL": WS,
            "DOUT": DATA}
    px = tx + tw
    for k, lab in (("3V", "3.3V"), ("GND", "GND"), ("BCLK", "pin 4 · BCLK2"),
                   ("LRCL", "pin 3 · WS"), ("DOUT", "pin 5 · data in")):
        s.pin(px, ys[k], lab, "right", cols[k])
    for k in ("3V", "GND", "DOUT"):
        s.wire([(px, ys[k]), (1250, ys[k])], cols[k])
    for k in ("BCLK", "LRCL"):
        s.wire([(px, ys[k]), (625, ys[k])], cols[k])
        s.resistor(625, ys[k], 715, ys[k], "", color=cols[k])
        s.wire([(715, ys[k]), (1250, ys[k])], cols[k])
    s.text(670, ys["3V"] - 14, "33 Ω on BCLK and WS: fit only if needed",
           size=11.5, anchor="middle")
    s.dot(760, ys["GND"], GND)
    s.wire([(760, ys["GND"]), (760, ys["G2"]), (1250, ys["G2"])], GND)
    s.dot(830, ys["DOUT"], DATA)
    s.resistor(830, ys["DOUT"], 830, ys["DOUT"] + 70, "100 kΩ", color=DATA,
               lside="left")
    s.gnd(830, ys["DOUT"] + 70)
    # strain relief + cable
    s.rect(872, 285, 16, 180, fill="#bbb", stroke="#777", rx=3)
    s.text(880, 486, "strain relief", size=11, anchor="middle")
    s.text(940, 280, "mic cable", size=12, anchor="middle", weight="bold")
    # glasses mount
    s.text(1130, 120, "Glasses mount (left temple)", size=13.5,
           anchor="middle", weight="bold")
    f = mic_board(s, 1030, 160, "FRONT mic", "SEL strapped to GND here",
                  w=210)
    r = mic_board(s, 1030, 540, "REAR mic", "SEL strapped to 3.3V here",
                  pins_on="top", w=210)
    m = {"3V": "3V", "GND": "GND", "BCLK": "BCLK", "LRCL": "LRCL",
         "DOUT": "DOUT"}
    for k in m:
        bus_drop(s, f[k], ys[k], cols[k])
        bus_drop(s, r[k], ys[k], cols[k])
    bus_drop(s, f["SEL"], ys["GND"], GND)
    bus_drop(s, r["SEL"], ys["3V"], V33)
    s.dot(1250, ys["GND"], GND)
    s.dot(1250, ys["G2"], GND)
    s.wire([(1250, ys["GND"]), (1250, ys["G2"])], GND)
    # slider
    s.pin(px, 640, "pin 24 · A10", "right", WIPER)
    slider(s, px, ty, 640, 570, 700, 690, 640)
    s.text(712, 722, "panel-mounted, reachable", size=11, color="#555")
    # output
    s.pin(px, 770, "jack · HP_R", "right", AUDR)
    s.pin(px, 800, "jack · HP_VGND", "right", VGND)
    s.wire([(px, 770), (640, 770)], AUDR)
    s.wire([(px, 800), (640, 800)], VGND, width=3)
    s.box(640, 750, 200, 70, "L-pad", "#fff",
          sub="secured inside; re-measured", sub_size=11)
    s.wire([(840, 770), (1010, 770)], AUDR)
    s.wire([(840, 800), (1010, 800)], VGND, width=3)
    s.rect(872, 758, 16, 54, fill="#bbb", stroke="#777", rx=3)
    s.box(1010, 740, 100, 90, "socket", "#f0f0f0", sub="end",
          sub_at="bottom")
    s.box(1130, 740, 140, 90, "Right EarPod", F_PART,
          sub=["unplug here =", "output disconnect"], sub_size=11)
    s.legend(40, 380, [
        (V33, "3.3 V"), (GND, "GND (two conductors)"), (BCLK, "BCLK"),
        (WS, "WS"), (DATA, "DATA"), (WIPER, "slider wiper"),
        (AUDR, "right audio"), (VGND, "HP_VGND return"), (USB, "USB"),
    ], cols=1, colw=220)
    y = s.note(40, 900, 600, "Build it", [
        "1. Stack Teensy #2 on adaptor #2 exactly as in W0. Leave the Phase 1 "
        "bench rig assembled.",
        "2. Mic cable, 6 conductors in this order: 3.3V · GND · BCLK · GND · "
        "WS · DATA. The extra GND sits beside BCLK and joins GND at both "
        "ends. SEL is strapped on each mic board, so it isn't in the cable.",
        "3. Start short. Add the 33 Ω series resistors at pins 4 and 3 only "
        "if the long cable shows a corrupt or missing channel.",
        "4. Build a new L-pad lead for this adaptor and these EarPods "
        "(W3), and fix it inside the pod so the earpiece always goes through "
        "it.",
    ])
    s.note(660, 900, 600, "Before the self-fit", [
        "• Flex the cable at its full wearable length while watching the W2 "
        "channel meters.",
        "• Repeat the Phase 1 checks (W6–W9) on the assembled pod under "
        "battery power.",
        "• Some power banks switch off at low current. If the pod dies "
        "after a few seconds, try another bank.",
    ], kind="check")
    return s


@diagram
def p2_02_ble_sd():
    s = Svg("p2-02-ble-sd", 1000, 680,
            "Phase 2 · N2 — Optional BLE presets and microSD logging",
            "Bluefruit LE UART Friend on Serial7 (pins 28/29, on the "
            "overhang). microSD uses the Teensy 4.1's own slot.")
    s.box(40, 110, 290, 380, "Teensy 4.1 + Rev D", F_TEENSY, sub_at="bottom",
          sub=["microSD: use the Teensy 4.1's", "built-in card slot (SDIO).",
               "No wiring. Leave the adaptor's", "SD socket empty."])
    s.pin(330, 160, "3.3V", "right", V33)
    s.pin(330, 200, "GND", "right", GND)
    s.pin(330, 280, "pin 29 · TX7", "right", UART)
    s.pin(330, 320, "pin 28 · RX7", "right", UART)
    s.box(640, 110, 300, 380, "Bluefruit LE UART Friend", F_PART,
          sub_at="bottom", sub=["mode switch → UART (data)",
                                "DFU, MOD: leave unconnected"])
    for y, lab, c in ((160, "VIN", V33), (200, "GND", GND),
                      (280, "RXI", UART), (320, "TXO", UART),
                      (380, "CTS", GND), (420, "RTS (not connected)", "#999")):
        s.pin(640, y, lab, "left", c)
    s.wire([(330, 160), (640, 160)], V33)
    s.wire([(330, 200), (640, 200)], GND)
    s.wire([(330, 280), (640, 280)], UART, arrow=True)
    s.wire([(640, 320), (330, 320)], UART, arrow=True, dash="9 5")
    s.text(485, 272, "Teensy TX → module RX", size=11.5, anchor="middle")
    s.text(485, 342, "module TX → Teensy RX", size=11.5, anchor="middle")
    s.wire([(640, 380), (580, 380), (580, 400)], GND)
    s.gnd(580, 400)
    s.text(570, 430, "CTS low = module may send", size=11, anchor="end",
           color="#555")
    s.note(40, 530, 440, "Why Serial7", [
        "Serial2 (7/8) and Serial5 (20/21) collide with the audio adaptor. "
        "Serial6 uses pin 24, the slider. Serial7 (28/29) is free and "
        "reachable on the overhang.",
    ])
    s.note(500, 530, 460, "Rules that still apply", [
        "• BLE and SD writes run in loop(), never in the audio update.",
        "• BLE selects bounded presets only. It never unmutes, and it never "
        "raises the limiter ceiling.",
        "• Repeat the one-hour soak with BLE and logging active.",
    ], kind="check")
    return s


@diagram
def p2_03_reference_mic():
    s = Svg("p2-03-reference-mic", 1000, 570,
            "Phase 2 stretch · N3 — Right-side electret reference mic",
            "Goes into the audio adaptor's mic input (SGTL5000, read on I²S1). "
            "Used for control only, never mixed into playback.")
    s.box(40, 120, 280, 260, "Rev D audio adaptor", F_ADAPT, sub_at="bottom",
          sub=["firmware: AudioInputI2S", "(I²S1) alongside I²S2"])
    s.pin(320, 200, "MIC pad", "right", ELEC)
    s.pin(320, 280, "GND pad", "right", GND)
    s.rect(430, 176, 290, 128, fill="none", stroke="#888", dash="5 4", rx=40,
           sw=2)
    s.text(575, 330, "shielded cable to the right side of the head",
           size=11.5, anchor="middle", color="#555")
    s.wire([(320, 200), (790, 200)], ELEC)
    s.wire([(320, 280), (790, 280)], "#777", width=3)
    s.text(575, 192, "centre conductor", size=11.5, anchor="middle")
    s.text(575, 272, "shield = return", size=11.5, anchor="middle")
    s.circle(845, 240, 52, fill="#ddd")
    s.circle(845, 240, 34, fill="#bbb", stroke="#666")
    s.pin(793, 200, "", "left", ELEC)
    s.pin(793, 280, "", "left", "#777")
    s.text(905, 200, "+ / output", size=11.5)
    s.text(905, 286, "− / case", size=11.5)
    s.text(845, 320, "electret capsule", size=12, anchor="middle")
    s.note(40, 420, 440, "Wire it", [
        "1. Identify the capsule's case terminal with the meter (continuity "
        "to the metal can). That's the return.",
        "2. Centre conductor → MIC pad. Shield → the adaptor GND pad.",
        "3. Mount it on the right side, away from the EarPod.",
    ])
    s.note(500, 420, 460, "Check before use", [
        "• Confirm on the Rev D schematic that the board provides mic bias "
        "on the MIC pad before adding any bias resistor.",
        "• Calibrate both sides against the same source, then check timing "
        "across restarts and long captures (plan, smart routing).",
    ], kind="check")
    return s


# ---------------------------------------------------------------------------
# Phase 3 — tethered glasses
# ---------------------------------------------------------------------------

@diagram
def p3_01_tethered():
    s = Svg("p3-01-tethered", 1200, 1080,
            "Phase 3 · G1 — Tethered glasses (mics and output on the frame, "
            "processor in the pod)",
            "Top view, wearer facing up. Wearer's left is on the left. The "
            "pod electronics are unchanged from Phase 2.")
    s.ellipse(600, 470, 250, 290, fill="#fbf3ee", stroke="#c9a38c",
              dash="6 5")
    s.text(600, 470, "head", size=13, anchor="middle", color="#b08870")
    s.rect(330, 160, 540, 14, fill="#333", stroke="#333", rx=4)
    for x in (340, 860):
        s.circle(x, 182, 7, fill="#999")
    s.rect(324, 186, 12, 420, fill="#555", stroke="#333", rx=3)
    s.rect(864, 186, 12, 420, fill="#555", stroke="#333", rx=3)
    s.ellipse(318, 520, 16, 34, fill="#f2d9c9", stroke="#b08870")
    s.ellipse(882, 520, 16, 34, fill="#f2d9c9", stroke="#b08870")
    # left mics
    s.rect(282, 215, 36, 72, fill=F_MIC, stroke="#333", rx=3)
    s.circle(300, 232, 4, fill="#222")
    s.circle(300, 270, 4, fill="#222")
    s.text(272, 236, "FRONT port", size=11.5, anchor="end")
    s.text(272, 274, "REAR port", size=11.5, anchor="end")
    s.text(272, 300, "10–15 mm apart, record it", size=11, anchor="end",
           color="#555")
    # left cable
    s.wire([(300, 287), (300, 620), (300, 900), (480, 900)], "#444", width=5)
    s.lines(60, 700, ["LEFT cable: 6 conductors", "3.3V · GND · BCLK · GND ·",
                      "WS · DATA (as in N1).", "SEL strapped on each mic",
                      "board."], size=12)
    # right side
    s.rect(882, 220, 34, 30, fill="#cde", stroke="#333", rx=3)
    s.text(928, 232, "reference electret (N3)", size=11.5)
    s.text(928, 247, "control only, not played", size=11, color="#555")
    s.rect(906, 498, 30, 44, fill=F_PART, stroke="#333", rx=6)
    s.text(946, 510, "output transducer", size=11.5)
    s.text(946, 525, "EarPod, Knowles RAQ-33985", size=11, color="#555")
    s.text(946, 540, "+ open dome, or frame speaker", size=11,
           color="#555")
    s.wire([(900, 250), (900, 900), (720, 900)], "#444", width=5)
    s.text(912, 400, "cable runs along the temple,", size=11, color="#555")
    s.text(912, 415, "past the transducer", size=11, color="#555")
    s.lines(940, 700, ["RIGHT cable:", "output pair: R (after L-pad)",
                       "+ HP_VGND return", "reference: shielded pair",
                       "(centre → MIC, shield → GND)"], size=12)
    s.box(480, 850, 240, 110, "Neck pod (N1)", F_TEENSY,
          sub=["I²S2 mic bus · slider", "L-pad re-measured for the",
               "selected output · MIC input"])
    s.note(40, 980 - 15, 1120, None, [
        "Keep the L-pad in the pod so the earpiece always includes it. "
        "Any wire that crosses a hinge (for example, parts on the front "
        "frame) needs a service loop. Check the mic channels while flexing, "
        "then again after 1,000 hinge cycles. Check feedback as a hand approaches each "
        "temple. Re-run the Phase 1 bench checks and the self-fit for the "
        "selected output.",
    ], kind="check")
    return s


# ---------------------------------------------------------------------------
# Phase 4 — dev-kit power measurement (provisional)
# ---------------------------------------------------------------------------

@diagram
def p4_01_devkit_power():
    s = Svg("p4-01-devkit-power", 1120, 600,
            "Phase 4 · D1 — Measure a candidate low-power dev kit "
            "(provisional)",
            "The chip isn't chosen yet (nRF5340, Alif or Ambiq), so pins "
            "depend on the kit. This shows only how the measurement is wired.")
    s.box(40, 150, 210, 110, "Bench supply", F_PART,
          sub=["or the planned cell,", "at battery voltage"])
    s.box(330, 150, 220, 110, "Current meter", F_PART,
          sub=["power profiler or", "ammeter, in series with +"])
    s.box(630, 120, 260, 280, "Dev kit", F_FIXT,
          sub=["power through its", "current-measurement header,",
               "not USB", "", "radio ON for the", "representative workload"])
    s.box(960, 120, 140, 90, "Digital mic(s)", F_MIC, sub="I²S or PDM")
    s.box(960, 260, 140, 110, "Amp + output", F_PART,
          sub=["Phase 3 transducer", "+ its attenuator"])
    s.wire([(250, 190), (330, 190)], V33, width=3)
    s.wire([(550, 190), (630, 190)], V33, width=3)
    s.text(290, 182, "+", size=14, anchor="middle", weight="bold")
    s.text(590, 182, "+", size=14, anchor="middle", weight="bold")
    s.wire([(145, 260), (145, 340), (630, 340)], GND, width=3)
    s.text(380, 332, "− return goes straight to the kit", size=11.5,
           anchor="middle")
    s.wire([(890, 165), (960, 165)], DATA, width=3)
    s.wire([(890, 315), (960, 315)], AUDR, width=3)
    s.box(630, 450, 260, 90, "Computer", F_PC,
          sub=["load the replay recordings", "log current vs time"])
    s.wire([(760, 400), (760, 450)], USB, width=3)
    s.text(770, 430, "debug / UART", size=11.5, color="#555")
    s.note(40, 450, 540, "Watch out", [
        "• A USB cable to the kit can power it around the meter. Use the "
        "kit's measurement header or a USB isolator, and check that the "
        "reading drops to zero when you open the meter path.",
        "• Measure with mics, driver and radio all active (plan Phase 4).",
    ], kind="warn")
    return s


# ---------------------------------------------------------------------------
# Smart-glasses track (stock frames: test setups, no circuit changes)
# ---------------------------------------------------------------------------

def glasses_top(s, cx, y, w=300, temple=230, label=None):
    s.rect(cx - w / 2, y, w, 12, fill="#333", stroke="#333", rx=4)
    s.rect(cx - w / 2 - 6, y + 12, 10, temple, fill="#555", stroke="#333",
           rx=3)
    s.rect(cx + w / 2 - 4, y + 12, 10, temple, fill="#555", stroke="#333",
           rx=3)
    if label:
        s.text(cx, y - 12, label, size=12.5, anchor="middle", weight="bold")
    return cx - w / 2 - 1, cx + w / 2 + 1


@diagram
def sg_01_capture():
    s = Svg("sg-01-capture", 1000, 590,
            "Smart glasses · S2.1 — Prove which channel is the left mic",
            "Stock frame on a stand, outputs muted. One small speaker, same "
            "distance and level, one port at a time.")
    lx, rx = glasses_top(s, 560, 170, label="glasses (top view), off-head")
    for k, py in enumerate((210, 290)):
        s.circle(lx - 8, py, 6, fill="#fff", stroke="#d62728", sw=2.5)
        s.text(lx + 16, py + 4, f"port {'AB'[k]}?", size=11.5)
    s.speaker(180, 210, "right", ["small speaker", "fixed distance d",
                                  "(record it)"])
    s.wire([(212, 210), (lx - 18, 210)], ACOU, dash="6 5", arrow=True)
    s.text(320, 200, "d", size=12, anchor="middle")
    s.text(lx + 16, 330, "left temple: find the ports on", size=11,
           color="#555")
    s.text(lx + 16, 345, "your unit (positions vary)", size=11,
           color="#555")
    s.box(760, 140, 210, 130, "Phone or computer", F_PC,
          sub=["Halo: BLE PCM capture", "16 kHz, 16-bit, 2-ch", "AEC and "
               "voice filter OFF"])
    s.wire([(rx + 8, 220), (760, 220)], "#4c6ef5", width=2.5, dash="3 5")
    s.text(740, 240, "BLE", size=11.5, anchor="middle", color="#4c6ef5")
    s.note(40, 420, 920, "Runs (save each interleaved recording)", [
        "1. Speaker at port A, then port B. Same distance and level.",
        "2. Repeat in reverse order, then again after a restart.",
        "3. Save per-channel levels, waveforms and a labelled photo. Look "
        "for duplicate streams, automatic gain changes, zero-filled slots "
        "and channel swaps.",
        "RV101 / Prism: same layout. Only the capture path changes (see "
        "the prototype plan).",
    ])
    return s


@diagram
def sg_02_output():
    s = Svg("sg-02-output", 1000, 650,
            "Smart glasses · S2.2 — Output identity, off-head",
            "Low-level left-only and right-only indicators. Halo: compare "
            "temple vibration. Air-conduction frames: EARS instead.")
    lx, rx = glasses_top(s, 450, 170, label="Halo on a stand, off-head")
    for x, lab, a, dx in ((lx, "L pickup", "end", -20),
                          (rx, "R pickup", "start", 20)):
        s.rect(x - 12, 330, 24, 18, fill="#e8c26a", stroke="#333", rx=3)
        s.text(x + dx, 344, lab, size=11.5, anchor=a)
    s.box(700, 300, 240, 110, "2-ch USB audio interface", F_PC,
          sub=["ch 1 = L pickup", "ch 2 = R pickup", "→ computer"])
    s.wire([(lx, 348), (lx, 450), (720, 450), (720, 410)], "#c08a1e",
           width=2.5)
    s.wire([(rx, 348), (rx, 430), (760, 430), (760, 410)], "#c08a1e",
           width=2.5)
    s.text(560, 470, "contact (piezo) pickups, same clamp and position "
           "each time", size=11.5, anchor="middle")
    s.note(40, 510, 920, None, [
        "Send interleaved stereo with a zero LEFT slot (a mono write can "
        "drive both amplifiers). Keep a separate airborne-leakage trace "
        "with a mic or EARS near the frame. Record the cross-coupling and "
        "which side is energised. Then repeat while capturing (duplex).",
    ])
    return s


@diagram
def sg_03_latency():
    s = Svg("sg-03-latency", 1000, 700,
            "Smart glasses · S4 — End-to-end latency, off-head",
            "Reference mic at the left port and right-side sensor on ONE "
            "interface, so both share a clock.")
    lx, rx = glasses_top(s, 520, 170, label="frame on a stand")
    s.circle(lx - 8, 230, 6, fill="#fff", stroke="#d62728", sw=2.5)
    s.text(lx - 20, 222, "left port", size=11.5, anchor="end")
    s.rect(lx - 30, 244, 20, 30, fill="#cde", stroke="#333", rx=3)
    s.text(lx - 40, 268, "reference mic", size=11.5, anchor="end")
    s.rect(rx - 12, 330, 24, 18, fill="#e8c26a", stroke="#333", rx=3)
    s.text(rx + 18, 344, "R sensor: contact pickup (Halo)", size=11.5)
    s.text(rx + 18, 360, "or EARS right ear (air conduction)", size=11.5,
           color="#555")
    s.speaker(110, 240, "right", ["chirp speaker"])
    s.wire([(142, 236), (lx - 32, 236)], ACOU, dash="6 5", arrow=True)
    s.rect(rx - 60, 150, 14, 120, fill="#9e9e9e", stroke="#555", rx=2)
    s.text(rx - 53, 140, "shield", size=11, anchor="middle")
    s.box(420, 440, 260, 100, "2-ch USB audio interface", F_PC,
          sub=["ch 1 = reference mic", "ch 2 = right sensor",
               "single device = common clock"])
    s.wire([(lx - 20, 274), (lx - 20, 490), (420, 490)], "#4c6ef5",
           width=2.5)
    s.wire([(rx, 348), (rx, 490), (680, 490)], "#c08a1e", width=2.5)
    s.note(40, 580, 920, None, [
        "Characterise the pickup and interface delay first (tap both "
        "sensors together). Record muted and routed runs, correct the "
        "source-to-input distance, correlate arrivals and report the range "
        "across restarts. Target ≤3 ms, provisional ≤5 ms.",
    ])
    return s


@diagram
def sg_04_halo_bound():
    s = Svg("sg-04-halo-bound", 1060, 720,
            "Smart glasses · S4 — Bounding Halo's bone-conduction output "
            "alone",
            "Left: loudness match by ear (steps 1–2). Right: electrical "
            "linearity, off-head (steps 3 and 5).")
    s.text(260, 110, "Steps 1–2: loudness match (worn)", size=14,
           anchor="middle", weight="bold")
    cx, cy = 260, 260
    s.circle(cx, cy, 62, fill="#f2d9c9")
    s.poly([(cx - 12, cy - 60), (cx, cy - 82), (cx + 12, cy - 60)],
           fill="#f2d9c9")
    s.rect(cx - 80, cy - 40, 12, 90, fill="#555", stroke="#333", rx=3)
    s.rect(cx + 68, cy - 40, 12, 90, fill="#555", stroke="#333", rx=3)
    s.text(cx + 92, cy - 30, "Halo, worn normally", size=11.5)
    s.rect(cx + 58, cy + 8, 18, 24, fill="#fff", stroke="#333", rx=7)
    s.text(cx + 92, cy + 26, "right EarPod + L-pad", size=11.5)
    s.text(cx + 92, cy + 41, "(Phase 1 rig, EARS-measured", size=11,
           color="#555")
    s.text(cx + 92, cy + 56, "at 60–65 dB SPL in step 1)", size=11,
           color="#555")
    s.box(70, 400, 380, 90, "Computer", F_PC,
          sub=["alternates: EarPod reference tone (Teensy)",
               "↔ Halo right-slot tone (BLE), same frequency"])
    s.text(830, 110, "Steps 3 and 5: electrical linearity (off-head)",
           size=14, anchor="middle", weight="bold")
    s.rect(600, 170, 220, 160, fill="#e3efe0", stroke="#333")
    s.text(710, 195, "Halo board", size=13, anchor="middle", weight="bold")
    s.box(630, 220, 110, 70, "class-D amp", "#fff", sub="(likely bridged)",
          sub_size=10.5, title_size=12)
    s.rect(880, 210, 70, 90, fill=F_PART, stroke="#333", rx=6)
    s.text(915, 320, "right transducer", size=11.5, anchor="middle")
    s.wire([(740, 240), (880, 240)], AUDR, width=3)
    s.wire([(740, 275), (880, 275)], AUDR, width=3, dash="7 4")
    s.dot(840, 240, AUDR)
    s.dot(840, 275, AUDR)
    s.wire([(840, 240), (840, 205), (1000, 205), (1000, 380)], "#333")
    s.wire([(840, 275), (860, 275), (860, 395), (960, 395)], "#333")
    s.rect(940, 380, 100, 80, fill="#ffe066", stroke="#333", rx=8)
    s.text(990, 415, "true-RMS", size=12, anchor="middle", weight="bold")
    s.text(990, 432, "meter, AC V", size=12, anchor="middle")
    s.text(990, 449, "battery powered", size=10.5, anchor="middle")
    s.note(560, 490, 470, "Never ground either speaker lead", [
        "A bridged class-D output has no ground side. Scope probe grounds "
        "are tied together and to mains earth, so a ground clip on either "
        "terminal can short the output through the scope, a second probe "
        "or a USB charger. Use a battery-powered meter across the two "
        "terminals, or two probe tips in A−B mode with the ground clip on "
        "board ground only.",
        "The meter also sees some switching residue. Step 3 needs only the "
        "trend: a rise in step with digital level until the amp clips.",
    ], kind="warn")
    s.note(40, 530, 480, "Notes", [
        "• Reaching the transducer means opening the frame. Do it only on "
        "a unit you accept risking.",
        "• Tones at 250, 500, 1k, 2k and 4 kHz. Three or more matches per "
        "frequency, reseating Halo each time.",
        "• Limiter target ≤80 dB SPL-equivalent at the most sensitive "
        "frequency, and no louder than stock maximum (step 5).",
    ])
    return s


def main():
    for fn in DIAGRAMS:
        path = fn().save(OUT)
        print(os.path.relpath(path))


if __name__ == "__main__":
    main()
