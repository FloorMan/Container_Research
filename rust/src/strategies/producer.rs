//! Producer: builds factories early, produces every turn, prices factory goods at $2-$3 and
//! rarely sails (only when it has nothing better to do).

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

pub struct Producer;

const SV: ShipValue = ShipValue { max_price: 3, use_card: false };
const AGGRESSION: f64 = 0.6;

impl Bot for Producer {
    fn name(&self) -> String {
        "producer".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let me = view.player();
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
        }
        let nf = me.factories.len();
        let reserve = if nf < 3 { 3 } else { 8 };
        if nf < MAX_FACTORIES && !end_near(view.state) && me.cash - FACTORY_COST[nf] >= reserve {
            if let Some(i) = find(legal, |a| matches!(a, Action::BuildFactory(_))) {
                return i;
            }
        }
        if let Some(i) = clearance_reprice(view, legal) {
            return i;
        }
        // Spare action and an empty harbor: stock it with cheap goods from other factories.
        if me.harbor.total() == 0 && me.cash >= 6 {
            if let Some(i) = best_factory_purchase(legal, 2) {
                return i;
            }
        }
        // Rarely sails: only to finish a voyage already under way, or for a full cheap load.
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
            // $3 while there is spare room, $2 once the factory fills up.
            District::Factory => if view.state.factory_free(view.me) > 0 { 3 } else { 2 },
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
        // Producing is the plan: borrow when short of the cash to keep factories running.
        let want = !view.state.produced_this_turn && view.state.factory_free(view.me) > 0;
        loan_rule(view, want || profitable_spend_available(view))
    }
}
