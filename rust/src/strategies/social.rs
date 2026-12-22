//! Sociable play styles: bots that try to keep goods and money moving around the table instead
//! of squeezing the best margin out of every deal. `Style` holds the dials; `fun_experiments`
//! sweeps them and measures the whole table (see that binary for the measures).

use super::common::*;
use crate::bot::Bot;
use crate::model::*;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Style {
    /// Price of newly made goods in the factory district ($1-$4).
    pub factory_price: u8,
    /// Price of newly bought goods in the harbor district ($2-$6).
    pub harbor_price: u8,
    /// Highest factory price paid when stocking the harbor.
    pub max_factory_buy: u8,
    /// Highest harbor price paid when loading the ship.
    pub max_harbor_buy: u8,
    /// Deliver as soon as this many containers are aboard.
    pub min_load: u32,
    /// Delivery bid as a share of what the load is worth to me.
    pub aggression: f64,
    /// Never bid less than this many dollars per container (cash permitting).
    pub floor: i32,
    pub factories: usize,
    pub warehouses: u8,
    /// Cash kept back when building.
    pub reserve: i32,
    /// Use the ship before restocking (otherwise produce / restock first).
    pub ship_first: bool,
    /// Bid on Off-Shore Bank lots.
    pub bank: bool,
}

impl Style {
    /// The style the experiments recommend.
    pub const SOCIABLE: Style = Style {
        factory_price: 2,
        harbor_price: 4,
        max_factory_buy: 3,
        max_harbor_buy: 5,
        min_load: 3,
        aggression: 0.6,
        floor: 3,
        factories: 2,
        warehouses: 3,
        reserve: 5,
        ship_first: true,
        bank: false,
    };
}

pub struct Social(pub Style);

impl Social {
    fn sv(&self) -> ShipValue {
        ShipValue { max_price: self.0.max_harbor_buy, use_card: false }
    }

    fn ship(&self, view: &PlayerView, legal: &[Action]) -> Option<usize> {
        let me = view.player();
        if me.ship != Loc::Ocean || me.cargo_total() > 0 || shipping_worthwhile(view, self.sv(), 1) {
            // Delivering ends the turn, so do something useful with the first action.
            let i = ship_routine(view, legal, self.sv(), self.0.min_load)?;
            if view.state.actions_left == 2 && legal[i] == Action::Sail(Loc::Island) {
                return self.home(view, legal).or(Some(i));
            }
            return Some(i);
        }
        None
    }

    fn home(&self, view: &PlayerView, legal: &[Action]) -> Option<usize> {
        let me = view.player();
        let s = &self.0;
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return Some(i);
        }
        if view.state.harbor_free(view.me) > 0 {
            if let Some(i) = best_factory_purchase(legal, s.max_factory_buy) {
                return Some(i);
            }
        }
        if !end_near(view.state) {
            let (w, f) = (me.warehouses as usize, me.factories.len());
            if me.warehouses < s.warehouses && me.cash - WAREHOUSE_COST[w] >= s.reserve {
                if let Some(i) = find(legal, |a| *a == Action::BuildWarehouse) {
                    return Some(i);
                }
            }
            if f < s.factories && me.cash - FACTORY_COST[f] >= s.reserve {
                // Prefer the colour with the most containers left, so the table sees variety.
                let best = legal
                    .iter()
                    .enumerate()
                    .filter_map(|(i, a)| if let Action::BuildFactory(c) = a { Some((view.state.supply[*c], i)) } else { None })
                    .max_by_key(|&(n, i)| (n, std::cmp::Reverse(i)));
                if let Some((_, i)) = best {
                    return Some(i);
                }
            }
        }
        None
    }

    fn bank_lot(&self, view: &PlayerView, legal: &[Action]) -> Option<usize> {
        let bank = view.state.bank.as_ref()?;
        let cash = view.player().cash;
        legal.iter().position(|a| match a {
            Action::CallBank { lot: BankLot::Container(j), bid } => {
                let n: u32 = bank.container_lots[*j].iter().map(|&x| x as u32).sum();
                n >= 2 && *bid <= 2 * n && cash - *bid as i32 >= self.0.reserve
            }
            _ => false,
        })
    }
}

impl Bot for Social {
    fn name(&self) -> String {
        "sociable".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let first = if self.0.ship_first { self.ship(view, legal) } else { self.home(view, legal) };
        first
            .or_else(|| if self.0.ship_first { self.home(view, legal) } else { self.ship(view, legal) })
            .or_else(|| if self.0.bank { self.bank_lot(view, legal) } else { None })
            .or_else(|| clearance_reprice(view, legal))
            .or_else(|| stuck_cash_lot(view, legal))
            .unwrap_or(0)
    }
    fn set_prices(&mut self, view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        let new = match district {
            District::Factory => self.0.factory_price,
            District::Harbor => self.0.harbor_price,
        };
        adaptive_prices(view, district, items, new)
    }
    fn harbor_purchase(&mut self, view: &PlayerView, _seller: usize, options: &[Vec<Group>]) -> usize {
        best_shipping_option(view, self.sv(), options)
    }
    fn auction_bid(&mut self, view: &PlayerView, lot: &Lot) -> i32 {
        let n: i32 = lot.containers.iter().map(|&x| x as i32).sum();
        delivery_bid(view, lot, self.0.aggression).max(self.0.floor * n).min(view.player().cash.max(0))
    }
    fn tiebreak_extra(&mut self, _view: &PlayerView, _lot: &Lot, _bid: i32) -> i32 {
        1
    }
    fn accept_or_buyout(&mut self, view: &PlayerView, lot: &Lot, top_bid: i32, _w: usize) -> bool {
        accept_rule(view, lot, top_bid)
    }
    fn manage_loans(&mut self, view: &PlayerView) -> LoanDecision {
        loan_rule(view, profitable_spend_available(view) || shipping_worthwhile(view, self.sv(), self.0.min_load))
    }
}
