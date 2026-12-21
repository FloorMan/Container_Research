"""Core data types, mirroring rust/src/model.rs.

Representations (all hashable and comparable, so actions can be compared with ``==``):

* colour: int 0..4 (see COLOUR_NAMES)
* Group: (colour, price, count) named tuple
* location of a ship (Loc): ("ocean",) | ("harbor", owner) | ("island",) | ("bank",)
* district: "factory" | "harbor"
* bank lot: ("container", i) | ("cash", i) with i in 0..3
* asset: ("island"|"ship"|"holding", colour, 0) | ("harbor"|"factory", colour, price)
* Action: frozen dataclass, see ``Action`` below.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple, Optional

from . import money

NUM_COLOURS = 5
COLOUR_NAMES = ["blue", "white", "yellow", "red", "green"]

STARTING_CASH = 20
LOAN_AMOUNT = 10
MAX_LOANS = 2
LOAN_PENALTY = 11
INTEREST_PER_LOAN = 1
PRODUCE_WAGE = 1  # paid to the player on your right
LEFTOVER_SHIP = 3  # per container on your ship / in the Bank holding area
LEFTOVER_HARBOR = 2
LEFTOVER_FACTORY = 0
FACTORY_STORAGE_PER_FACTORY = 2
MAX_WAREHOUSES = 5
MAX_FACTORIES = 4
SHIP_CAPACITY = 5
MAX_SHIPS_PER_HARBOR = 4
WAREHOUSE_COST = [0, 4, 5, 6, 7]  # rulebook p.8 track, indexed by warehouses owned
FACTORY_COST = [0, 6, 9, 12]  # rulebook p.8 track, indexed by factories owned
PRICE_RANGE = {"factory": (1, 4), "harbor": (2, 6)}
NUM_BANK_LOTS = 3
BANK_CASH_LOTS_START = [1, 2, 3]

TWO_VALUE = -1
TWO_VALUE_HIGH = 10
TWO_VALUE_LOW = 5
# Columns follow COLOUR_NAMES. Cards 0-2 are printed in the 10th Anniversary rulebook (final
# scoring example); cards 3-4 are the only completion that keeps the deck a Latin square.
SCORING_CARDS = [
    [6, 2, 4, TWO_VALUE, 10],
    [4, 10, 2, 6, TWO_VALUE],
    [10, 6, TWO_VALUE, 2, 4],
    [TWO_VALUE, 4, 6, 10, 2],
    [2, TWO_VALUE, 10, 4, 6],
]

CONTAINERS_PER_COLOUR = {
    "short": [9, 11, 13],
    "standard": [11, 14, 17],
    "extended": [12, 16, 20],
}

OCEAN = ("ocean",)
ISLAND = ("island",)
BANK = ("bank",)


def harbor(owner: int) -> tuple:
    return ("harbor", owner)


def factories_per_colour(n: int) -> int:
    return [2, 3, 4][n - 3]


def warehouses_in_supply(n: int) -> int:
    return [12, 16, 20][n - 3]


def bank_tokens(n: int) -> int:
    return 2 if n >= 5 else 1


def colour_name(c: int) -> str:
    return COLOUR_NAMES[c]


class Group(NamedTuple):
    colour: int
    price: int
    count: int

    def to_json(self):
        return [COLOUR_NAMES[self.colour], self.price, self.count]


def groups_json(gs) -> list:
    return [g.to_json() for g in gs]


def loc_json(loc: tuple) -> dict:
    if loc[0] == "harbor":
        return {"at": "harbor", "owner": loc[1]}
    return {"at": loc[0]}


def lot_json(lot: tuple) -> dict:
    return {"kind": lot[0], "lot": lot[1]}


def asset_json(a: tuple) -> list:
    return [a[0], COLOUR_NAMES[a[1]], a[2]]


@dataclass
class GameOptions:
    ruleset: str = "anniversary"  # or "classic"
    length: str = "standard"  # short | standard | extended
    max_rounds: int = 150  # stall guard
    log: bool = False


class Store:
    """A district: counts[colour][price], price 0 = not yet priced."""

    __slots__ = ("counts",)

    def __init__(self):
        self.counts = [[0] * 7 for _ in range(NUM_COLOURS)]

    def copy(self) -> "Store":
        s = Store()
        s.counts = [row[:] for row in self.counts]
        return s

    def total(self) -> int:
        return sum(sum(r) for r in self.counts)

    def colour_total(self, c: int) -> int:
        return sum(self.counts[c])

    def add(self, c: int, price: int, n: int = 1) -> None:
        self.counts[c][price] += n

    def remove(self, c: int, price: int, n: int = 1) -> None:
        if self.counts[c][price] < n:
            raise ValueError("removing missing containers")
        self.counts[c][price] -= n

    def groups(self) -> list:
        return [
            Group(c, p, self.counts[c][p])
            for c in range(NUM_COLOURS)
            for p in range(7)
            if self.counts[c][p] > 0
        ]

    def items(self) -> list:
        out = []
        for g in self.groups():
            out.extend([(g.colour, g.price)] * g.count)
        return out

    def clear(self) -> None:
        self.counts = [[0] * 7 for _ in range(NUM_COLOURS)]

    def to_json(self) -> list:
        return groups_json(self.groups())

    def __eq__(self, other):
        return isinstance(other, Store) and self.counts == other.counts

    def __repr__(self):
        return f"Store({self.groups()})"


@dataclass(frozen=True)
class Action:
    """A concrete legal action. ``kind`` is one of:
    pass, build_warehouse, build_factory(colour), produce(colours), factory_purchase(seller, items),
    harbor_purchase(seller, items), reprice(district), sail(to), call_bank(lot, bid)."""

    kind: str
    colour: Optional[int] = None
    colours: tuple = ()
    seller: Optional[int] = None
    items: tuple = ()
    district: Optional[str] = None
    to: Optional[tuple] = None
    lot: Optional[tuple] = None
    bid: Optional[int] = None

    def to_json(self) -> dict:
        k = self.kind
        d = {"kind": k}
        if k == "build_factory":
            d["colour"] = COLOUR_NAMES[self.colour]
        elif k == "produce":
            d["colours"] = [COLOUR_NAMES[c] for c in self.colours]
        elif k in ("factory_purchase", "harbor_purchase"):
            d["seller"] = self.seller
            d["items"] = groups_json(self.items)
        elif k == "reprice":
            d["district"] = self.district
        elif k == "sail":
            d["to"] = loc_json(self.to)
        elif k == "call_bank":
            d["lot"] = lot_json(self.lot)
            d["bid"] = self.bid
        return d

    def __str__(self):
        k = self.kind
        if k == "build_factory":
            return f"build {COLOUR_NAMES[self.colour]} factory"
        if k == "produce":
            return "produce " + ",".join(COLOUR_NAMES[c] for c in self.colours)
        if k in ("factory_purchase", "harbor_purchase"):
            it = " ".join(f"{g.count}x{COLOUR_NAMES[g.colour]}@{g.price}" for g in self.items)
            return f"{k.replace('_', ' ')} from P{self.seller}: {it}"
        if k == "reprice":
            return f"reprice {self.district}"
        if k == "sail":
            return "sail to " + (f"P{self.to[1]}'s harbor" if self.to[0] == "harbor" else self.to[0])
        if k == "call_bank":
            return f"call bank {self.lot[0]} lot {'I' * (self.lot[1] + 1)} bid {self.bid}"
        return k.replace("_", " ")


PASS = Action("pass")
BUILD_WAREHOUSE = Action("build_warehouse")


def build_factory(c: int) -> Action:
    return Action("build_factory", colour=c)


def produce(colours) -> Action:
    return Action("produce", colours=tuple(colours))


def factory_purchase(seller: int, items) -> Action:
    return Action("factory_purchase", seller=seller, items=tuple(items))


def harbor_purchase(seller: int, items) -> Action:
    return Action("harbor_purchase", seller=seller, items=tuple(items))


def reprice(district: str) -> Action:
    return Action("reprice", district=district)


def sail(to: tuple) -> Action:
    return Action("sail", to=to)


def call_bank(lot: tuple, bid: int) -> Action:
    return Action("call_bank", lot=lot, bid=bid)


@dataclass
class Player:
    cash: int = STARTING_CASH  # always equals money.value(hand); private information
    hand: list = field(default_factory=lambda: money.STARTING_HAND[:])  # cards per money.DENOMS
    bluff: int = 0  # $0 bluff cards (2 under the 10th Anniversary rules)
    loans: int = 0
    warehouses: int = 1
    factories: list = field(default_factory=list)  # build order; [0] is the free starting one
    factory: Store = field(default_factory=Store)
    harbor: Store = field(default_factory=Store)
    ship: tuple = OCEAN
    cargo: list = field(default_factory=lambda: [0] * NUM_COLOURS)
    island: list = field(default_factory=lambda: [0] * NUM_COLOURS)
    holding: list = field(default_factory=lambda: [0] * NUM_COLOURS)

    def cargo_total(self) -> int:
        return sum(self.cargo)

    def hand_cards(self) -> int:
        """Public: number of cards in hand (money cards plus bluff cards)."""
        return money.count(self.hand) + self.bluff

    def set_cash(self, amount: int) -> None:
        """Set cash outright (tests, custom setups): the hand becomes the fewest cards."""
        self.cash = amount
        self.hand = money.fewest(amount)

    def gain(self, amount: int) -> None:
        """Receive ``amount`` from the supply/Bank as the fewest cards."""
        if amount <= 0:
            return
        self.cash += amount
        self.hand = money.add(self.hand, money.fewest(amount))

    def gain_cards(self, cards) -> None:
        """Receive exactly these cards (paid by another player)."""
        self.cash += money.value(cards)
        self.hand = money.add(self.hand, cards)

    def spend(self, amount: int) -> list:
        """Pay ``amount`` (making change if needed); returns the cards handed over."""
        if amount <= 0:
            return [0] * 5
        if amount > money.value(self.hand):
            allc = self.hand
            self.hand = [0] * 5
            self.cash -= amount
            return allc
        cards = money.make_change(self.hand, amount)
        self.pay_cards(cards)
        return cards

    def pay_cards(self, cards) -> None:
        self.hand = money.sub(self.hand, cards)
        self.cash -= money.value(cards)

    def island_total(self) -> int:
        return sum(self.island)

    def holding_total(self) -> int:
        return sum(self.holding)

    def copy(self) -> "Player":
        return Player(
            self.cash, self.hand[:], self.bluff, self.loans, self.warehouses, self.factories[:], self.factory.copy(),
            self.harbor.copy(), self.ship, self.cargo[:], self.island[:], self.holding[:],
        )


@dataclass
class BankAuction:
    lot: tuple
    holder: int
    bid: int  # cash (container lot) or number of containers (cash lot)
    reserved: list = field(default_factory=list)  # [(district, colour, price)]
    cards: list = field(default_factory=lambda: [0] * 5)  # money cards on the bid tile


@dataclass
class Bank:
    container_lots: list
    cash_lots: list
    auctions: list
    tokens: int

    def lot_busy(self, lot: tuple) -> bool:
        return any(a.lot == lot for a in self.auctions)


@dataclass
class GameState:
    num_players: int
    options: GameOptions
    players: list
    supply: list
    factories_left: list
    warehouses_left: int
    removed: int
    bank: Optional[Bank]
    first_player: int
    current: int
    round: int = 1
    turn: int = 0
    actions_left: int = 0
    produced_this_turn: bool = False
    called_bank_this_turn: bool = False
    won_bank_this_turn: bool = False
    end_triggered: bool = False
    _cards: list = field(default_factory=list)  # secret; use PlayerView.card
    auction_cards: list = field(default_factory=list)  # [(bidder, cards)] of facedown delivery bids

    def right_of(self, p: int) -> int:
        return (p + self.num_players - 1) % self.num_players

    def exhausted_colours(self) -> int:
        return sum(1 for s in self.supply if s == 0)

    def ships_at(self, loc: tuple) -> int:
        return sum(1 for p in self.players if p.ship == loc)

    def reserved_in(self, p: int, district: str) -> int:
        if self.bank is None:
            return 0
        return sum(
            sum(1 for r in a.reserved if r[0] == district) for a in self.bank.auctions if a.holder == p
        )

    def locked_cash(self, p: int) -> int:
        if self.bank is None:
            return 0
        return sum(a.bid for a in self.bank.auctions if a.holder == p and a.lot[0] == "container")

    def factory_capacity(self, p: int) -> int:
        return FACTORY_STORAGE_PER_FACTORY * len(self.players[p].factories)

    def factory_free(self, p: int) -> int:
        used = self.players[p].factory.total() + self.reserved_in(p, "factory")
        return max(0, self.factory_capacity(p) - used)

    def harbor_free(self, p: int) -> int:
        used = self.players[p].harbor.total() + self.reserved_in(p, "harbor")
        return max(0, self.players[p].warehouses - used)


class PlayerView:
    """Read-only view handed to bots: public state plus the viewer's own scoring card.
    (Python cannot enforce read-only access: bots must not mutate ``state``.)"""

    __slots__ = ("state", "me")

    def __init__(self, state: GameState, me: int):
        self.state = state
        self.me = me

    @property
    def player(self) -> Player:
        return self.state.players[self.me]

    @property
    def card(self) -> list:
        return SCORING_CARDS[self.state._cards[self.me]]

    @property
    def card_index(self) -> int:
        return self.state._cards[self.me]

    @property
    def two_value_colour(self) -> int:
        return self.card.index(TWO_VALUE)

    @property
    def is_my_turn(self) -> bool:
        return self.state.current == self.me

    def hand_cards(self, p: int) -> int:
        """Public: cards player ``p`` holds (money + bluff). Opponents' cash is private: bots
        should not read other players' ``cash``/``hand``."""
        return self.state.players[p].hand_cards()

    @property
    def bid_cards(self) -> list:
        """Public during a delivery auction: [(bidder, cards in the facedown bid)]."""
        return self.state.auction_cards


@dataclass
class Lot:
    """What is being sold in a delivery auction."""

    seller: int
    containers: list


@dataclass
class LoanDecision:
    take: int = 0
    repay: int = 0
