//! Collector (auction-aggressive): values every load with its secret card, counting the
//! two-value colour and the all-5-colours bonus and avoiding stacking its most common colour,
//! and bids up to ~90% of that value. Takes Bank container lots when they are cheap; otherwise
//! ships loads it values, produces and trades a little.

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

pub struct Collector;

const SV: ShipValue = ShipValue { max_price: 4, use_card: true };
const AGGRESSION: f64 = 0.9;
/// Assumed worth of a Bank holding-area container ($3 at scoring, more if delivered).
const HOLDING_WORTH: f64 = 4.5;

/// Cheapest worthwhile Bank container-lot bid: value - bid >= $3 and $4 left over.
fn cheap_bank_lot(view: &PlayerView, legal: &[Action]) -> Option<usize> {
    let bank = view.state.bank.as_ref()?;
    let cash = view.player().cash;
    let mut best: Option<(usize, f64)> = None;
    for (i, a) in legal.iter().enumerate() {
        if let Action::CallBank { lot: BankLot::Container(j), bid } = a {
            let n: u32 = bank.container_lots[*j].iter().map(|&x| x as u32).sum();
            let gain = n as f64 * HOLDING_WORTH - *bid as f64;
            if gain >= 3.0 && cash - *bid as i32 >= 4 && best.map_or(true, |(_, g)| gain > g) {
                best = Some((i, gain));
            }
        }
    }
    best.map(|b| b.0)
}

impl Bot for Collector {
    fn name(&self) -> String {
        "collector".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        if !end_near(view.state) {
            if let Some(i) = cheap_bank_lot(view, legal) {
                return i;
            }
        }
        if let Some(i) = ship_routine(view, legal, SV, 3) {
            return i;
        }
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
        }
        if view.state.harbor_free(view.me) > 0 {
            if let Some(i) = best_factory_purchase(legal, 2) {
                return i;
            }
        }
        if let Some(i) = clearance_reprice(view, legal) {
            return i;
        }
        if let Some(i) = stuck_cash_lot(view, legal) {
            return i;
        }
        if let Some(i) = idle_investment(view, legal) {
            return i;
        }
        0
    }
    fn set_prices(&mut self, view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        let new = match district {
            District::Factory => 2,
            District::Harbor => 4,
        };
        adaptive_prices(view, district, items, new)
    }
    fn harbor_purchase(&mut self, view: &PlayerView, _seller: usize, options: &[Vec<Group>]) -> usize {
        best_shipping_option(view, SV, options)
    }
    fn auction_bid(&mut self, view: &PlayerView, lot: &Lot) -> i32 {
        delivery_bid(view, lot, AGGRESSION)
    }
    fn accept_or_buyout(&mut self, view: &PlayerView, lot: &Lot, top_bid: i32, _w: usize) -> bool {
        accept_rule(view, lot, top_bid)
    }
    fn manage_loans(&mut self, view: &PlayerView) -> LoanDecision {
        loan_rule(view, profitable_spend_available(view))
    }
    fn choose_discard_tie(&mut self, view: &PlayerView, tied: &[Colour]) -> Colour {
        let card = view.my_card();
        *tied.iter().min_by_key(|&&c| card[c]).unwrap()
    }
}
