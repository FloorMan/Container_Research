//! Shared rules used by every strategy bot: load valuation, delivery bids, accept/buy-out,
//! loans, pricing and a parameterised ship routine.
//!
//! Everything here is deterministic: no randomness, ties broken by option order.

use crate::engine::enumerate_purchases;
use crate::model::*;

/// Assumed income per container from delivering it (the deliverer receives the top bid twice).
/// A heuristic, not a measured number.
pub const DELIVERY_VALUE: f64 = 6.0;
/// Margin subtracted from every delivery-auction bid.
pub const BID_MARGIN: i32 = 1;
/// Repay a loan when cash is above this.
pub const REPAY_ABOVE: i32 = 20;

pub fn find(legal: &[Action], pred: impl Fn(&Action) -> bool) -> Option<usize> {
    legal.iter().position(pred)
}

pub fn count(items: &[Group]) -> u32 {
    items.iter().map(|g| g.count as u32).sum()
}

pub fn cost(items: &[Group]) -> i32 {
    items.iter().map(|g| g.count as i32 * g.price as i32).sum()
}

// ---------------------------------------------------------------- valuation

/// Estimated end-game value of an island holding under `card`.
///
/// * The two-value colour is worth $10 with all 5 colours and $5 without; in between it is
///   smoothed to $5 + $1 per colour present, so each new colour raises its value.
/// * The most common colour is discarded at the end (the two-value colour if it is among the
///   tied ones, otherwise the cheapest tied colour). Early on the discard is uncertain, so the
///   penalty is scaled by how full the island is (full weight from 6 containers).
pub fn island_estimate(card: &[i32; NUM_COLOURS], isl: &[u8; NUM_COLOURS]) -> f64 {
    let present = isl.iter().filter(|&&x| x > 0).count();
    let two_value = if present == NUM_COLOURS { TWO_VALUE_HIGH as f64 } else { TWO_VALUE_LOW as f64 + present as f64 };
    let val = |c: Colour| if card[c] == TWO_VALUE { two_value } else { card[c] as f64 };
    let total: f64 = (0..NUM_COLOURS).map(|c| isl[c] as f64 * val(c)).sum();
    let max = *isl.iter().max().unwrap();
    if max == 0 {
        return 0.0;
    }
    let tied: Vec<Colour> = (0..NUM_COLOURS).filter(|&c| isl[c] == max).collect();
    let discard = match tied.iter().find(|&&c| card[c] == TWO_VALUE) {
        Some(&c) => c,
        None => *tied.iter().min_by(|&&a, &&b| val(a).partial_cmp(&val(b)).unwrap()).unwrap(),
    };
    let n: u32 = isl.iter().map(|&x| x as u32).sum();
    let weight = (n as f64 / 6.0).min(1.0);
    total - weight * max as f64 * val(discard)
}

/// What adding `add` to my island is worth to me (can be negative when it stacks my most
/// common colour).
pub fn marginal_value(view: &PlayerView, add: &[u8; NUM_COLOURS]) -> f64 {
    let card = view.my_card();
    let isl = view.player().island;
    let mut after = isl;
    for c in 0..NUM_COLOURS {
        after[c] += add[c];
    }
    island_estimate(&card, &after) - island_estimate(&card, &isl)
}

/// Shared delivery bid: value of the load to me x aggression, minus a margin.
pub fn delivery_bid(view: &PlayerView, lot: &Lot, aggression: f64) -> i32 {
    let v = marginal_value(view, &lot.containers);
    let b = (v * aggression).floor() as i32 - BID_MARGIN;
    b.clamp(0, view.player().cash.max(0))
}

/// Shared accept/buy-out rule. Accepting pays me 2 x top bid; buying out costs me the top bid
/// and I keep the load. So buy out only when the load is worth more to me than the 3 x top bid
/// swing (and I can pay).
pub fn accept_rule(view: &PlayerView, lot: &Lot, top_bid: i32) -> bool {
    let v = marginal_value(view, &lot.containers);
    let can_pay = view.player().cash >= top_bid;
    !(can_pay && v > 3.0 * top_bid as f64)
}

/// True once the end of the game is close: a colour is exhausted or two are nearly gone.
pub fn end_near(st: &GameState) -> bool {
    let mut s = st.supply;
    s.sort();
    s[0] == 0 || s[1] <= 2
}

/// Shared loan rule: take a loan only on my own turn, when short of cash and `want_cash`
/// (a clearly profitable spend is available) and not near the end, or when I cannot even pay
/// the $1 wage to produce into an empty factory slot; repay above $20, or as soon as possible
/// near the end (an unpaid loan costs $11 at scoring).
pub fn loan_rule(view: &PlayerView, want_cash: bool) -> LoanDecision {
    let pl = view.player();
    let st = view.state;
    let can_produce = pl.factories.iter().any(|&c| st.supply[c] > 0) && st.factory_free(view.me) > 0;
    // Borrowing just to pay the wage is allowed even near the end: production is what ends
    // the game, and a broke player who cannot produce can freeze it.
    let produce_loan = pl.cash < 1 && !st.produced_this_turn && can_produce;
    let mut d = LoanDecision::default();
    if !view.is_my_turn() {
        return d;
    }
    let near = end_near(view.state);
    if pl.loans > 0 && (pl.cash > REPAY_ABOVE || (near && pl.cash >= LOAN_AMOUNT)) {
        d.repay = 1;
    } else if pl.loans < MAX_LOANS && ((want_cash && !near && pl.cash < 4) || produce_loan) {
        d.take = 1;
    }
    d
}

/// A clearly profitable spend: docked next to cheap goods with room on the ship.
pub fn profitable_spend_available(view: &PlayerView) -> bool {
    let pl = view.player();
    if let Loc::Harbor(s) = pl.ship {
        let room = SHIP_CAPACITY - pl.cargo_total();
        return room >= 2 && view.state.players[s].harbor.groups().iter().any(|g| (g.price as f64) <= DELIVERY_VALUE - 2.0);
    }
    false
}

// ---------------------------------------------------------------- pricing

/// Below this much cash a bot cannot keep producing or buying, so it clears its stock.
pub const BROKE: i32 = 2;

/// True when a district's stock should be cleared: the district is full, or I am broke.
pub fn needs_clearing(view: &PlayerView, district: District) -> bool {
    let full = match district {
        District::Factory => view.state.factory_free(view.me) == 0,
        District::Harbor => view.state.harbor_free(view.me) == 0,
    };
    full || view.player().cash < BROKE
}

/// New containers get `new_price`; when the district is full (or I am broke) every price drops
/// by $1 (to the district minimum) so unsold stock clears; otherwise prices are kept.
pub fn adaptive_prices(view: &PlayerView, district: District, items: &[(Colour, u8)], new_price: u8) -> Vec<u8> {
    let (lo, hi) = district.price_range();
    let full = needs_clearing(view, district);
    items
        .iter()
        .map(|&(_, cur)| if cur == 0 { new_price.clamp(lo, hi) } else if full { (cur - 1).max(lo) } else { cur })
        .collect()
}

/// Reprice a full district (or any district when I am broke) that still has containers above
/// the minimum price.
pub fn clearance_reprice(view: &PlayerView, legal: &[Action]) -> Option<usize> {
    let me = view.player();
    if needs_clearing(view, District::Harbor) && me.harbor.groups().iter().any(|g| g.price > HARBOR_PRICES.0) {
        if let Some(i) = find(legal, |a| *a == Action::Reprice(District::Harbor)) {
            return Some(i);
        }
    }
    if needs_clearing(view, District::Factory) && me.factory.groups().iter().any(|g| g.price > FACTORY_PRICES.0) {
        if let Some(i) = find(legal, |a| *a == Action::Reprice(District::Factory)) {
            return Some(i);
        }
    }
    None
}

// ---------------------------------------------------------------- buying

/// Factory purchase with the most containers, all priced at most `max_price` (cheapest on ties).
pub fn best_factory_purchase(legal: &[Action], max_price: u8) -> Option<usize> {
    let mut best: Option<(usize, u32, i32)> = None;
    for (i, a) in legal.iter().enumerate() {
        if let Action::FactoryPurchase { items, .. } = a {
            if items.iter().all(|g| g.price <= max_price) {
                let (n, c) = (count(items), cost(items));
                if best.map_or(true, |(_, bn, bc)| n > bn || (n == bn && c < bc)) {
                    best = Some((i, n, c));
                }
            }
        }
    }
    best.map(|b| b.0)
}

/// How a bot values a container it might carry to the island.
#[derive(Clone, Copy)]
pub struct ShipValue {
    /// Highest price the bot pays at a harbor.
    pub max_price: u8,
    /// Use the bot's own card (max of card value and DELIVERY_VALUE) instead of DELIVERY_VALUE.
    pub use_card: bool,
}

fn container_worth(view: &PlayerView, sv: ShipValue, c: Colour) -> f64 {
    if sv.use_card {
        let v = view.my_card()[c];
        let v = if v == TWO_VALUE { 7.0 } else { v as f64 };
        v.max(DELIVERY_VALUE)
    } else {
        DELIVERY_VALUE
    }
}

pub fn shipping_score(view: &PlayerView, sv: ShipValue, items: &[Group]) -> f64 {
    if items.iter().any(|g| g.price > sv.max_price) {
        return f64::MIN;
    }
    items.iter().map(|g| g.count as f64 * (container_worth(view, sv, g.colour) - g.price as f64)).sum()
}

/// Best purchase option by shipping score (index 0 = "nothing" when none is positive).
pub fn best_shipping_option(view: &PlayerView, sv: ShipValue, options: &[Vec<Group>]) -> usize {
    let mut best = 0;
    let mut best_score = 0.0;
    for (i, o) in options.iter().enumerate() {
        let s = shipping_score(view, sv, o);
        if s > best_score {
            best = i;
            best_score = s;
        }
    }
    best
}

/// Best score of a free harbor purchase at `seller`'s harbor.
pub fn harbor_score(view: &PlayerView, sv: ShipValue, seller: usize) -> f64 {
    let me = view.player();
    let room = SHIP_CAPACITY - me.cargo_total();
    if room == 0 {
        return 0.0;
    }
    let opts = enumerate_purchases(&view.state.players[seller].harbor.groups(), room, me.cash, true);
    let i = best_shipping_option(view, sv, &opts);
    if i == 0 { 0.0 } else { shipping_score(view, sv, &opts[i]) }
}

/// Ship routine: buy at the current harbor; from the ocean deliver once `min_load` containers
/// are aboard, otherwise collect Bank holdings or visit the best harbor, otherwise deliver
/// whatever is aboard. Returns None when the ship has nothing useful to do.
pub fn ship_routine(view: &PlayerView, legal: &[Action], sv: ShipValue, min_load: u32) -> Option<usize> {
    let me = view.player();
    let cargo = me.cargo_total();
    match me.ship {
        Loc::Harbor(_) => {
            if cargo < SHIP_CAPACITY {
                let mut best: Option<(usize, f64)> = None;
                for (i, a) in legal.iter().enumerate() {
                    if let Action::HarborPurchase { items, .. } = a {
                        let s = shipping_score(view, sv, items);
                        if s > 0.0 && best.map_or(true, |(_, b)| s > b) {
                            best = Some((i, s));
                        }
                    }
                }
                if let Some((i, _)) = best {
                    return Some(i);
                }
            }
            find(legal, |a| *a == Action::Sail(Loc::Ocean))
        }
        Loc::Island | Loc::Bank => find(legal, |a| *a == Action::Sail(Loc::Ocean)),
        Loc::Ocean => {
            if cargo >= min_load.min(SHIP_CAPACITY) {
                if let Some(i) = find(legal, |a| *a == Action::Sail(Loc::Island)) {
                    return Some(i);
                }
            }
            if me.holding_total() > 0 && cargo < SHIP_CAPACITY {
                if let Some(i) = find(legal, |a| *a == Action::Sail(Loc::Bank)) {
                    return Some(i);
                }
            }
            let mut best: Option<(usize, f64)> = None;
            for (i, a) in legal.iter().enumerate() {
                if let Action::Sail(Loc::Harbor(s)) = a {
                    let score = harbor_score(view, sv, *s);
                    if score > 0.0 && best.map_or(true, |(_, b)| score > b) {
                        best = Some((i, score));
                    }
                }
            }
            if let Some((i, _)) = best {
                return Some(i);
            }
            if cargo > 0 {
                return find(legal, |a| *a == Action::Sail(Loc::Island));
            }
            None
        }
    }
}

/// Is there anything worth shipping right now (cargo aboard, holdings, or a harbor whose
/// goods give a load of at least `min_load` at acceptable prices)?
pub fn shipping_worthwhile(view: &PlayerView, sv: ShipValue, min_load: u32) -> bool {
    let me = view.player();
    if me.cargo_total() > 0 || me.holding_total() > 0 {
        return true;
    }
    let st = view.state;
    (0..st.num_players).filter(|&s| s != view.me).any(|s| {
        let n: u32 = st.players[s].harbor.groups().iter().filter(|g| g.price <= sv.max_price).map(|g| g.count as u32).sum();
        n >= min_load
    })
}

// ---------------------------------------------------------------- shared fallbacks

/// Turn unsold stock into cash: bid containers on a Bank cash lot when I am short of cash or
/// my factory is full. Picks the lot with the best cash per container bid (bid <= half the lot).
pub fn stuck_cash_lot(view: &PlayerView, legal: &[Action]) -> Option<usize> {
    let bank = view.state.bank.as_ref()?;
    let stuck = view.player().cash < 4 || view.state.factory_free(view.me) == 0;
    if !stuck || end_near(view.state) {
        return None;
    }
    let mut best: Option<(usize, f64)> = None;
    for (i, a) in legal.iter().enumerate() {
        if let Action::CallBank { lot: BankLot::Cash(j), bid } = a {
            let cash = bank.cash_lots[*j] as f64;
            let bid = *bid as f64;
            let gain = cash - 2.0 * bid;
            if gain > 0.0 && best.map_or(true, |(_, g)| gain > g) {
                best = Some((i, gain));
            }
        }
    }
    best.map(|b| b.0)
}

/// Spare cash and nothing better to do: grow the harbor if it is full and cheap goods are on
/// offer, otherwise buy cheap factory goods into it.
pub fn idle_investment(view: &PlayerView, legal: &[Action]) -> Option<usize> {
    let st = view.state;
    let me = view.player();
    let cheap = (0..st.num_players).any(|s| s != view.me && st.players[s].factory.groups().iter().any(|g| g.price <= 2));
    if st.harbor_free(view.me) == 0 {
        if cheap && me.cash >= 20 {
            return find(legal, |a| *a == Action::BuildWarehouse);
        }
        return None;
    }
    if me.cash >= 8 { best_factory_purchase(legal, 2) } else { None }
}
