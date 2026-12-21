"""The Bot interface (mirror of rust/src/bot.rs).

Subclass ``Bot`` and override ``choose_action``; every other callback has a default.
All callbacks receive a read-only ``PlayerView`` (``view.state`` = public state, ``view.me`` =
your seat, ``view.card`` = your own scoring card). Index-returning callbacks pick from the
options they are given; invalid answers fall back to a safe default (index 0 / clamping).
"""

from __future__ import annotations

from .model import Action, LoanDecision, Lot, PlayerView


class Bot:
    def name(self) -> str:
        return type(self).__name__

    def choose_action(self, view: PlayerView, legal: list) -> int:
        """Return an index into ``legal`` (engine-enumerated legal actions; ``legal[0]`` is pass)."""
        raise NotImplementedError

    def set_prices(self, view: PlayerView, district: str, items: list) -> list:
        """``items`` = [(colour, current price)] for every container in the district (price 0 =
        new). Return one price per item; clamped to $1-$4 (factory) / $2-$6 (harbor)."""
        p = 2 if district == "factory" else 4
        return [cur if cur else p for _, cur in items]

    def harbor_purchase(self, view: PlayerView, seller: int, options: list) -> int:
        """Free purchase on arrival at ``seller``'s harbor. ``options[0]`` buys nothing."""
        return 0

    def bank_load(self, view: PlayerView, options: list) -> int:
        """Load holding-area containers at the Off-Shore Bank. Default: as many as possible."""
        best, best_n = 0, 0
        for i, o in enumerate(options):
            n = sum(g.count for g in o)
            if n > best_n:
                best, best_n = i, n
        return best

    def choose_bid_containers(self, view: PlayerView, count: int, available: list) -> list:
        """Pick ``count`` indices of ``available`` assets to bid on a Bank cash lot."""
        return list(range(count))

    def auction_bid(self, view: PlayerView, lot: Lot) -> int:
        """Secret delivery-auction bid (clamped to [min bid, cash])."""
        return 0

    def tiebreak_extra(self, view: PlayerView, lot: Lot, current_bid: int) -> int:
        return 0

    def auction_bluffs(self, view: PlayerView, lot: Lot, bid: int) -> int:
        """$0 bluff cards (0-2, 10th Anniversary only) to add to your facedown delivery bid so
        others can't count your cash from the number of cards. Default: none."""
        return 0

    def bid_makeup(self, view: PlayerView, lot: Lot, bid: int):
        """Money cards for a delivery bid (counts per money.DENOMS, in hand, summing to ``bid``).
        None = fewest cards, making change with the supply."""
        return None

    def tiebreak_bluffs(self, view: PlayerView, lot: Lot, current_bid: int, extra: int) -> int:
        """Bluff cards for your runoff bid; bluffs return after each reveal. Default: none."""
        return 0

    def choose_tie_winner(self, view: PlayerView, lot: Lot, tied: list) -> int:
        return tied[0]

    def accept_or_buyout(self, view: PlayerView, lot: Lot, top_bid: int, top_bidder: int) -> bool:
        """True = accept the bid; False = buy out (pay the bid yourself, keep the containers)."""
        return True

    def manage_loans(self, view: PlayerView) -> LoanDecision:
        """Free loan actions (repay only on your own turn)."""
        return LoanDecision()

    def choose_seizure(self, view: PlayerView, victim: int, options: list) -> int:
        """As the defaulting player's right neighbour, pick the seized container."""
        return 0

    def choose_discard_tie(self, view: PlayerView, tied: list) -> int:
        """Return the colour to discard when several tie for most common on your island."""
        return tied[0]


__all__ = ["Bot", "Action", "LoanDecision", "Lot", "PlayerView"]
