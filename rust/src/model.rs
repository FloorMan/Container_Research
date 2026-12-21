//! Core data types: colours, stores, actions, game state, and the read-only PlayerView.

use crate::json::Json;
use crate::money::{self, Hand};

pub type Colour = usize;
pub const NUM_COLOURS: usize = 5;
pub const COLOUR_NAMES: [&str; NUM_COLOURS] = ["blue", "white", "yellow", "red", "green"];

pub const STARTING_CASH: i32 = 20;
pub const LOAN_AMOUNT: i32 = 10;
pub const MAX_LOANS: u8 = 2;
pub const LOAN_PENALTY: i32 = 11;
pub const MAX_WAREHOUSES: u8 = 5;
pub const MAX_FACTORIES: usize = 4;
pub const SHIP_CAPACITY: u32 = 5;
pub const MAX_SHIPS_PER_HARBOR: usize = 4;
/// Cost of the next warehouse, indexed by warehouses currently owned (rulebook p.8 building track).
pub const WAREHOUSE_COST: [i32; 5] = [0, 4, 5, 6, 7];
/// Cost of the next factory, indexed by factories currently owned (rulebook p.8 building track).
pub const FACTORY_COST: [i32; 4] = [0, 6, 9, 12];
pub const FACTORY_PRICES: (u8, u8) = (1, 4);
pub const HARBOR_PRICES: (u8, u8) = (2, 6);
pub const NUM_BANK_LOTS: usize = 3;
pub const BANK_CASH_LOTS_START: [i32; NUM_BANK_LOTS] = [1, 2, 3];

/// Marker for the two-value colour on a scoring card.
pub const TWO_VALUE: i32 = -1;
pub const TWO_VALUE_HIGH: i32 = 10;
pub const TWO_VALUE_LOW: i32 = 5;
/// Final scoring cards (data). Columns follow COLOUR_NAMES. Cards 0-2 are printed in the 10th
/// Anniversary rulebook (final scoring example); cards 3-4 are the only completion that keeps the
/// deck a Latin square (each colour takes each value on exactly one card).
pub const SCORING_CARDS: [[i32; NUM_COLOURS]; 5] = [
    [6, 2, 4, TWO_VALUE, 10],
    [4, 10, 2, 6, TWO_VALUE],
    [10, 6, TWO_VALUE, 2, 4],
    [TWO_VALUE, 4, 6, 10, 2],
    [2, TWO_VALUE, 10, 4, 6],
];

pub fn colour_name(c: Colour) -> &'static str {
    COLOUR_NAMES[c]
}

pub fn colour_from_name(s: &str) -> Option<Colour> {
    COLOUR_NAMES.iter().position(|n| *n == s)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ruleset {
    /// 10th Anniversary default rules, with the Off-Shore Bank.
    Anniversary,
    /// 10th Anniversary "Classic Game Variant" (no Bank).
    Classic,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GameLength {
    Short,
    Standard,
    Extended,
}

impl GameLength {
    pub fn containers_per_colour(self, players: usize) -> u8 {
        let t = match self {
            GameLength::Short => [9, 11, 13],
            GameLength::Standard => [11, 14, 17],
            GameLength::Extended => [12, 16, 20],
        };
        t[players - 3]
    }
    pub fn name(self) -> &'static str {
        match self {
            GameLength::Short => "short",
            GameLength::Standard => "standard",
            GameLength::Extended => "extended",
        }
    }
}

pub fn factories_per_colour(players: usize) -> u8 {
    [2, 3, 4][players - 3]
}
pub fn warehouses_in_supply(players: usize) -> u8 {
    [12, 16, 20][players - 3]
}
pub fn bank_tokens(players: usize) -> usize {
    if players >= 5 { 2 } else { 1 }
}

#[derive(Clone, Debug)]
pub struct GameOptions {
    pub ruleset: Ruleset,
    pub length: GameLength,
    /// Stall guard: the game is stopped (and flagged `stalled`) after this many rounds.
    pub max_rounds: u32,
    /// Record a JSON event log.
    pub log: bool,
}

impl Default for GameOptions {
    fn default() -> Self {
        GameOptions { ruleset: Ruleset::Anniversary, length: GameLength::Standard, max_rounds: 150, log: false }
    }
}

/// Where a ship is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Loc {
    Ocean,
    /// Docked at this player's harbor.
    Harbor(usize),
    Island,
    /// The Off-Shore Bank (Anniversary rules only).
    Bank,
}

impl Loc {
    pub fn to_json(self) -> Json {
        match self {
            Loc::Ocean => Json::obj(vec![("at", Json::s("ocean"))]),
            Loc::Island => Json::obj(vec![("at", Json::s("island"))]),
            Loc::Bank => Json::obj(vec![("at", Json::s("bank"))]),
            Loc::Harbor(p) => Json::obj(vec![("at", Json::s("harbor")), ("owner", Json::Int(p as i64))]),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum District {
    Factory,
    Harbor,
}

impl District {
    pub fn name(self) -> &'static str {
        match self {
            District::Factory => "factory",
            District::Harbor => "harbor",
        }
    }
    pub fn price_range(self) -> (u8, u8) {
        match self {
            District::Factory => FACTORY_PRICES,
            District::Harbor => HARBOR_PRICES,
        }
    }
}

/// A group of identical containers: `count` containers of `colour` at `price`
/// (price is 0 for unpriced things such as Bank holding-area containers).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Group {
    pub colour: Colour,
    pub price: u8,
    pub count: u8,
}

impl Group {
    pub fn to_json(&self) -> Json {
        Json::Arr(vec![Json::s(colour_name(self.colour)), Json::Int(self.price as i64), Json::Int(self.count as i64)])
    }
}

pub fn groups_json(gs: &[Group]) -> Json {
    Json::Arr(gs.iter().map(|g| g.to_json()).collect())
}

/// A district's containers: counts[colour][price]; price 0 = not yet priced.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Store {
    pub counts: [[u8; 7]; NUM_COLOURS],
}

impl Store {
    pub fn total(&self) -> u32 {
        self.counts.iter().flatten().map(|&x| x as u32).sum()
    }
    pub fn colour_total(&self, c: Colour) -> u32 {
        self.counts[c].iter().map(|&x| x as u32).sum()
    }
    pub fn add(&mut self, c: Colour, price: u8, n: u8) {
        self.counts[c][price as usize] += n;
    }
    pub fn remove(&mut self, c: Colour, price: u8, n: u8) {
        let slot = &mut self.counts[c][price as usize];
        assert!(*slot >= n, "removing missing containers");
        *slot -= n;
    }
    /// Non-empty groups sorted by (colour, price).
    pub fn groups(&self) -> Vec<Group> {
        let mut v = Vec::new();
        for c in 0..NUM_COLOURS {
            for p in 0..7 {
                let n = self.counts[c][p];
                if n > 0 {
                    v.push(Group { colour: c, price: p as u8, count: n });
                }
            }
        }
        v
    }
    /// One entry per container, sorted by (colour, price).
    pub fn items(&self) -> Vec<(Colour, u8)> {
        let mut v = Vec::new();
        for g in self.groups() {
            for _ in 0..g.count {
                v.push((g.colour, g.price));
            }
        }
        v
    }
    pub fn clear(&mut self) {
        self.counts = [[0; 7]; NUM_COLOURS];
    }
    pub fn to_json(&self) -> Json {
        groups_json(&self.groups())
    }
}

/// A Bank lot.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BankLot {
    /// Container lot I/II/III (index 0..3), bid for with cash.
    Container(usize),
    /// Cash lot I/II/III (index 0..3), bid for with containers.
    Cash(usize),
}

impl BankLot {
    pub fn to_json(self) -> Json {
        match self {
            BankLot::Container(i) => Json::obj(vec![("kind", Json::s("container")), ("lot", Json::Int(i as i64))]),
            BankLot::Cash(i) => Json::obj(vec![("kind", Json::s("cash")), ("lot", Json::Int(i as i64))]),
        }
    }
    pub fn is_container(self) -> bool {
        matches!(self, BankLot::Container(_))
    }
}

/// An identifiable container or building, used for seizures, bank bids and choices.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Asset {
    Island(Colour),
    Ship(Colour),
    Holding(Colour),
    Harbor(Colour, u8),
    Factory(Colour, u8),
}

impl Asset {
    pub fn to_json(self) -> Json {
        let (w, c, p) = match self {
            Asset::Island(c) => ("island", c, 0),
            Asset::Ship(c) => ("ship", c, 0),
            Asset::Holding(c) => ("holding", c, 0),
            Asset::Harbor(c, p) => ("harbor", c, p),
            Asset::Factory(c, p) => ("factory", c, p),
        };
        Json::Arr(vec![Json::s(w), Json::s(colour_name(c)), Json::Int(p as i64)])
    }
    pub fn colour(self) -> Colour {
        match self {
            Asset::Island(c) | Asset::Ship(c) | Asset::Holding(c) | Asset::Harbor(c, _) | Asset::Factory(c, _) => c,
        }
    }
}

/// A concrete, fully-parameterised action. The engine enumerates legal ones.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Action {
    Pass,
    BuildWarehouse,
    BuildFactory(Colour),
    /// Produce; the colours produced (maximal set, chosen if storage limits it).
    Produce(Vec<Colour>),
    /// Buy these groups from `seller`'s factory district into your harbor district.
    FactoryPurchase { seller: usize, items: Vec<Group> },
    /// Buy these groups from the harbor your ship is docked at (costs an action).
    HarborPurchase { seller: usize, items: Vec<Group> },
    /// Rearrange the prices of one of your districts.
    Reprice(District),
    Sail(Loc),
    /// Start a Bank auction on `lot` or outbid its holder. `bid` is cash for a container lot
    /// and a number of containers for a cash lot.
    CallBank { lot: BankLot, bid: u32 },
}

impl Action {
    pub fn kind(&self) -> &'static str {
        match self {
            Action::Pass => "pass",
            Action::BuildWarehouse => "build_warehouse",
            Action::BuildFactory(_) => "build_factory",
            Action::Produce(_) => "produce",
            Action::FactoryPurchase { .. } => "factory_purchase",
            Action::HarborPurchase { .. } => "harbor_purchase",
            Action::Reprice(_) => "reprice",
            Action::Sail(_) => "sail",
            Action::CallBank { .. } => "call_bank",
        }
    }

    pub fn to_json(&self) -> Json {
        let k = ("kind", Json::s(self.kind()));
        match self {
            Action::Pass | Action::BuildWarehouse => Json::obj(vec![k]),
            Action::BuildFactory(c) => Json::obj(vec![k, ("colour", Json::s(colour_name(*c)))]),
            Action::Produce(cs) => {
                Json::obj(vec![k, ("colours", Json::Arr(cs.iter().map(|c| Json::s(colour_name(*c))).collect()))])
            }
            Action::FactoryPurchase { seller, items } | Action::HarborPurchase { seller, items } => {
                Json::obj(vec![k, ("seller", Json::Int(*seller as i64)), ("items", groups_json(items))])
            }
            Action::Reprice(d) => Json::obj(vec![k, ("district", Json::s(d.name()))]),
            Action::Sail(l) => Json::obj(vec![k, ("to", l.to_json())]),
            Action::CallBank { lot, bid } => {
                Json::obj(vec![k, ("lot", lot.to_json()), ("bid", Json::Int(*bid as i64))])
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Player {
    /// Total cash; always equals the value of `hand` (cash is private information).
    pub cash: i32,
    /// Money cards per denomination (money::DENOMS). Only the card count is public.
    pub hand: Hand,
    /// $0 bluff cards (2 under the 10th Anniversary rules, 0 in Classic). Never spent.
    pub bluff: u8,
    pub loans: u8,
    pub warehouses: u8,
    /// Factory colours in build order (index 0 is the free starting factory).
    pub factories: Vec<Colour>,
    pub factory: Store,
    pub harbor: Store,
    pub ship: Loc,
    pub cargo: [u8; NUM_COLOURS],
    /// Scoring area on Container Island.
    pub island: [u8; NUM_COLOURS],
    /// Holding area on the Bank board (containers won from Bank container lots).
    pub holding: [u8; NUM_COLOURS],
}

impl Player {
    /// Public information: number of cards in hand (money cards plus bluff cards).
    pub fn hand_cards(&self) -> u32 {
        money::count(&self.hand) + self.bluff as u32
    }
    /// Set cash outright (tests, custom setups): the hand becomes the fewest cards.
    pub fn set_cash(&mut self, amount: i32) {
        self.cash = amount;
        self.hand = money::fewest(amount);
    }
    /// Receive `amount` from the supply/Bank as the fewest cards.
    pub fn gain(&mut self, amount: i32) {
        if amount <= 0 {
            return;
        }
        self.cash += amount;
        self.hand = money::add(&self.hand, &money::fewest(amount));
    }
    /// Receive exactly these cards (paid by another player).
    pub fn gain_cards(&mut self, cards: &Hand) {
        self.cash += money::value(cards);
        self.hand = money::add(&self.hand, cards);
    }
    /// Pay `amount` (making change with the supply if needed); returns the cards handed over.
    pub fn spend(&mut self, amount: i32) -> Hand {
        if amount <= 0 {
            return [0; 5];
        }
        if amount > money::value(&self.hand) {
            let all = self.hand;
            self.hand = [0; 5];
            self.cash -= amount;
            return all;
        }
        let cards = money::make_change(&mut self.hand, amount);
        self.pay_cards(&cards);
        cards
    }
    /// Hand over exactly these cards (must be in hand).
    pub fn pay_cards(&mut self, cards: &Hand) {
        self.hand = money::sub(&self.hand, cards);
        self.cash -= money::value(cards);
    }
    pub fn cargo_total(&self) -> u32 {
        self.cargo.iter().map(|&x| x as u32).sum()
    }
    pub fn island_total(&self) -> u32 {
        self.island.iter().map(|&x| x as u32).sum()
    }
    pub fn holding_total(&self) -> u32 {
        self.holding.iter().map(|&x| x as u32).sum()
    }
}

/// An active Bank auction.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BankAuction {
    pub lot: BankLot,
    pub holder: usize,
    /// Cash on the bid tile (container lot) or number of containers bid (cash lot).
    pub bid: u32,
    /// Containers bid on a cash lot: (district, colour, price). They still occupy storage.
    pub reserved: Vec<(District, Colour, u8)>,
    /// Money cards on the bid tile (container lot); returned as-is if outbid.
    pub cards: Hand,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bank {
    pub container_lots: [[u8; NUM_COLOURS]; NUM_BANK_LOTS],
    pub cash_lots: [i32; NUM_BANK_LOTS],
    pub auctions: Vec<BankAuction>,
    pub tokens: usize,
}

impl Bank {
    pub fn lot_busy(&self, lot: BankLot) -> bool {
        self.auctions.iter().any(|a| a.lot == lot)
    }
}

#[derive(Clone, Debug)]
pub struct GameState {
    pub num_players: usize,
    pub options: GameOptions,
    pub players: Vec<Player>,
    /// Containers left in the supply per colour.
    pub supply: [u8; NUM_COLOURS],
    pub factories_left: [u8; NUM_COLOURS],
    pub warehouses_left: u8,
    /// Containers removed from the game (Classic seizures).
    pub removed: u32,
    /// None under the Classic ruleset.
    pub bank: Option<Bank>,
    pub first_player: usize,
    pub current: usize,
    pub round: u32,
    pub turn: u32,
    pub actions_left: u8,
    pub produced_this_turn: bool,
    pub called_bank_this_turn: bool,
    pub won_bank_this_turn: bool,
    pub end_triggered: bool,
    /// Secret scoring card per seat (index into SCORING_CARDS). Not public: use PlayerView::my_card.
    pub(crate) cards: Vec<usize>,
    /// Card count of each facedown bid in the running delivery auction (empty otherwise).
    pub auction_cards: Vec<(usize, u32)>,
}

impl GameState {
    pub fn right_of(&self, p: usize) -> usize {
        (p + self.num_players - 1) % self.num_players
    }
    pub fn exhausted_colours(&self) -> usize {
        self.supply.iter().filter(|&&s| s == 0).count()
    }
    pub fn ships_at(&self, loc: Loc) -> usize {
        self.players.iter().filter(|p| p.ship == loc).count()
    }
    /// Containers of player `p` reserved as bank bids, per district.
    pub fn reserved_in(&self, p: usize, d: District) -> u32 {
        match &self.bank {
            None => 0,
            Some(b) => b
                .auctions
                .iter()
                .filter(|a| a.holder == p)
                .map(|a| a.reserved.iter().filter(|r| r.0 == d).count() as u32)
                .sum(),
        }
    }
    /// Cash player `p` has locked on bank bid tiles.
    pub fn locked_cash(&self, p: usize) -> i32 {
        match &self.bank {
            None => 0,
            Some(b) => b
                .auctions
                .iter()
                .filter(|a| a.holder == p && a.lot.is_container())
                .map(|a| a.bid as i32)
                .sum(),
        }
    }
    pub fn factory_capacity(&self, p: usize) -> u32 {
        2 * self.players[p].factories.len() as u32
    }
    pub fn factory_free(&self, p: usize) -> u32 {
        let used = self.players[p].factory.total() + self.reserved_in(p, District::Factory);
        self.factory_capacity(p).saturating_sub(used)
    }
    pub fn harbor_free(&self, p: usize) -> u32 {
        let used = self.players[p].harbor.total() + self.reserved_in(p, District::Harbor);
        (self.players[p].warehouses as u32).saturating_sub(used)
    }
}

/// Read-only view handed to bots: the public state plus the viewer's own scoring card.
pub struct PlayerView<'a> {
    pub state: &'a GameState,
    pub me: usize,
}

impl<'a> PlayerView<'a> {
    pub fn new(state: &'a GameState, me: usize) -> Self {
        PlayerView { state, me }
    }
    pub fn player(&self) -> &Player {
        &self.state.players[self.me]
    }
    pub fn my_card(&self) -> [i32; NUM_COLOURS] {
        SCORING_CARDS[self.state.cards[self.me]]
    }
    pub fn my_card_index(&self) -> usize {
        self.state.cards[self.me]
    }
    pub fn two_value_colour(&self) -> Colour {
        self.my_card().iter().position(|&v| v == TWO_VALUE).unwrap()
    }
    pub fn is_my_turn(&self) -> bool {
        self.state.current == self.me
    }
    /// Public: how many cards player `p` holds (money + bluff cards). Opponents' cash is private.
    pub fn hand_cards(&self, p: usize) -> u32 {
        self.state.players[p].hand_cards()
    }
    /// Public during a delivery auction (after the facedown bids are placed): (bidder, cards bid).
    pub fn bid_cards(&self) -> &[(usize, u32)] {
        &self.state.auction_cards
    }
}

/// What is being sold in a delivery auction.
#[derive(Clone, Debug)]
pub struct Lot {
    pub seller: usize,
    pub containers: [u8; NUM_COLOURS],
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct LoanDecision {
    pub take: u8,
    pub repay: u8,
}
