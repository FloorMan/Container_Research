//! Built-in bots: a random baseline and two simple heuristics that exercise the engine.
//! These are mirrored exactly in python/container_sim/bots.py (same decisions, same RNG use).

use crate::bot::Bot;
use crate::model::*;
use crate::rng::SplitMix64;

/// Every bot name `make_bot` knows. The strategy bots live in `crate::strategies`; the original
/// producer and trader heuristics (the ones mirrored in Python) stay available as `-v0`.
/// `bluffer` is trader-v0 plus random $0 bluff cards (also mirrored in Python).
pub const BOT_NAMES: [&str; 9] = [
    "random", "producer", "trader", "shipper", "collector", "balanced", "producer-v0", "trader-v0", "bluffer",
];

pub fn make_bot(name: &str, seed: u64) -> Option<Box<dyn Bot>> {
    if let Some(b) = crate::strategies::make_strategy(name) {
        return Some(b);
    }
    match name {
        "random" => Some(Box::new(RandomBot::new(seed))),
        "producer-v0" => Some(Box::new(ProducerBot)),
        "trader-v0" => Some(Box::new(TraderBot)),
        "bluffer" => Some(Box::new(Bluffer::new(TraderBot, "bluffer", seed))),
        _ => None,
    }
}

// ---------------------------------------------------------------- shared heuristics

/// Heuristic value of one island container of colour `c` for the viewer
/// (the two-value colour is counted as 7).
pub fn heuristic_value(view: &PlayerView, c: Colour) -> i32 {
    let v = view.my_card()[c];
    if v == TWO_VALUE { 7 } else { v }
}

pub fn lot_value(view: &PlayerView, containers: &[u8; NUM_COLOURS]) -> i32 {
    (0..NUM_COLOURS).map(|c| containers[c] as i32 * heuristic_value(view, c)).sum()
}

fn find(legal: &[Action], pred: impl Fn(&Action) -> bool) -> Option<usize> {
    legal.iter().position(pred)
}

/// Factory purchase buying the most containers, all priced at most `max_price`.
fn cheap_factory_purchase(legal: &[Action], max_price: u8) -> Option<usize> {
    let mut best: Option<(usize, u32)> = None;
    for (i, a) in legal.iter().enumerate() {
        if let Action::FactoryPurchase { items, .. } = a {
            if items.iter().all(|g| g.price <= max_price) {
                let n: u32 = items.iter().map(|g| g.count as u32).sum();
                if best.map_or(true, |(_, bn)| n > bn) {
                    best = Some((i, n));
                }
            }
        }
    }
    best.map(|b| b.0)
}

/// New containers get the default price; when the district is full, every price drops by $1
/// (so unsold stock eventually clears); otherwise prices are kept.
fn adaptive_prices(view: &PlayerView, district: District, items: &[(Colour, u8)], factory: u8, harbor: u8) -> Vec<u8> {
    let (lo, _) = district.price_range();
    let (default, full) = match district {
        District::Factory => (factory, view.state.factory_free(view.me) == 0),
        District::Harbor => (harbor, view.state.harbor_free(view.me) == 0),
    };
    items
        .iter()
        .map(|&(_, cur)| if cur == 0 { default } else if full { (cur - 1).max(lo) } else { cur })
        .collect()
}

/// Reprice a full district that still has containers above the minimum price.
fn clearance_reprice(view: &PlayerView, legal: &[Action]) -> Option<usize> {
    let me = view.player();
    if view.state.harbor_free(view.me) == 0 && me.harbor.groups().iter().any(|g| g.price > HARBOR_PRICES.0) {
        if let Some(i) = find(legal, |a| *a == Action::Reprice(District::Harbor)) {
            return Some(i);
        }
    }
    if view.state.factory_free(view.me) == 0 && me.factory.groups().iter().any(|g| g.price > FACTORY_PRICES.0) {
        if let Some(i) = find(legal, |a| *a == Action::Reprice(District::Factory)) {
            return Some(i);
        }
    }
    None
}

fn accept_heuristic(view: &PlayerView, lot: &Lot, top_bid: i32) -> bool {
    3 * top_bid >= lot_value(view, &lot.containers)
}

// ---------------------------------------------------------------- RandomBot

/// Picks uniformly at random: first an action kind, then an action of that kind.
pub struct RandomBot {
    rng: SplitMix64,
}

impl RandomBot {
    pub fn new(seed: u64) -> Self {
        RandomBot { rng: SplitMix64::new(seed) }
    }
    fn pick(&mut self, n: usize) -> usize {
        self.rng.below(n as u64) as usize
    }
}

impl Bot for RandomBot {
    fn name(&self) -> String {
        "random".into()
    }
    fn choose_action(&mut self, _view: &PlayerView, legal: &[Action]) -> usize {
        let mut kinds: Vec<&str> = Vec::new();
        for a in legal {
            if !kinds.contains(&a.kind()) {
                kinds.push(a.kind());
            }
        }
        let k = kinds[self.pick(kinds.len())];
        let members: Vec<usize> = (0..legal.len()).filter(|&i| legal[i].kind() == k).collect();
        members[self.pick(members.len())]
    }
    fn set_prices(&mut self, _view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        let (lo, hi) = district.price_range();
        items.iter().map(|_| lo + self.pick((hi - lo + 1) as usize) as u8).collect()
    }
    fn harbor_purchase(&mut self, _view: &PlayerView, _seller: usize, options: &[Vec<Group>]) -> usize {
        self.pick(options.len())
    }
    fn bank_load(&mut self, _view: &PlayerView, options: &[Vec<Group>]) -> usize {
        self.pick(options.len())
    }
    fn choose_bid_containers(&mut self, _view: &PlayerView, count: usize, available: &[Asset]) -> Vec<usize> {
        let mut idx: Vec<usize> = (0..available.len()).collect();
        for i in 0..count {
            let j = i + self.pick(idx.len() - i);
            idx.swap(i, j);
        }
        idx.truncate(count);
        idx
    }
    fn auction_bid(&mut self, view: &PlayerView, _lot: &Lot) -> i32 {
        let cash = view.player().cash.max(0);
        self.pick(cash as usize + 1) as i32
    }
    fn tiebreak_extra(&mut self, view: &PlayerView, _lot: &Lot, current_bid: i32) -> i32 {
        let room = (view.player().cash - current_bid).max(0);
        self.pick(room as usize + 1) as i32
    }
    fn choose_tie_winner(&mut self, _view: &PlayerView, _lot: &Lot, tied: &[usize]) -> usize {
        tied[self.pick(tied.len())]
    }
    fn accept_or_buyout(&mut self, _view: &PlayerView, _lot: &Lot, _top_bid: i32, _top_bidder: usize) -> bool {
        self.pick(2) == 0
    }
    fn manage_loans(&mut self, view: &PlayerView) -> LoanDecision {
        let pl = view.player();
        let mut d = LoanDecision::default();
        if pl.loans < MAX_LOANS && pl.cash < 5 && self.pick(10) == 0 {
            d.take = 1;
        }
        if view.is_my_turn() && pl.loans > 0 && pl.cash >= 25 {
            d.repay = 1;
        }
        d
    }
    fn choose_seizure(&mut self, _view: &PlayerView, _victim: usize, options: &[Asset]) -> usize {
        self.pick(options.len())
    }
    fn choose_discard_tie(&mut self, _view: &PlayerView, tied: &[Colour]) -> Colour {
        tied[self.pick(tied.len())]
    }
}

// ---------------------------------------------------------------- shipping helpers

/// What a container is worth to carry to the island: its value on our card, but at least $6
/// (delivery auctions pay the deliverer the winning bid twice over).
pub fn ship_worth(view: &PlayerView, c: Colour) -> i32 {
    heuristic_value(view, c).max(6)
}

fn shipping_score(view: &PlayerView, items: &[Group]) -> i32 {
    items.iter().map(|g| g.count as i32 * (ship_worth(view, g.colour) - g.price as i32)).sum()
}

/// Best free/paid harbor purchase by shipping score (index 0 = nothing if none is positive).
pub fn best_shipping_option(view: &PlayerView, options: &[Vec<Group>]) -> usize {
    let mut best = 0;
    let mut best_score = 0;
    for (i, o) in options.iter().enumerate() {
        let s = shipping_score(view, o);
        if s > best_score {
            best = i;
            best_score = s;
        }
    }
    best
}

/// Common ship routine: buy at the current harbor, otherwise head out; from the ocean deliver
/// once `deliver_at` containers are aboard, else visit the most attractive affordable harbor
/// (or the Bank holding area), else deliver whatever is aboard.
fn ship_routine(view: &PlayerView, legal: &[Action], deliver_at: u32) -> Option<usize> {
    let me = view.player();
    let st = view.state;
    match me.ship {
        Loc::Harbor(_) => {
            let mut best: Option<(usize, i32)> = None;
            for (i, a) in legal.iter().enumerate() {
                if let Action::HarborPurchase { items, .. } = a {
                    let s = shipping_score(view, items);
                    if s > 0 && best.map_or(true, |(_, b)| s > b) {
                        best = Some((i, s));
                    }
                }
            }
            if let Some((i, _)) = best {
                return Some(i);
            }
            find(legal, |a| *a == Action::Sail(Loc::Ocean))
        }
        Loc::Island | Loc::Bank => find(legal, |a| *a == Action::Sail(Loc::Ocean)),
        Loc::Ocean => {
            let cargo = me.cargo_total();
            if cargo >= deliver_at {
                if let Some(i) = find(legal, |a| *a == Action::Sail(Loc::Island)) {
                    return Some(i);
                }
            }
            if me.holding_total() > 0 && cargo < SHIP_CAPACITY {
                if let Some(i) = find(legal, |a| *a == Action::Sail(Loc::Bank)) {
                    return Some(i);
                }
            }
            let mut best: Option<(usize, i32)> = None;
            for (i, a) in legal.iter().enumerate() {
                if let Action::Sail(Loc::Harbor(s)) = a {
                    let opts = crate::engine::enumerate_purchases(
                        &st.players[*s].harbor.groups(),
                        SHIP_CAPACITY - cargo,
                        me.cash,
                        true,
                    );
                    let score = shipping_score(view, &opts[best_shipping_option(view, &opts)]);
                    if score > 0 && best.map_or(true, |(_, b)| score > b) {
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

// ---------------------------------------------------------------- ProducerBot

/// Produces every turn with two factories, stocks its harbor with cheap goods, clears unsold
/// stock by lowering prices, and ships with its spare action.
pub struct ProducerBot;

impl Bot for ProducerBot {
    fn name(&self) -> String {
        "producer-v0".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let me = view.player();
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
        }
        let nf = me.factories.len();
        if nf < 2 && me.cash - FACTORY_COST[nf] >= 5 {
            if let Some(i) = find(legal, |a| matches!(a, Action::BuildFactory(_))) {
                return i;
            }
        }
        if (me.warehouses as usize) < nf + 1 && me.cash - WAREHOUSE_COST[me.warehouses as usize] >= 4 {
            if let Some(i) = find(legal, |a| *a == Action::BuildWarehouse) {
                return i;
            }
        }
        if let Some(i) = clearance_reprice(view, legal) {
            return i;
        }
        if let Some(i) = cheap_factory_purchase(legal, 2) {
            return i;
        }
        if let Some(i) = ship_routine(view, legal, 2) {
            return i;
        }
        0
    }
    fn set_prices(&mut self, view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        adaptive_prices(view, district, items, 2, 4)
    }
    fn harbor_purchase(&mut self, view: &PlayerView, _seller: usize, options: &[Vec<Group>]) -> usize {
        best_shipping_option(view, options)
    }
    fn auction_bid(&mut self, view: &PlayerView, lot: &Lot) -> i32 {
        lot_value(view, &lot.containers) * 3 / 5
    }
    fn accept_or_buyout(&mut self, view: &PlayerView, lot: &Lot, top_bid: i32, _top_bidder: usize) -> bool {
        accept_heuristic(view, lot, top_bid)
    }
}

// ---------------------------------------------------------------- TraderBot

/// Focuses on shipping: buys goods at harbors, delivers to the island in loads of 3+,
/// stocks its harbor cheaply and bids on cheap Bank container lots.
pub struct TraderBot;

impl Bot for TraderBot {
    fn name(&self) -> String {
        "trader-v0".into()
    }
    fn choose_action(&mut self, view: &PlayerView, legal: &[Action]) -> usize {
        let me = view.player();
        let st = view.state;
        if let Some(i) = ship_routine(view, legal, 3) {
            return i;
        }
        if let Some(i) = clearance_reprice(view, legal) {
            return i;
        }
        if let Some(i) = cheap_factory_purchase(legal, 2) {
            return i;
        }
        if let Some(i) = find(legal, |a| matches!(a, Action::Produce(_))) {
            return i;
        }
        if let Some(bank) = &st.bank {
            let mut seen: Vec<usize> = Vec::new();
            for (i, a) in legal.iter().enumerate() {
                if let Action::CallBank { lot: BankLot::Container(j), bid } = a {
                    if seen.contains(j) {
                        continue;
                    }
                    seen.push(*j);
                    let value = lot_value(view, &bank.container_lots[*j]);
                    let bid = *bid as i32;
                    if value - bid >= 6 && me.cash - bid >= 5 {
                        return i;
                    }
                }
            }
        }
        if me.warehouses < 3 && me.cash - WAREHOUSE_COST[me.warehouses as usize] >= 8 {
            if let Some(i) = find(legal, |a| *a == Action::BuildWarehouse) {
                return i;
            }
        }
        0
    }
    fn set_prices(&mut self, view: &PlayerView, district: District, items: &[(Colour, u8)]) -> Vec<u8> {
        adaptive_prices(view, district, items, 2, 4)
    }
    fn harbor_purchase(&mut self, view: &PlayerView, _seller: usize, options: &[Vec<Group>]) -> usize {
        best_shipping_option(view, options)
    }
    fn auction_bid(&mut self, view: &PlayerView, lot: &Lot) -> i32 {
        lot_value(view, &lot.containers) * 2 / 3
    }
    fn accept_or_buyout(&mut self, view: &PlayerView, lot: &Lot, top_bid: i32, _top_bidder: usize) -> bool {
        accept_heuristic(view, lot, top_bid)
    }
}

// ---------------------------------------------------------------- bluffer

/// Wraps another bot and adds a random 0-2 $0 bluff cards to every delivery bid and runoff bid
/// (its own RNG, so the wrapped bot plays exactly as before). `bluffer` = trader + bluffs.
pub struct Bluffer<B: Bot> {
    inner: B,
    name: &'static str,
    rng: SplitMix64,
}

impl<B: Bot> Bluffer<B> {
    pub fn new(inner: B, name: &'static str, seed: u64) -> Self {
        Bluffer { inner, name, rng: SplitMix64::new(seed) }
    }
}

impl<B: Bot> Bot for Bluffer<B> {
    fn name(&self) -> String {
        self.name.into()
    }
    fn choose_action(&mut self, v: &PlayerView, legal: &[Action]) -> usize {
        self.inner.choose_action(v, legal)
    }
    fn set_prices(&mut self, v: &PlayerView, d: District, items: &[(Colour, u8)]) -> Vec<u8> {
        self.inner.set_prices(v, d, items)
    }
    fn harbor_purchase(&mut self, v: &PlayerView, seller: usize, o: &[Vec<Group>]) -> usize {
        self.inner.harbor_purchase(v, seller, o)
    }
    fn bank_load(&mut self, v: &PlayerView, o: &[Vec<Group>]) -> usize {
        self.inner.bank_load(v, o)
    }
    fn choose_bid_containers(&mut self, v: &PlayerView, count: usize, a: &[Asset]) -> Vec<usize> {
        self.inner.choose_bid_containers(v, count, a)
    }
    fn auction_bid(&mut self, v: &PlayerView, lot: &Lot) -> i32 {
        self.inner.auction_bid(v, lot)
    }
    fn tiebreak_extra(&mut self, v: &PlayerView, lot: &Lot, bid: i32) -> i32 {
        self.inner.tiebreak_extra(v, lot, bid)
    }
    fn auction_bluffs(&mut self, _v: &PlayerView, _lot: &Lot, _bid: i32) -> u8 {
        self.rng.below(3) as u8
    }
    fn tiebreak_bluffs(&mut self, _v: &PlayerView, _lot: &Lot, _bid: i32, _extra: i32) -> u8 {
        self.rng.below(3) as u8
    }
    fn choose_tie_winner(&mut self, v: &PlayerView, lot: &Lot, tied: &[usize]) -> usize {
        self.inner.choose_tie_winner(v, lot, tied)
    }
    fn accept_or_buyout(&mut self, v: &PlayerView, lot: &Lot, top: i32, by: usize) -> bool {
        self.inner.accept_or_buyout(v, lot, top, by)
    }
    fn manage_loans(&mut self, v: &PlayerView) -> LoanDecision {
        self.inner.manage_loans(v)
    }
    fn choose_seizure(&mut self, v: &PlayerView, victim: usize, o: &[Asset]) -> usize {
        self.inner.choose_seizure(v, victim, o)
    }
    fn choose_discard_tie(&mut self, v: &PlayerView, tied: &[Colour]) -> Colour {
        self.inner.choose_discard_tie(v, tied)
    }
}
