"""Cash as cards and $0 bluff cards (10th Anniversary rules)."""

import json

from container_sim import GameOptions, bot_seed, make_bot, play_game
from container_sim import money
from test_rules import Scripted, game_with


class Bluffing(Scripted):
    def __init__(self, bluffs=0, tie_bluffs=0, **kw):
        super().__init__(**kw)
        self.bluffs, self.tie_bluffs = bluffs, tie_bluffs
        self.seen = None

    def auction_bluffs(self, view, lot, bid):
        return self.bluffs

    def tiebreak_bluffs(self, view, lot, current_bid, extra):
        return self.tie_bluffs

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        # Public information the deliverer can see: card counts, not amounts.
        self.seen = (list(view.bid_cards), [view.hand_cards(p) for p in range(view.state.num_players)])
        return self.accept


def _delivery(g):
    return next(e for e in g.events if e["type"] == "delivery")


def _logged(bots, ruleset="anniversary"):
    g = game_with(bots, ruleset)
    g.events = []
    g.state.players[0].cargo = [1, 1, 0, 0, 0]
    g.delivery_auction(0)
    return g


def test_money_helpers():
    assert money.value(money.STARTING_HAND) == 20
    assert money.fewest(38) == [1, 1, 1, 1, 1]
    assert money.exact(money.STARTING_HAND, 9) == [0, 2, 1, 0, 0]
    assert money.exact([0, 3, 1, 0, 0], 6) == [0, 3, 0, 0, 0]
    h = [0, 0, 0, 0, 1]
    assert money.make_change(h, 3) == [1, 1, 0, 0, 0] and money.value(h) == 20


def test_setup_hands_and_bluffs():
    g = game_with([Scripted() for _ in range(3)])
    for p in g.state.players:
        assert p.hand == [5, 5, 1, 0, 0] and p.bluff == 2 and p.cash == 20
        assert p.hand_cards() == 13
    g = game_with([Scripted() for _ in range(3)], "classic")
    assert all(p.bluff == 0 for p in g.state.players)


def test_all_bluff_zero_bid():
    g = _logged([Bluffing(), Bluffing(bid=0, bluffs=2), Bluffing(bid=4, bluffs=0)])
    e = _delivery(g)
    assert e["bids"] == [[1, 0], [2, 4]]
    assert e["bid_cards"] == [[1, 2], [2, 2]]  # $0 in two bluff cards looks like $4 in two cards
    assert e["bluffs"] == [[1, 2], [2, 0]]
    p1 = g.state.players[1]
    assert p1.bluff == 2 and p1.cash == 20 and p1.hand == [5, 5, 1, 0, 0]


def test_bluffs_return_and_are_reused_in_runoff():
    g = _logged([Bluffing(), Bluffing(bid=5, extra=1, bluffs=2, tie_bluffs=2), Bluffing(bid=5, extra=3)])
    e = _delivery(g)
    assert e["extras"] == [[1, 1], [2, 3]]
    assert e["extra_cards"] == [[1, 3], [2, 2]]  # P1 reuses both bluff cards with its $1
    assert e["winner"] == 2 and e["price"] == 8
    assert g.state.players[1].bluff == 2 and g.state.players[1].cash == 20
    assert g.state.players[2].bluff == 2 and g.state.players[2].cash == 12
    assert g.state.auction_cards == []


def test_card_counts_public_values_hidden():
    seller = Bluffing()
    g = _logged([seller, Bluffing(bid=7, bluffs=1), Bluffing(bid=2, bluffs=2)])
    bid_cards, hand_cards = seller.seen
    # $7 = $5+$2 (+1 bluff) and $2 = $2 (+2 bluffs): same card count, different amounts.
    assert bid_cards == [(1, 3), (2, 3)]
    assert all(isinstance(c, int) for _, c in bid_cards)
    assert hand_cards == [13, 13, 13]


def test_winning_cards_go_to_deliverer():
    g = _logged([Bluffing(), Bluffing(bid=9, bluffs=1), Bluffing(bid=6)])
    p0, p1 = g.state.players[0], g.state.players[1]
    assert p1.hand == [5, 3, 0, 0, 0] and p1.cash == 11 and p1.bluff == 2
    # Deliverer gets Red's actual cards ($5+$2+$2) plus $9 from the Bank (fewest cards: $5+$2+$2).
    assert p0.hand == [5, 9, 3, 0, 0] and p0.cash == 38 and p0.bluff == 2


def test_cash_matches_hand_all_game():
    bots = [make_bot(n, bot_seed(3, s)) for s, n in enumerate(["bluffer", "random", "producer-v0", "trader-v0"])]
    res = play_game(bots, 3, GameOptions(log=True))
    for e in res.log:
        if "state" in e:
            for p in e["state"]["players"]:
                assert p["cash"] == money.value(p["hand"]) or (p["cash"] < 0 and sum(p["hand"]) == 0)
                assert p["bluff"] == 2


def test_bluffs_do_not_change_scores():
    def run(lineup, seed):
        bots = [make_bot(n, bot_seed(seed, s)) for s, n in enumerate(lineup)]
        r = play_game(bots, seed, GameOptions(log=True))
        bluffed = sum(b for e in r.log if e["type"] == "delivery" for _, b in e["bluffs"])
        return [s.total for s in r.scores], bluffed

    total_bluffs = 0
    for seed in range(5):
        plain, b0 = run(["trader-v0", "trader-v0", "producer-v0"], seed)
        bluff, b1 = run(["bluffer", "bluffer", "producer-v0"], seed)
        assert plain == bluff and b0 == 0
        total_bluffs += b1
    assert total_bluffs > 0  # the bluffer really bluffs
