//! Balanced: greedy one-step lookahead. For every legal action it estimates the cash or asset
//! gain (using fixed heuristic values for goods in each place) and picks the best; ties go to
//! the earlier action, so it is deterministic.

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

pub struct Balanced;

const SV: ShipValue = ShipValue { max_price: 5, use_card: false };
const AGGRESSION: f64 = 0.7;
/// Heuristic worth of a container: expected factory sale price, harbor resale price, and its
/// end-of-game value on a ship.
const FACTORY_SALE: f64 = 2.5;
const HARBOR_RESALE: f64 = 4.0;
const SHIP_END: f64 = 3.0;
/// Fixed cost of a voyage that delivers (it ends the turn).
const TRIP_COST: f64 = 2.0;

/// Rough number of my remaining turns: the second-scarcest colour's supply.
fn turns_left(st: &GameState) -> f64 {
    let mut s = st.supply;
    s.sort();
    (s[1] as f64).clamp(0.0, 12.0)
}

pub fn action_gain(view: &PlayerView, a: &Action) -> f64 {
    let st = view.state;
    let me = view.player();
    let r = turns_left(st);
    let cargo = me.cargo_total() as f64;
    match a {
        Action::Pass => 0.0,
        Action::Produce(cs) => {
            let sell = if end_near(st) { 0.5 } else { 1.0 };
            cs.len() as f64 * FACTORY_SALE * sell - 1.0
        }
        Action::BuildFactory(_) => 0.8 * r.min(10.0) - FACTORY_COST[me.factories.len()] as f64,
        Action::BuildWarehouse => {
            // A full harbor next to cheap factory goods: the new space is used at once.
            let unlocks = st.harbor_free(view.me) == 0
                && (0..st.num_players)
                    .any(|s| s != view.me && st.players[s].factory.groups().iter().any(|g| g.price <= 2));
            let bonus = if unlocks { HARBOR_RESALE - 1.5 } else { 0.0 };
            0.6 * r.clamp(5.0, 10.0) + bonus - WAREHOUSE_COST[me.warehouses as usize] as f64
        }
        Action::FactoryPurchase { items, .. } => {
            let resale = if end_near(st) { 2.0 } else { HARBOR_RESALE - 0.5 };
            items.iter().map(|g| g.count as f64 * (resale - g.price as f64)).sum()
        }
        Action::HarborPurchase { items, .. } => 0.8 * shipping_score(view, SV, items).max(-10.0),
        Action::Reprice(d) => {
            let full = match d {
                District::Factory => st.factory_free(view.me) == 0,
                District::Harbor => st.harbor_free(view.me) == 0,
            };
            let lo = d.price_range().0;
            let store = match d {
                District::Factory => &me.factory,
                District::Harbor => &me.harbor,
            };
            if full && store.groups().iter().any(|g| g.price > lo) { 1.0 } else { -1.0 }
        }
        Action::Sail(loc) => match loc {
            Loc::Island => cargo * (DELIVERY_VALUE - SHIP_END) - TRIP_COST,
            Loc::Harbor(s) => 0.9 * harbor_score(view, SV, *s),
            Loc::Bank => {
                let room = (SHIP_CAPACITY - me.cargo_total()).min(me.holding_total()) as f64;
                room * (DELIVERY_VALUE - SHIP_END) * 0.5
            }
            Loc::Ocean => match me.ship {
                Loc::Island | Loc::Bank => 1.0,
                // Leaving a harbor: worth it when loaded or nothing is left to buy here.
                _ => if cargo > 0.0 { 0.5 } else { 0.1 },
            },
        },
        Action::CallBank { lot, bid } => {
            let bank = match &st.bank {
                Some(b) => b,
                None => return -1.0,
            };
            match lot {
                BankLot::Container(j) => {
                    let n: u32 = bank.container_lots[*j].iter().map(|&x| x as u32).sum();
                    n as f64 * 4.5 - *bid as f64 - 1.0
                }
                BankLot::Cash(j) => bank.cash_lots[*j] as f64 - *bid as f64 * 3.0 - 0.5,
            }
        }
    }
}

impl Bot for Balanced {
    fn name(&self) -> String {
        "balanced".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let mut best = 0;
        let mut best_gain = 0.0;
        for (i, a) in legal.iter().enumerate() {
            let g = action_gain(view, a);
            if g > best_gain {
                best = i;
                best_gain = g;
            }
        }
        best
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
}
