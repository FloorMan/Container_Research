"""Tutorial mode: a scripted 3-player game (You = Blue vs Red and Yellow) with popups loaded from
docs/tutorial/tutorial_steps.json.

* Steps are data: id, chapter, trigger (plain text), highlight, text, requires, tip, plus the
  structured fields ``when`` / ``move`` / ``mode`` / ``areas`` / ``template`` (see
  docs/tutorial/add_triggers.py). Triggers are matched against the engine's JSON log events and a
  few engine hook points (decision, delivery_start, delivery_bids, game_over).
* Red and Yellow (and your own non-required moves) follow a fixed script through Chapter 6; after
  that the bots play normally (Red = producer, Yellow = trader) and only conditional/Tip popups fire.
* Play mode: the game pauses at each popup until Continue or the exact required move.
  Watch mode: a bot plays Blue, pausing ``pause`` seconds (default 2) on each popup.
* Rule numbers in popups come from engine constants (``template`` fields), not from the text.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import model as M
from . import money
from .bot import Bot
from .bots import ProducerBot, TraderBot, heuristic_value, lot_value
from .engine import Game, GameResult
from .model import (
    COLOUR_NAMES, NUM_COLOURS, SCORING_CARDS, TWO_VALUE, Bank, GameOptions, GameState, LoanDecision,
    Player,
)
from .render import describe_event, render_scores, render_snapshot
from .engine import snapshot

STEPS_PATH = Path(__file__).resolve().parents[2] / "docs" / "tutorial" / "tutorial_steps.json"
NAMES = ["you", "red", "yellow"]
SEAT = {n: i for i, n in enumerate(NAMES)}
DISPLAY = ["You (Blue)", "Red", "Yellow"]
BLUE, WHITE, YELLOW, RED, GREEN = range(5)
SEAT_COLOUR = [BLUE, RED, YELLOW]


def load_steps(path: Optional[str] = None) -> dict:
    with open(path or STEPS_PATH, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------ the tutorial table

def tutorial_state(seed: int = 2026, options: Optional[GameOptions] = None) -> GameState:
    """The fixed tutorial setup: You=Blue (seat 0, first player), Red (seat 1), Yellow (seat 2,
    on your right). Standard 3-player rules setup with fixed colours, cards and Bank lots."""
    o = options or GameOptions()
    o.ruleset, o.log = "anniversary", True
    n = 3
    per = M.CONTAINERS_PER_COLOUR[o.length][0]
    supply = [per] * NUM_COLOURS
    factories_left = [M.factories_per_colour(n)] * NUM_COLOURS
    players = []
    for c in SEAT_COLOUR:
        factories_left[c] -= 1
        supply[c] -= 1
        p = Player(factories=[c], bluff=money.BLUFF_CARDS)
        p.factory.add(c, 2, 1)
        players.append(p)
    lots = [[0] * NUM_COLOURS for _ in range(M.NUM_BANK_LOTS)]
    lots[0][WHITE] += 1
    lots[0][GREEN] += 1
    lots[1][BLUE] += 1
    for c in (WHITE, GREEN, BLUE):
        supply[c] -= 1
    bank = Bank(lots, M.BANK_CASH_LOTS_START[:], [], M.bank_tokens(n))
    # Cards: yours has red as the two-value colour.
    return GameState(
        num_players=n, options=o, players=players, supply=supply, factories_left=factories_left,
        warehouses_left=M.warehouses_in_supply(n) - n, removed=0, bank=bank, first_player=0, current=0,
        _cards=[0, 3, 1],
    )


# Scripted moves through Chapter 6, keyed by engine turn number. Patterns match legal actions
# (see match_action). Blue's entries are played for you unless a popup requires the move.
SCRIPT = {
    1: {"you": [{"kind": "produce"}, {"kind": "sail", "to": "yellow.harbor"}]},
    2: {"red": [{"kind": "factory_purchase", "seller": "you", "count": 1}, {"kind": "build_warehouse"}]},
    3: {"yellow": [{"kind": "produce"}, {"kind": "pass"}]},
    4: {"you": [{"kind": "build_factory", "colour": "green"},
                {"kind": "factory_purchase", "seller": "red", "count": 1, "price": 2}]},
    5: {"red": [{"kind": "build_warehouse"}, {"kind": "factory_purchase", "seller": "yellow", "count": 2}]},
    6: {"yellow": [{"kind": "sail", "to": "you.harbor"}, {"kind": "pass"}]},
    7: {"you": [{"kind": "sail", "to": "ocean"}, {"kind": "sail", "to": "red.harbor"}]},
    8: {"red": [{"kind": "produce"}, {"kind": "pass"}]},
    9: {"yellow": [{"kind": "produce"}, {"kind": "pass"}]},
    10: {"you": [{"kind": "sail", "to": "ocean"}, {"kind": "sail", "to": "island"}]},
    11: {"red": [{"kind": "pass"}, {"kind": "pass"}]},
    12: {"yellow": [{"kind": "sail", "to": "ocean"}, {"kind": "sail", "to": "island"}]},
    13: {"you": [{"kind": "build_warehouse"}, {"kind": "build_factory"}]},
    14: {"red": [{"kind": "pass"}, {"kind": "pass"}]},
    15: {"yellow": [{"kind": "pass"}, {"kind": "pass"}]},
    16: {"you": [{"kind": "produce"}, {"kind": "build_warehouse"}]},
    17: {"red": [{"kind": "pass"}, {"kind": "pass"}]},
    18: {"yellow": [{"kind": "pass"}, {"kind": "pass"}]},
    19: {"you": [{"kind": "call_bank", "lot_kind": "container", "bid": 3}, {"kind": "pass"}]},
    20: {"red": [{"kind": "pass"}, {"kind": "pass"}]},
    21: {"yellow": [{"kind": "pass"}, {"kind": "pass"}]},
}
SCRIPT_LAST_TURN = max(SCRIPT)
SCRIPT_GRACE_TURNS = 6
# Factory/harbor prices set by the scripted bots (new containers; existing ones keep their price).
SCRIPT_PRICES = {"red": {"factory": 2, "harbor": 3}, "yellow": {"factory": 2, "harbor": 4}, "you": {"factory": 2, "harbor": 4}}
# Delivery bids while scripted: {deliverer: {bidder: bid}}.
SCRIPT_BIDS = {"you": {"red": 9, "yellow": 6}, "yellow": {"you": 4, "red": 2}, "red": {"you": 0, "yellow": 0}}
# $0 bluff cards added to scripted bids (seller -> bidder -> count). Bids use the fewest cards
# from the bidder's hand: on your first load Red bids $9 in 5 cards ($2+$2+$2+$2+$1) and Yellow
# $6 in 2 cards ($5+$1) plus one bluff card. At Yellow's delivery (step 4.10) Blue's watch-mode
# bid is $4 ($2+$2) plus one bluff card.
SCRIPT_BLUFFS = {"you": {"yellow": 1}, "red": {"you": 2, "yellow": 1}, "yellow": {"you": 1}}


def _loc_name(loc: tuple) -> str:
    if loc[0] == "harbor":
        return f"{NAMES[loc[1]]}.harbor"
    return loc[0]


def match_action(pat: dict, a: M.Action) -> bool:
    if a.kind != pat["kind"]:
        return False
    if "seller" in pat and a.seller != SEAT[pat["seller"]]:
        return False
    if "to" in pat and _loc_name(a.to) != pat["to"]:
        return False
    if "count" in pat and sum(g.count for g in a.items) != pat["count"]:
        return False
    if "price" in pat and any(g.price != pat["price"] for g in a.items):
        return False
    if "colour" in pat and COLOUR_NAMES[a.colour] != pat["colour"]:
        return False
    if "lot_kind" in pat and a.lot[0] != pat["lot_kind"]:
        return False
    if "bid" in pat and a.bid != pat["bid"]:
        return False
    return True


def describe_move(move: Optional[dict]) -> str:
    if not move:
        return "Continue"
    if "action" in move:
        return _pat_text(move["action"])
    if "actions" in move:
        return ", then ".join(_pat_text(p) for p in move["actions"])
    if "set_prices" in move:
        return f"price the new container(s) at ${move['set_prices']['new_price']}"
    if "harbor_purchase" in move:
        return f"buy {move['harbor_purchase']['count']} containers"
    if "accept" in move:
        return "accept the bid" if move["accept"] else "buy out"
    if "bid" in move:
        return "place a bid (you may add up to 2 $0 bluff cards)"
    if "loan" in move:
        return "take a loan"
    return "Continue"


def _pat_text(p: dict) -> str:
    bits = [p["kind"].replace("_", " ")]
    for k in ("colour", "seller", "to", "count", "price", "lot_kind", "bid"):
        if k in p:
            bits.append(f"{k}={p[k]}")
    return " ".join(bits)


# ------------------------------------------------------------------ user interface

class TextUI:
    """Terminal UI. ``interactive`` = play mode (waits for input); otherwise watch mode."""

    def __init__(self, interactive: bool, pause: float = 2.0, color: bool = False, out=print, inp=input,
                 show_events: bool = True):
        self.interactive, self.pause, self.color = interactive, pause, color
        self.out, self.inp, self.show_events = out, inp, show_events

    def board(self, state, areas=None, cards=None):
        self.out(render_snapshot(snapshot(state), None, cards, self.color, DISPLAY, set(areas or ())))

    def event(self, text: str):
        if self.show_events:
            self.out(f"  . {text}")

    def popup(self, step: dict, text: str, state, cards):
        self.board(state, step.get("areas"), cards)
        tag = "Tip" if step.get("tip") else "Step"
        width = 76
        self.out("+" + "-" * width + "+")
        self.out(f"| {tag} {step['id']}  ({step['chapter']})".ljust(width + 1) + "|")
        for line in _wrap(text, width - 2):
            self.out(f"| {line}".ljust(width + 1) + "|")
        move = step.get("move")
        if move and not move.get("show_results"):
            req = describe_move(move) + ("  (or Enter to let the tutorial do it)" if step.get("optional") else "")
            self.out(f"| > {req}".ljust(width + 1) + "|")
        self.out("+" + "-" * width + "+")
        if self.interactive:
            if not move or move.get("show_results"):
                self.inp("[Enter] " + ("Show results" if move else "Continue") + " ")
        elif self.pause:
            time.sleep(self.pause)

    def ask(self, prompt: str) -> str:
        return self.inp(prompt).strip()


def _wrap(text: str, width: int) -> list:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


class NullUI(TextUI):
    """Records popups; no output, no pauses (for tests)."""

    def __init__(self):
        super().__init__(False, 0, out=lambda *a: None)
        self.shown = []

    def popup(self, step, text, state, cards):
        self.shown.append((step["id"], text))


# ------------------------------------------------------------------ director

class Director:
    def __init__(self, data: dict, ui: TextUI, tips: bool = True):
        self.data = data
        self.steps = {s["id"]: s for s in data["steps"]}
        self.sequence = data["sequence"]
        self.ui = ui
        self.tips = tips
        self.game: Optional[Game] = None
        self.pos = 0
        self.closed: set = set()
        self.fired: list = []
        self.skipped: list = []
        self.required = None  # (step, [move parts])
        self.armed_chapters: set = set()
        self.ctx: dict = {}
        self.counts: dict = {}
        self.trackers = {"harbor_full": 0, "factory_full": 0, "idle_cash": 0, "bought_this_turn": False,
                         "harbor_sold_this_turn": False, "blue_turns": 0, "last_high_winner": None,
                         "high_streak": 0}
        self.scripted = True

    # --- helpers
    @property
    def state(self) -> GameState:
        return self.game.state

    def chapter_key(self, sid: str) -> str:
        return sid.split(".")[0]

    def is_armed(self, step: dict) -> bool:
        key = self.chapter_key(step["id"])
        if key == "T":
            return self.data["chapter_arms"]["T"] in self.closed
        return key in self.armed_chapters

    # --- event processing
    def on_event(self, ev: dict) -> None:
        self._track(ev)
        if self.ui.show_events and ev["type"] not in ("decision", "delivery_start", "delivery_bids", "game_over",
                                                     "your_bid", "turn_end", "prices", "setup"):
            self.ui.event(describe_event(ev))
        while True:
            progressed = False
            while self.required is None and self.pos < len(self.sequence):
                s = self.steps[self.sequence[self.pos]]
                if s["tip"] and not self.tips:
                    self.pos += 1
                    self.closed.add(s["id"])
                    self.skipped.append(s["id"])
                elif self._matches(s, ev):
                    self.pos += 1
                    self._fire(s, ev)
                else:
                    break
            for s in self.data["steps"]:
                if (s["mode"] == "conditional" and s["id"] not in self.closed and s["id"] not in self.fired
                        and (self.tips or not s["tip"]) and self.is_armed(s) and self._matches(s, ev)):
                    self._fire(s, ev)
                    progressed = True
            if not progressed:
                break

    def _fire(self, s: dict, ev: dict) -> None:
        self.armed_chapters.add(self.chapter_key(s["id"]))
        self.fired.append(s["id"])
        text = self.render_text(s)
        cards = None
        self.ui.popup(s, text, self.state, cards)
        move = s.get("move")
        if move and not move.get("show_results"):
            parts = move["actions"] if "actions" in move else [move]
            self.required = (s, list(parts))
        else:
            self._close(s)

    def _close(self, s: dict) -> None:
        self.closed.add(s["id"])
        if s["id"] == self.data["script_ends_after"]:
            self.scripted = False

    def render_text(self, s: dict) -> str:
        tpl = s.get("template")
        if not tpl:
            return s["text"]
        ctx = self.context()

        class D(dict):
            def __missing__(self, k):
                return "?"

        return tpl.format_map(D(ctx))

    # --- required moves
    def required_part(self, kind: str):
        """The pending required move part if it is of this kind, else None."""
        if self.required is None:
            return None
        part = self.required[1][0]
        key = "action" if ("kind" in part or "action" in part) else next(iter(part))
        if kind == "action" and ("kind" in part or "action" in part):
            return part.get("action", part)
        if key == kind:
            return part[kind]
        return None

    def move_done(self) -> None:
        step, parts = self.required
        parts.pop(0)
        if not parts:
            self.required = None
            self._close(step)

    # --- matching
    def _matches(self, s: dict, ev: dict) -> bool:
        w = s["when"]
        if "after" in w:
            return w["after"] in self.closed
        if w["event"] != "any" and w["event"] != ev["type"]:
            return False
        t = ev["type"]
        for key in ("player", "seller", "victim"):
            val = ev[key] if key in ev else ev.get("action", {}).get(key)
            if key in w and val != SEAT[w[key]]:
                return False
        if "bidder" in w and ev.get("seller") == SEAT[w["bidder"]]:
            return False
        if "kind" in w and (t != "action" or ev["action"]["kind"] != w["kind"]):
            return False
        if "to" in w:
            to = ev["action"].get("to", {})
            name = f"{NAMES[to['owner']]}.harbor" if to.get("at") == "harbor" else to.get("at")
            if name != w["to"]:
                return False
        if "accepted" in w and ev.get("accepted") != w["accepted"]:
            return False
        if w.get("first"):
            key = (t, ev.get("player"), ev.get("action", {}).get("kind"))
            if self.counts.get(key, 0) != 1:
                return False
        if "nth_turn" in w and (self.trackers["blue_turns"] != w["nth_turn"] or self.state.actions_left != 2):
            return False
        if "condition" in w and not self._condition(w["condition"], w.get("value"), ev):
            return False
        return True

    def _condition(self, name: str, v, ev: dict) -> bool:
        st = self.state
        me = st.players[0]
        tr = self.trackers
        if name == "your_cash_below":
            return me.cash < v
        if name == "your_island_colour_at_least":
            return max(me.island) >= v
        if name == "your_island_colours":
            return sum(1 for x in me.island if x) == v
        if name == "min_supply_at_most":
            return min(st.supply) <= v
        if name == "exhausted_colours_at_least":
            return st.exhausted_colours() >= v
        if name == "container_lot_available":
            return any(a.kind == "call_bank" and a.lot[0] == "container" for a in ev.get("legal", []))
        if name == "tie":
            return bool(ev.get("tie"))
        if name == "load_has_your_two_value":
            two = SCORING_CARDS[st._cards[0]].index(TWO_VALUE)
            return ev["lot"].containers[two] > 0
        if name == "harbor_full_unsold_turns":
            return tr["harbor_full"] >= v
        if name == "factory_full_turns":
            return tr["factory_full"] >= v
        if name == "idle_cash_turns":
            return tr["idle_cash"] >= v
        if name == "bid_above_load_value":
            return ev["bid"] > ev["value"]
        if name == "opponent_won_twice_high":
            return tr["high_streak"] >= 2
        if name == "third_factory_before_second_warehouse":
            return len(me.factories) == 2 and me.warehouses < 2
        if name == "winner_is_leader_with_two_value":
            w = ev["winner"]
            leader = max(range(1, 3), key=lambda i: st.players[i].cash + 6 * sum(st.players[i].island))
            two = SCORING_CARDS[st._cards[w]].index(TWO_VALUE)
            return w == leader and ev["lot"].containers[two] > 0
        if name == "near_default":
            return me.loans == 2 and me.cash < 3
        if name == "cheap_opponent_harbor":
            return any(sum(g.count for g in st.players[i].harbor.groups() if g.price <= 3) >= v for i in (1, 2))
        raise ValueError(f"unknown condition {name}")

    # --- trackers and template context
    def _track(self, ev: dict) -> None:
        t = ev["type"]
        tr = self.trackers
        key = (t, ev.get("player"), ev.get("action", {}).get("kind") if t == "action" else None)
        self.counts[key] = self.counts.get(key, 0) + 1
        if t == "turn_start" and ev["player"] == 0:
            tr["blue_turns"] += 1
            tr["bought_this_turn"] = False
        if t == "action" and ev["player"] == 0 and ev["action"]["kind"] in ("factory_purchase", "harbor_purchase"):
            tr["bought_this_turn"] = True
            if ev["action"]["kind"] == "factory_purchase":
                self.ctx["harbor_buy_price"] = ev["action"]["items"][0][1]
        if t == "anchor_purchase":
            if ev["player"] == 0:
                tr["bought_this_turn"] = True
            if ev["seller"] == 0:
                tr["harbor_sold_this_turn"] = True
                self.ctx["harbor_sale_price"] = ev["items"][0][1]
        if t == "action" and ev["action"]["kind"] == "factory_purchase" and ev["action"]["seller"] == 0:
            self.ctx["sale_price"] = sum(p * n for _, p, n in ev["action"]["items"])
        if t == "turn_end" and ev["player"] == 0:
            st = self.state
            tr["harbor_full"] = tr["harbor_full"] + 1 if st.harbor_free(0) == 0 and not tr["harbor_sold_this_turn"] else 0
            tr["harbor_sold_this_turn"] = False
            tr["factory_full"] = tr["factory_full"] + 1 if st.factory_free(0) == 0 else 0
            tr["idle_cash"] = tr["idle_cash"] + 1 if st.players[0].cash >= 15 and not tr["bought_this_turn"] else 0
        if t == "delivery":
            w = ev["winner"] if ev["accepted"] else ev["seller"]
            if w != 0 and ev["price"] >= 10:
                tr["high_streak"] = tr["high_streak"] + 1 if tr["last_high_winner"] == w else 1
                tr["last_high_winner"] = w
            else:
                tr["high_streak"], tr["last_high_winner"] = 0, None
        if t == "delivery_start":
            self.ctx["lot_obj"] = ev["lot"]
        if t == "delivery_bids":
            bids = ev["bids"]
            self.ctx["bids_text"] = " and ".join(f"{DISPLAY[s]} bid ${b}" for s, b in bids) + "."
            self.ctx["winner_name"] = DISPLAY[ev["winner"]]
            self.ctx["price"] = ev["price"]
            self.ctx["double_price"] = 2 * ev["price"]
        if t == "delivery":
            self.ctx["winner_name"] = DISPLAY[ev["winner"] if ev["accepted"] else ev["seller"]]
        if t == "bank_win" and ev["player"] == 0:
            self.ctx["bank_bid"] = ev["bid"]
        if t == "game_end":
            sc = ev["scores"][0]
            self.ctx.update({
                "island_value": sc["island_value"], "your_total": sc["total"],
                "your_loan_penalty": sc["loan_penalty"],
                "leftover_total": sc["ship_value"] + sc["holding_value"] + sc["harbor_value"],
                "discarded_text": f"{sc['discarded_count']} {sc['discarded']}" if sc["discarded"] else "nothing",
            })
            self.final_scores = ev["scores"]

    def context(self) -> dict:
        st = self.state
        me = st.players[0]
        card = SCORING_CARDS[st._cards[0]]
        two = card.index(TWO_VALUE)
        c = {
            "produce_wage": M.PRODUCE_WAGE, "interest": M.INTEREST_PER_LOAN,
            "factory_price_min": M.PRICE_RANGE["factory"][0], "factory_price_max": M.PRICE_RANGE["factory"][1],
            "harbor_price_min": M.PRICE_RANGE["harbor"][0], "harbor_price_max": M.PRICE_RANGE["harbor"][1],
            "factory_storage": M.FACTORY_STORAGE_PER_FACTORY,
            "factory_costs": ", ".join("free" if x == 0 else f"${x}" for x in M.FACTORY_COST),
            "warehouse_costs": ", ".join("free" if x == 0 else f"${x}" for x in M.WAREHOUSE_COST),
            "next_factory_cost": M.FACTORY_COST[len(me.factories)] if len(me.factories) < M.MAX_FACTORIES else "-",
            "max_warehouses": M.MAX_WAREHOUSES, "ship_capacity": M.SHIP_CAPACITY,
            "loan_amount": M.LOAN_AMOUNT, "max_loans": M.MAX_LOANS, "loan_penalty": M.LOAN_PENALTY,
            "two_value_high": M.TWO_VALUE_HIGH, "two_value_low": M.TWO_VALUE_LOW,
            "two_value_colour": COLOUR_NAMES[two],
            "leftover_ship": M.LEFTOVER_SHIP, "leftover_harbor": M.LEFTOVER_HARBOR,
            "leftover_factory": M.LEFTOVER_FACTORY,
            "card_text": ", ".join(f"{COLOUR_NAMES[i]} ${'10/5' if v == TWO_VALUE else v}" for i, v in enumerate(card)),
        }
        c.update(self.ctx)
        if "sale_price" in c:
            c["sale_profit"] = c["sale_price"] - M.PRODUCE_WAGE
        lot = self.ctx.get("lot_obj")
        if lot is not None:
            c["load_text"] = ", ".join(f"{n} {COLOUR_NAMES[i]}" for i, n in enumerate(lot.containers) if n)
            c["load_value"] = sum(n * (M.TWO_VALUE_LOW if card[i] == TWO_VALUE else card[i])
                                  for i, n in enumerate(lot.containers))
        return c


# ------------------------------------------------------------------ players

class _Scripted(Bot):
    """Shared scripted behaviour: follow SCRIPT while the director says so."""

    def __init__(self, seat: int, director: Director, fallback: Bot):
        self.seat, self.d, self.fallback = seat, director, fallback
        self.who = NAMES[seat]

    def name(self):
        return f"tutorial-{self.who}"

    def scripted_pattern(self, view):
        if self.d.scripted and view.state.turn > SCRIPT_LAST_TURN + SCRIPT_GRACE_TURNS:
            # The player's own choices took the game off the script (e.g. a different bid kept
            # their cash too high for step 6.1): stop scripting rather than pass forever.
            self.d.scripted = False
        if not self.d.scripted:
            return None
        plan = SCRIPT.get(view.state.turn, {}).get(self.who)
        if not plan:
            return {"kind": "pass"}
        idx = 2 - view.state.actions_left
        return plan[idx] if idx < len(plan) else {"kind": "pass"}

    def choose_action(self, view, legal):
        pat = self.scripted_pattern(view)
        if pat is None:
            return self.fallback.choose_action(view, legal)
        for i, a in enumerate(legal):
            if match_action(pat, a):
                return i
        raise RuntimeError(f"tutorial script: {self.who} cannot play {pat} on turn {view.state.turn} "
                           f"(cash {view.player.cash}; legal: {[str(a) for a in legal][:12]})")

    def set_prices(self, view, district, items):
        if not self.d.scripted:
            return self.fallback.set_prices(view, district, items)
        p = SCRIPT_PRICES[self.who][district]
        return [cur if cur else p for _, cur in items]

    def harbor_purchase(self, view, seller, options):
        if not self.d.scripted:
            return self.fallback.harbor_purchase(view, seller, options)
        return max(range(len(options)), key=lambda i: sum(g.count for g in options[i]))

    def auction_bid(self, view, lot):
        if not self.d.scripted:
            return self.fallback.auction_bid(view, lot)
        return SCRIPT_BIDS.get(NAMES[lot.seller], {}).get(self.who, 0)

    def auction_bluffs(self, view, lot, bid):
        if not self.d.scripted:
            return self.fallback.auction_bluffs(view, lot, bid)
        return SCRIPT_BLUFFS.get(NAMES[lot.seller], {}).get(self.who, 0)

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        if not self.d.scripted:
            return self.fallback.accept_or_buyout(view, lot, top_bid, top_bidder)
        return True

    def manage_loans(self, view):
        if not self.d.scripted:
            return self.fallback.manage_loans(view)
        return LoanDecision()


class Opponent(_Scripted):
    pass


class BluePlayer(_Scripted):
    """You. Required moves come from the popups; in watch mode they are made automatically, in
    play mode you type them. Other moves follow the script until Chapter 6 ends; then the watch
    bot (trader) or you play freely."""

    def __init__(self, director: Director, ui: TextUI, watch: bool):
        super().__init__(0, director, TraderBot())
        self.ui, self.watch = ui, watch

    def name(self):
        return "you"

    # ---- actions
    def choose_action(self, view, legal):
        req = self.d.required_part("action")
        if req is not None:
            matching = [i for i, a in enumerate(legal) if match_action(req, a)]
            if not matching:
                raise RuntimeError(f"required move {req} not legal on turn {view.state.turn}")
            pat = self.scripted_pattern(view)
            preferred = [i for i in matching if pat is not None and match_action(pat, legal[i])] or matching
            choice = preferred[0] if self.watch or self._optional_auto() else self._ask_action(legal, matching)
            self.d.move_done()
            return choice
        if self.d.scripted or self.watch:
            return super().choose_action(view, legal)
        return self._ask_action(legal, None)

    def _optional_auto(self) -> bool:
        step = self.d.required[0]
        if not step.get("optional"):
            return False
        ans = self.ui.ask("Do it yourself (number below), or Enter to let the tutorial do it: ")
        self._pending_answer = ans
        return ans == ""

    def _ask_action(self, legal, allowed):
        self.last_legal, self.last_allowed = legal, allowed
        pre = getattr(self, "_pending_answer", None)
        self._pending_answer = None
        if pre is None:
            self._list(legal)
        while True:
            ans = pre if pre is not None else self.ui.ask(f"Action number (0-{len(legal) - 1}), ? to list: ")
            pre = None
            if ans == "?":
                self._list(legal)
                continue
            try:
                i = int(ans)
            except ValueError:
                continue
            if not 0 <= i < len(legal):
                continue
            if allowed is not None and i not in allowed:
                self.ui.out(f"  Not this time: the tutorial needs '{describe_move(self.d.required[1][0])}'.")
                continue
            return i

    def _list(self, legal):
        for i, a in enumerate(legal):
            self.ui.out(f"  {i:3}: {a}")

    # ---- callbacks
    def set_prices(self, view, district, items):
        req = self.d.required_part("set_prices")
        if req is not None and req["district"] == district:
            target = req["new_price"]
            if self.watch:
                prices = [cur if cur else target for _, cur in items]
            else:
                prices = self._ask_prices(district, items, target)
            self.d.move_done()
            return prices
        if self.d.scripted or self.watch:
            return super().set_prices(view, district, items)
        return self._ask_prices(district, items, None)

    def _ask_prices(self, district, items, target):
        self.last_prices = (district, items, target)
        lo, hi = M.PRICE_RANGE[district]
        while True:
            desc = ", ".join(f"{COLOUR_NAMES[c]}(${p})" if p else f"{COLOUR_NAMES[c]}(new)" for c, p in items)
            ans = self.ui.ask(f"Prices for your {district} [{desc}] as numbers ${lo}-${hi}, space separated: ")
            try:
                prices = [int(x) for x in ans.replace(",", " ").split()]
            except ValueError:
                continue
            if len(prices) != len(items) or any(not lo <= p <= hi for p in prices):
                continue
            if target is not None and any(p != target for (c, cur), p in zip(items, prices) if cur == 0):
                self.ui.out(f"  The tutorial asks you to put the new container(s) in the ${target} lot.")
                continue
            return prices

    def harbor_purchase(self, view, seller, options):
        req = self.d.required_part("harbor_purchase")
        if req is not None:
            ok = [i for i, o in enumerate(options) if sum(g.count for g in o) == req["count"]]
            if self.watch:
                choice = ok[0]
            else:
                choice = self._ask_option(options, ok)
            self.d.move_done()
            return choice
        if self.d.scripted or self.watch:
            return self.fallback.harbor_purchase(view, seller, options)
        return self._ask_option(options, None)

    def _ask_option(self, options, allowed):
        self.last_options, self.last_allowed = options, allowed
        for i, o in enumerate(options):
            self.ui.out(f"  {i:3}: " + (", ".join(f"{g.count} {COLOUR_NAMES[g.colour]} @${g.price}" for g in o) or "nothing"))
        while True:
            try:
                i = int(self.ui.ask("Option number: "))
            except ValueError:
                continue
            if 0 <= i < len(options) and (allowed is None or i in allowed):
                return i

    def auction_bid(self, view, lot):
        req = self.d.required_part("bid")
        if self.watch or (req is None and self.d.scripted):
            if self.d.scripted:
                bid = SCRIPT_BIDS.get(NAMES[lot.seller], {}).get("you", 0)
            else:
                bid = self.fallback.auction_bid(view, lot)
        else:
            bid = self._ask_int(f"Your secret bid (cash ${view.player.cash}): ", 0, max(view.player.cash, 0))
        self._bid_required = req is not None
        if req is not None:
            self.d.move_done()
        self.d.on_event({"type": "your_bid", "bid": bid, "value": lot_value(view, lot.containers)})
        return bid

    def auction_bluffs(self, view, lot, bid):
        """Bluff cards: up to 2 $0 cards in your facedown bid (step 4.10)."""
        have = view.player.bluff
        if have <= 0:
            return 0
        if self.watch or (self.d.scripted and not getattr(self, "_bid_required", False)):
            if self.d.scripted:
                return SCRIPT_BLUFFS.get(NAMES[lot.seller], {}).get("you", 0)
            return self.fallback.auction_bluffs(view, lot, bid)
        return self._ask_int(f"Add $0 bluff cards to your facedown bid (0-{have}): ", 0, have)

    def _ask_int(self, prompt, lo, hi):
        while True:
            try:
                v = int(self.ui.ask(prompt))
            except ValueError:
                continue
            if lo <= v <= hi:
                return v

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        req = self.d.required_part("accept")
        if req is not None:
            if not self.watch:
                while self.ui.ask("Type 'a' to accept: ").lower() != "a":
                    self.ui.out("  The tutorial asks you to accept this time.")
            self.d.move_done()
            return req
        if self.d.scripted or self.watch:
            return super().accept_or_buyout(view, lot, top_bid, top_bidder)
        return self.ui.ask(f"Top bid ${top_bid} by P{top_bidder}: [a]ccept or [b]uy out? ").lower() != "b"

    def manage_loans(self, view):
        req = self.d.required_part("loan")
        if req is not None:
            if not self.watch:
                self.ui.ask("Press Enter to take the loan: ")
            self.d.move_done()
            return LoanDecision(take=req.get("take", 1))
        if self.d.scripted or self.watch:
            return super().manage_loans(view)
        if not view.is_my_turn and view.player.cash >= 5:
            return LoanDecision()
        ans = self.ui.ask(f"Cash ${view.player.cash}, loans {view.player.loans}. Loans: Enter=none, t=take, r=repay: ").lower()
        return LoanDecision(take=1 if ans == "t" else 0, repay=1 if ans == "r" else 0)


# ------------------------------------------------------------------ game

class TutorialGame(Game):
    def __init__(self, director: Director, bots: list, seed: int, options: GameOptions):
        super().__init__(bots, seed, options, tutorial_state(seed, options))
        self.director = director
        director.game = self

    def log(self, ev) -> None:
        e = ev() if callable(ev) else ev
        self.events.append(e)
        self.director.on_event(e)

    def hook(self, name: str, **data) -> None:
        if name == "decision" and data["player"] != 0:
            return
        self.director.on_event({"type": name, **data})


def build_tutorial(mode: str = "watch", ui: Optional[TextUI] = None, tips: bool = True, pause: float = 2.0,
                   steps_path: Optional[str] = None, max_rounds: int = 150):
    """Create (game, director, blue player) without running it."""
    data = load_steps(steps_path)
    watch = mode == "watch"
    ui = ui or TextUI(interactive=not watch, pause=pause if watch else 0)
    d = Director(data, ui, tips)
    blue = BluePlayer(d, ui, watch)
    red = Opponent(1, d, ProducerBot())
    yellow = Opponent(2, d, TraderBot())
    game = TutorialGame(d, [blue, red, yellow], data.get("seed", 2026), GameOptions(max_rounds=max_rounds, log=True))
    return game, d, blue


def run_tutorial(mode: str = "watch", pause: float = 2.0, tips: bool = True, ui: Optional[TextUI] = None,
                 steps_path: Optional[str] = None, max_rounds: int = 150) -> tuple:
    """Run the tutorial. mode = "watch" (a bot plays Blue, pausing on popups) or "play" (you type
    the moves). Returns (GameResult, Director)."""
    game, d, _ = build_tutorial(mode, ui, tips, pause, steps_path, max_rounds)
    result = game.play()
    if hasattr(d, "final_scores"):
        d.ui.out(render_scores(d.final_scores, DISPLAY))
    return result, d
