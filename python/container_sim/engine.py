"""Rules engine, a line-by-line mirror of rust/src/engine.rs (seeded games give identical logs)."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations as _combinations
from typing import Optional

from .model import *  # noqa: F401,F403
from .model import (
    BANK, BANK_CASH_LOTS_START, CONTAINERS_PER_COLOUR, FACTORY_COST, ISLAND, LOAN_AMOUNT,
    LOAN_PENALTY, MAX_FACTORIES, MAX_LOANS, MAX_SHIPS_PER_HARBOR, MAX_WAREHOUSES, NUM_BANK_LOTS,
    NUM_COLOURS, OCEAN, PASS, PRICE_RANGE, SCORING_CARDS, SHIP_CAPACITY, TWO_VALUE, TWO_VALUE_HIGH,
    TWO_VALUE_LOW, WAREHOUSE_COST, INTEREST_PER_LOAN, LEFTOVER_HARBOR, LEFTOVER_SHIP, PRODUCE_WAGE, BUILD_WAREHOUSE, Action, Bank, BankAuction, GameOptions,
    GameState, Group, Lot, Player, PlayerView, Store, asset_json, bank_tokens, build_factory,
    call_bank, colour_name, factories_per_colour, factory_purchase, groups_json, harbor,
    harbor_purchase, loc_json, lot_json, produce, reprice, sail, warehouses_in_supply,
)
from . import money
from .rng import SplitMix64


@dataclass
class ScoreBreakdown:
    cash: int
    island_value: int
    island_scored: int
    discarded: Optional[int]
    discarded_count: int
    harbor_value: int
    ship_value: int
    holding_value: int
    loan_penalty: int
    total: int
    factory_containers: int

    def to_json(self) -> dict:
        return {
            "cash": self.cash,
            "island_value": self.island_value,
            "island_scored": self.island_scored,
            "discarded": None if self.discarded is None else colour_name(self.discarded),
            "discarded_count": self.discarded_count,
            "harbor_value": self.harbor_value,
            "ship_value": self.ship_value,
            "holding_value": self.holding_value,
            "loan_penalty": self.loan_penalty,
            "total": self.total,
            "factory_containers": self.factory_containers,
        }


@dataclass
class GameResult:
    bot_names: list
    scores: list
    winners: list
    rounds: int
    turns: int
    stalled: bool
    log: Optional[list] = None

    def summary_json(self) -> dict:
        return {
            "bots": self.bot_names,
            "scores": [s.to_json() for s in self.scores],
            "winners": self.winners,
            "rounds": self.rounds,
            "turns": self.turns,
            "stalled": self.stalled,
        }


def play_game(bots: list, seed: int, options: Optional[GameOptions] = None) -> GameResult:
    """Play one complete game; the player count is len(bots) (3-5)."""
    return Game(bots, seed, options or GameOptions()).play()


# ------------------------------------------------------------------ setup

def new_state(num_players: int, seed: int, options: GameOptions) -> GameState:
    n = num_players
    if not 3 <= n <= 5:
        raise ValueError("Container needs 3-5 players")
    rng = SplitMix64(seed)
    per = CONTAINERS_PER_COLOUR[options.length][n - 3]
    supply = [per] * NUM_COLOURS
    factories_left = [factories_per_colour(n)] * NUM_COLOURS
    warehouses_left = warehouses_in_supply(n) - n

    colours = list(range(NUM_COLOURS))
    rng.shuffle(colours)
    cards = list(range(len(SCORING_CARDS)))
    rng.shuffle(cards)

    players = []
    for c in colours[:n]:
        factories_left[c] -= 1
        supply[c] -= 1
        pl = Player(factories=[c], bluff=money.BLUFF_CARDS if options.ruleset == "anniversary" else 0)
        pl.factory.add(c, 2, 1)
        players.append(pl)

    bank = None
    if options.ruleset == "anniversary":
        bc = list(range(NUM_COLOURS))
        rng.shuffle(bc)
        lots = [[0] * NUM_COLOURS for _ in range(NUM_BANK_LOTS)]
        lots[0][bc[0]] += 1
        lots[0][bc[1]] += 1
        lots[1][bc[2]] += 1
        for c in bc[:3]:
            supply[c] -= 1
        bank = Bank(lots, BANK_CASH_LOTS_START[:], [], bank_tokens(n))
    elif options.ruleset != "classic":
        raise ValueError(f"unknown ruleset {options.ruleset}")
    first = rng.below(n)
    return GameState(
        num_players=n, options=options, players=players, supply=supply,
        factories_left=factories_left, warehouses_left=warehouses_left, removed=0, bank=bank,
        first_player=first, current=first, _cards=cards[:n],
    )


# ------------------------------------------------------------------ enumeration helpers

def enumerate_purchases(groups: list, cap: int, cash: int, include_empty: bool) -> list:
    """All sub-multisets of ``groups`` (count <= cap, total price <= cash) in canonical order."""
    out = []
    cur = []

    def rec(i, cap, cash):
        if i == len(groups):
            out.append(tuple(cur))
            return
        g = groups[i]
        maxk = min(g.count, cap)
        if g.price > 0:
            maxk = min(maxk, max(cash, 0) // g.price)
        for k in range(maxk + 1):
            if k > 0:
                cur.append(Group(g.colour, g.price, k))
            rec(i + 1, cap - k, cash - k * g.price)
            if k > 0:
                cur.pop()

    rec(0, cap, cash)
    if not include_empty:
        out.pop(0)
    return out


BANK_LOTS_ORDER = [("container", 0), ("container", 1), ("container", 2), ("cash", 0), ("cash", 1), ("cash", 2)]


def lot_rank(lot: tuple) -> int:
    return lot[1] + (0 if lot[0] == "container" else 3)


def legal_actions(st: GameState, p: int) -> list:
    """Legal actions for player p (``[0]`` is always pass)."""
    n = st.num_players
    pl = st.players[p]
    cash = pl.cash
    v = [PASS]

    w = pl.warehouses
    if w < MAX_WAREHOUSES and st.warehouses_left > 0 and cash >= WAREHOUSE_COST[w]:
        v.append(BUILD_WAREHOUSE)
    nf = len(pl.factories)
    if nf < MAX_FACTORIES and cash >= FACTORY_COST[nf]:
        for c in range(NUM_COLOURS):
            if c not in pl.factories and st.factories_left[c] > 0:
                v.append(build_factory(c))

    if not st.produced_this_turn and cash >= 1:
        producible = sorted(c for c in pl.factories if st.supply[c] > 0)
        cap = st.factory_free(p)
        if cap > 0 and producible:
            k = min(cap, len(producible))
            for combo in _combinations(producible, k):
                v.append(produce(combo))

    hcap = st.harbor_free(p)
    if hcap > 0:
        for k in range(1, n):
            s = (p + k) % n
            groups = st.players[s].factory.groups()
            if not groups:
                continue
            for items in enumerate_purchases(groups, hcap, cash, False):
                v.append(factory_purchase(s, items))

    if pl.ship[0] == "harbor":
        s = pl.ship[1]
        cap = SHIP_CAPACITY - pl.cargo_total()
        groups = st.players[s].harbor.groups()
        if cap > 0 and groups:
            for items in enumerate_purchases(groups, cap, cash, False):
                v.append(harbor_purchase(s, items))

    if pl.factory.total() > 0:
        v.append(reprice("factory"))
    if pl.harbor.total() > 0:
        v.append(reprice("harbor"))

    if pl.ship == OCEAN:
        for k in range(1, n):
            s = (p + k) % n
            if st.ships_at(harbor(s)) < MAX_SHIPS_PER_HARBOR:
                v.append(sail(harbor(s)))
        if pl.cargo_total() > 0:
            v.append(sail(ISLAND))
        if st.bank is not None:
            v.append(sail(BANK))
    else:
        v.append(sail(OCEAN))

    bank = st.bank
    if bank is not None and not st.called_bank_this_turn and not st.won_bank_this_turn and not st.end_triggered:
        avail = pl.factory.total() + pl.harbor.total()
        for lot in BANK_LOTS_ORDER:
            active = next((a for a in bank.auctions if a.lot == lot), None)
            if active is not None:
                min_bid, ok = active.bid + 1, active.holder != p
            else:
                same_kind = any(a.lot[0] == lot[0] for a in bank.auctions)
                if lot[0] == "container":
                    nonempty = any(x > 0 for x in bank.container_lots[lot[1]])
                else:
                    nonempty = bank.cash_lots[lot[1]] > 0
                min_bid, ok = 1, len(bank.auctions) < bank.tokens and not same_kind and nonempty
            if not ok:
                continue
            max_bid = max(cash, 0) if lot[0] == "container" else avail
            for bid in range(min_bid, max_bid + 1):
                v.append(call_bank(lot, bid))
    return v


def _clamp(x: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, x))


def snapshot(st: GameState) -> dict:
    players = [
        {
            "cash": pl.cash,
            "hand": pl.hand[:],
            "bluff": pl.bluff,
            "loans": pl.loans,
            "warehouses": pl.warehouses,
            "factories": [colour_name(c) for c in pl.factories],
            "factory": pl.factory.to_json(),
            "harbor": pl.harbor.to_json(),
            "ship": loc_json(pl.ship),
            "cargo": pl.cargo[:],
            "island": pl.island[:],
            "holding": pl.holding[:],
        }
        for pl in st.players
    ]
    bank = None
    if st.bank is not None:
        b = st.bank
        bank = {
            "container_lots": [l[:] for l in b.container_lots],
            "cash_lots": b.cash_lots[:],
            "auctions": [
                {"lot": lot_json(a.lot), "holder": a.holder, "bid": a.bid, "reserved": _reserved_json(a.reserved)}
                for a in b.auctions
            ],
            "tokens": b.tokens,
        }
    return {
        "round": st.round,
        "turn": st.turn,
        "current": st.current,
        "supply": st.supply[:],
        "factories_left": st.factories_left[:],
        "warehouses_left": st.warehouses_left,
        "removed": st.removed,
        "bank": bank,
        "players": players,
    }


def _reserved_json(reserved) -> list:
    return [[d, colour_name(c), pr] for (d, c, pr) in reserved]


def _loan_event(p, take, repay, forced):
    return {"type": "loan", "player": p, "take": take, "repay": repay, "forced": forced}


def seizure_options(st: GameState, p: int) -> list:
    """Containers in the first non-empty location: island, ship, holding, harbor, factory."""
    pl = st.players[p]
    for where, arr in (("island", pl.island), ("ship", pl.cargo), ("holding", pl.holding)):
        opts = [(where, c, 0) for c in range(NUM_COLOURS) if arr[c] > 0]
        if opts:
            return opts
    h = [("harbor", g.colour, g.price) for g in pl.harbor.groups()]
    if h:
        return h
    return [("factory", g.colour, g.price) for g in pl.factory.groups()]


class Game:
    def __init__(self, bots: list, seed: int, options: GameOptions, state: Optional[GameState] = None):
        self.bots = bots
        self.seed = seed
        self.state = state if state is not None else new_state(len(bots), seed, options)
        self.events = [] if self.state.options.log else None
        self.stalled = False

    def _view(self, p: int) -> PlayerView:
        return PlayerView(self.state, p)

    def hook(self, name: str, **data) -> None:
        """Extra observation points (not written to the log), used by the tutorial:
        decision, delivery_start, delivery_bids, game_over."""

    def log(self, ev) -> None:
        if self.events is not None:
            self.events.append(ev() if callable(ev) else ev)

    # -------------------------------------------------------------- main loop

    def play(self) -> GameResult:
        st = self.state
        self.log(lambda: {
            "type": "setup",
            "seed": str(self.seed),
            "ruleset": st.options.ruleset,
            "length": st.options.length,
            "players": st.num_players,
            "bots": [b.name() for b in self.bots],
            "cards": st._cards[:],
            "first_player": st.first_player,
            "state": snapshot(st),
        })
        n = st.num_players
        first = st.first_player
        p = first
        while True:
            self.take_turn(p)
            if st.end_triggered:
                break
            p = (p + 1) % n
            if p == first:
                if st.round >= st.options.max_rounds:
                    self.stalled = True
                    break
                st.round += 1
        return self.finish()

    def finish(self) -> GameResult:
        st = self.state
        n = st.num_players
        self.hook("game_over")
        self.resolve_all_bank_auctions()
        scores = [self.score_player(i) for i in range(n)]
        best = max(s.total for s in scores)
        best_tb = max(s.factory_containers for s in scores if s.total == best)
        winners = [i for i in range(n) if scores[i].total == best and scores[i].factory_containers == best_tb]
        self.log(lambda: {
            "type": "game_end",
            "stalled": self.stalled,
            "rounds": st.round,
            "turns": st.turn,
            "scores": [s.to_json() for s in scores],
            "winners": winners,
            "state": snapshot(st),
        })
        return GameResult([b.name() for b in self.bots], scores, winners, st.round, st.turn, self.stalled, self.events)

    def resolve_all_bank_auctions(self) -> None:
        while self.state.bank is not None and self.state.bank.auctions:
            lot = min((a.lot for a in self.state.bank.auctions), key=lot_rank)
            self.resolve_bank_auction(lot)

    def take_turn(self, p: int) -> None:
        st = self.state
        st.current = p
        st.turn += 1
        st.produced_this_turn = False
        st.called_bank_this_turn = False
        st.won_bank_this_turn = False
        st.actions_left = 2
        self.log(lambda: {"type": "turn_start", "player": p, "round": st.round, "turn": st.turn})

        self.pay_interest(p)

        if st.bank is not None:
            held = sorted((a.lot for a in st.bank.auctions if a.holder == p), key=lot_rank)
            for lot in held:
                self.resolve_bank_auction(lot)
                st.won_bank_this_turn = True

        delivered = False
        while st.actions_left > 0:
            self.loans(p, True)
            legal = legal_actions(st, p)
            self.hook("decision", player=p, legal=legal)
            i = self.bots[p].choose_action(self._view(p), legal)
            a = legal[i] if isinstance(i, int) and 0 <= i < len(legal) else PASS
            st.actions_left -= 1
            if self.do_action(p, a):
                delivered = True
                break
        if not delivered:
            self.loans(p, True)
        st.actions_left = 0
        self.log(lambda: {"type": "turn_end", "player": p, "state": snapshot(st)})

    # -------------------------------------------------------------- loans & interest

    def loans(self, p: int, allow_repay: bool) -> None:
        d = self.bots[p].manage_loans(self._view(p))
        pl = self.state.players[p]
        repaid = 0
        if allow_repay:
            r = max(0, min(d.repay, pl.loans, max(pl.cash, 0) // LOAN_AMOUNT))
            pl.spend(LOAN_AMOUNT * r)
            pl.loans -= r
            repaid = r
        t = max(0, min(d.take, MAX_LOANS - pl.loans))
        pl.gain(LOAN_AMOUNT * t)
        pl.loans += t
        if repaid > 0 or t > 0:
            self.log(_loan_event(p, t, repaid, False))

    def pay_interest(self, p: int) -> None:
        pl = self.state.players[p]
        loans = pl.loans
        paid = 0
        for _ in range(loans):
            if pl.cash < 1 and pl.loans < MAX_LOANS:
                pl.loans += 1
                pl.gain(LOAN_AMOUNT)
                self.log(_loan_event(p, 1, 0, True))
            if pl.cash >= INTEREST_PER_LOAN:
                pl.spend(INTEREST_PER_LOAN)
                self.pay_bank_cash(INTEREST_PER_LOAN)
                paid += 1
            else:
                self.seize(p)
        if loans > 0:
            self.log({"type": "interest", "player": p, "paid": paid})

    def seize(self, p: int) -> None:
        st = self.state
        opts = seizure_options(st, p)
        by = st.right_of(p)
        if not opts:
            self.log({"type": "forgiven", "player": p})
            return
        i = self.bots[by].choose_seizure(self._view(by), p, opts)
        a = opts[i] if isinstance(i, int) and 0 <= i < len(opts) else opts[0]
        pl = st.players[p]
        where, c, pr = a
        if where == "island":
            pl.island[c] -= 1
        elif where == "ship":
            pl.cargo[c] -= 1
        elif where == "holding":
            pl.holding[c] -= 1
        elif where == "harbor":
            pl.harbor.remove(c, pr, 1)
        else:
            pl.factory.remove(c, pr, 1)
        self.pay_bank_containers([c])
        self.log({"type": "seize", "victim": p, "by": by, "asset": asset_json(a)})

    # -------------------------------------------------------------- paying the bank

    def pay_bank_cash(self, amount: int) -> None:
        bank = self.state.bank
        if bank is None:
            return
        cursor = 0
        for _ in range(amount):
            placed = False
            for k in range(NUM_BANK_LOTS):
                j = (cursor + k) % NUM_BANK_LOTS
                if not bank.lot_busy(("cash", j)):
                    bank.cash_lots[j] += 1
                    cursor = j + 1
                    placed = True
                    break
            if not placed:
                break

    def pay_bank_containers(self, colours: list) -> None:
        bank = self.state.bank
        if bank is None:
            self.state.removed += len(colours)
            return
        cursor = 0
        for c in colours:
            placed = False
            for k in range(NUM_BANK_LOTS):
                j = (cursor + k) % NUM_BANK_LOTS
                if not bank.lot_busy(("container", j)):
                    bank.container_lots[j][c] += 1
                    cursor = j + 1
                    placed = True
                    break
            if not placed:
                self.state.removed += 1

    # -------------------------------------------------------------- actions

    def do_action(self, p: int, a: Action) -> bool:
        """Apply a (legal) action. Returns True if the turn ends immediately (delivery)."""
        st = self.state
        self.log(lambda: {"type": "action", "player": p, "action": a.to_json()})
        pl = st.players[p]
        k = a.kind
        if k == "pass":
            pass
        elif k == "build_warehouse":
            pl.spend(WAREHOUSE_COST[pl.warehouses])
            pl.warehouses += 1
            st.warehouses_left -= 1
        elif k == "build_factory":
            pl.spend(FACTORY_COST[len(pl.factories)])
            pl.factories.append(a.colour)
            st.factories_left[a.colour] -= 1
        elif k == "produce":
            right = st.right_of(p)
            st.players[right].gain_cards(pl.spend(PRODUCE_WAGE))
            for c in a.colours:
                st.supply[c] -= 1
                pl.factory.add(c, 0, 1)
            st.produced_this_turn = True
            if not st.end_triggered and st.exhausted_colours() >= 2:
                st.end_triggered = True
                self.log({"type": "end_triggered", "player": p})
            self.reprice(p, "factory")
        elif k == "factory_purchase":
            seller = st.players[a.seller]
            for g in a.items:
                cost = g.price * g.count
                seller.factory.remove(g.colour, g.price, g.count)
                seller.gain_cards(pl.spend(cost))
                pl.harbor.add(g.colour, 0, g.count)
            self.reprice(p, "harbor")
        elif k == "harbor_purchase":
            self.load_from_harbor(p, a.seller, a.items)
        elif k == "reprice":
            self.reprice(p, a.district)
        elif k == "sail":
            pl.ship = a.to
            if a.to[0] == "harbor":
                self.anchor_harbor(p, a.to[1])
            elif a.to == BANK:
                self.anchor_bank(p)
            elif a.to == ISLAND:
                self.delivery_auction(p)
                return True
        elif k == "call_bank":
            self.call_bank(p, a.lot, a.bid)
            st.called_bank_this_turn = True
        else:
            raise ValueError(f"unknown action {a}")
        return False

    def reprice(self, p: int, district: str) -> None:
        pl = self.state.players[p]
        store = pl.factory if district == "factory" else pl.harbor
        items = store.items()
        if not items:
            return
        prices = self.bots[p].set_prices(self._view(p), district, items) or []
        lo, hi = PRICE_RANGE[district]
        new = Store()
        for i, (c, cur) in enumerate(items):
            pr = prices[i] if i < len(prices) else cur
            new.add(c, _clamp(int(pr), lo, hi), 1)
        if district == "factory":
            pl.factory = new
        else:
            pl.harbor = new
        self.log({"type": "prices", "player": p, "district": district, "store": new.to_json()})

    def load_from_harbor(self, p: int, seller: int, items) -> None:
        pl, s = self.state.players[p], self.state.players[seller]
        for g in items:
            cost = g.price * g.count
            s.harbor.remove(g.colour, g.price, g.count)
            s.gain_cards(pl.spend(cost))
            pl.cargo[g.colour] += g.count

    def anchor_harbor(self, p: int, s: int) -> None:
        pl = self.state.players[p]
        cap = SHIP_CAPACITY - pl.cargo_total()
        groups = self.state.players[s].harbor.groups()
        if not groups or cap == 0:
            return
        opts = enumerate_purchases(groups, cap, pl.cash, True)
        i = self.bots[p].harbor_purchase(self._view(p), s, opts)
        items = opts[i] if isinstance(i, int) and 0 <= i < len(opts) else ()
        if items:
            self.load_from_harbor(p, s, items)
            self.log({"type": "anchor_purchase", "player": p, "seller": s, "items": groups_json(items)})

    def anchor_bank(self, p: int) -> None:
        pl = self.state.players[p]
        cap = SHIP_CAPACITY - pl.cargo_total()
        groups = [Group(c, 0, pl.holding[c]) for c in range(NUM_COLOURS) if pl.holding[c] > 0]
        if not groups or cap == 0:
            return
        opts = enumerate_purchases(groups, cap, 0, True)
        i = self.bots[p].bank_load(self._view(p), opts)
        items = opts[i] if isinstance(i, int) and 0 <= i < len(opts) else ()
        if items:
            for g in items:
                pl.holding[g.colour] -= g.count
                pl.cargo[g.colour] += g.count
            self.log({"type": "bank_load", "player": p, "items": groups_json(items)})

    # -------------------------------------------------------------- bank auctions

    def call_bank(self, p: int, lot: tuple, bid: int) -> None:
        st = self.state
        bank = st.bank
        outbid = None
        old = next((a for a in bank.auctions if a.lot == lot), None)
        if old is not None:
            bank.auctions.remove(old)
            outbid = old.holder
            q = st.players[old.holder]
            if old.lot[0] == "container":
                q.gain_cards(old.cards)
            else:
                for d, c, pr in old.reserved:
                    (q.factory if d == "factory" else q.harbor).add(c, pr, 1)
        reserved = []
        cards = [0] * 5
        pl = st.players[p]
        if lot[0] == "container":
            cards = pl.spend(bid)
        else:
            available = [("factory", c, pr) for c, pr in pl.factory.items()]
            available += [("harbor", c, pr) for c, pr in pl.harbor.items()]
            n = bid
            chosen = self.bots[p].choose_bid_containers(self._view(p), n, available)
            ok = (
                isinstance(chosen, (list, tuple))
                and len(chosen) == n
                and all(isinstance(i, int) and 0 <= i < len(available) for i in chosen)
                and len(set(chosen)) == n
            )
            idx = list(chosen) if ok else list(range(n))
            for i in idx:
                d, c, pr = available[i]
                (pl.factory if d == "factory" else pl.harbor).remove(c, pr, 1)
                reserved.append((d, c, pr))
            reserved.sort(key=lambda r: (r[0] == "harbor", r[1], r[2]))
        bank.auctions.append(BankAuction(lot, p, bid, reserved, cards))
        self.log({
            "type": "bank_bid", "player": p, "lot": lot_json(lot), "bid": bid,
            "reserved": _reserved_json(reserved), "outbid": outbid,
        })

    def resolve_bank_auction(self, lot: tuple) -> None:
        st = self.state
        bank = st.bank
        a = next(x for x in bank.auctions if x.lot == lot)
        bank.auctions.remove(a)
        h = st.players[a.holder]
        if lot[0] == "container":
            cont = bank.container_lots[lot[1]]
            bank.container_lots[lot[1]] = [0] * NUM_COLOURS
            for c in range(NUM_COLOURS):
                h.holding[c] += cont[c]
            gained = cont[:]
            self.pay_bank_cash(a.bid)
        else:
            amt = bank.cash_lots[lot[1]]
            bank.cash_lots[lot[1]] = 0
            h.gain(amt)
            gained = amt
            self.pay_bank_containers([r[1] for r in a.reserved])
        self.log({"type": "bank_win", "player": a.holder, "lot": lot_json(lot), "bid": a.bid, "gained": gained})

    # -------------------------------------------------------------- delivery auction

    def delivery_auction(self, seller: int) -> None:
        st = self.state
        n = st.num_players
        lot = Lot(seller, st.players[seller].cargo[:])
        classic = st.options.ruleset == "classic"
        self.hook("delivery_start", seller=seller, lot=lot)
        bids = []
        # Facedown bids: money cards (kept in hand until paid) plus $0 bluff cards.
        bid_hands = [[0] * 5 for _ in range(n)]
        bluffs = []
        st.auction_cards = []
        for k in range(1, n):
            b = (seller + k) % n
            self.loans(b, False)
            raw = int(self.bots[b].auction_bid(self._view(b), lot))
            cash = max(st.players[b].cash, 0)
            mn = 1 if classic and cash >= 1 else 0
            amount = _clamp(raw, mn, cash)
            makeup = self.bots[b].bid_makeup(self._view(b), lot, amount)
            bl = int(self.bots[b].auction_bluffs(self._view(b), lot, amount))
            pl = st.players[b]
            if (isinstance(makeup, (list, tuple)) and len(makeup) == 5
                    and all(isinstance(x, int) and x >= 0 for x in makeup)
                    and money.contains(pl.hand, makeup) and money.value(makeup) == amount):
                cards = list(makeup)
            else:
                cards = money.make_change(pl.hand, amount)
            bl = _clamp(bl, 0, pl.bluff)
            bid_hands[b] = cards
            bids.append((b, amount))
            bluffs.append((b, bl))
            st.auction_cards.append((b, money.count(cards) + bl))
        bid_cards = [(b, c) for b, c in st.auction_cards]
        top = max(x[1] for x in bids)
        tied = [x[0] for x in bids if x[1] == top]
        extras = []
        extra_cards = []
        extra_hands = [[0] * 5 for _ in range(n)]
        if len(tied) == 1:
            winner, price = tied[0], top
        else:
            for t in tied:
                e = int(self.bots[t].tiebreak_extra(self._view(t), lot, top))
                room = max(st.players[t].cash - top, 0)
                e = _clamp(e, 0, room)
                # Bluff cards come back after the reveal and may be reused in the runoff.
                bl = int(self.bots[t].tiebreak_bluffs(self._view(t), lot, top, e))
                pl = st.players[t]
                bl = _clamp(bl, 0, pl.bluff)
                rest = money.sub(pl.hand, bid_hands[t])
                cards = money.make_change(rest, e)
                pl.hand = money.add(bid_hands[t], rest)
                extra_hands[t] = cards
                extras.append((t, e))
                extra_cards.append((t, money.count(cards) + bl))
            st.auction_cards = extra_cards[:]
            top2 = max(x[1] for x in extras)
            tied2 = [x[0] for x in extras if x[1] == top2]
            if len(tied2) == 1:
                w = tied2[0]
            else:
                w = self.bots[seller].choose_tie_winner(self._view(seller), lot, tied2)
                if w not in tied2:
                    w = tied2[0]
            winner, price = w, top + top2
        self.hook("delivery_bids", seller=seller, lot=lot, bids=bids, extras=extras, winner=winner,
                  price=price, tie=len(tied) > 1)
        self.loans(seller, False)
        accept = bool(self.bots[seller].accept_or_buyout(self._view(seller), lot, price, winner))
        sp = st.players[seller]
        if not accept and sp.cash < price:
            accept = True
        cargo = sp.cargo
        sp.cargo = [0] * NUM_COLOURS
        if accept:
            # The winner's bid cards go to the deliverer; the Bank adds the same amount.
            paid = money.add(bid_hands[winner], extra_hands[winner])
            st.players[winner].pay_cards(paid)
            sp.gain_cards(paid)
            sp.gain(price)
            receiver = st.players[winner]
        else:
            sp.spend(price)
            self.pay_bank_cash(price)
            receiver = sp
        st.auction_cards = []
        for c in range(NUM_COLOURS):
            receiver.island[c] += cargo[c]
        self.log({
            "type": "delivery", "seller": seller, "lot": cargo[:],
            "bids": [[s, b] for s, b in bids], "extras": [[s, b] for s, b in extras],
            "bid_cards": [[s, c] for s, c in bid_cards], "bluffs": [[s, c] for s, c in bluffs],
            "extra_cards": [[s, c] for s, c in extra_cards],
            "winner": winner, "price": price, "accepted": accept,
        })

    # -------------------------------------------------------------- scoring

    def score_player(self, p: int) -> ScoreBreakdown:
        st = self.state
        card = SCORING_CARDS[st._cards[p]]
        two = card.index(TWO_VALUE)
        pl = st.players[p]
        isl = pl.island
        collected_all = all(x > 0 for x in isl)
        mx = max(isl)
        discarded = None
        if mx > 0:
            tied = [c for c in range(NUM_COLOURS) if isl[c] == mx]
            if two in tied:
                d = two
            elif len(tied) == 1:
                d = tied[0]
            else:
                d = self.bots[p].choose_discard_tie(self._view(p), tied)
                if d not in tied:
                    d = tied[0]
            discarded = d
        island_value = 0
        island_scored = 0
        for c in range(NUM_COLOURS):
            if c == discarded:
                continue
            v = card[c]
            if v == TWO_VALUE:
                v = TWO_VALUE_HIGH if collected_all else TWO_VALUE_LOW
            island_value += v * isl[c]
            island_scored += isl[c]
        harbor_value = LEFTOVER_HARBOR * pl.harbor.total()
        ship_value = LEFTOVER_SHIP * pl.cargo_total()
        holding_value = LEFTOVER_SHIP * pl.holding_total()
        loan_penalty = LOAN_PENALTY * pl.loans
        return ScoreBreakdown(
            cash=pl.cash, island_value=island_value, island_scored=island_scored,
            discarded=discarded, discarded_count=0 if discarded is None else isl[discarded],
            harbor_value=harbor_value, ship_value=ship_value, holding_value=holding_value,
            loan_penalty=loan_penalty,
            total=pl.cash + island_value + harbor_value + ship_value + holding_value - loan_penalty,
            factory_containers=pl.factory.total(),
        )
