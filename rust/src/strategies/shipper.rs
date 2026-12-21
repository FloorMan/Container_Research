//! Shipper: keeps a small production base (its starting factory) and spends most actions
//! sailing: buys 3-5 containers at the cheapest harbors, delivers, and bids low in other
//! players' auctions.

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

pub struct Shipper;

const SV: ShipValue = ShipValue { max_price: 5, use_card: false };
const AGGRESSION: f64 = 0.4;
const MIN_LOAD: u32 = 3;

impl Bot for Shipper {
    fn name(&self) -> String {
        "shipper".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        if let Some(i) = ship_routine(view, legal, SV, MIN_LOAD) {
            return i;
        }
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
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
        loan_rule(view, profitable_spend_available(view) || shipping_worthwhile(view, SV, MIN_LOAD))
    }
}
