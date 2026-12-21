"""Built-in bots, mirroring rust/src/bots.rs exactly (same decisions, same RNG use)."""

from __future__ import annotations

from .bot import Bot
from .engine import enumerate_purchases
from .model import (
    BANK, FACTORY_COST, ISLAND, MAX_LOANS, NUM_COLOURS, OCEAN, PRICE_RANGE, SHIP_CAPACITY,
    TWO_VALUE, WAREHOUSE_COST, LoanDecision, reprice, sail, BUILD_WAREHOUSE,
)
from .rng import SplitMix64


def heuristic_value(view, c: int) -> int:
    v = view.card[c]
    return 7 if v == TWO_VALUE else v


def lot_value(view, containers) -> int:
    return sum(containers[c] * heuristic_value(view, c) for c in range(NUM_COLOURS))


def ship_worth(view, c: int) -> int:
    return max(heuristic_value(view, c), 6)


def shipping_score(view, items) -> int:
    return sum(g.count * (ship_worth(view, g.colour) - g.price) for g in items)


def best_shipping_option(view, options) -> int:
    best, best_score = 0, 0
    for i, o in enumerate(options):
        s = shipping_score(view, o)
        if s > best_score:
            best, best_score = i, s
    return best


def find(legal, pred):
    for i, a in enumerate(legal):
        if pred(a):
            return i
    return None


def cheap_factory_purchase(legal, max_price: int):
    best = None
    for i, a in enumerate(legal):
        if a.kind == "factory_purchase" and all(g.price <= max_price for g in a.items):
            n = sum(g.count for g in a.items)
            if best is None or n > best[1]:
                best = (i, n)
    return None if best is None else best[0]


def adaptive_prices(view, district, items, factory: int, harbor: int) -> list:
    lo = PRICE_RANGE[district][0]
    if district == "factory":
        default, full = factory, view.state.factory_free(view.me) == 0
    else:
        default, full = harbor, view.state.harbor_free(view.me) == 0
    return [default if cur == 0 else (max(cur - 1, lo) if full else cur) for _, cur in items]


def clearance_reprice(view, legal):
    me = view.player
    st = view.state
    if st.harbor_free(view.me) == 0 and any(g.price > PRICE_RANGE["harbor"][0] for g in me.harbor.groups()):
        i = find(legal, lambda a: a == reprice("harbor"))
        if i is not None:
            return i
    if st.factory_free(view.me) == 0 and any(g.price > PRICE_RANGE["factory"][0] for g in me.factory.groups()):
        i = find(legal, lambda a: a == reprice("factory"))
        if i is not None:
            return i
    return None


def accept_heuristic(view, lot, top_bid) -> bool:
    return 3 * top_bid >= lot_value(view, lot.containers)


def ship_routine(view, legal, deliver_at: int):
    me = view.player
    st = view.state
    if me.ship[0] == "harbor":
        best = None
        for i, a in enumerate(legal):
            if a.kind == "harbor_purchase":
                s = shipping_score(view, a.items)
                if s > 0 and (best is None or s > best[1]):
                    best = (i, s)
        if best is not None:
            return best[0]
        return find(legal, lambda a: a == sail(OCEAN))
    if me.ship in (ISLAND, BANK):
        return find(legal, lambda a: a == sail(OCEAN))
    cargo = me.cargo_total()
    if cargo >= deliver_at:
        i = find(legal, lambda a: a == sail(ISLAND))
        if i is not None:
            return i
    if me.holding_total() > 0 and cargo < SHIP_CAPACITY:
        i = find(legal, lambda a: a == sail(BANK))
        if i is not None:
            return i
    best = None
    for i, a in enumerate(legal):
        if a.kind == "sail" and a.to[0] == "harbor":
            opts = enumerate_purchases(st.players[a.to[1]].harbor.groups(), SHIP_CAPACITY - cargo, me.cash, True)
            score = shipping_score(view, opts[best_shipping_option(view, opts)])
            if score > 0 and (best is None or score > best[1]):
                best = (i, score)
    if best is not None:
        return best[0]
    if cargo > 0:
        return find(legal, lambda a: a == sail(ISLAND))
    return None


class RandomBot(Bot):
    """Uniformly random: first an action kind, then an action of that kind."""

    def __init__(self, seed: int = 0):
        self.rng = SplitMix64(seed)

    def name(self):
        return "random"

    def pick(self, n: int) -> int:
        return self.rng.below(n)

    def choose_action(self, view, legal):
        kinds = []
        for a in legal:
            if a.kind not in kinds:
                kinds.append(a.kind)
        k = kinds[self.pick(len(kinds))]
        members = [i for i, a in enumerate(legal) if a.kind == k]
        return members[self.pick(len(members))]

    def set_prices(self, view, district, items):
        lo, hi = PRICE_RANGE[district]
        return [lo + self.pick(hi - lo + 1) for _ in items]

    def harbor_purchase(self, view, seller, options):
        return self.pick(len(options))

    def bank_load(self, view, options):
        return self.pick(len(options))

    def choose_bid_containers(self, view, count, available):
        idx = list(range(len(available)))
        for i in range(count):
            j = i + self.pick(len(idx) - i)
            idx[i], idx[j] = idx[j], idx[i]
        return idx[:count]

    def auction_bid(self, view, lot):
        return self.pick(max(view.player.cash, 0) + 1)

    def tiebreak_extra(self, view, lot, current_bid):
        return self.pick(max(view.player.cash - current_bid, 0) + 1)

    def choose_tie_winner(self, view, lot, tied):
        return tied[self.pick(len(tied))]

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        return self.pick(2) == 0

    def manage_loans(self, view):
        pl = view.player
        d = LoanDecision()
        if pl.loans < MAX_LOANS and pl.cash < 5 and self.pick(10) == 0:
            d.take = 1
        if view.is_my_turn and pl.loans > 0 and pl.cash >= 25:
            d.repay = 1
        return d

    def choose_seizure(self, view, victim, options):
        return self.pick(len(options))

    def choose_discard_tie(self, view, tied):
        return tied[self.pick(len(tied))]


class ProducerBot(Bot):
    """Produces every turn with two factories, stocks its harbor cheaply, clears unsold stock
    by lowering prices, and ships with its spare action."""

    def name(self):
        return "producer-v0"

    def choose_action(self, view, legal):
        me = view.player
        i = find(legal, lambda a: a.kind == "produce")
        if i is not None:
            return i
        nf = len(me.factories)
        if nf < 2 and me.cash - FACTORY_COST[nf] >= 5:
            i = find(legal, lambda a: a.kind == "build_factory")
            if i is not None:
                return i
        if me.warehouses < nf + 1 and me.cash - WAREHOUSE_COST[me.warehouses] >= 4:
            i = find(legal, lambda a: a == BUILD_WAREHOUSE)
            if i is not None:
                return i
        for f in (lambda: clearance_reprice(view, legal), lambda: cheap_factory_purchase(legal, 2),
                  lambda: ship_routine(view, legal, 2)):
            i = f()
            if i is not None:
                return i
        return 0

    def set_prices(self, view, district, items):
        return adaptive_prices(view, district, items, 2, 4)

    def harbor_purchase(self, view, seller, options):
        return best_shipping_option(view, options)

    def auction_bid(self, view, lot):
        return lot_value(view, lot.containers) * 3 // 5

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        return accept_heuristic(view, lot, top_bid)


class TraderBot(Bot):
    """Ships goods to the island in loads of 3+, stocks its harbor cheaply and bids on cheap
    Bank container lots."""

    def name(self):
        return "trader-v0"

    def choose_action(self, view, legal):
        me = view.player
        st = view.state
        for f in (lambda: ship_routine(view, legal, 3), lambda: clearance_reprice(view, legal),
                  lambda: cheap_factory_purchase(legal, 2), lambda: find(legal, lambda a: a.kind == "produce")):
            i = f()
            if i is not None:
                return i
        if st.bank is not None:
            seen = []
            for i, a in enumerate(legal):
                if a.kind == "call_bank" and a.lot[0] == "container":
                    j = a.lot[1]
                    if j in seen:
                        continue
                    seen.append(j)
                    value = lot_value(view, st.bank.container_lots[j])
                    if value - a.bid >= 6 and me.cash - a.bid >= 5:
                        return i
        if me.warehouses < 3 and me.cash - WAREHOUSE_COST[me.warehouses] >= 8:
            i = find(legal, lambda a: a == BUILD_WAREHOUSE)
            if i is not None:
                return i
        return 0

    def set_prices(self, view, district, items):
        return adaptive_prices(view, district, items, 2, 4)

    def harbor_purchase(self, view, seller, options):
        return best_shipping_option(view, options)

    def auction_bid(self, view, lot):
        return lot_value(view, lot.containers) * 2 // 3

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        return accept_heuristic(view, lot, top_bid)


class BlufferBot(TraderBot):
    """Trader that adds a random 0-2 $0 bluff cards to every delivery bid and runoff bid
    (its own RNG; otherwise plays exactly like the trader). Mirrors Rust ``Bluffer<TraderBot>``."""

    def __init__(self, seed: int = 0):
        self.rng = SplitMix64(seed)

    def name(self):
        return "bluffer"

    def auction_bluffs(self, view, lot, bid):
        return self.rng.below(3)

    def tiebreak_bluffs(self, view, lot, current_bid, extra):
        return self.rng.below(3)


BOTS = {
    "random": RandomBot,
    # The original heuristics, mirrored exactly from Rust (same names there). Rust's plain
    # "producer"/"trader" are the newer strategy bots (rust/src/strategies), not ported to Python;
    # here "producer"/"trader" are kept as aliases of the -v0 bots.
    "producer-v0": lambda seed=0: ProducerBot(),
    "trader-v0": lambda seed=0: TraderBot(),
    "producer": lambda seed=0: ProducerBot(),
    "trader": lambda seed=0: TraderBot(),
    "bluffer": BlufferBot,
}


def make_bot(name: str, seed: int = 0) -> Bot:
    """Create a registered bot by name. Register more with ``BOTS[name] = factory(seed)``."""
    try:
        return BOTS[name](seed)
    except KeyError:
        raise ValueError(f"unknown bot {name!r} (known: {', '.join(BOTS)})") from None
