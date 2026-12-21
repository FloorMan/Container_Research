//! Warehouse trader: builds warehouses, buys factory goods at $1-$2 and relists them in its
//! harbor at $3-$5. Produces with its starting factory when it has a spare action and only
//! sails when it has nothing better to do.

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

pub struct Trader;

const SV: ShipValue = ShipValue { max_price: 3, use_card: false };
const AGGRESSION: f64 = 0.6;
const TARGET_WAREHOUSES: u8 = 4;

impl Bot for Trader {
    fn name(&self) -> String {
        "trader".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let me = view.player();
        let w = me.warehouses;
        let free = view.state.harbor_free(view.me);
        if w < TARGET_WAREHOUSES && !end_near(view.state) && me.cash - WAREHOUSE_COST[w as usize] >= 4 {
            if let Some(i) = find(legal, |a| *a == Action::BuildWarehouse) {
                return i;
            }
        }
        if free > 0 {
            if let Some(i) = best_factory_purchase(legal, 2) {
                return i;
            }
            // Empty harbor and plenty of cash: accept $3 goods rather than sit idle.
            if me.harbor.total() == 0 && me.cash >= 15 {
                if let Some(i) = best_factory_purchase(legal, 3) {
                    return i;
                }
            }
        }
        if let Some(i) = clearance_reprice(view, legal) {
            return i;
        }
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
        }
        if me.ship != Loc::Ocean || me.cargo_total() > 0 || shipping_worthwhile(view, SV, 4) {
            if let Some(i) = ship_routine(view, legal, SV, 3) {
                return i;
            }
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
            // $5 while the harbor has room, $4 when it is nearly full; clearance goes lower.
            District::Harbor => if view.state.harbor_free(view.me) > 1 { 5 } else { 4 },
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
        let st = view.state;
        let cheap_goods = view.state.harbor_free(view.me) > 0
            && (0..st.num_players).any(|s| s != view.me && st.players[s].factory.groups().iter().any(|g| g.price <= 2));
        loan_rule(view, cheap_goods || profitable_spend_available(view))
    }
}
