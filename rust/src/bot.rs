//! The Bot interface. Implement `choose_action`; every other callback has a default.
//!
//! All callbacks receive a read-only [`PlayerView`] (public state + own scoring card).
//! Index-returning callbacks pick from the option slice they are given; out-of-range
//! answers fall back to a safe default (index 0 / clamping), so a buggy bot cannot
//! break the rules.

use crate::model::*;

pub trait Bot: Send {
    fn name(&self) -> String;

    /// Pick one of the engine-enumerated legal actions (returns an index into `legal`).
    /// `legal[0]` is always `Action::Pass`.
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize;

    /// Set the price of every container in a district after producing, buying into the
    /// harbor, repricing, or a returned bank bid. `items` lists (colour, current price)
    /// per container (price 0 = new/unpriced). Return one price per item; values are
    /// clamped to the district's range ($1-$4 factory, $2-$6 harbor).
    fn set_prices(&mut self, _view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        let p = match district {
            District::Factory => 2,
            District::Harbor => 4,
        };
        items.iter().map(|&(_, cur)| if cur == 0 { p } else { cur }).collect()
    }

    /// Free Harbor Purchase when sailing into `seller`'s harbor. `options[0]` is "buy nothing".
    fn harbor_purchase(&mut self, _view: &PlayerView, _seller: usize, _options: &[Vec<Group>]) -> usize {
        0
    }

    /// Load containers from your Bank holding area when sailing to the Off-Shore Bank.
    /// `options[0]` is "load nothing"; groups have price 0. Default: load as many as possible.
    fn bank_load(&mut self, _view: &PlayerView, options: &[Vec<Group>]) -> usize {
        let mut best = 0;
        let mut best_n = 0u32;
        for (i, o) in options.iter().enumerate() {
            let n: u32 = o.iter().map(|g| g.count as u32).sum();
            if n > best_n {
                best = i;
                best_n = n;
            }
        }
        best
    }

    /// Choose which `count` containers (indices into `available`) to bid on a Bank cash lot.
    /// Default: the first `count` (factory district first, cheapest first).
    fn choose_bid_containers(&mut self, _view: &PlayerView, count: usize, _available: &[Asset]) -> Vec<usize> {
        (0..count).collect()
    }

    /// Secret bid in someone else's delivery auction. Clamped to [min_bid, cash].
    fn auction_bid(&mut self, _view: &PlayerView, _lot: &Lot) -> i32 {
        0
    }

    /// Tied for the top bid: add secret extra money once (clamped to what you can pay).
    fn tiebreak_extra(&mut self, _view: &PlayerView, _lot: &Lot, _current_bid: i32) -> i32 {
        0
    }

    /// $0 bluff cards (0..=2, 10th Anniversary only) to add to your facedown delivery bid of
    /// `bid` so others can't count your cash from the number of cards. Default: none.
    fn auction_bluffs(&mut self, _view: &PlayerView, _lot: &Lot, _bid: i32) -> u8 {
        0
    }

    /// Which money cards make up a delivery bid of `bid` (counts per money::DENOMS; must be in
    /// your hand and sum to `bid`). None = fewest cards, making change with the supply.
    fn bid_makeup(&mut self, _view: &PlayerView, _lot: &Lot, _bid: i32) -> Option<crate::money::Hand> {
        None
    }

    /// Bluff cards to add to your runoff (tiebreak) bid of `extra`. Bluffs return after each
    /// reveal, so they can be reused here. Default: none.
    fn tiebreak_bluffs(&mut self, _view: &PlayerView, _lot: &Lot, _current_bid: i32, _extra: i32) -> u8 {
        0
    }

    /// As deliverer, choose the winner among still-tied bidders.
    fn choose_tie_winner(&mut self, _view: &PlayerView, _lot: &Lot, tied: &[usize]) -> usize {
        tied[0]
    }

    /// As deliverer: true = accept the top bid, false = buy out (pay the bid yourself and keep
    /// the containers). Buying out is only possible with enough cash.
    fn accept_or_buyout(&mut self, _view: &PlayerView, _lot: &Lot, _top_bid: i32, _top_bidder: usize) -> bool {
        true
    }

    /// Free loan actions. Called before each of your actions, before your delivery-auction
    /// bid, and before an accept/buyout decision. Repaying only happens on your own turn.
    fn manage_loans(&mut self, _view: &PlayerView) -> LoanDecision {
        LoanDecision::default()
    }

    /// As the right-hand neighbour of a defaulting `victim`, choose which container the
    /// Bank seizes (index into `options`).
    fn choose_seizure(&mut self, _view: &PlayerView, _victim: usize, _options: &[Asset]) -> usize {
        0
    }

    /// Final scoring: several colours tie for most common on your island (and your
    /// two-value colour is not among them). Return the colour to discard.
    fn choose_discard_tie(&mut self, _view: &PlayerView, tied: &[Colour]) -> Colour {
        tied[0]
    }
}
