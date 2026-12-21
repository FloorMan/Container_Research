"""Graphical board (Tkinter, standard library only).

* ``BoardCanvas`` draws a JSON snapshot (the same snapshots the text board and replay use) as a
  colourful table: supply, player boards (harbor + factory districts, warehouses, factories,
  storage lots), ships, Container Island with a scoring area per player, the Off-Shore Bank, money
  cards, bluff cards, loans and scoring cards.
* ``ReplayWindow`` steps through frames (a saved JSON log, turn by turn, or a freshly played bot
  game, action by action) with playback controls.
* ``TutorialWindow`` runs the tutorial (docs/tutorial/tutorial_steps.json) with textbox popups and
  clickable moves. The engine runs in a worker thread; every question it asks is a request
  posted to the Tk main loop.
* ``Launcher`` is a small start menu (``python -m container_sim gui``).
"""

from __future__ import annotations

import bisect
import json
import math
import queue
import re
import threading
import time
import traceback
from typing import Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import model as M
from .engine import Game, snapshot
from .model import COLOUR_NAMES, FACTORY_COST, SCORING_CARDS, TWO_VALUE, WAREHOUSE_COST
from .render import describe_event

# ------------------------------------------------------------------ palette

W, H = 1600, 900  # logical canvas size; everything is scaled to the window

CONTAINER = {"blue": "#3B82D6", "white": "#F4F4EF", "yellow": "#F6C934", "red": "#E2483D", "green": "#3DAA4E"}
CONTAINER_DARK = {"blue": "#1F57A0", "white": "#9A9A92", "yellow": "#B88D0E", "red": "#9C2018", "green": "#1F7130"}
PLAYER_COLOURS = ["#F28C28", "#8E5CC4", "#17A2A0", "#E2669A", "#3E444C"]
MONEY = {1: "#D9C97E", 2: "#EE9A86", 5: "#7DC982", 10: "#62AEE8", 20: "#B9A2E0", 0: "#A7A7A7"}
DENOMS = [1, 2, 5, 10, 20]

OCEAN = "#2E86C1"
OCEAN_DEEP = "#21679A"
WAVE = "#5DADE2"
LIME = "#A4CF3C"
LIME_DARK = "#6E9A1E"
PANEL = "#F7F9F4"
HARBOR_BG = "#E3ECF3"
FACTORY_BG = "#EAF3E0"
TEAL = "#1FA99A"
ROAD = "#B9A89A"
GOLD = "#FFD21F"
INK = "#1E2A36"
ISLAND = "#8FCB55"
ISLAND_DARK = "#5E9B2E"
SAND = "#F1DFA6"
BANK_BLUE = "#2D7FC1"
PAPER = "#FFFDF5"

ROMAN = ["I", "II", "III"]

# Player-board slots (x, y) on the 1600x900 table, clockwise from top-left.
BOARD_W, BOARD_H = 360, 270
SLOT = {"A": (10, 82), "B": (1230, 82), "C": (1230, 362), "D": (620, 622), "E": (10, 362)}
SLOTS_FOR = {3: "ABD", 4: "ABCE", 5: "ABCDE"}
OCEAN_SPOTS = [(402, 640), (996, 640), (996, 730), (402, 730), (402, 820)]
HEX_CENTRES = {
    3: [(568, 226), (692, 226), (630, 352)],
    4: [(568, 226), (692, 226), (692, 352), (568, 352)],
    5: [(506, 226), (630, 226), (754, 226), (692, 352), (568, 352)],
}
HEX_R = 66


def darken(hex_colour: str, f: float = 0.7) -> str:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (int(r * f), int(g * f), int(b * f))


def lighten(hex_colour: str, f: float = 0.5) -> str:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (int(r + (255 - r) * f), int(g + (255 - g) * f), int(b + (255 - b) * f))


def card_label(v: int) -> str:
    return "10/5" if v == TWO_VALUE else str(v)


def seat_names(n: int, bots=None) -> list:
    return [f"P{i}" + (f" {bots[i]}" if bots else "") for i in range(n)]


def name_players(text: str, names: list) -> str:
    """Replace P0, P1, ... in an event line by display names."""
    return re.sub(r"\bP(\d)\b", lambda m: names[int(m.group(1))] if int(m.group(1)) < len(names) else m.group(0), text)


# ------------------------------------------------------------------ board canvas

class BoardCanvas(tk.Canvas):
    """Draws a snapshot on a 1600x900 logical table scaled to the widget."""

    def __init__(self, master, **kw):
        super().__init__(master, background=OCEAN_DEEP, highlightthickness=0, **kw)
        self.snap = None
        self.opts: dict = {}
        self.k, self.ox, self.oy = 1.0, 0.0, 0.0
        self.rects: dict = {}
        self.after_redraw = []  # callbacks (e.g. reposition popups)
        self.zoom = 1.0  # on top of fitting the table to the widget; >1 shows part of it
        self.focus_pt = (W / 2, H / 2)  # logical point kept at the view centre when zoomed in
        self.k0, self.ox0, self.oy0 = 1.0, 0.0, 0.0  # the fitted (unzoomed) scale and offsets
        self._drag = None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._drag_start)
        self.bind("<B1-Motion>", self._drag_move)
        self.bind("<MouseWheel>", self._wheel_pan)
        self.bind("<Shift-MouseWheel>", lambda e: self._wheel_pan(e, horizontal=True))

    # ---- zoom and pan
    @staticmethod
    def _clamp(off: float, lo: float) -> float:
        """Offset for one axis: centred if the table is narrower than the view, else within [lo, 0]."""
        return lo / 2 if lo >= 0 else max(lo, min(0.0, off))

    def set_zoom(self, z: float, at=None) -> None:
        """Zoom the table (z >= 1); ``at`` is a pixel point that stays put (default: the view centre)."""
        z = max(1.0, z)
        if at is None:
            lx, ly = self.focus_pt
            self.zoom = z
        else:
            px, py = at
            lx, ly = (px - self.ox) / self.k, (py - self.oy) / self.k
            self.zoom = z
            w, h = max(self.winfo_width(), 50), max(self.winfo_height(), 50)
            k = self.k0 * z
            lx, ly = lx + (w / 2 - px) / k, ly + (h / 2 - py) / k
        self.focus_pt = (lx, ly)
        self.redraw()

    def _pan(self, dx_px: float, dy_px: float) -> None:
        if self.zoom <= 1.0:
            return
        lx, ly = self.focus_pt
        self.focus_pt = (lx - dx_px / self.k, ly - dy_px / self.k)
        self.redraw()

    def _drag_start(self, e):
        self._drag = (e.x, e.y)

    def _drag_move(self, e):
        if self._drag is not None:
            dx, dy = e.x - self._drag[0], e.y - self._drag[1]
            self._drag = (e.x, e.y)
            self._pan(dx, dy)

    def _wheel_pan(self, e, horizontal=False):
        if e.state & 0x4:  # Ctrl+wheel / pinch: the window zooms
            return
        step = -_wheel_steps(e) * 60
        self._pan(step, 0) if horizontal else self._pan(0, step)

    # ---- public
    def show(self, snap: dict, **opts) -> None:
        """opts: names, bots, cards (list of card indices), show_cards (list of bool), colours,
        highlight (set of area keys), recent (list of str), title, scores, ruleset, hide_events,
        popup_space (reserve the lower-left area for a popup)."""
        self.snap, self.opts = snap, opts
        self.redraw()

    def to_px(self, x: float, y: float) -> tuple:
        return self.ox + x * self.k, self.oy + y * self.k

    # ---- primitives (logical coordinates)
    def X(self, x):
        return self.ox + x * self.k

    def Y(self, y):
        return self.oy + y * self.k

    def font(self, size, bold=False, family="Segoe UI"):
        px = max(6, int(round(size * self.k)))
        return (family, -px, "bold") if bold else (family, -px)

    def rect(self, x0, y0, x1, y1, **kw):
        if "width" in kw:
            kw["width"] = max(1, kw["width"] * self.k)
        return self.create_rectangle(self.X(x0), self.Y(y0), self.X(x1), self.Y(y1), **kw)

    def rrect(self, x0, y0, x1, y1, r=8, **kw):
        r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1,
               x0, y1 - r, x0, y0 + r, x0, y0]
        return self.poly(pts, smooth=True, **kw)

    def poly(self, pts, **kw):
        if "width" in kw:
            kw["width"] = max(1, kw["width"] * self.k)
        flat = []
        for i in range(0, len(pts), 2):
            flat += [self.X(pts[i]), self.Y(pts[i + 1])]
        return self.create_polygon(*flat, **kw)

    def line(self, pts, **kw):
        if "width" in kw:
            kw["width"] = max(1, kw["width"] * self.k)
        flat = []
        for i in range(0, len(pts), 2):
            flat += [self.X(pts[i]), self.Y(pts[i + 1])]
        return self.create_line(*flat, **kw)

    def oval(self, x0, y0, x1, y1, **kw):
        if "width" in kw:
            kw["width"] = max(1, kw["width"] * self.k)
        return self.create_oval(self.X(x0), self.Y(y0), self.X(x1), self.Y(y1), **kw)

    def text(self, x, y, s, size=11, bold=False, fill=INK, anchor="center", width=None, **kw):
        if width is not None:
            kw["width"] = width * self.k
        return self.create_text(self.X(x), self.Y(y), text=s, font=self.font(size, bold), fill=fill, anchor=anchor, **kw)

    # ---- pieces
    def container(self, x, y, w, h, colour: str):
        fill, dark = CONTAINER[colour], CONTAINER_DARK[colour]
        self.rect(x, y, x + w, y + h, fill=fill, outline=dark, width=1)
        if w * self.k >= 10:
            for i in range(1, 4):
                xx = x + w * i / 4
                self.line([xx, y + h * 0.18, xx, y + h * 0.82], fill=dark, width=1)
        self.line([x + 1, y + 1, x + w - 1, y + 1], fill=lighten(fill, 0.45), width=1)

    def factory_icon(self, x, y, w, h, colour: str, ghost=False):
        fill = CONTAINER[colour] if not ghost else ""
        dark = darken(CONTAINER_DARK[colour], 0.8) if not ghost else "#A9B59A"
        pts = [x, y + h, x, y + h * 0.42, x + w * 0.25, y + h * 0.25, x + w * 0.25, y + h * 0.42,
               x + w * 0.5, y + h * 0.25, x + w * 0.5, y + h * 0.42, x + w * 0.72, y + h * 0.25,
               x + w * 0.72, y, x + w * 0.88, y, x + w * 0.88, y + h * 0.42, x + w, y + h * 0.42, x + w, y + h]
        self.poly(pts, fill=fill, outline=dark, width=1.5 if not ghost else 1, dash=() if not ghost else (2, 2))
        if not ghost:
            for i in range(3):
                wx = x + w * (0.14 + i * 0.27)
                self.rect(wx, y + h * 0.6, wx + w * 0.14, y + h * 0.8, fill=lighten(fill, 0.6), outline="")

    def warehouse_icon(self, x, y, w, h, ghost=False):
        fill = "#4F565E" if not ghost else ""
        dark = "#2A2F34" if not ghost else "#9FAAB5"
        pts = [x, y + h, x, y + h * 0.35]
        teeth = 3
        for i in range(teeth):
            x0 = x + w * i / teeth
            pts += [x0 + w / teeth * 0.5, y, x0 + w / teeth, y + h * 0.35]
        pts += [x + w, y + h]
        self.poly(pts, fill=fill, outline=dark, width=1, dash=() if not ghost else (2, 2))
        if not ghost:
            for i in range(3):
                yy = y + h * (0.5 + 0.15 * i)
                self.line([x + w * 0.1, yy, x + w * 0.9, yy], fill="#8A939C", width=1)

    def money_card(self, x, y, value: int, w=13, h=19):
        fill = MONEY.get(value, "#CCCCCC")
        self.rect(x, y, x + w, y + h, fill=fill, outline=darken(fill, 0.6), width=1)
        if w * self.k >= 9:
            self.text(x + w / 2, y + h / 2, f"${value}" if value else "$0", size=max(5.5, w * 0.42), bold=True,
                      fill=darken(fill, 0.35))

    def loan_card(self, x, y, w=14, h=19):
        self.rect(x, y, x + w, y + h, fill="#EFE6C6", outline="#8C7A45", width=1)
        self.text(x + w / 2, y + h / 2, "L", size=w * 0.55, bold=True, fill="#7A5C14")

    def ship(self, x, y, w, h, pc, cargo: list, label: str = ""):
        dark = darken(pc, 0.6)
        hull = [x, y + h * 0.45, x + w * 0.93, y + h * 0.45, x + w, y + h * 0.28, x + w * 0.9, y + h,
                x + w * 0.07, y + h]
        self.poly(hull, fill=pc, outline=dark, width=1.5)
        self.line([x + w * 0.04, y + h * 0.82, x + w * 0.93, y + h * 0.82], fill=dark, width=1)
        self.rect(x + w * 0.03, y + h * 0.02, x + w * 0.17, y + h * 0.45, fill="#F5F5F5", outline=dark, width=1)
        self.rect(x + w * 0.05, y + h * 0.1, x + w * 0.15, y + h * 0.2, fill="#7FB3D5", outline="")
        cols = [COLOUR_NAMES[c] for c in range(len(cargo)) for _ in range(cargo[c])]
        slot_w = w * 0.70 / M.SHIP_CAPACITY
        for i in range(M.SHIP_CAPACITY):
            sx = x + w * 0.19 + i * slot_w
            if i < len(cols):
                self.container(sx + 0.5, y + h * 0.06, slot_w - 1, h * 0.39, cols[i])
            else:
                self.rect(sx + 0.5, y + h * 0.33, sx + slot_w - 0.5, y + h * 0.45, fill=lighten(pc, 0.5), outline="")
        if label:
            self.text(x + w * 0.5, y + h * 0.66, label, size=max(6, h * 0.28), bold=True, fill="white")

    def hexagon(self, cx, cy, r, **kw):
        pts = []
        for i in range(6):
            a = math.radians(60 * i - 90)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
        return self.poly(pts, **kw)

    def container_grid(self, x0, y0, x1, y1, colours: list, cw=14, ch=10):
        """Draw containers packed into a box; shrink if needed."""
        n = len(colours)
        if not n:
            return
        bw, bh = x1 - x0, y1 - y0
        while True:
            per_row = max(1, int((bw + 2) // (cw + 2)))
            rows = math.ceil(n / per_row)
            if rows * (ch + 2) <= bh + 2 or cw <= 5:
                break
            cw, ch = cw * 0.85, ch * 0.85
        for i, c in enumerate(colours):
            r, q = divmod(i, per_row)
            self.container(x0 + q * (cw + 2), y1 - (r + 1) * (ch + 2) + 2, cw, ch, c)

    # ---- the table
    def redraw(self) -> None:
        self.delete("all")
        w, h = max(self.winfo_width(), 50), max(self.winfo_height(), 50)
        self.k0 = min(w / W, h / H)
        self.ox0, self.oy0 = (w - W * self.k0) / 2, (h - H * self.k0) / 2
        self.k = self.k0 * self.zoom
        self.ox, self.oy = self.ox0, self.oy0
        if self.zoom > 1.0:  # centre on focus_pt, but never scroll past the table's edges
            lx, ly = self.focus_pt
            self.ox = self._clamp(w / 2 - lx * self.k, w - W * self.k)
            self.oy = self._clamp(h / 2 - ly * self.k, h - H * self.k)
            self.focus_pt = ((w / 2 - self.ox) / self.k, (h / 2 - self.oy) / self.k)
        self.rects = {}
        self.create_rectangle(0, 0, w, h, fill=OCEAN_DEEP, outline="")
        self.rect(0, 0, W, H, fill=OCEAN, outline="")
        self._waves()
        if self.snap is None:
            self.text(W / 2, H / 2, "No game loaded", size=30, bold=True, fill="white")
            return
        s, o = self.snap, self.opts
        n = len(s["players"])
        self.n = n
        self.names = o.get("names") or seat_names(n)
        self.colours = o.get("colours") or PLAYER_COLOURS[:n]
        cards = o.get("cards")
        show_cards = o.get("show_cards") or [bool(cards)] * n
        self.cards = [cards[i] if cards and show_cards[i] else None for i in range(n)]
        self._supply(s)
        self._island(s)
        self._bank(s)
        slots = SLOTS_FOR.get(n, "ABCDE")
        used = set()
        for i, p in enumerate(s["players"]):
            bx, by = SLOT[slots[i]]
            used.add(slots[i])
            self._player_board(i, p, bx, by, s)
        for key in "ABCDE":
            if key not in used:
                self._empty_slot(*SLOT[key])
        self._ships(s, slots)
        if not o.get("hide_events"):
            self._recent(o.get("recent") or [])
        self._scoreboard(s)
        if o.get("scores"):
            self._final_scores(o["scores"])
        self._highlight(o.get("highlight") or set())
        for cb in self.after_redraw:
            cb()

    def _waves(self):
        for row in range(0, H, 46):
            for col in range(0, W, 70):
                x = col + (23 if (row // 46) % 2 else 0)
                self.line([x, row + 20, x + 8, row + 15, x + 16, row + 20], fill=WAVE, width=1.4, smooth=True)

    def _empty_slot(self, x, y):
        self.rrect(x + 20, y + 20, x + BOARD_W - 20, y + BOARD_H - 20, r=26, fill="", outline=WAVE, width=2, dash=(6, 6))
        self.text(x + BOARD_W / 2, y + BOARD_H / 2, "open sea", size=16, fill=WAVE, bold=True)

    # ---- supply bar
    def _supply(self, s):
        self.rect(0, 0, W, 72, fill="#1C3550", outline="")
        self.line([0, 72, W, 72], fill=GOLD, width=3)
        self.rects["supply"] = (4, 4, 1150, 70)
        self.text(16, 14, "SUPPLY", size=12, bold=True, fill=GOLD, anchor="nw")
        self.text(16, 34, "containers", size=9, fill="#C9D6E3", anchor="nw")
        x = 110
        for c, cnt in enumerate(s["supply"]):
            name = COLOUR_NAMES[c]
            for j in range(min(cnt, 4)):
                self.container(x + j * 3, 44 - j * 7, 34, 16, name)
            col = "#FF6B6B" if cnt == 0 else "white"
            self.text(x + 52, 36, f"×{cnt}", size=15, bold=True, fill=col, anchor="w")
            if cnt == 0:
                self.line([x - 2, 24, x + 42, 60], fill="#FF6B6B", width=3)
            x += 108
        x += 10
        self.text(x, 14, "FACTORIES", size=10, bold=True, fill=GOLD, anchor="nw")
        for c, cnt in enumerate(s["factories_left"]):
            fx = x + c * 44
            self.factory_icon(fx, 34, 22, 22, COLOUR_NAMES[c])
            self.text(fx + 25, 47, str(cnt), size=11, bold=True, fill="white", anchor="w")
        x += 5 * 44 + 18
        self.text(x, 14, "WAREHOUSES", size=10, bold=True, fill=GOLD, anchor="nw")
        self.warehouse_icon(x, 34, 28, 22)
        self.text(x + 34, 46, f"×{s['warehouses_left']}", size=13, bold=True, fill="white", anchor="w")
        # game status
        ex = sum(1 for v in s["supply"] if v == 0)
        title = self.opts.get("title") or ""
        self.text(W - 14, 12, f"Round {s['round']}   Turn {s['turn']}", size=14, bold=True, fill="white", anchor="ne")
        cur = s["current"]
        self.rrect(W - 300, 38, W - 14, 64, r=8, fill=self.colours[cur], outline="white", width=1.5)
        self.text(W - 157, 51, f"Now: {self.names[cur]}", size=11, bold=True, fill="white")
        warn = "#FF6B6B" if ex >= 1 else "#C9D6E3"
        self.text(W - 310, 51, f"Colours sold out: {ex}/2 (game ends at 2)", size=10, fill=warn, anchor="e")
        if title:
            self.text(W - 310, 14, title, size=11, bold=True, fill=GOLD, anchor="ne")
        if s.get("removed"):
            self.text(1150, 62, f"removed: {s['removed']}", size=9, fill="#C9D6E3", anchor="e")

    # ---- Container Island
    def _island(self, s):
        x0, y0, x1, y1 = 392, 92, 868, 600
        self.rects["island"] = (x0, y0, x1, y1)
        blob = [430, 120, 520, 98, 640, 106, 760, 96, 845, 128, 862, 240, 850, 360, 862, 470, 820, 560,
                700, 592, 560, 588, 440, 570, 400, 470, 412, 350, 398, 240]
        sand = []
        for i in range(0, len(blob), 2):
            cx, cy = 630, 345
            sand += [cx + (blob[i] - cx) * 1.03, cy + (blob[i + 1] - cy) * 1.03]
        self.poly(sand, fill=SAND, outline="", smooth=True)
        self.poly(blob, fill=ISLAND, outline=ISLAND_DARK, width=2, smooth=True)
        # sign
        self.rrect(520, 108, 740, 140, r=8, fill="#E05A47", outline="white", width=2)
        self.text(630, 124, "CONTAINER ISLAND", size=15, bold=True, fill="white")
        # palm trees and a compass for decoration
        for (px, py) in ((430, 160), (838, 165), (845, 395)):
            self.line([px, py + 18, px + 2, py], fill="#7B5A33", width=3)
            for dx, dy in ((-12, -4), (12, -4), (-8, -10), (8, -10)):
                self.line([px + 2, py, px + 2 + dx, py + dy + 6], fill="#2F7D32", width=3, smooth=True)
        self._compass(440, 410, 22)
        n = len(s["players"])
        centres = HEX_CENTRES.get(n, HEX_CENTRES[5])
        for i, p in enumerate(s["players"]):
            cx, cy = centres[i]
            self._scoring_area(i, p, cx, cy)
        # lagoon with the island docks
        self.rrect(404, 444, 856, 538, r=18, fill=OCEAN, outline=SAND, width=4)
        self.rect(404, 444, 856, 452, fill="#A0785A", outline="#6B4E35", width=1)
        for xx in range(410, 856, 91):
            self.rect(xx + 84, 452, xx + 88, 530, fill="#A0785A", outline="")
        self.text(630, 552, "island docks: deliveries are auctioned here", size=9, bold=True, fill="#2D4A1A")

    def _compass(self, cx, cy, r):
        self.oval(cx - r, cy - r, cx + r, cy + r, fill="#F8F4E3", outline=INK, width=1.5)
        self.poly([cx, cy - r * 0.9, cx + r * 0.18, cy, cx, cy + r * 0.9, cx - r * 0.18, cy], fill=INK)
        self.poly([cx - r * 0.9, cy, cx, cy - r * 0.18, cx + r * 0.9, cy, cx, cy + r * 0.18], fill="#E05A47")
        self.text(cx, cy - r - 7, "N", size=8, bold=True, fill=INK)

    def _scoring_area(self, i, p, cx, cy):
        pc = self.colours[i]
        self.hexagon(cx, cy, HEX_R, fill="#B6DE85", outline=pc, width=5)
        self.rects[(i, "island")] = (cx - HEX_R * 0.9, cy - HEX_R, cx + HEX_R * 0.9, cy + HEX_R)
        self.rrect(cx - 40, cy - HEX_R + 2, cx + 40, cy - HEX_R + 18, r=6, fill=pc, outline="")
        self.text(cx, cy - HEX_R + 10, self._short(i), size=9, bold=True, fill="white")
        isl = p["island"]
        total = sum(isl)
        card = SCORING_CARDS[self.cards[i]] if self.cards[i] is not None else None
        top = max(isl) if total else 0
        rows = [c for c in range(len(isl)) if isl[c]]
        yy = cy - 38
        for c in rows:
            cnt = isl[c]
            for j in range(min(cnt, 4)):
                self.container(cx - 42 + j * 12, yy, 11, 9, COLOUR_NAMES[c])
            label = f"×{cnt}"
            if card is not None:
                label += f" ${card_label(card[c])}"
            self.text(cx + 10, yy + 5, label, size=8, bold=True, fill=INK, anchor="w")
            if cnt == top and total:
                self.text(cx - 45, yy + 5, "✕", size=8, bold=True, fill="#B03A2E", anchor="e")
            yy += 13
        if not total:
            self.text(cx, cy + 4, "scoring area", size=8, fill="#4C7A26")
        else:
            self.text(cx, cy + HEX_R - 12, f"{total} delivered", size=8, fill="#2D4A1A")

    def _short(self, i):
        nm = self.names[i]
        return nm if len(nm) <= 14 else nm[:13] + "…"

    # ---- Off-Shore Bank
    def _bank(self, s):
        x0, y0, x1, y1 = 884, 92, 1218, 600
        self.rects["bank"] = (x0, y0, x1, y1)
        bank = s.get("bank")
        self.rrect(x0, y0, x1, y1, r=16, fill=BANK_BLUE, outline="#1A5585", width=2)
        self.rrect(x0 + 8, y0 + 34, x1 - 8, y1 - 92, r=10, fill="#EAF2F8", outline="")
        self.text((x0 + x1) / 2, y0 + 17, "OFF-SHORE BANK", size=15, bold=True, fill="white")
        if bank is None:
            self.text((x0 + x1) / 2, (y0 + y1) / 2 - 40, "Classic rules\nno Off-Shore Bank", size=14, bold=True,
                      fill="#7F8C99", justify="center")
            self._bank_loans(s, x0, y1)
            return
        auctions = {(a["lot"]["kind"], a["lot"]["lot"]): a for a in bank["auctions"]}
        # container lots
        self.text(x0 + 16, y0 + 42, "CONTAINER LOTS", size=9, bold=True, fill="#1A5585", anchor="nw")
        lw = (x1 - x0 - 32) / 3
        for li, lot in enumerate(bank["container_lots"]):
            lx = x0 + 12 + li * (lw + 4)
            ly = y0 + 58
            act = auctions.get(("container", li))
            self.rect(lx, ly, lx + lw, ly + 70, fill="white", outline=GOLD if act else "#9FB8CC", width=3 if act else 1)
            self.text(lx + 8, ly + 9, ROMAN[li], size=10, bold=True, fill="#1A5585", anchor="w")
            cols = [COLOUR_NAMES[c] for c in range(len(lot)) for _ in range(lot[c])]
            self.container_grid(lx + 6, ly + 20, lx + lw - 6, ly + 66, cols, 16, 11)
            if act:
                self._auction_tag(lx + lw - 4, ly + 4, act)
        # cash lots
        self.text(x0 + 16, y0 + 136, "CASH LOTS", size=9, bold=True, fill="#1A5585", anchor="nw")
        for li, v in enumerate(bank["cash_lots"]):
            lx = x0 + 12 + li * (lw + 4)
            ly = y0 + 152
            act = auctions.get(("cash", li))
            self.rect(lx, ly, lx + lw, ly + 54, fill="white", outline=GOLD if act else "#9FB8CC", width=3 if act else 1)
            self.text(lx + 8, ly + 9, ROMAN[li], size=10, bold=True, fill="#1A5585", anchor="w")
            cards = _cards_for(v)
            for j, cv in enumerate(cards[:8]):
                self.money_card(lx + 8 + j * 9, ly + 22, cv, 15, 22)
            self.text(lx + lw - 8, ly + 34, f"${v}", size=13, bold=True, fill="#2E7D32", anchor="e")
            if act:
                self._auction_tag(lx + lw - 4, ly + 4, act)
        # auctions
        ay = y0 + 214
        self.text(x0 + 16, ay, f"AUCTIONS   (tokens free: {bank['tokens']})", size=9, bold=True, fill="#1A5585", anchor="nw")
        if not bank["auctions"]:
            self.text(x0 + 24, ay + 20, "no active auction", size=9, fill="#7F8C99", anchor="nw")
        for k, a in enumerate(bank["auctions"]):
            yy = ay + 18 + k * 30
            hc = self.colours[a["holder"]]
            self.rrect(x0 + 16, yy, x1 - 16, yy + 26, r=6, fill=lighten(hc, 0.75), outline=hc, width=1.5)
            what = f"${a['bid']} cash" if a["lot"]["kind"] == "container" else f"{a['bid']} container(s)"
            self.text(x0 + 24, yy + 13, f"{self._short(a['holder'])} leads lot {ROMAN[a['lot']['lot']]} "
                                         f"({a['lot']['kind']}) with {what}", size=9, bold=True, fill=INK, anchor="w")
            for j, r in enumerate(a.get("reserved", [])[:6]):
                self.container(x1 - 24 - j * 13, yy + 8, 11, 9, r[1])
        # holding areas
        hy = y0 + 290
        self.text(x0 + 16, hy, "HOLDING AREAS", size=9, bold=True, fill="#1A5585", anchor="nw")
        for i, p in enumerate(s["players"]):
            yy = hy + 16 + i * 21
            pc = self.colours[i]
            self.rrect(x0 + 16, yy, x1 - 16, yy + 18, r=5, fill=lighten(pc, 0.8), outline=pc, width=1)
            self.text(x0 + 22, yy + 9, self._short(i), size=8, bold=True, fill=darken(pc, 0.7), anchor="w")
            hold = p.get("holding", [0] * 5)
            cols = [COLOUR_NAMES[c] for c in range(len(hold)) for _ in range(hold[c])]
            for j, c in enumerate(cols[:10]):
                self.container(x0 + 140 + j * 15, yy + 4, 13, 10, c)
            self.rects[(i, "holding")] = (x0 + 14, yy - 2, x1 - 14, yy + 20)
        self._bank_loans(s, x0, y1)

    def _auction_tag(self, x, y, a):
        hc = self.colours[a["holder"]]
        self.rrect(x - 60, y, x, y + 16, r=5, fill=GOLD, outline=darken(GOLD, 0.6))
        self.text(x - 30, y + 8, "AUCTION", size=8, bold=True, fill=INK)
        self.oval(x - 72, y + 2, x - 60, y + 14, fill=hc, outline="white")

    def _bank_loans(self, s, x0, y1):
        out = sum(p["loans"] for p in s["players"])
        self.text(x0 + 16, y1 - 84, f"bank docks      loans out: {out}", size=9, bold=True, fill="white", anchor="w")

    # ---- player boards
    def _player_board(self, i, p, bx, by, s):
        pc = self.colours[i]
        w, h = BOARD_W, BOARD_H
        current = s["current"] == i
        self.rects[(i, "board")] = (bx, by, bx + w, by + h)
        if current:
            self.rrect(bx - 5, by - 5, bx + w + 5, by + h + 5, r=16, fill="", outline="white", width=3)
        self.rrect(bx, by, bx + w, by + h, r=12, fill=LIME, outline=LIME_DARK, width=2)
        # header
        self.rrect(bx + 4, by + 4, bx + w - 4, by + 44, r=9, fill=pc, outline=darken(pc, 0.7), width=1)
        self.text(bx + 12, by + 14, ("▶ " if current else "") + self.names[i], size=12, bold=True, fill="white",
                  anchor="w")
        bots = self.opts.get("bots")
        if bots and bots[i] and bots[i] not in self.names[i]:
            self.text(bx + 12, by + 33, bots[i], size=9, fill="white", anchor="w")
        # scoring card (or face-down card)
        self._scoring_chip(i, bx + 120, by + 25)
        # hand: money cards and bluff cards
        hand = p.get("hand")
        fan = []
        if hand:
            for d, cnt in zip(DENOMS, hand):
                fan += [d] * cnt
        fan += [0] * p.get("bluff", 0)
        fx = bx + 236
        step = min(6, 70 / max(1, len(fan)))
        for j, v in enumerate(fan):
            self.money_card(fx + j * step, by + 8, v, 12, 17)
        self.rects[(i, "bluff")] = (fx - 2, by + 6, fx + 82, by + 28)
        self.text(fx, by + 36, f"{len(fan)} cards", size=7, fill="white", anchor="w")
        self.text(bx + w - 10, by + 18, f"${p['cash']}", size=16, bold=True, fill="white", anchor="e")
        self.rects[(i, "cash")] = (bx + w - 70, by + 6, bx + w - 6, by + 30)
        for j in range(p["loans"]):
            self.loan_card(bx + w - 26 - j * 16, by + 30, 13, 11)
        if p["loans"]:
            self.text(bx + w - 30 - p["loans"] * 16, by + 36, "loans", size=7, fill="white", anchor="e")
        self.rects[(i, "loans")] = (bx + w - 80, by + 28, bx + w - 6, by + 43)
        # docks (water band)
        dy0, dy1 = by + 48, by + 82
        self.rect(bx + 4, dy0, bx + w - 4, dy1, fill=OCEAN, outline="#1E6FA8", width=1)
        for j in range(M.MAX_SHIPS_PER_HARBOR):
            px = bx + 8 + j * 84
            self.rect(px + 76, dy0 + 2, px + 80, dy1, fill="#D9D2C5", outline="")
        self.text(bx + w - 8, dy0 + 6, "docks", size=7, fill="white", anchor="ne")
        # harbor district
        hy0, hy1 = by + 84, by + 172
        self.rect(bx + 4, hy0, bx + w - 4, hy1, fill=HARBOR_BG, outline="")
        self.rects[(i, "harbor")] = (bx + 2, dy0, bx + w - 2, hy1)
        self.text(bx + 8, hy0 + 4, "HARBOR", size=8, bold=True, fill="#2B5C85", anchor="nw")
        for j in range(M.MAX_WAREHOUSES):
            wx = bx + 8 + j * 16
            owned = j < p["warehouses"]
            self.warehouse_icon(wx, hy0 + 20, 14, 16, ghost=not owned)
            if not owned:
                self.text(wx + 7, hy0 + 45, f"${WAREHOUSE_COST[j]}", size=7, fill="#6F7F8E")
        used_h = sum(g[2] for g in p["harbor"]) + self._reserved(s, i, "harbor")
        self.text(bx + 8, hy1 - 12, f"storage {used_h}/{p['warehouses']}", size=8, bold=True,
                  fill="#B03A2E" if used_h >= p["warehouses"] else "#2B5C85", anchor="w")
        self._lots(p["harbor"], range(M.PRICE_RANGE["harbor"][0], M.PRICE_RANGE["harbor"][1] + 1), bx + 92, hy0 + 3,
                   bx + w - 6, hy1 - 3)
        # road between districts
        self.rect(bx + 4, hy1, bx + w - 4, hy1 + 6, fill=ROAD, outline="")
        for xx in range(int(bx + 10), int(bx + w - 10), 18):
            self.line([xx, hy1 + 3, xx + 8, hy1 + 3], fill="white", width=1)
        # factory district
        fy0, fy1 = hy1 + 6, by + h - 4
        self.rect(bx + 4, fy0, bx + w - 4, fy1, fill=FACTORY_BG, outline="")
        self.rects[(i, "factory")] = (bx + 2, fy0, bx + w - 2, fy1 + 2)
        self.text(bx + 8, fy0 + 4, "FACTORIES", size=8, bold=True, fill="#3F6E1F", anchor="nw")
        for j in range(M.MAX_FACTORIES):
            fxx = bx + 8 + j * 20
            if j < len(p["factories"]):
                self.factory_icon(fxx, fy0 + 20, 18, 20, p["factories"][j])
            else:
                self.factory_icon(fxx, fy0 + 20, 18, 20, "white", ghost=True)
                self.text(fxx + 9, fy0 + 48, f"${FACTORY_COST[j]}", size=7, fill="#6F7F5E")
        cap = M.FACTORY_STORAGE_PER_FACTORY * len(p["factories"])
        used_f = sum(g[2] for g in p["factory"]) + self._reserved(s, i, "factory")
        self.text(bx + 8, fy1 - 10, f"storage {used_f}/{cap}", size=8, bold=True,
                  fill="#B03A2E" if used_f >= cap else "#3F6E1F", anchor="w")
        self._lots(p["factory"], range(M.PRICE_RANGE["factory"][0], M.PRICE_RANGE["factory"][1] + 1), bx + 92,
                   fy0 + 3, bx + w - 6, fy1 - 3)

    def _scoring_chip(self, i, x, y):
        """Small scoring card: five colour bars with values (or a face-down card)."""
        idx = self.cards[i]
        self.rects[(i, "card")] = (x - 4, y - 20, x + 110, y + 18)
        if idx is None:
            self.rrect(x, y - 17, x + 28, y + 17, r=4, fill="#F6E7B0", outline="#8C7A45", width=1)
            self.text(x + 14, y, "?", size=14, bold=True, fill="#8C7A45")
            self.text(x + 34, y, "secret card", size=8, fill="white", anchor="w")
            return
        card = SCORING_CARDS[idx]
        order = sorted(range(5), key=lambda c: -(10.5 if card[c] == TWO_VALUE else card[c]))
        self.rrect(x - 2, y - 19, x + 108, y + 18, r=5, fill=PAPER, outline="#8C7A45", width=1)
        for j, c in enumerate(order):
            cx = x + 2 + j * 21
            self.rect(cx, y - 15, cx + 19, y - 3, fill=CONTAINER[COLOUR_NAMES[c]], outline=CONTAINER_DARK[COLOUR_NAMES[c]])
            self.text(cx + 9.5, y + 7, card_label(card[c]), size=7 if card[c] == TWO_VALUE else 8, bold=True, fill=INK)

    def _reserved(self, s, i, district):
        bank = s.get("bank")
        if not bank:
            return 0
        return sum(1 for a in bank["auctions"] if a["holder"] == i for r in a.get("reserved", []) if r[0] == district)

    def _lots(self, groups, prices, x0, y0, x1, y1):
        prices = list(prices)
        n = len(prices)
        lw = (x1 - x0 - (n - 1) * 3) / n
        by_price = {}
        for colour, price, count in groups:
            by_price.setdefault(price, []).extend([colour] * count)
        for j, pr in enumerate(prices):
            lx = x0 + j * (lw + 3)
            self.rect(lx, y0, lx + lw, y1, fill="white", outline="#C5CFD8", width=1)
            self.rect(lx, y0, lx + 22, y0 + 13, fill=TEAL, outline="")
            self.text(lx + 11, y0 + 6.5, f"${pr}", size=8, bold=True, fill="white")
            cols = sorted(by_price.get(pr, []), key=COLOUR_NAMES.index)
            self.container_grid(lx + 4, y0 + 16, lx + lw - 3, y1 - 3, cols, 14, 10)

    # ---- ships
    def _ships(self, s, slots):
        at_harbor, at_island, at_bank = {}, [], []
        for i, p in enumerate(s["players"]):
            loc = p["ship"]
            if loc["at"] == "harbor":
                at_harbor.setdefault(loc["owner"], []).append(i)
            elif loc["at"] == "island":
                at_island.append(i)
            elif loc["at"] == "bank":
                at_bank.append(i)
        for i, p in enumerate(s["players"]):
            loc = p["ship"]
            pc = self.colours[i]
            if loc["at"] == "harbor":
                owner = loc["owner"]
                bx, by = SLOT[slots[owner]]
                k = at_harbor[owner].index(i)
                x, y, w, h = bx + 8 + k * 84, by + 51, 76, 28
            elif loc["at"] == "island":
                k = at_island.index(i)
                x, y, w, h = 412 + k * 91, 470, 80, 30
            elif loc["at"] == "bank":
                k = at_bank.index(i)
                x, y, w, h = 892 + (k % 3) * 108, 514 + (k // 3) * 40, 100, 32
            else:
                x, y = OCEAN_SPOTS[i]
                w, h = 112, 36
            self.ship(x, y, w, h, pc, p["cargo"], str(i))
            self.rects[(i, "ship")] = (x - 3, y - 3, x + w + 3, y + h + 3)
        self.text(506, 628, "ocean", size=10, bold=True, fill=WAVE)

    # ---- side boxes
    def _recent(self, lines):
        x0, y0, x1, y1 = 10, 640, 386, 892
        if self.n >= 4:  # E is used: the box sits below it
            y0 = 640
        self.rrect(x0, y0, x1, y1, r=10, fill=PAPER, outline="#C9BC8F", width=1.5)
        self.text(x0 + 12, y0 + 8, "RECENT MOVES", size=10, bold=True, fill="#8C6D1F", anchor="nw")
        y = y1 - 8
        for line in reversed(lines[-14:]):
            item = self.text(x0 + 12, y, line, size=9, fill=INK, anchor="sw", width=x1 - x0 - 24)
            bb = self.bbox(item)
            hgt = (bb[3] - bb[1]) / self.k if bb else 14
            if y - hgt < y0 + 26:
                self.delete(item)
                break
            y -= hgt + 2

    def _scoreboard(self, s):
        x0, y0, x1, y1 = 1230, 640, 1590, 892
        self.rects["scores"] = (x0, y0, x1, y1)
        self.rrect(x0, y0, x1, y1, r=10, fill=PAPER, outline="#C9BC8F", width=1.5)
        self.text(x0 + 12, y0 + 8, "PLAYERS", size=10, bold=True, fill="#8C6D1F", anchor="nw")
        self.text(x1 - 12, y0 + 10, "cash  island  loans", size=8, fill="#8C6D1F", anchor="ne")
        for i, p in enumerate(s["players"]):
            yy = y0 + 32 + i * 26
            pc = self.colours[i]
            self.oval(x0 + 12, yy, x0 + 26, yy + 14, fill=pc, outline=darken(pc))
            self.text(x0 + 32, yy + 7, self._short(i), size=10, bold=True, fill=INK, anchor="w")
            self.text(x1 - 112, yy + 7, f"${p['cash']}", size=10, bold=True, fill="#2E7D32", anchor="e")
            self.text(x1 - 60, yy + 7, str(sum(p["island"])), size=10, fill=INK, anchor="e")
            self.text(x1 - 18, yy + 7, str(p["loans"]), size=10, fill="#B03A2E" if p["loans"] else INK, anchor="e")
        # legend
        ly = y1 - 30
        self.text(x0 + 12, ly - 8, "money cards", size=8, fill="#8C6D1F", anchor="w")
        for j, v in enumerate([1, 2, 5, 10, 20, 0]):
            self.money_card(x0 + 12 + j * 30, ly, v, 24, 22)
        self.loan_card(x0 + 200, ly, 18, 22)
        self.text(x0 + 222, ly + 11, "loan  ($0 = bluff)", size=8, fill="#8C6D1F", anchor="w")

    def _final_scores(self, scores):
        x0, y0, x1, y1 = 420, 150, 1190, 150 + 90 + 34 * len(scores)
        self.rrect(x0 + 6, y0 + 6, x1 + 6, y1 + 6, r=16, fill="#0E2233", outline="")
        self.rrect(x0, y0, x1, y1, r=16, fill=PAPER, outline=GOLD, width=4)
        self.text((x0 + x1) / 2, y0 + 26, "FINAL SCORES", size=20, bold=True, fill="#8C6D1F")
        cols = [("cash", "cash"), ("island", "island_value"), ("harbor", "harbor_value"), ("ship", "ship_value"),
                ("holding", "holding_value"), ("loans", "loan_penalty"), ("TOTAL", "total")]
        hx = x0 + 250
        for j, (lab, _) in enumerate(cols):
            self.text(hx + j * 72, y0 + 62, lab, size=10, bold=True, fill="#8C6D1F", anchor="e")
        best = max(sc["total"] for sc in scores)
        for i, sc in enumerate(scores):
            yy = y0 + 92 + i * 34
            pc = self.colours[i]
            if sc["total"] == best:
                self.rrect(x0 + 14, yy - 15, x1 - 14, yy + 15, r=8, fill=lighten(GOLD, 0.6), outline="")
                self.text(x0 + 22, yy, "★", size=16, bold=True, fill="#C98A00", anchor="w")
            self.oval(x0 + 44, yy - 8, x0 + 60, yy + 8, fill=pc, outline=darken(pc))
            self.text(x0 + 68, yy, self.names[i], size=12, bold=True, fill=INK, anchor="w")
            for j, (_, key) in enumerate(cols):
                v = sc[key]
                txt = f"-{v}" if key == "loan_penalty" and v else str(v)
                self.text(hx + j * 72, yy, txt, size=12, bold=key == "total", fill=INK, anchor="e")
            if sc.get("discarded"):
                self.text(x1 - 20, yy, f"discarded {sc['discarded_count']} {sc['discarded']}", size=8,
                          fill="#B03A2E", anchor="e")

    # ---- highlights
    def area_rects(self, highlight) -> list:
        hl = set(highlight or ())
        if not hl:
            return []
        if "table" in hl:
            return [(4, 76, W - 4, H - 4)]
        out = []
        for key in ("bank", "supply", "island", "scores"):
            if key in hl and key in self.rects:
                out.append(self.rects[key])
        names = [n.lower() for n in (self.opts.get("keys") or [f"p{i}" for i in range(self.n)])]
        for i in range(self.n):
            for part in ("factory", "harbor", "ship", "island", "holding", "cash", "loans", "card", "bluff"):
                keys = {f"{names[i]}.{part}", f"p{i}.{part}"}
                if i != 0:
                    keys.add(f"opponents.{part}")
                if keys & hl and (i, part) in self.rects:
                    out.append(self.rects[(i, part)])
        return out

    def _highlight(self, hl):
        for (x0, y0, x1, y1) in self.area_rects(hl):
            self.rrect(x0 - 6, y0 - 6, x1 + 6, y1 + 6, r=10, fill="", outline="#FFF6B0", width=8)
            self.rrect(x0 - 4, y0 - 4, x1 + 4, y1 + 4, r=9, fill="", outline=GOLD, width=4)
            self.rrect(x0 - 1, y0 - 1, x1 + 1, y1 + 1, r=8, fill="", outline="#E07B00", width=1.5)


def _cards_for(v: int) -> list:
    out = []
    for d in (20, 10, 5, 2, 1):
        while v >= d:
            out.append(d)
            v -= d
    return out


# ------------------------------------------------------------------ frames

def frames_from_log(events: list) -> list:
    """Turn-by-turn frames from a JSON log: [(title, lines, snapshot)]."""
    from .replay import Replay

    return Replay(events).frames


class RecordingGame(Game):
    """A Game that keeps a snapshot at every log event (for action-by-action replays)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.timeline = []

    def log(self, ev) -> None:
        e = ev() if callable(ev) else ev
        if self.events is not None:
            self.events.append(e)
        self.timeline.append((e, snapshot(self.state)))


SKIP_FRAME = {"turn_end"}


def frames_from_timeline(timeline: list) -> list:
    """Action-by-action frames: each event is shown with the board after it took effect."""
    frames = []
    for k, (e, snap_at) in enumerate(timeline):
        if e["type"] in SKIP_FRAME:
            continue
        after = e.get("state")
        if after is None:
            after = timeline[k + 1][1] if k + 1 < len(timeline) else snap_at
        t = e["type"]
        if t == "setup":
            title = "Setup"
        elif t == "game_end":
            title = "Game over"
        else:
            title = f"Turn {after['turn']}"
        frames.append((title, [describe_event(e)], after))
    return frames


def record_game(lineup: list, seed: int, options: Optional[M.GameOptions] = None):
    from .bots import make_bot
    from .rng import bot_seed

    o = options or M.GameOptions()
    o.log = True
    bots = [make_bot(n, bot_seed(seed, s)) for s, n in enumerate(lineup)]
    g = RecordingGame(bots, seed, o)
    res = g.play()
    return res, frames_from_timeline(g.timeline)


# ------------------------------------------------------------------ replay window

class ReplayWindow:
    def __init__(self, root: tk.Misc, frames: list, bots=None, cards=None, final=None, title="Container replay",
                 names=None):
        self.top = root if isinstance(root, (tk.Tk, tk.Toplevel)) else tk.Toplevel(root)
        self.top.title(title)
        _fit_window(self.top)
        self.frames, self.bots, self.cards, self.final = frames, bots, cards, final
        n = len(frames[0][2]["players"])
        self.names = names or [f"P{i}" for i in range(n)]
        self.i = 0
        self.playing = False
        bar = tk.Frame(self.top, bg="#1C3550", pady=6)
        bar.pack(side="bottom", fill="x")
        main = tk.Frame(self.top, bg="#1C3550")
        main.pack(fill="both", expand=True)
        self.board = BoardCanvas(main)
        self.board.pack(side="left", fill="both", expand=True)
        self._build_move_list(main)
        btn = dict(bg="#2D7FC1", fg="white", activebackground="#3D97DD", activeforeground="white", relief="flat",
                   font=("Segoe UI", 11, "bold"), padx=10, pady=2, cursor="hand2")
        tk.Button(bar, text="⏮", command=lambda: self.go(0), **btn).pack(side="left", padx=(10, 2))
        tk.Button(bar, text="◀", command=lambda: self.go(self.i - 1), **btn).pack(side="left", padx=2)
        self.play_btn = tk.Button(bar, text="▶ Play", width=7, command=self.toggle, **btn)
        self.play_btn.pack(side="left", padx=2)
        tk.Button(bar, text="▶❙", command=lambda: self.go(self.i + 1), **btn).pack(side="left", padx=2)
        tk.Button(bar, text="⏭", command=lambda: self.go(len(self.frames) - 1), **btn).pack(side="left", padx=2)
        tk.Label(bar, text="speed", bg="#1C3550", fg="#C9D6E3", font=("Segoe UI", 9)).pack(side="left", padx=(14, 2))
        self.speed = tk.Scale(bar, from_=0.1, to=3.0, resolution=0.1, orient="horizontal", length=120,
                              bg="#1C3550", fg="white", highlightthickness=0, troughcolor="#2D7FC1", showvalue=False)
        self.speed.set(1.0)
        self.speed.pack(side="left")
        self.pos = tk.Scale(bar, from_=0, to=len(frames) - 1, orient="horizontal", length=420, bg="#1C3550",
                            fg="white", highlightthickness=0, troughcolor="#2D7FC1", showvalue=False,
                            command=lambda v: self.go(int(float(v)), from_slider=True))
        self.pos.pack(side="left", padx=12)
        self.secret = tk.BooleanVar(value=True)
        tk.Checkbutton(bar, text="show secret cards", variable=self.secret, command=self.render, bg="#1C3550",
                       fg="white", selectcolor="#1C3550", activebackground="#1C3550",
                       font=("Segoe UI", 9)).pack(side="left", padx=6)
        self.label = tk.Label(bar, text="", bg="#1C3550", fg="white", font=("Segoe UI", 10, "bold"), anchor="w")
        self.label.pack(side="left", padx=8, fill="x", expand=True)
        for key, fn in (("<Right>", lambda e: self.go(self.i + 1)), ("<Left>", lambda e: self.go(self.i - 1)),
                        ("<Home>", lambda e: self.go(0)), ("<End>", lambda e: self.go(len(self.frames) - 1)),
                        ("<space>", lambda e: self.toggle())):
            self.top.bind(key, fn)
        self.zoomer = _Zoomer(self.top, [self.board])
        self.top.after(50, self.render)

    def _build_move_list(self, master):
        """A scrollable list of every move in the game; click a move to jump to it."""
        side = tk.Frame(master, bg="#F4EFE1", width=340)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="MOVES", bg="#F4EFE1", fg="#8C6D1F", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=10, pady=(8, 2))
        self.moves = _scrolled_text(side)
        t = self.moves
        t.tag_configure("head", font=("Segoe UI", 9, "bold"), foreground="#8C6D1F", spacing1=4)
        t.tag_configure("cur", background="#FFE9A8")
        t.tag_configure("future", foreground="#9AA5B1")
        self.frame_line = []  # first text line of each frame
        prev = None
        for title, lines, _ in self.frames:
            self.frame_line.append(int(t.index("end-1c").split(".")[0]))
            if title != prev:
                t.insert("end", title + "\n", "head")
                prev = title
            for x in lines:
                t.insert("end", "• " + name_players(x, self.names) + "\n")
        self.frame_line.append(int(t.index("end-1c").split(".")[0]))
        t.config(state="disabled", cursor="hand2")
        t.bind("<Button-1>", self._click_move)

    def _click_move(self, e):
        line = int(self.moves.index(f"@{e.x},{e.y}").split(".")[0])
        self.go(max(0, bisect.bisect_right(self.frame_line, line) - 1))
        return "break"

    def _mark_move(self):
        t, a, b = self.moves, self.frame_line[self.i], self.frame_line[self.i + 1]
        t.tag_remove("cur", "1.0", "end")
        t.tag_remove("future", "1.0", "end")
        t.tag_add("cur", f"{a}.0", f"{b}.0")
        t.tag_add("future", f"{b}.0", "end")
        t.see(f"{b}.0")
        t.see(f"{a}.0")

    def go(self, i, from_slider=False):
        self.i = max(0, min(i, len(self.frames) - 1))
        if not from_slider:
            self.pos.set(self.i)
        self.render()

    def toggle(self):
        self.playing = not self.playing
        self.play_btn.config(text="⏸ Pause" if self.playing else "▶ Play")
        if self.playing:
            self._tick()

    def _tick(self):
        if not self.playing:
            return
        if self.i >= len(self.frames) - 1:
            self.toggle()
            return
        self.go(self.i + 1)
        self.top.after(int(900 / self.speed.get()), self._tick)

    def render(self):
        title, lines, snap = self.frames[self.i]
        last = self.i == len(self.frames) - 1
        scores = self.final["scores"] if last and self.final else None
        self.board.show(snap, names=self.names, bots=self.bots, cards=self.cards if self.secret.get() else None,
                        hide_events=True, scores=scores)
        self._mark_move()
        head = name_players(lines[-1], self.names) if lines else ""
        self.label.config(text=f"[{self.i}/{len(self.frames) - 1}] {title}:  {head}"[:160])


def open_replay(root, path: str):
    with open(path) as f:
        events = json.load(f)
    return replay_from_events(root, events, title=f"Container replay - {path}")


def replay_from_events(root, events, title="Container replay", frames=None):
    setup = events[0]
    final = next((e for e in events if e["type"] == "game_end"), None)
    return ReplayWindow(root, frames or frames_from_log(events), bots=setup.get("bots"), cards=setup.get("cards"),
                        final=final, title=title)


# ------------------------------------------------------------------ tutorial window

class _Closed(Exception):
    pass


def _who(name: str) -> str:
    from .tutorial import DISPLAY, NAMES

    if name.endswith(".harbor"):
        return ("your" if name.startswith("you") else DISPLAY[NAMES.index(name.split(".")[0])] + "'s") + " harbor"
    if name in NAMES:
        return "you" if name == "you" else DISPLAY[NAMES.index(name)]
    return {"ocean": "the ocean", "island": "Container Island", "bank": "the Off-Shore Bank"}.get(name, name)


def _plain_pattern(p: dict) -> str:
    k = p["kind"]
    if k == "produce":
        return "Produce"
    if k == "build_factory":
        return f"Build a {p['colour']} factory" if "colour" in p else "Build a factory"
    if k == "build_warehouse":
        return "Build a warehouse"
    if k == "sail":
        return f"Sail to {_who(p['to'])}"
    if k == "factory_purchase":
        n = p.get("count")
        what = f"{n} container{'s' if n != 1 else ''}" if n else "containers"
        price = f" at ${p['price']}" if "price" in p else ""
        return f"Buy {what} from {_who(p['seller'])}'s factory district{price}"
    if k == "call_bank":
        return f"Call the Bank: bid {'$' if p.get('lot_kind') == 'container' else ''}{p.get('bid', '')} on a " \
               f"{p.get('lot_kind', '')} lot"
    if k == "pass":
        return "Pass"
    return k.replace("_", " ").capitalize()


def nice_action(a, st, names) -> str:
    """A legal action as a button label."""
    k = a.kind
    pl = st.players[st.current]

    def items():
        return ", ".join(f"{g.count} {COLOUR_NAMES[g.colour]} @ ${g.price}" for g in a.items)

    if k == "pass":
        return "Pass"
    if k == "build_warehouse":
        return f"Build a warehouse (${WAREHOUSE_COST[min(pl.warehouses, len(WAREHOUSE_COST) - 1)]})"
    if k == "build_factory":
        return f"Build a {COLOUR_NAMES[a.colour]} factory (${FACTORY_COST[min(len(pl.factories), len(FACTORY_COST) - 1)]})"
    if k == "produce":
        return f"Produce {', '.join(COLOUR_NAMES[c] for c in a.colours)} (pay ${M.PRODUCE_WAGE} wage)"
    if k == "factory_purchase":
        return f"Buy from {names[a.seller]}'s factory: {items()}"
    if k == "harbor_purchase":
        return f"Buy at {names[a.seller]}'s harbor: {items()}"
    if k == "reprice":
        return f"Reprice your {a.district} district"
    if k == "sail":
        to = a.to
        where = {"ocean": "the ocean", "island": "Container Island (deliver!)", "bank": "the Off-Shore Bank"}.get(to[0])
        return "Sail to " + (where or f"{names[to[1]]}'s harbor")
    if k == "call_bank":
        kind, lot = a.lot
        what = f"${a.bid}" if kind == "container" else f"{a.bid} container(s)"
        return f"Call the Bank: bid {what} on {kind} lot {ROMAN[lot]}"
    return name_players(str(a), names)


def plain_move(move: dict) -> str:
    """A required tutorial move in plain words."""
    if "action" in move:
        return _plain_pattern(move["action"])
    if "actions" in move:
        return ", then ".join(_plain_pattern(p) for p in move["actions"])
    if "set_prices" in move:
        return f"Put the new container(s) in your ${move['set_prices']['new_price']} lot"
    if "harbor_purchase" in move:
        return f"Load {move['harbor_purchase']['count']} containers onto your ship"
    if "accept" in move:
        return "Accept the highest bid" if move["accept"] else "Buy out the load"
    if "bid" in move:
        return "Place a secret bid (you may add up to 2 $0 bluff cards)"
    if "loan" in move:
        return "Take a $10 loan"
    return "Continue"


class GuiTutorialUI:
    """The tutorial's UI object, called from the engine (worker) thread."""

    def __init__(self, win: "TutorialWindow", watch: bool):
        self.win = win
        self.interactive = not watch
        self.watch = watch
        self.show_events = True
        self.color = False
        self.pause = 0
        self.game = None
        self._pending = []
        self._deferred = None

    # engine-side helpers
    def _post(self, kind, wait=False, **data):
        if self.win.closed:
            raise _Closed()
        q = queue.Queue() if wait else None
        self.win.inbox.put((kind, data, q))
        if not wait:
            return None
        while True:
            try:
                return q.get(timeout=0.1)
            except queue.Empty:
                if self.win.closed:
                    raise _Closed()

    def _sleep(self, secs):
        end = time.time() + secs
        while time.time() < end:
            if self.win.closed:
                raise _Closed()
            time.sleep(0.03)

    def before_event(self, ev: dict) -> None:
        """Called before the Director sees each engine event: a popup that was triggered by an action
        is shown here, once the action has taken effect on the board."""
        self._show_deferred()

    def _show_deferred(self):
        if self._deferred is not None:
            step, text = self._deferred
            self._deferred = None
            self._popup_now(step, text, self.game.state)

    def _flush(self):
        self._show_deferred()
        if not self._pending or self.game is None:
            return
        lines, self._pending = self._pending, []
        self._post("board", snap=snapshot(self.game.state), lines=lines)
        self._sleep(self.win.delay())

    # TextUI interface used by the Director / BluePlayer
    def out(self, *a):
        pass

    def board(self, state, areas=None, cards=None):
        self._post("board", snap=snapshot(state), lines=[])

    def event(self, text: str):
        self._flush()
        self._pending.append(text)

    def popup(self, step: dict, text: str, state, cards):
        self._flush()
        if step.get("when", {}).get("event") == "action" and self.game is not None:
            self._deferred = (step, text)  # the action is logged before it is carried out
            return
        self._popup_now(step, text, state)

    def _popup_now(self, step: dict, text: str, state):
        move = step.get("move")
        blocking = self.watch or not move or bool(move.get("show_results"))
        req = None
        if move and not move.get("show_results"):
            req = plain_move(move)
        self._post("popup", wait=blocking, step=step, text=text, snap=snapshot(state), req=req, blocking=blocking)

    def ask(self, prompt: str) -> str:  # generic fallback
        return self._post("text", wait=True, prompt=prompt)

    # richer questions
    def choose(self, prompt, options, allowed=None, extra=None, hint=None):
        """options: list of labels; extra: list of (label, value) buttons. Returns index or value."""
        self._flush()
        return self._post("choose", wait=True, prompt=prompt, options=options, allowed=allowed, extra=extra or [],
                          hint=hint)

    def prices(self, district, items, target, lo, hi):
        self._flush()
        return self._post("prices", wait=True, district=district, items=items, target=target, lo=lo, hi=hi)

    def number(self, prompt, lo, hi, default=0, extra=None):
        self._flush()
        return self._post("number", wait=True, prompt=prompt, lo=lo, hi=hi, default=default, extra=extra or [])


def _make_gui_blue():
    from .bots import lot_value
    from .engine import legal_actions
    from .model import LoanDecision
    from .tutorial import DISPLAY, NAMES, SCRIPT_BIDS, BluePlayer, _Scripted, describe_move, match_action

    def nice(a, st) -> str:
        return nice_action(a, st, DISPLAY)

    class GuiBluePlayer(BluePlayer):
        """Blue for the graphical tutorial: moves are clicked instead of typed."""

        _loan_req = None

        def _choose_action(self, view, legal, allowed=None, auto=None, hint=None):
            ui = self.ui
            while True:
                pl = view.state.players[0]
                extra = []
                if auto is not None:
                    extra.append(("Let the tutorial do it", "auto"))
                if allowed is None:
                    if pl.loans < M.MAX_LOANS:
                        extra.append((f"Take a ${M.LOAN_AMOUNT} loan", "take"))
                    if pl.loans and pl.cash >= M.LOAN_AMOUNT:
                        extra.append((f"Repay a loan (${M.LOAN_AMOUNT})", "repay"))
                prompt = (f"Your action ({view.state.actions_left} left this turn). Cash ${pl.cash}, "
                          f"loans {pl.loans}.")
                res = ui.choose(prompt, [nice(a, view.state) for a in legal], allowed, extra, hint)
                if res == "auto":
                    return auto
                if res in ("take", "repay"):
                    self._loan_req = LoanDecision(take=1) if res == "take" else LoanDecision(repay=1)
                    self.d.game.loans(0, True)
                    legal[:] = legal_actions(view.state, 0)
                    continue
                return res

        def choose_action(self, view, legal):
            if self.watch:
                return super().choose_action(view, legal)
            req = self.d.required_part("action")
            if req is not None:
                matching = [i for i, a in enumerate(legal) if match_action(req, a)]
                if not matching:
                    raise RuntimeError(f"required move {req} not legal on turn {view.state.turn}")
                pat = self.scripted_pattern(view)
                preferred = [i for i in matching if pat is not None and match_action(pat, legal[i])] or matching
                optional = self.d.required[0].get("optional")
                choice = self._choose_action(view, legal, matching, preferred[0] if optional else None,
                                             "The tutorial asks you to: " + plain_move({"action": req}))
                self.d.move_done()
                return choice
            if self.d.scripted:
                return _Scripted.choose_action(self, view, legal)
            return self._choose_action(view, legal)

        def _ask_prices(self, district, items, target):
            lo, hi = M.PRICE_RANGE[district]
            return self.ui.prices(district, [(COLOUR_NAMES[c], p) for c, p in items], target, lo, hi)

        def _ask_option(self, options, allowed):
            labels = [", ".join(f"{g.count} {COLOUR_NAMES[g.colour]} @ ${g.price}" for g in o) or "buy nothing"
                      for o in options]
            return self.ui.choose("Which containers do you load onto your ship?", labels, allowed)

        def _ask_int(self, prompt, lo, hi):
            return self.ui.number(prompt, lo, hi, lo)

        def auction_bid(self, view, lot):
            req = self.d.required_part("bid")
            if self.watch or (req is None and self.d.scripted):
                return super().auction_bid(view, lot)
            while True:
                pl = view.player
                load = ", ".join(f"{n} {COLOUR_NAMES[c]}" for c, n in enumerate(lot.containers) if n)
                extra = [(f"Take a ${M.LOAN_AMOUNT} loan first", "take")] if pl.loans < M.MAX_LOANS else []
                default = 0
                prompt = (f"{DISPLAY[lot.seller]} is auctioning {load}. Worth to you with your card: "
                          f"${lot_value(view, lot.containers)}. Your secret bid (cash ${pl.cash}):")
                if req is not None:
                    default = min(SCRIPT_BIDS.get(NAMES[lot.seller], {}).get("you", 0), max(pl.cash, 0))
                    prompt += f"\n(The tutorial's story continues best with a ${default} bid.)"
                v = self.ui.number(prompt, 0, max(pl.cash, 0), default, extra)
                if v == "take":
                    self._loan_req = LoanDecision(take=1)
                    self.d.game.loans(0, False)
                    continue
                break
            bid = v
            self._bid_required = req is not None
            if req is not None:
                self.d.move_done()
            self.d.on_event({"type": "your_bid", "bid": bid, "value": lot_value(view, lot.containers)})
            return bid

        def accept_or_buyout(self, view, lot, top_bid, top_bidder):
            req = self.d.required_part("accept")
            if req is not None:
                if not self.watch:
                    self.ui.choose(f"{DISPLAY[top_bidder]} bid ${top_bid}. The tutorial asks you to accept.",
                                   [f"Accept ${top_bid} (+ ${top_bid} subsidy)"])
                self.d.move_done()
                return req
            if self.d.scripted or self.watch:
                return _Scripted.accept_or_buyout(self, view, lot, top_bid, top_bidder)
            ok = [0, 1] if view.player.cash >= top_bid else [0]
            r = self.ui.choose(
                f"Top bid: ${top_bid} by {DISPLAY[top_bidder]}. Accept (you get ${top_bid} plus a ${top_bid} "
                f"subsidy, they get the containers) or buy out (pay ${top_bid} to the Bank, keep the containers "
                f"in your own scoring area)?", [f"Accept ${top_bid}", f"Buy out for ${top_bid}"], ok)
            return r == 0

        def manage_loans(self, view):
            req = self.d.required_part("loan")
            if req is not None:
                if not self.watch:
                    self.ui.choose("The tutorial asks you to take a loan.", [f"Take the ${M.LOAN_AMOUNT} loan"])
                self.d.move_done()
                return LoanDecision(take=req.get("take", 1))
            if self._loan_req is not None:
                r, self._loan_req = self._loan_req, None
                return r
            if self.d.scripted or self.watch:
                return _Scripted.manage_loans(self, view)
            return LoanDecision()

    return GuiBluePlayer


class TutorialWindow:
    TUT_COLOURS = ["#2F6FD0", "#D8443A", "#E0A800"]

    def __init__(self, root, watch: bool = False, tips: bool = True):
        from .tutorial import DISPLAY, NAMES

        self.top = root if isinstance(root, (tk.Tk, tk.Toplevel)) else tk.Toplevel(root)
        self.top.title("Container tutorial - " + ("watch" if watch else "play"))
        _fit_window(self.top)
        self.watch, self.tips = watch, tips
        self.names, self.keys = DISPLAY, NAMES
        self.inbox: "queue.Queue" = queue.Queue()
        self.closed = False
        self.snap = None
        self.recent: list = []
        self.highlight: set = set()
        self.popup_frame = None
        self.reply_q = None
        self.cards = None
        self.final_scores = None
        self._dirty = False

        main = tk.Frame(self.top, bg="#1C3550")
        main.pack(fill="both", expand=True)
        self.board = BoardCanvas(main)
        self.board.pack(side="left", fill="both", expand=True)
        self.board.after_redraw.append(self._place_popup)
        side = tk.Frame(main, bg="#F4EFE1", width=390)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        self.side = side
        head = tk.Frame(side, bg="#1C3550")
        head.pack(fill="x")
        tk.Label(head, text="TUTORIAL", bg="#1C3550", fg=GOLD, font=("Segoe UI", 14, "bold")).pack(anchor="w",
                                                                                                 padx=10, pady=(8, 0))
        tk.Label(head, text=("Watching: a bot plays Blue" if watch else "You play Blue (seat 0)"), bg="#1C3550",
                 fg="white", font=("Segoe UI", 10)).pack(anchor="w", padx=10)
        ctl = tk.Frame(head, bg="#1C3550")
        ctl.pack(fill="x", padx=10, pady=6)
        tk.Label(ctl, text="speed", bg="#1C3550", fg="#C9D6E3", font=("Segoe UI", 9)).pack(side="left")
        self._delay = 0.8 if watch else 0.4
        self.speed = tk.Scale(ctl, from_=0.0, to=2.0, resolution=0.1, orient="horizontal", length=110,
                              bg="#1C3550", fg="white", highlightthickness=0, troughcolor="#2D7FC1", showvalue=False,
                              command=self._set_delay)
        self.speed.set(self._delay)
        self.speed.pack(side="left")
        tk.Label(ctl, text="s/move", bg="#1C3550", fg="#C9D6E3", font=("Segoe UI", 9)).pack(side="left")
        self.auto = tk.BooleanVar(value=False)
        if watch:
            tk.Checkbutton(ctl, text="auto-continue", variable=self.auto, bg="#1C3550", fg="white",
                           selectcolor="#1C3550", activebackground="#1C3550",
                           font=("Segoe UI", 9)).pack(side="left", padx=6)
        self.move_box = tk.Frame(side, bg="#F4EFE1")
        self.move_box.pack(fill="x", padx=8, pady=8)
        tk.Label(side, text="Recent moves", bg="#F4EFE1", fg="#8C6D1F", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=10)
        self.log = _scrolled_text(side)
        self.log.config(state="disabled")
        self._idle_panel()
        self.zoomer = _Zoomer(self.top, [self.board])
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._start(watch, tips)
        self.top.after(30, self._poll)

    # ---- engine thread
    def _start(self, watch, tips):
        from .bots import ProducerBot, TraderBot
        from .tutorial import Director, Opponent, TutorialGame, load_steps

        GuiBlue = _make_gui_blue()
        self.ui = GuiTutorialUI(self, watch)
        data = load_steps()
        d = Director(data, self.ui, tips)
        blue = GuiBlue(d, self.ui, watch)
        red = Opponent(1, d, ProducerBot())
        yellow = Opponent(2, d, TraderBot())
        game = TutorialGame(d, [blue, red, yellow], data.get("seed", 2026), M.GameOptions(max_rounds=150, log=True))
        self.ui.game = game
        on_event = d.on_event

        def watched(ev, _orig=on_event):
            self.ui.before_event(ev)
            _orig(ev)

        d.on_event = watched
        self.cards = game.state._cards[:]
        self.director = d

        def run():
            try:
                res = game.play()
                self.ui._flush()
                self.inbox.put(("done", {"scores": getattr(d, "final_scores", None), "log": res.log}, None))
            except _Closed:
                pass
            except Exception:
                self.inbox.put(("error", {"trace": traceback.format_exc()}, None))

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def _set_delay(self, v):
        self._delay = float(v)

    def delay(self) -> float:
        """Seconds to pause after each move (read by the engine thread: no Tk calls here)."""
        return self._delay

    def close(self):
        self.closed = True
        self.top.destroy()

    # ---- main-thread message pump
    def _poll(self):
        if self.closed:
            return
        handled = False
        try:
            while True:
                kind, data, q = self.inbox.get_nowait()
                getattr(self, "_on_" + kind)(data, q)
                handled = True
                if q is not None:  # a question: draw it now, the engine waits for the answer
                    break
        except queue.Empty:
            pass
        if handled and self.zoomer.z != 1.0:  # new panels and popups come at 100%: bring them to the zoom
            self.zoomer.apply(self.side)
            if self.popup_frame is not None:
                self.zoomer.apply(self.popup_frame)
        if self._dirty:
            self._dirty = False
            self._render()
        self.top.after(30, self._poll)

    def _render(self):
        if self.snap is None:
            return
        show = [True, False, False]
        self.board.show(self.snap, names=self.names, keys=self.keys, colours=self.TUT_COLOURS, cards=self.cards,
                        show_cards=show, highlight=self.highlight, hide_events=True,
                        recent=self.recent[-14:], scores=self.final_scores,
                        title="Tutorial" + (" (watch)" if self.watch else ""))

    def _add_lines(self, lines):
        lines = [name_players(x, self.names) for x in lines]
        self.recent += lines
        self.log.config(state="normal")
        for x in lines:
            self.log.insert("end", "• " + x + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _on_board(self, data, q):
        self.snap = data["snap"]
        if (self.popup_frame is not None and not getattr(self.popup_frame, "_blocking", True)
                and self.director.required is None):
            self._hide_popup()
        self._add_lines(data["lines"])
        self._dirty = True

    def _on_popup(self, data, q):
        self.snap = data["snap"]
        step = data["step"]
        self.highlight = set(step.get("areas") or [])
        self._render()
        self._show_popup(step, data["text"], data["req"], q)
        if "actions" in self.highlight:
            self.move_box.config(highlightbackground=GOLD, highlightthickness=3)
        if q is not None and self.watch and self.auto.get():
            secs = max(1.5, len(data["text"]) / 45)
            self.top.after(int(secs * 1000), lambda: self._continue(q))

    def _show_popup(self, step, text, req, q):
        if self.popup_frame is not None:
            self.popup_frame.destroy()
        tip = step.get("tip")
        bg = "#FFF8DC" if not tip else "#E8F6EC"
        edge = GOLD if not tip else "#3DAA4E"
        f = tk.Frame(self.board, bg=edge, padx=4, pady=4)
        inner = tk.Frame(f, bg=bg, padx=14, pady=10)
        inner.pack(fill="both", expand=True)
        hdr = tk.Frame(inner, bg=bg)
        hdr.pack(fill="x")
        tk.Label(hdr, text=("TIP " if tip else "STEP ") + step["id"], bg=edge, fg=INK,
                 font=("Segoe UI", 10, "bold"), padx=6).pack(side="left")
        tk.Label(hdr, text=step["chapter"], bg=bg, fg="#8C6D1F", font=("Segoe UI", 9, "italic"),
                 wraplength=300, justify="left").pack(side="left", padx=8)
        self.popup_text = tk.Label(inner, text=text, bg=bg, fg=INK, font=("Segoe UI", 12), justify="left",
                                   wraplength=420, anchor="w")
        self.popup_text.pack(fill="x", pady=(8, 6))
        if req and not self.watch:
            tk.Label(inner, text="➤ Your move: " + req, bg=bg, fg="#1E7B34", font=("Segoe UI", 11, "bold"),
                     wraplength=420, justify="left").pack(anchor="w", pady=(0, 6))
        elif req and self.watch:
            tk.Label(inner, text="➤ Blue will: " + req, bg=bg, fg="#1E7B34", font=("Segoe UI", 10, "bold"),
                     wraplength=420, justify="left").pack(anchor="w", pady=(0, 6))
        if q is not None:
            label = "Show results" if (step.get("move") or {}).get("show_results") else "Continue  ▶"
            b = tk.Button(inner, text=label, command=lambda: self._continue(q), bg="#2D7FC1", fg="white",
                          activebackground="#3D97DD", activeforeground="white", relief="flat",
                          font=("Segoe UI", 11, "bold"), padx=14, pady=3, cursor="hand2")
            b.pack(anchor="e")
            self.top.bind("<Return>", lambda e: self._continue(q))
            b.focus_set()
        f._blocking = q is not None
        self.popup_frame = f
        self._place_popup()

    def _place_popup(self):
        if self.popup_frame is None or not self.popup_frame.winfo_exists():
            return
        # placed by the fitted (unzoomed) board, so zooming or panning the board never hides it
        b, z = self.board, self.zoomer.z if hasattr(self, "zoomer") else 1.0
        x, y = b.ox0 + 14 * b.k0, b.oy0 + 366 * b.k0
        width = min(max(300, 372 * b.k0 + 110) * z, max(300, b.winfo_width() - x - 10))
        self.popup_frame.place(x=x, y=y, width=width)
        for child in self.popup_frame.winfo_children():
            for c in child.winfo_children():
                if isinstance(c, tk.Label) and int(c.cget("wraplength") or 0) > 0:
                    c._own_wrap = True
                    c.config(wraplength=int(width - 60 * z))
        self.popup_frame.lift()

    def _continue(self, q):
        if q is None or getattr(q, "_answered", False):
            return
        q._answered = True
        self.top.unbind("<Return>")
        self._hide_popup()
        q.put(True)

    def _hide_popup(self):
        if self.popup_frame is not None:
            self.popup_frame.destroy()
            self.popup_frame = None
        self.highlight = set()
        self.move_box.config(highlightthickness=0)
        self._dirty = True

    # ---- move panel
    def _clear_panel(self):
        for c in self.move_box.winfo_children():
            c.destroy()

    def _idle_panel(self):
        self._clear_panel()
        tk.Label(self.move_box, text="Waiting for the other players…", bg="#F4EFE1", fg="#7F8C99",
                 font=("Segoe UI", 10, "italic")).pack(anchor="w")

    def _answer(self, q, value):
        if getattr(q, "_answered", False):
            return
        q._answered = True
        self._idle_panel()
        q.put(value)

    def _panel_title(self, text, hint=None):
        tk.Label(self.move_box, text="YOUR MOVE", bg="#F4EFE1", fg="#1E7B34", font=("Segoe UI", 12, "bold")).pack(
            anchor="w")
        tk.Label(self.move_box, text=text, bg="#F4EFE1", fg=INK, font=("Segoe UI", 10), wraplength=310,
                 justify="left").pack(anchor="w", pady=(0, 4))
        if hint:
            tk.Label(self.move_box, text=hint, bg="#F4EFE1", fg="#1E7B34", font=("Segoe UI", 10, "bold"),
                     wraplength=310, justify="left").pack(anchor="w", pady=(0, 4))

    def _on_choose(self, data, q):
        self._clear_panel()
        self._panel_title(data["prompt"], data.get("hint"))
        allowed = data["allowed"]
        box = _Scrollable(self.move_box)
        box.pack(fill="x")
        for i, label in enumerate(data["options"]):
            ok = allowed is None or i in allowed
            b = tk.Button(box.inner, text=label, anchor="w", justify="left", wraplength=280, relief="flat",
                          bg="#2D7FC1" if ok and allowed is not None else ("#E1E8EF" if ok else "#EEEEEE"),
                          fg="white" if ok and allowed is not None else (INK if ok else "#A0A0A0"),
                          font=("Segoe UI", 10, "bold" if ok and allowed is not None else "normal"),
                          state="normal" if ok else "disabled", cursor="hand2" if ok else "",
                          command=lambda i=i: self._answer(q, i))
            b.pack(fill="x", pady=1)
        for label, value in data["extra"]:
            tk.Button(self.move_box, text=label, relief="flat", bg="#E0A800", fg=INK, font=("Segoe UI", 10, "bold"),
                      cursor="hand2", command=lambda v=value: self._answer(q, v)).pack(fill="x", pady=(4, 0))
        # The list gets what the side panel has left (keeping room for the recent-moves log) and scrolls.
        if self.zoomer.z != 1.0:
            self.zoomer.apply(self.move_box)
        self.side.update_idletasks()
        others = self.move_box.winfo_reqheight() - box.winfo_reqheight()
        room = self.side.winfo_height() - self.move_box.winfo_y() - others - 140
        box.fit(max(110, min(room, 460)))

    def _on_prices(self, data, q):
        self._clear_panel()
        lo, hi, target = data["lo"], data["hi"], data["target"]
        txt = f"Set the price of every container in your {data['district']} district (${lo}-${hi})."
        hint = f"The tutorial asks you to put new containers in the ${target} lot." if target else None
        self._panel_title(txt, hint)
        vars_ = []
        for colour, cur in data["items"]:
            row = tk.Frame(self.move_box, bg="#F4EFE1")
            row.pack(fill="x", pady=1)
            tk.Label(row, text="  ", bg=CONTAINER[colour], relief="solid", bd=1).pack(side="left", padx=(0, 6))
            tk.Label(row, text=f"{colour}" + (f" (now ${cur})" if cur else " (new)"), bg="#F4EFE1",
                     font=("Segoe UI", 10), width=16, anchor="w").pack(side="left")
            v = tk.IntVar(value=cur if cur else (target or lo))
            tk.Spinbox(row, from_=lo, to=hi, textvariable=v, width=4, font=("Segoe UI", 11)).pack(side="left")
            vars_.append((v, cur))
        msg = tk.Label(self.move_box, text="", bg="#F4EFE1", fg="#B03A2E", font=("Segoe UI", 9))
        msg.pack(anchor="w")

        def ok():
            try:
                prices = [int(v.get()) for v, _ in vars_]
            except (tk.TclError, ValueError):
                msg.config(text="Prices must be numbers.")
                return
            if any(not lo <= p <= hi for p in prices):
                msg.config(text=f"Prices must be between ${lo} and ${hi}.")
                return
            if target is not None and any(p != target for (v, cur), p in zip(vars_, prices) if not cur):
                msg.config(text=f"Put the new container(s) at ${target}.")
                return
            self._answer(q, prices)

        tk.Button(self.move_box, text="Set prices", command=ok, bg="#2D7FC1", fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), cursor="hand2").pack(fill="x", pady=(4, 0))

    def _on_number(self, data, q):
        self._clear_panel()
        self._panel_title(data["prompt"])
        lo, hi = data["lo"], data["hi"]
        v = tk.IntVar(value=data["default"])
        row = tk.Frame(self.move_box, bg="#F4EFE1")
        row.pack(fill="x")
        tk.Spinbox(row, from_=lo, to=hi, textvariable=v, width=5, font=("Segoe UI", 13)).pack(side="left")
        tk.Scale(row, from_=lo, to=max(hi, lo), orient="horizontal", variable=v, length=200, bg="#F4EFE1",
                 highlightthickness=0, showvalue=False).pack(side="left", padx=6)

        def ok():
            try:
                x = int(v.get())
            except (tk.TclError, ValueError):
                return
            if lo <= x <= hi:
                self._answer(q, x)

        tk.Button(self.move_box, text="OK", command=ok, bg="#2D7FC1", fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), cursor="hand2").pack(fill="x", pady=(4, 0))
        for label, value in data["extra"]:
            tk.Button(self.move_box, text=label, relief="flat", bg="#E0A800", fg=INK, font=("Segoe UI", 10, "bold"),
                      cursor="hand2", command=lambda val=value: self._answer(q, val)).pack(fill="x", pady=(4, 0))

    def _on_text(self, data, q):
        self._clear_panel()
        self._panel_title(data["prompt"])
        e = tk.Entry(self.move_box, font=("Segoe UI", 11))
        e.pack(fill="x")
        e.bind("<Return>", lambda ev: self._answer(q, e.get()))
        tk.Button(self.move_box, text="OK", command=lambda: self._answer(q, e.get())).pack(fill="x")

    def _on_done(self, data, q):
        self.final_scores = data["scores"]
        self.done_log = data["log"]
        self._clear_panel()
        tk.Label(self.move_box, text="Tutorial finished!", bg="#F4EFE1", fg="#1E7B34",
                 font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Button(self.move_box, text="Save game log…", command=self._save, relief="flat", bg="#2D7FC1",
                  fg="white", font=("Segoe UI", 10, "bold")).pack(fill="x", pady=2)
        tk.Button(self.move_box, text="Open as replay", command=self._as_replay, relief="flat", bg="#2D7FC1",
                  fg="white", font=("Segoe UI", 10, "bold")).pack(fill="x", pady=2)
        self._render()

    def _save(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON game log", "*.json")])
        if path:
            with open(path, "w") as f:
                json.dump(self.done_log, f, separators=(",", ":"))

    def _as_replay(self):
        replay_from_events(self.top, self.done_log, title="Tutorial replay")

    def _on_error(self, data, q):
        messagebox.showerror("Tutorial error", data["trace"][-2000:], parent=self.top)


def _scrolled_text(master, bg=PAPER) -> tk.Text:
    """A read-only-style word-wrapped Text with a vertical scrollbar, packed to fill ``master``."""
    f = tk.Frame(master, bg=master.cget("bg"))
    f.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    t = tk.Text(f, height=12, wrap="word", bg=bg, relief="flat", font=("Segoe UI", 9), padx=6, pady=4)
    sb = tk.Scrollbar(f, orient="vertical", command=t.yview)
    t.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    t.pack(side="left", fill="both", expand=True)
    return t


def _on_wheel(e):
    """Mouse wheel over a _Scrollable (or any widget inside one) scrolls it."""
    if e.state & 0x4:  # Ctrl+wheel (and touchpad pinch) zooms instead
        return
    try:
        w = e.widget.winfo_containing(e.x_root, e.y_root)
    except (KeyError, tk.TclError, AttributeError):
        return
    while w is not None and not isinstance(w, _Scrollable):
        w = w.master
    if w is not None:
        w.canvas.yview_scroll(_wheel_steps(e), "units")


def _wheel_steps(e) -> int:
    """Wheel event -> scroll steps (negative = up); touchpads send small deltas."""
    num = getattr(e, "num", None)
    if num in (4, 5):
        return -1 if num == 4 else 1
    return -int(e.delta / 120) or (-1 if e.delta > 0 else 1)


class _Scrollable(tk.Frame):
    """A vertically scrolling frame: put children in ``.inner``, then call ``fit``."""

    def __init__(self, master, height=300):
        super().__init__(master, bg="#F4EFE1")
        self.canvas = tk.Canvas(self, bg="#F4EFE1", highlightthickness=0, height=height, yscrollincrement=12)
        self.sb = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg="#F4EFE1")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        root = self._root()
        if not getattr(root, "_wheel_bound", False):  # one app-wide handler serves every _Scrollable
            root.bind_all("<MouseWheel>", _on_wheel, add="+")
            root.bind_all("<Button-4>", _on_wheel, add="+")
            root.bind_all("<Button-5>", _on_wheel, add="+")
            root._wheel_bound = True

    def fit(self, max_height: int) -> None:
        """Shrink to the content when it is short; otherwise cap at max_height and show the scrollbar."""
        self.inner.update_idletasks()
        need = self.inner.winfo_reqheight()
        self.canvas.configure(height=min(need, max_height))
        if need <= max_height:
            self.sb.pack_forget()
        self.canvas.yview_moveto(0)


class _Zoomer:
    """Window zoom: Ctrl + / Ctrl - / Ctrl 0, and Ctrl+wheel (a touchpad pinch arrives as Ctrl+wheel).

    Text and panels (fonts, wrap widths, side-panel widths) scale by ``z``; the board, which already
    fits itself to the window, magnifies by ``z`` too once z > 1 and can then be dragged or scrolled."""

    MIN, MAX, STEP = 0.5, 3.0, 1.15

    def __init__(self, top, boards=()):
        self.top, self.boards, self.z = top, list(boards), 1.0
        self._pending = False
        top._zoomer = self
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            top.bind(seq, lambda e: self.set(self.z * self.STEP))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            top.bind(seq, lambda e: self.set(self.z / self.STEP))
        for seq in ("<Control-0>", "<Control-KP_0>"):
            top.bind(seq, lambda e: self.set(1.0))
        top.bind("<Control-MouseWheel>", self._wheel)
        top.bind("<Control-Button-4>", self._wheel)
        top.bind("<Control-Button-5>", self._wheel)

    def _wheel(self, e):
        num = getattr(e, "num", None)
        notches = (1 if num == 4 else -1) if num in (4, 5) else e.delta / 120  # pinch: many small deltas
        at = None  # zoom the board around the pointer when the pinch is over it
        for b in self.boards:
            if b.winfo_exists() and b.winfo_containing(e.x_root, e.y_root) is b:
                at = (b, e.x_root - b.winfo_rootx(), e.y_root - b.winfo_rooty())
        self.set(self.z * self.STEP ** notches, at)
        return "break"

    def set(self, z: float, at=None) -> None:
        """New zoom; ``at`` = (board, x, y) keeps that pixel of that board in place."""
        z = max(self.MIN, min(self.MAX, z))
        if abs(z - 1.0) < 0.005:  # undo float drift from repeated Ctrl+/Ctrl-
            z = 1.0
        if z == self.z:
            return
        self.z = z
        for b in self.boards:
            if b.winfo_exists():
                b.set_zoom(z, at[1:] if at is not None and at[0] is b else None)
        if not self._pending:  # a pinch sends a burst of events: restyle the widgets once per burst
            self._pending = True
            self.top.after_idle(self.apply)

    def apply(self, widget=None) -> None:
        """Scale every widget under ``widget`` (default: the window) to the current zoom.
        Widgets made later (new move panels, popups) are picked up by calling this again."""
        self._pending = False
        stack = [widget or self.top]
        while stack:
            w = stack.pop()
            if not w.winfo_exists():
                continue
            stack.extend(w.winfo_children())
            if isinstance(w, BoardCanvas):
                continue
            self._scale(w)

    def _scale(self, w) -> None:
        z = self.z
        opts = w.keys()
        if "font" in opts:
            if not hasattr(w, "_base_font"):
                w._base_font = w.cget("font")
            f = _scaled_font(w, w._base_font, z)
            if f is not None:
                w.configure(font=f)
        if "wraplength" in opts and not getattr(w, "_own_wrap", False):
            if not hasattr(w, "_base_wrap"):
                w._base_wrap = int(float(str(w.cget("wraplength")) or 0))
            if w._base_wrap:
                w.configure(wraplength=int(w._base_wrap * z))
        if isinstance(w, tk.Frame) and not isinstance(w, (tk.Canvas, _Scrollable)):
            if not hasattr(w, "_base_width"):
                w._base_width = int(w.cget("width"))
            if w._base_width:
                w.configure(width=int(w._base_width * z))
        if isinstance(w, tk.Scale):
            if not hasattr(w, "_base_len"):
                w._base_len = int(w.cget("length"))
            w.configure(length=int(w._base_len * z))
        if isinstance(w, tk.Text):  # tag fonts (e.g. bold headers in the move list)
            bases = w.__dict__.setdefault("_base_tags", {})
            for tag in w.tag_names():
                if tag not in bases:
                    font = w.tag_cget(tag, "font")
                    if not font:
                        continue
                    bases[tag] = font
                f = _scaled_font(w, bases[tag], z)
                if f is not None:
                    w.tag_configure(tag, font=f)


def _scaled_font(w, base, z):
    """('Segoe UI', 10, 'bold') scaled by z; None for named fonts (TkDefaultFont etc.)."""
    parts = w.tk.splitlist(base) if isinstance(base, str) else tuple(base)
    if len(parts) < 2:
        return None
    try:
        size = int(float(parts[1]))
    except (TypeError, ValueError):
        return None
    new = round(abs(size) * z)
    new = max(5, new) * (1 if size >= 0 else -1)
    return (parts[0], new) + tuple(parts[2:])


# ------------------------------------------------------------------ launcher

class Launcher:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Container")
        root.configure(bg="#1C3550")
        tk.Label(root, text="CONTAINER", bg="#1C3550", fg=GOLD, font=("Segoe UI", 28, "bold")).pack(pady=(18, 0))
        tk.Label(root, text="simulator • replays • tutorial", bg="#1C3550", fg="#C9D6E3",
                 font=("Segoe UI", 11)).pack(pady=(0, 14))
        btn = dict(bg="#2D7FC1", fg="white", activebackground="#3D97DD", activeforeground="white", relief="flat",
                   font=("Segoe UI", 12, "bold"), width=32, pady=6, cursor="hand2")
        tk.Button(root, text="Tutorial: play it yourself", command=lambda: TutorialWindow(root, False), **btn).pack(pady=4)
        tk.Button(root, text="Tutorial: watch it", command=lambda: TutorialWindow(root, True), **btn).pack(pady=4)
        tk.Button(root, text="Open a game log…", command=self.open_log, **btn).pack(pady=4)
        box = tk.Frame(root, bg="#1C3550")
        box.pack(pady=(12, 4))
        tk.Label(box, text="Bot game lineup", bg="#1C3550", fg="white", font=("Segoe UI", 10)).grid(row=0, column=0,
                                                                                                     sticky="w")
        self.lineup = tk.StringVar(value="producer,trader,bluffer,producer-v0")
        tk.Entry(box, textvariable=self.lineup, width=36, font=("Segoe UI", 10)).grid(row=0, column=1, padx=6)
        tk.Label(box, text="seed", bg="#1C3550", fg="white", font=("Segoe UI", 10)).grid(row=1, column=0, sticky="w")
        self.seed = tk.IntVar(value=1)
        tk.Spinbox(box, from_=0, to=10 ** 9, textvariable=self.seed, width=10).grid(row=1, column=1, sticky="w",
                                                                                     padx=6)
        tk.Button(root, text="Watch a bot game", command=self.bot_game, **btn).pack(pady=(4, 18), padx=30)
        _Zoomer(root)

    def open_log(self):
        path = filedialog.askopenfilename(filetypes=[("JSON game log", "*.json"), ("All files", "*.*")])
        if path:
            try:
                open_replay(self.root, path)
            except Exception as e:  # noqa: BLE001 - show any load problem
                messagebox.showerror("Cannot open log", str(e))

    def bot_game(self):
        from .bots import BOTS

        lineup = [x.strip() for x in self.lineup.get().split(",") if x.strip()]
        bad = [b for b in lineup if b not in BOTS]
        if not 3 <= len(lineup) <= 5 or bad:
            messagebox.showerror("Lineup", f"Name 3-5 bots from: {', '.join(BOTS)}")
            return
        show_bot_game(self.root, lineup, int(self.seed.get()))


def show_bot_game(root, lineup, seed, options=None):
    res, frames = record_game(lineup, seed, options)
    return replay_from_events(root, res.log, title=f"Container - {', '.join(lineup)} (seed {seed})", frames=frames)


# ------------------------------------------------------------------ entry points

def _fit_window(top):
    try:
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        w, h = int(sw * 0.92), int(sh * 0.86)
        top.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}")
    except tk.TclError:
        pass
    top.configure(bg="#1C3550")


def _dpi_aware():
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001 - not Windows / not available
        pass


def new_root() -> tk.Tk:
    _dpi_aware()
    root = tk.Tk()
    return root


def run_launcher():
    root = new_root()
    Launcher(root)
    root.mainloop()


def run_replay(path: str):
    root = new_root()
    open_replay(root, path)
    root.mainloop()


def run_bot_game(lineup, seed, options=None):
    root = new_root()
    show_bot_game(root, lineup, seed, options)
    root.mainloop()


def run_tutorial_gui(watch: bool = False, tips: bool = True):
    root = new_root()
    TutorialWindow(root, watch, tips)
    root.mainloop()
