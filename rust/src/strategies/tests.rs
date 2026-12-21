//! Every strategy bot only returns legal answers, in every callback, across player counts and
//! rulesets; and the bots are deterministic.

use super::{make_strategy, STRATEGY_NAMES};
use crate::bot::Bot;
use crate::bots::make_bot;
use crate::engine::{legal_actions, play_game};
use crate::model::*;
use crate::rng::bot_seed;

/// Wraps a bot and panics on any illegal or out-of-range answer.
struct Checked {
    inner: Box<dyn Bot>,
}

impl Bot for Checked {
    fn name(&self) -> String {
        self.inner.name()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        assert_eq!(legal, &legal_actions(view.state, view.me)[..], "engine legal list mismatch");
        let i = self.inner.choose_action(view, legal);
        assert!(i < legal.len(), "{}: action index {} of {}", self.name(), i, legal.len());
        i
    }
    fn set_prices(&mut self, view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        let p = self.inner.set_prices(view, district, items);
        let (lo, hi) = district.price_range();
        assert_eq!(p.len(), items.len(), "{}: price count", self.name());
        assert!(p.iter().all(|&x| x >= lo && x <= hi), "{}: price out of range {:?}", self.name(), p);
        p
    }
    fn harbor_purchase(&mut self, view: &PlayerView, seller: usize, options: &[Vec<Group>]) -> usize {
        let i = self.inner.harbor_purchase(view, seller, options);
        assert!(i < options.len(), "{}: harbor purchase index", self.name());
        i
    }
    fn bank_load(&mut self, view: &PlayerView, options: &[Vec<Group>]) -> usize {
        let i = self.inner.bank_load(view, options);
        assert!(i < options.len(), "{}: bank load index", self.name());
        i
    }
    fn choose_bid_containers(&mut self, view: &PlayerView, count: usize, available: &[Asset]) -> Vec<usize> {
        let v = self.inner.choose_bid_containers(view, count, available);
        let mut s = v.clone();
        s.sort();
        s.dedup();
        assert!(v.len() == count && s.len() == count && v.iter().all(|&i| i < available.len()), "{}: bid containers", self.name());
        v
    }
    fn auction_bid(&mut self, view: &PlayerView, lot: &Lot) -> i32 {
        let b = self.inner.auction_bid(view, lot);
        assert!(b >= 0 && b <= view.player().cash.max(0), "{}: bid {} with cash {}", self.name(), b, view.player().cash);
        b
    }
    fn tiebreak_extra(&mut self, view: &PlayerView, lot: &Lot, current_bid: i32) -> i32 {
        let e = self.inner.tiebreak_extra(view, lot, current_bid);
        assert!(e >= 0 && e <= (view.player().cash - current_bid).max(0), "{}: tiebreak", self.name());
        e
    }
    fn choose_tie_winner(&mut self, view: &PlayerView, lot: &Lot, tied: &[usize]) -> usize {
        let w = self.inner.choose_tie_winner(view, lot, tied);
        assert!(tied.contains(&w), "{}: tie winner", self.name());
        w
    }
    fn accept_or_buyout(&mut self, view: &PlayerView, lot: &Lot, top_bid: i32, top_bidder: usize) -> bool {
        let a = self.inner.accept_or_buyout(view, lot, top_bid, top_bidder);
        assert!(a || view.player().cash >= top_bid, "{}: buy-out without the cash", self.name());
        a
    }
    fn manage_loans(&mut self, view: &PlayerView) -> LoanDecision {
        let d = self.inner.manage_loans(view);
        let pl = view.player();
        assert!(pl.loans + d.take <= MAX_LOANS, "{}: too many loans", self.name());
        assert!(d.repay <= pl.loans, "{}: repaying a loan it does not have", self.name());
        assert!(d.repay == 0 || view.is_my_turn(), "{}: repay off-turn", self.name());
        assert!(d.repay as i32 * LOAN_AMOUNT <= pl.cash.max(0), "{}: repay without the cash", self.name());
        d
    }
    fn choose_seizure(&mut self, view: &PlayerView, victim: usize, options: &[Asset]) -> usize {
        let i = self.inner.choose_seizure(view, victim, options);
        assert!(i < options.len(), "{}: seizure index", self.name());
        i
    }
    fn choose_discard_tie(&mut self, view: &PlayerView, tied: &[Colour]) -> Colour {
        let c = self.inner.choose_discard_tie(view, tied);
        assert!(tied.contains(&c), "{}: discard", self.name());
        c
    }
}

/// Strategy bots are wrapped in the checker. The random baseline is left unwrapped: it relies
/// on the engine's documented clamping (e.g. a buy-out it cannot afford becomes an accept).
fn checked(name: &str, seed: u64) -> Box<dyn Bot> {
    let b = make_bot(name, seed).unwrap();
    if STRATEGY_NAMES.contains(&name) { Box::new(Checked { inner: b }) } else { b }
}

fn all_names() -> Vec<&'static str> {
    let mut v: Vec<&str> = STRATEGY_NAMES.to_vec();
    v.push("random");
    v
}

#[test]
fn registry_knows_every_strategy() {
    for n in STRATEGY_NAMES {
        assert_eq!(make_strategy(n).unwrap().name(), n);
        assert_eq!(make_bot(n, 0).unwrap().name(), n);
    }
}

#[test]
fn strategies_only_return_legal_answers() {
    let names = all_names();
    for ruleset in [Ruleset::Anniversary, Ruleset::Classic] {
        let o = GameOptions { ruleset, ..Default::default() };
        for players in 3..=5usize {
            for g in 0..12u64 {
                let seed = 1000 * players as u64 + g;
                // Rotate through the strategies so each meets every other one.
                let lineup: Vec<&str> = (0..players).map(|s| names[(g as usize + s * 2) % names.len()]).collect();
                let bots = lineup.iter().enumerate().map(|(s, n)| checked(n, bot_seed(seed, s))).collect();
                let r = play_game(bots, seed, &o);
                assert_eq!(r.scores.len(), players);
            }
        }
    }
}

#[test]
fn each_strategy_in_a_mirror_match_is_legal() {
    for n in STRATEGY_NAMES {
        for g in 0..4u64 {
            let bots = (0..4).map(|s| checked(n, bot_seed(g, s))).collect();
            play_game(bots, 77 + g, &GameOptions::default());
        }
    }
}

#[test]
fn strategies_are_deterministic() {
    let lineup = ["producer", "trader", "shipper", "collector", "balanced"];
    let play = |seed: u64| {
        let bots = lineup.iter().enumerate().map(|(s, n)| make_bot(n, bot_seed(seed, s)).unwrap()).collect();
        let r = play_game(bots, seed, &GameOptions::default());
        (r.scores.iter().map(|s| s.total).collect::<Vec<_>>(), r.winners, r.rounds)
    };
    for seed in [3u64, 4, 5] {
        assert_eq!(play(seed), play(seed));
    }
}

#[test]
fn island_estimate_rules() {
    use super::common::island_estimate;
    let card = SCORING_CARDS[0]; // [4, 6, 2, two-value(red), 10]
    // Empty island is worth nothing.
    assert_eq!(island_estimate(&card, &[0; 5]), 0.0);
    // All five colours: two-value red is worth $10; a full island (>= 6) discards the most
    // common colour (green, 2 x $10).
    let v = island_estimate(&card, &[1, 1, 1, 1, 2]);
    assert_eq!(v, 4.0 + 6.0 + 2.0 + 10.0 + 20.0 - 20.0);
    // The two-value colour is discarded when it ties for most common.
    let v = island_estimate(&card, &[2, 2, 0, 2, 0]);
    assert_eq!(v, 8.0 + 12.0 + 2.0 * 8.0 - 2.0 * 8.0);
}
