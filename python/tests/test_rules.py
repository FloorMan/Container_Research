"""Rules tests (Python port of rust/src/tests.rs)."""

import json

import pytest

from container_sim import Bot, GameOptions, bot_seed, make_bot, play_game
from container_sim.engine import Game, enumerate_purchases, legal_actions, new_state, seizure_options
from container_sim.model import (
    BANK, BUILD_WAREHOUSE, ISLAND, OCEAN, PASS, SCORING_CARDS, TWO_VALUE, Group, LoanDecision,
    build_factory, call_bank, factory_purchase, harbor, harbor_purchase, produce, sail,
)
from container_sim.rng import SplitMix64


class Scripted(Bot):
    def __init__(self, plan=None, bid=0, extra=0, accept=True, discard=None):
        self.plan = list(plan or [])
        self.bid, self.extra, self.accept, self.discard = bid, extra, accept, discard

    def name(self):
        return "scripted"

    def choose_action(self, view, legal):
        if not self.plan:
            return 0
        a = self.plan.pop(0)
        assert a in legal, f"{a} not legal"
        return legal.index(a)

    def auction_bid(self, view, lot):
        return self.bid

    def tiebreak_extra(self, view, lot, current_bid):
        return self.extra

    def accept_or_buyout(self, view, lot, top_bid, top_bidder):
        return self.accept

    def choose_discard_tie(self, view, tied):
        return self.discard if self.discard is not None else tied[0]


def game_with(bots, ruleset="anniversary", seed=7):
    o = GameOptions(ruleset=ruleset)
    return Game(bots, seed, o, new_state(len(bots), seed, o))


def scripted(n):
    return [Scripted() for _ in range(n)]


def total_containers(st):
    t = sum(st.supply) + st.removed
    for p in st.players:
        t += p.factory.total() + p.harbor.total() + p.cargo_total() + p.island_total() + p.holding_total()
    if st.bank:
        t += sum(sum(l) for l in st.bank.container_lots) + sum(len(a.reserved) for a in st.bank.auctions)
    return t


def test_rng_reference_values():
    r = SplitMix64(0)
    assert r.next_u64() == 0xE220A8397B1DCDAF
    assert r.next_u64() == 0x6E789E6AA1B965F4


def test_setup():
    for n in (3, 4, 5):
        st = new_state(n, 3, GameOptions())
        assert total_containers(st) == 5 * [11, 14, 17][n - 3]
        assert sum(st.bank.container_lots[0]) == 2 and sum(st.bank.container_lots[1]) == 1
        assert st.bank.cash_lots == [1, 2, 3]
        assert st.bank.tokens == (2 if n == 5 else 1)
        assert len({p.factories[0] for p in st.players}) == n
        assert all(p.cash == 20 and p.factory.counts[p.factories[0]][2] == 1 for p in st.players)
    assert new_state(4, 3, GameOptions(ruleset="classic")).bank is None


def test_scoring_cards_latin_square():
    for c in range(5):
        assert sorted(card[c] for card in SCORING_CARDS) == [TWO_VALUE, 2, 4, 6, 10]


def test_build_costs():
    g = game_with(scripted(3))
    st = g.state
    st.players[0].set_cash(100)
    c = next(c for c in range(5) if c not in st.players[0].factories and st.factories_left[c] > 0)
    g.do_action(0, build_factory(c))
    assert st.players[0].cash == 94
    for expect in (4, 5, 6, 7):
        before = st.players[0].cash
        g.do_action(0, BUILD_WAREHOUSE)
        assert before - st.players[0].cash == expect
    assert BUILD_WAREHOUSE not in legal_actions(st, 0)
    st.players[0].set_cash(8)
    assert not any(a.kind == "build_factory" for a in legal_actions(st, 0))
    st.players[0].set_cash(9)
    assert any(a.kind == "build_factory" for a in legal_actions(st, 0))


def test_production():
    g = game_with(scripted(3), "classic")
    st = g.state
    c0 = st.players[0].factories[0]
    g.do_action(0, produce([c0]))
    assert st.players[0].cash == 19 and st.players[2].cash == 21
    assert st.players[0].factory.total() == 2
    st.produced_this_turn = False
    assert not any(a.kind == "produce" for a in legal_actions(st, 0))
    st.players[0].factories = [0, 1, 2]
    st.players[0].factory.add(3, 1, 2)
    assert sum(a.kind == "produce" for a in legal_actions(st, 0)) == 3
    st.supply[0] = 0
    assert produce([1, 2]) in legal_actions(st, 0)


def test_factory_purchase():
    g = game_with(scripted(3), "classic")
    st = g.state
    st.players[1].factory.clear()
    st.players[1].factory.add(0, 1, 2)
    st.players[1].factory.add(1, 3, 1)
    opts = [a for a in legal_actions(st, 0) if a.kind == "factory_purchase" and a.seller == 1]
    assert len(opts) == 2
    st.players[0].warehouses = 3
    opts = [a for a in legal_actions(st, 0) if a.kind == "factory_purchase" and a.seller == 1]
    assert len(opts) == 5
    buy = factory_purchase(1, [Group(0, 1, 2), Group(1, 3, 1)])
    assert buy in opts
    g.do_action(0, buy)
    assert st.players[0].cash == 15 and st.players[1].cash == 25
    assert st.players[0].harbor.counts[0][4] == 2


def test_sailing_and_harbor_purchase():
    g = game_with(scripted(3))
    st = g.state
    legal = legal_actions(st, 0)
    assert sail(harbor(1)) in legal and sail(harbor(0)) not in legal
    assert sail(ISLAND) not in legal and sail(BANK) in legal
    st.players[1].harbor.add(2, 5, 6)
    st.players[0].set_cash(100)
    g.do_action(0, sail(harbor(1)))
    legal = legal_actions(st, 0)
    assert sum(a.kind == "harbor_purchase" for a in legal) == 5
    assert sail(ISLAND) not in legal
    g.do_action(0, harbor_purchase(1, [Group(2, 5, 5)]))
    assert st.players[0].cash == 75 and st.players[1].cash == 45 and st.players[0].cargo[2] == 5


def delivery(ruleset, bids, accept):
    g = game_with([Scripted(bid=b, accept=accept) for b in bids], ruleset)
    g.state.players[0].cargo = [2, 1, 0, 0, 0]
    return g


def test_delivery_accept():
    g = delivery("anniversary", [0, 7, 5], True)
    g.delivery_auction(0)
    p = g.state.players
    assert (p[0].cash, p[1].cash, p[2].cash) == (34, 13, 20)
    assert p[1].island == [2, 1, 0, 0, 0] and p[0].cargo_total() == 0


def test_delivery_buyout_pays_bank():
    g = delivery("anniversary", [0, 7, 5], False)
    g.delivery_auction(0)
    assert g.state.players[0].cash == 13 and g.state.players[0].island == [2, 1, 0, 0, 0]
    assert g.state.bank.cash_lots == [4, 4, 5]


def test_delivery_buyout_needs_cash():
    g = delivery("anniversary", [0, 30, 5], False)
    g.state.players[1].set_cash(30)
    g.delivery_auction(0)
    assert g.state.players[1].island == [2, 1, 0, 0, 0] and g.state.players[0].cash == 80


def test_delivery_classic_min_bid_tie():
    g = delivery("classic", [0, 0, 0], True)
    g.delivery_auction(0)
    assert g.state.players[1].island == [2, 1, 0, 0, 0]
    assert g.state.players[1].cash == 19 and g.state.players[0].cash == 22


def test_delivery_tie_extra():
    g = game_with([Scripted(), Scripted(bid=5, extra=1), Scripted(bid=5, extra=3)])
    g.state.players[0].cargo = [1, 0, 0, 0, 0]
    g.delivery_auction(0)
    assert g.state.players[2].island[0] == 1
    assert g.state.players[2].cash == 12 and g.state.players[0].cash == 36


def test_interest_and_default():
    g = game_with(scripted(3))
    p = g.state.players[0]
    p.loans = 1
    p.set_cash(0)
    g.pay_interest(0)
    assert (p.loans, p.cash) == (2, 9) and g.state.bank.cash_lots == [2, 2, 3]

    g = game_with(scripted(3))
    p = g.state.players[0]
    p.loans = 2
    p.set_cash(0)
    p.island = [0, 1, 0, 0, 0]
    p.cargo = [0, 0, 3, 0, 0]
    before = total_containers(g.state)
    g.pay_interest(0)
    assert p.island == [0] * 5 and p.cargo == [0, 0, 2, 0, 0] and p.loans == 2
    assert sum(sum(l) for l in g.state.bank.container_lots) == 5
    assert total_containers(g.state) == before

    g = game_with(scripted(3), "classic")
    p = g.state.players[0]
    p.loans = 2
    p.set_cash(0)
    g.pay_interest(0)
    assert g.state.removed == 1 and p.factory.total() == 0
    g.pay_interest(0)
    assert g.state.removed == 1


def test_seizure_order():
    st = new_state(3, 1, GameOptions())
    st.players[0].harbor.add(1, 3, 1)
    st.players[0].holding = [0, 0, 0, 1, 0]
    assert seizure_options(st, 0) == [("holding", 3, 0)]
    st.players[0].holding = [0] * 5
    assert seizure_options(st, 0) == [("harbor", 1, 3)]


def test_bank_auction_cycle():
    g = game_with(scripted(3))
    st = g.state
    lot = st.bank.container_lots[0][:]
    legal = legal_actions(st, 0)
    assert call_bank(("container", 0), 1) in legal and call_bank(("container", 0), 20) in legal
    assert call_bank(("container", 2), 1) not in legal
    assert call_bank(("cash", 2), 1) in legal
    g.do_action(0, call_bank(("container", 0), 4))
    assert st.players[0].cash == 16
    st.called_bank_this_turn = False
    legal = legal_actions(st, 1)
    assert all(a.lot == ("container", 0) for a in legal if a.kind == "call_bank")
    g.do_action(1, call_bank(("container", 0), 5))
    assert st.players[0].cash == 20 and st.players[1].cash == 15
    g.take_turn(1)
    assert st.players[1].holding == lot
    assert st.bank.cash_lots == [3, 4, 4] and not st.bank.auctions and st.won_bank_this_turn


def test_bank_cash_lot():
    g = game_with(scripted(3))
    st = g.state
    c0 = st.players[0].factories[0]
    st.players[0].harbor.add(4, 6, 1)
    g.do_action(0, call_bank(("cash", 2), 2))
    assert st.factory_free(0) == 1 and st.harbor_free(0) == 0
    before = total_containers(st)
    lots = [l[:] for l in st.bank.container_lots]
    g.take_turn(0)
    assert st.players[0].cash == 23 and st.bank.cash_lots[2] == 0
    assert st.bank.container_lots[0][c0] == lots[0][c0] + 1
    assert st.bank.container_lots[1][4] == lots[1][4] + 1
    assert total_containers(st) == before


def test_scoring():
    g = game_with(scripted(3))
    st = g.state
    st._cards = [0, 1, 2]
    p = st.players[0]
    p.set_cash(10)
    p.island = [3, 1, 1, 3, 2]
    p.harbor.add(0, 3, 2)
    p.cargo = [1, 0, 0, 0, 0]
    p.holding = [0, 1, 0, 0, 0]
    p.loans = 1
    s = g.score_player(0)
    assert s.discarded == 3 and s.island_value == 44 and s.total == 10 + 44 + 4 + 3 + 3 - 11
    p.cash, p.loans, p.cargo, p.holding = 0, 0, [0] * 5, [0] * 5
    p.harbor.clear()
    p.island = [4, 1, 1, 2, 1]
    assert g.score_player(0).island_value == 2 + 4 + 20 + 10
    p.island = [4, 0, 1, 2, 1]
    assert g.score_player(0).island_value == 4 + 10 + 10
    g = game_with([Scripted(discard=4), Scripted(), Scripted()])
    g.state._cards = [0, 1, 2]
    g.state.players[0].island = [2, 0, 0, 0, 2]
    s = g.score_player(0)
    assert s.discarded == 4 and s.island_value == 12


def test_end_trigger():
    probe = new_state(3, 7, GameOptions(ruleset="classic"))
    p = probe.first_player
    c = probe.players[p].factories[0]
    bots = [Scripted(plan=[produce([c])] if i == p else []) for i in range(3)]
    g = game_with(bots, "classic")
    g.state.supply = [1] * 5
    g.state.supply[next(x for x in range(5) if x != c)] = 0
    g.state.players[p].factory.clear()
    r = g.play()
    assert not r.stalled and r.turns == 1


def test_stall_guard():
    r = play_game(scripted(4), 1, GameOptions(max_rounds=5))
    assert r.stalled and r.rounds == 5 and r.turns == 20


def test_enumerate_purchases_order():
    gs = [Group(0, 1, 2), Group(1, 3, 1)]
    assert enumerate_purchases(gs, 5, 100, True) == [
        (), (Group(1, 3, 1),), (Group(0, 1, 1),), (Group(0, 1, 1), Group(1, 3, 1)),
        (Group(0, 1, 2),), (Group(0, 1, 2), Group(1, 3, 1)),
    ]


@pytest.mark.parametrize("ruleset", ["anniversary", "classic"])
def test_games_finish_deterministic_and_conserving(ruleset):
    lineup = ["random", "producer-v0", "trader-v0", "random", "trader-v0"]
    for n in (3, 4, 5):
        for seed in range(3):
            def make():
                return [make_bot(lineup[s], bot_seed(seed, s)) for s in range(n)]
            o = GameOptions(ruleset=ruleset, log=True)
            g = Game(make(), seed, o)
            start = total_containers(g.state)
            r1 = g.play()
            assert total_containers(g.state) == start
            for p in g.state.players:
                assert p.cash >= 0 and p.cargo_total() <= 5
                assert p.harbor.total() <= p.warehouses and p.factory.total() <= 2 * len(p.factories)
            r2 = play_game(make(), seed, o)
            assert json.dumps(r1.log) == json.dumps(r2.log)


def test_heuristic_bots_finish_games():
    stalled = 0
    for seed in range(20):
        bots = [make_bot(n, bot_seed(seed, s)) for s, n in enumerate(["producer-v0", "trader-v0", "producer-v0", "trader-v0"])]
        stalled += play_game(bots, seed, GameOptions()).stalled
    assert stalled == 0
