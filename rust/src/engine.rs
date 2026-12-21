//! The rules engine: setup, legal-action enumeration, turn flow, auctions, loans, scoring.

use crate::bot::Bot;
use crate::json::Json;
use crate::model::*;
use crate::money::{self, Hand};
use crate::rng::SplitMix64;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ScoreBreakdown {
    pub cash: i32,
    pub island_value: i32,
    /// Island containers that scored (after the discard).
    pub island_scored: u32,
    pub discarded: Option<Colour>,
    pub discarded_count: u32,
    pub harbor_value: i32,
    pub ship_value: i32,
    pub holding_value: i32,
    pub loan_penalty: i32,
    pub total: i32,
    /// Tie-breaker: containers left in the factory district.
    pub factory_containers: u32,
}

impl ScoreBreakdown {
    pub fn to_json(&self) -> Json {
        Json::obj(vec![
            ("cash", Json::Int(self.cash as i64)),
            ("island_value", Json::Int(self.island_value as i64)),
            ("island_scored", Json::Int(self.island_scored as i64)),
            ("discarded", self.discarded.map(|c| Json::s(colour_name(c))).unwrap_or(Json::Null)),
            ("discarded_count", Json::Int(self.discarded_count as i64)),
            ("harbor_value", Json::Int(self.harbor_value as i64)),
            ("ship_value", Json::Int(self.ship_value as i64)),
            ("holding_value", Json::Int(self.holding_value as i64)),
            ("loan_penalty", Json::Int(self.loan_penalty as i64)),
            ("total", Json::Int(self.total as i64)),
            ("factory_containers", Json::Int(self.factory_containers as i64)),
        ])
    }
}

#[derive(Clone, Debug)]
pub struct GameResult {
    pub bot_names: Vec<String>,
    pub scores: Vec<ScoreBreakdown>,
    pub winners: Vec<usize>,
    pub rounds: u32,
    pub turns: u32,
    pub stalled: bool,
    pub log: Option<Json>,
}

impl GameResult {
    pub fn summary_json(&self) -> Json {
        Json::obj(vec![
            ("bots", Json::Arr(self.bot_names.iter().map(|s| Json::s(s)).collect())),
            ("scores", Json::Arr(self.scores.iter().map(|s| s.to_json()).collect())),
            ("winners", Json::arr_int(self.winners.iter().map(|&w| w as i64))),
            ("rounds", Json::Int(self.rounds as i64)),
            ("turns", Json::Int(self.turns as i64)),
            ("stalled", Json::Bool(self.stalled)),
        ])
    }
}

/// Play one complete game. The number of players is `bots.len()` (3-5).
pub fn play_game(bots: Vec<Box<dyn Bot>>, seed: u64, options: &GameOptions) -> GameResult {
    let mut g = Game::new(bots, seed, options.clone());
    g.play()
}

// ---------------------------------------------------------------- setup

pub fn new_state(num_players: usize, seed: u64, options: GameOptions) -> GameState {
    assert!((3..=5).contains(&num_players), "Container needs 3-5 players");
    let n = num_players;
    let mut rng = SplitMix64::new(seed);
    let per = options.length.containers_per_colour(n);
    let mut supply = [per; NUM_COLOURS];
    let mut factories_left = [factories_per_colour(n); NUM_COLOURS];
    let warehouses_left = warehouses_in_supply(n) - n as u8;

    let mut colours: Vec<Colour> = (0..NUM_COLOURS).collect();
    rng.shuffle(&mut colours);
    let mut cards: Vec<usize> = (0..SCORING_CARDS.len()).collect();
    rng.shuffle(&mut cards);

    let mut players = Vec::with_capacity(n);
    for &c in colours.iter().take(n) {
        factories_left[c] -= 1;
        supply[c] -= 1;
        let mut factory = Store::default();
        factory.add(c, 2, 1);
        players.push(Player {
            cash: STARTING_CASH,
            hand: money::STARTING_HAND,
            bluff: if options.ruleset == Ruleset::Anniversary { money::BLUFF_CARDS } else { 0 },
            loans: 0,
            warehouses: 1,
            factories: vec![c],
            factory,
            harbor: Store::default(),
            ship: Loc::Ocean,
            cargo: [0; NUM_COLOURS],
            island: [0; NUM_COLOURS],
            holding: [0; NUM_COLOURS],
        });
    }

    let bank = match options.ruleset {
        Ruleset::Classic => None,
        Ruleset::Anniversary => {
            let mut bc: Vec<Colour> = (0..NUM_COLOURS).collect();
            rng.shuffle(&mut bc);
            let mut container_lots = [[0u8; NUM_COLOURS]; NUM_BANK_LOTS];
            container_lots[0][bc[0]] += 1;
            container_lots[0][bc[1]] += 1;
            container_lots[1][bc[2]] += 1;
            for &c in &bc[..3] {
                supply[c] -= 1;
            }
            Some(Bank { container_lots, cash_lots: BANK_CASH_LOTS_START, auctions: vec![], tokens: bank_tokens(n) })
        }
    };
    let first_player = rng.below(n as u64) as usize;

    GameState {
        num_players: n,
        options,
        players,
        supply,
        factories_left,
        warehouses_left,
        removed: 0,
        bank,
        first_player,
        current: first_player,
        round: 1,
        turn: 0,
        actions_left: 0,
        produced_this_turn: false,
        called_bank_this_turn: false,
        won_bank_this_turn: false,
        end_triggered: false,
        cards: cards[..n].to_vec(),
        auction_cards: Vec::new(),
    }
}

// ---------------------------------------------------------------- enumeration helpers

/// All sub-multisets of `groups` with total count <= `cap` and total price <= `cash`,
/// in a canonical depth-first order (the empty purchase comes first).
pub fn enumerate_purchases(groups: &[Group], cap: u32, cash: i32, include_empty: bool) -> Vec<Vec<Group>> {
    fn rec(groups: &[Group], i: usize, cap: u32, cash: i32, cur: &mut Vec<Group>, out: &mut Vec<Vec<Group>>) {
        if i == groups.len() {
            out.push(cur.clone());
            return;
        }
        let g = groups[i];
        let mut maxk = (g.count as u32).min(cap);
        if g.price > 0 {
            maxk = maxk.min((cash.max(0) / g.price as i32) as u32);
        }
        for k in 0..=maxk {
            if k > 0 {
                cur.push(Group { count: k as u8, ..g });
            }
            rec(groups, i + 1, cap - k, cash - k as i32 * g.price as i32, cur, out);
            if k > 0 {
                cur.pop();
            }
        }
    }
    let mut out = Vec::new();
    rec(groups, 0, cap, cash, &mut Vec::new(), &mut out);
    if !include_empty {
        out.remove(0);
    }
    out
}

/// k-combinations of `items` in lexicographic order.
pub fn combinations(items: &[Colour], k: usize) -> Vec<Vec<Colour>> {
    fn rec(items: &[Colour], start: usize, k: usize, cur: &mut Vec<Colour>, out: &mut Vec<Vec<Colour>>) {
        if cur.len() == k {
            out.push(cur.clone());
            return;
        }
        for i in start..items.len() {
            cur.push(items[i]);
            rec(items, i + 1, k, cur, out);
            cur.pop();
        }
    }
    let mut out = Vec::new();
    rec(items, 0, k, &mut Vec::new(), &mut out);
    out
}

pub const BANK_LOTS_ORDER: [BankLot; 6] = [
    BankLot::Container(0),
    BankLot::Container(1),
    BankLot::Container(2),
    BankLot::Cash(0),
    BankLot::Cash(1),
    BankLot::Cash(2),
];

fn lot_rank(l: BankLot) -> usize {
    match l {
        BankLot::Container(i) => i,
        BankLot::Cash(i) => 3 + i,
    }
}

/// Legal actions for player `p` in the current state (`legal[0]` is Pass).
pub fn legal_actions(st: &GameState, p: usize) -> Vec<Action> {
    let n = st.num_players;
    let pl = &st.players[p];
    let cash = pl.cash;
    let mut v = vec![Action::Pass];

    // Build.
    let w = pl.warehouses as usize;
    if pl.warehouses < MAX_WAREHOUSES && st.warehouses_left > 0 && cash >= WAREHOUSE_COST[w] {
        v.push(Action::BuildWarehouse);
    }
    let nf = pl.factories.len();
    if nf < MAX_FACTORIES && cash >= FACTORY_COST[nf] {
        for c in 0..NUM_COLOURS {
            if !pl.factories.contains(&c) && st.factories_left[c] > 0 {
                v.push(Action::BuildFactory(c));
            }
        }
    }

    // Produce.
    if !st.produced_this_turn && cash >= 1 {
        let mut producible: Vec<Colour> = pl.factories.iter().copied().filter(|&c| st.supply[c] > 0).collect();
        producible.sort();
        let cap = st.factory_free(p) as usize;
        if cap > 0 && !producible.is_empty() {
            let k = cap.min(producible.len());
            for combo in combinations(&producible, k) {
                v.push(Action::Produce(combo));
            }
        }
    }

    // Factory purchase from one opponent.
    let hcap = st.harbor_free(p);
    if hcap > 0 {
        for k in 1..n {
            let s = (p + k) % n;
            let groups = st.players[s].factory.groups();
            if groups.is_empty() {
                continue;
            }
            for items in enumerate_purchases(&groups, hcap, cash, false) {
                v.push(Action::FactoryPurchase { seller: s, items });
            }
        }
    }

    // Harbor purchase where docked.
    if let Loc::Harbor(s) = pl.ship {
        let cap = SHIP_CAPACITY - pl.cargo_total();
        let groups = st.players[s].harbor.groups();
        if cap > 0 && !groups.is_empty() {
            for items in enumerate_purchases(&groups, cap, cash, false) {
                v.push(Action::HarborPurchase { seller: s, items });
            }
        }
    }

    // Reprice.
    if pl.factory.total() > 0 {
        v.push(Action::Reprice(District::Factory));
    }
    if pl.harbor.total() > 0 {
        v.push(Action::Reprice(District::Harbor));
    }

    // Sail.
    match pl.ship {
        Loc::Ocean => {
            for k in 1..n {
                let s = (p + k) % n;
                if st.ships_at(Loc::Harbor(s)) < MAX_SHIPS_PER_HARBOR {
                    v.push(Action::Sail(Loc::Harbor(s)));
                }
            }
            if pl.cargo_total() > 0 {
                v.push(Action::Sail(Loc::Island));
            }
            if st.bank.is_some() {
                v.push(Action::Sail(Loc::Bank));
            }
        }
        _ => v.push(Action::Sail(Loc::Ocean)),
    }

    // Call Bank.
    if let Some(bank) = &st.bank {
        if !st.called_bank_this_turn && !st.won_bank_this_turn && !st.end_triggered {
            let avail_containers = pl.factory.total() + pl.harbor.total();
            for lot in BANK_LOTS_ORDER {
                let (min_bid, ok) = match bank.auctions.iter().find(|a| a.lot == lot) {
                    Some(a) => (a.bid + 1, a.holder != p),
                    None => {
                        let same_kind = bank.auctions.iter().any(|a| a.lot.is_container() == lot.is_container());
                        let nonempty = match lot {
                            BankLot::Container(i) => bank.container_lots[i].iter().any(|&x| x > 0),
                            BankLot::Cash(i) => bank.cash_lots[i] > 0,
                        };
                        (1, bank.auctions.len() < bank.tokens && !same_kind && nonempty)
                    }
                };
                if !ok {
                    continue;
                }
                let max_bid = match lot {
                    BankLot::Container(_) => cash.max(0) as u32,
                    BankLot::Cash(_) => avail_containers,
                };
                for bid in min_bid..=max_bid {
                    v.push(Action::CallBank { lot, bid });
                }
            }
        }
    }
    v
}

// ---------------------------------------------------------------- the game

pub struct Game {
    pub state: GameState,
    bots: Vec<Box<dyn Bot>>,
    events: Option<Vec<Json>>,
    seed: u64,
    stalled: bool,
}

fn loan_event(p: usize, take: u8, repay: u8, forced: bool) -> Json {
    Json::obj(vec![
        ("type", Json::s("loan")),
        ("player", Json::Int(p as i64)),
        ("take", Json::Int(take as i64)),
        ("repay", Json::Int(repay as i64)),
        ("forced", Json::Bool(forced)),
    ])
}

fn reserved_json(reserved: &[(District, Colour, u8)]) -> Json {
    Json::Arr(
        reserved
            .iter()
            .map(|&(d, c, pr)| Json::Arr(vec![Json::s(d.name()), Json::s(colour_name(c)), Json::Int(pr as i64)]))
            .collect(),
    )
}

fn pairs_json(v: &[(usize, i32)]) -> Json {
    Json::Arr(v.iter().map(|&(s, b)| Json::arr_int([s as i64, b as i64])).collect())
}

impl Game {
    pub fn new(bots: Vec<Box<dyn Bot>>, seed: u64, options: GameOptions) -> Game {
        let log = options.log;
        let state = new_state(bots.len(), seed, options);
        Game { state, bots, events: if log { Some(Vec::new()) } else { None }, seed, stalled: false }
    }

    /// Build a game around an explicit state (used by tests).
    pub fn from_state(bots: Vec<Box<dyn Bot>>, state: GameState) -> Game {
        let log = state.options.log;
        Game { state, bots, events: if log { Some(Vec::new()) } else { None }, seed: 0, stalled: false }
    }

    fn log(&mut self, f: impl FnOnce(&GameState) -> Json) {
        if self.events.is_some() {
            let e = f(&self.state);
            self.events.as_mut().unwrap().push(e);
        }
    }

    pub fn play(&mut self) -> GameResult {
        let seed = self.seed;
        let names: Vec<String> = self.bots.iter().map(|b| b.name()).collect();
        let names2 = names.clone();
        self.log(|st| {
            Json::obj(vec![
                ("type", Json::s("setup")),
                ("seed", Json::Str(seed.to_string())),
                (
                    "ruleset",
                    Json::s(match st.options.ruleset {
                        Ruleset::Anniversary => "anniversary",
                        Ruleset::Classic => "classic",
                    }),
                ),
                ("length", Json::s(st.options.length.name())),
                ("players", Json::Int(st.num_players as i64)),
                ("bots", Json::Arr(names2.iter().map(|s| Json::s(s)).collect())),
                ("cards", Json::arr_int(st.cards.iter().map(|&c| c as i64))),
                ("first_player", Json::Int(st.first_player as i64)),
                ("state", snapshot(st)),
            ])
        });

        let n = self.state.num_players;
        let first = self.state.first_player;
        let mut p = first;
        loop {
            self.take_turn(p);
            if self.state.end_triggered {
                break;
            }
            p = (p + 1) % n;
            if p == first {
                if self.state.round >= self.state.options.max_rounds {
                    self.stalled = true;
                    break;
                }
                self.state.round += 1;
            }
        }
        self.finish()
    }

    /// Resolve open bank auctions, score, and build the result.
    pub fn finish(&mut self) -> GameResult {
        let n = self.state.num_players;
        self.resolve_all_bank_auctions();
        let names: Vec<String> = self.bots.iter().map(|b| b.name()).collect();
        let scores: Vec<ScoreBreakdown> = (0..n).map(|i| self.score_player(i)).collect();
        let best = scores.iter().map(|s| s.total).max().unwrap();
        let best_tb = scores.iter().filter(|s| s.total == best).map(|s| s.factory_containers).max().unwrap();
        let winners: Vec<usize> =
            (0..n).filter(|&i| scores[i].total == best && scores[i].factory_containers == best_tb).collect();
        let stalled = self.stalled;
        let (sc, wn) = (scores.clone(), winners.clone());
        self.log(|st| {
            Json::obj(vec![
                ("type", Json::s("game_end")),
                ("stalled", Json::Bool(stalled)),
                ("rounds", Json::Int(st.round as i64)),
                ("turns", Json::Int(st.turn as i64)),
                ("scores", Json::Arr(sc.iter().map(|s| s.to_json()).collect())),
                ("winners", Json::arr_int(wn.iter().map(|&w| w as i64))),
                ("state", snapshot(st)),
            ])
        });
        GameResult {
            bot_names: names,
            scores,
            winners,
            rounds: self.state.round,
            turns: self.state.turn,
            stalled,
            log: self.events.take().map(Json::Arr),
        }
    }

    fn resolve_all_bank_auctions(&mut self) {
        loop {
            let lot = match &self.state.bank {
                Some(b) if !b.auctions.is_empty() => {
                    b.auctions.iter().map(|a| a.lot).min_by_key(|l| lot_rank(*l)).unwrap()
                }
                _ => break,
            };
            self.resolve_bank_auction(lot);
        }
    }

    pub fn take_turn(&mut self, p: usize) {
        {
            let st = &mut self.state;
            st.current = p;
            st.turn += 1;
            st.produced_this_turn = false;
            st.called_bank_this_turn = false;
            st.won_bank_this_turn = false;
            st.actions_left = 2;
        }
        self.log(|st| {
            Json::obj(vec![
                ("type", Json::s("turn_start")),
                ("player", Json::Int(p as i64)),
                ("round", Json::Int(st.round as i64)),
                ("turn", Json::Int(st.turn as i64)),
            ])
        });

        self.pay_interest(p);

        // Win bank auctions you still hold.
        let held: Vec<BankLot> = match &self.state.bank {
            Some(b) => {
                let mut v: Vec<BankLot> = b.auctions.iter().filter(|a| a.holder == p).map(|a| a.lot).collect();
                v.sort_by_key(|l| lot_rank(*l));
                v
            }
            None => vec![],
        };
        for lot in held {
            self.resolve_bank_auction(lot);
            self.state.won_bank_this_turn = true;
        }

        let mut delivered = false;
        while self.state.actions_left > 0 {
            self.loans(p, true);
            let legal = legal_actions(&self.state, p);
            let i = {
                let view = PlayerView::new(&self.state, p);
                self.bots[p].choose_action(&view, &legal)
            };
            let a = legal.get(i).cloned().unwrap_or(Action::Pass);
            self.state.actions_left -= 1;
            if self.do_action(p, a) {
                delivered = true;
                break;
            }
        }
        if !delivered {
            self.loans(p, true);
        }
        self.state.actions_left = 0;
        self.log(|st| {
            Json::obj(vec![("type", Json::s("turn_end")), ("player", Json::Int(p as i64)), ("state", snapshot(st))])
        });
    }

    // ------------------------------------------------------------ loans & interest

    /// Ask `p` for free loan actions. Repaying is only allowed when `allow_repay`.
    fn loans(&mut self, p: usize, allow_repay: bool) {
        let d = {
            let view = PlayerView::new(&self.state, p);
            self.bots[p].manage_loans(&view)
        };
        let pl = &mut self.state.players[p];
        let mut repaid = 0u8;
        if allow_repay {
            let r = d.repay.min(pl.loans).min((pl.cash.max(0) / LOAN_AMOUNT) as u8);
            pl.spend(LOAN_AMOUNT * r as i32);
            pl.loans -= r;
            repaid = r;
        }
        let t = d.take.min(MAX_LOANS - pl.loans);
        pl.gain(LOAN_AMOUNT * t as i32);
        pl.loans += t;
        if repaid > 0 || t > 0 {
            self.log(|_| loan_event(p, t, repaid, false));
        }
    }

    pub fn pay_interest(&mut self, p: usize) {
        let loans = self.state.players[p].loans;
        let mut paid = 0;
        for _ in 0..loans {
            if self.state.players[p].cash < 1 && self.state.players[p].loans < MAX_LOANS {
                let pl = &mut self.state.players[p];
                pl.loans += 1;
                pl.gain(LOAN_AMOUNT);
                self.log(|_| loan_event(p, 1, 0, true));
            }
            if self.state.players[p].cash >= 1 {
                self.state.players[p].spend(1);
                self.pay_bank_cash(1);
                paid += 1;
            } else {
                self.seize(p);
            }
        }
        if loans > 0 {
            self.log(|_| {
                Json::obj(vec![
                    ("type", Json::s("interest")),
                    ("player", Json::Int(p as i64)),
                    ("paid", Json::Int(paid)),
                ])
            });
        }
    }

    /// Seizure options: containers in the first non-empty location
    /// (island, ship, bank holding area, harbor district, factory district).
    pub fn seizure_options(st: &GameState, p: usize) -> Vec<Asset> {
        let pl = &st.players[p];
        let isl: Vec<Asset> = (0..NUM_COLOURS).filter(|&c| pl.island[c] > 0).map(Asset::Island).collect();
        if !isl.is_empty() {
            return isl;
        }
        let ship: Vec<Asset> = (0..NUM_COLOURS).filter(|&c| pl.cargo[c] > 0).map(Asset::Ship).collect();
        if !ship.is_empty() {
            return ship;
        }
        let hold: Vec<Asset> = (0..NUM_COLOURS).filter(|&c| pl.holding[c] > 0).map(Asset::Holding).collect();
        if !hold.is_empty() {
            return hold;
        }
        let h: Vec<Asset> = pl.harbor.groups().iter().map(|g| Asset::Harbor(g.colour, g.price)).collect();
        if !h.is_empty() {
            return h;
        }
        pl.factory.groups().iter().map(|g| Asset::Factory(g.colour, g.price)).collect()
    }

    fn seize(&mut self, p: usize) {
        let opts = Self::seizure_options(&self.state, p);
        let by = self.state.right_of(p);
        if opts.is_empty() {
            self.log(|_| Json::obj(vec![("type", Json::s("forgiven")), ("player", Json::Int(p as i64))]));
            return;
        }
        let i = {
            let view = PlayerView::new(&self.state, by);
            self.bots[by].choose_seizure(&view, p, &opts)
        };
        let a = opts[if i < opts.len() { i } else { 0 }];
        let pl = &mut self.state.players[p];
        match a {
            Asset::Island(c) => pl.island[c] -= 1,
            Asset::Ship(c) => pl.cargo[c] -= 1,
            Asset::Holding(c) => pl.holding[c] -= 1,
            Asset::Harbor(c, pr) => pl.harbor.remove(c, pr, 1),
            Asset::Factory(c, pr) => pl.factory.remove(c, pr, 1),
        }
        self.pay_bank_containers(&[a.colour()]);
        self.log(|_| {
            Json::obj(vec![
                ("type", Json::s("seize")),
                ("victim", Json::Int(p as i64)),
                ("by", Json::Int(by as i64)),
                ("asset", a.to_json()),
            ])
        });
    }

    // ------------------------------------------------------------ paying the bank

    /// Pay cash to the Bank: $1 at a time into cash lots I, II, III, I, ... skipping lots
    /// under auction (each payment starts at lot I). Classic: to the supply.
    fn pay_bank_cash(&mut self, amount: i32) {
        if let Some(bank) = &mut self.state.bank {
            let mut cursor = 0usize;
            for _ in 0..amount {
                let mut placed = false;
                for k in 0..NUM_BANK_LOTS {
                    let j = (cursor + k) % NUM_BANK_LOTS;
                    if !bank.lot_busy(BankLot::Cash(j)) {
                        bank.cash_lots[j] += 1;
                        cursor = j + 1;
                        placed = true;
                        break;
                    }
                }
                if !placed {
                    break;
                }
            }
        }
    }

    /// Pay containers to the Bank: one at a time (in the given order) into container lots
    /// I, II, III, I, ... skipping lots under auction. Classic: removed from the game.
    fn pay_bank_containers(&mut self, colours: &[Colour]) {
        match &mut self.state.bank {
            None => self.state.removed += colours.len() as u32,
            Some(bank) => {
                let mut cursor = 0usize;
                for &c in colours {
                    let mut placed = false;
                    for k in 0..NUM_BANK_LOTS {
                        let j = (cursor + k) % NUM_BANK_LOTS;
                        if !bank.lot_busy(BankLot::Container(j)) {
                            bank.container_lots[j][c] += 1;
                            cursor = j + 1;
                            placed = true;
                            break;
                        }
                    }
                    if !placed {
                        self.state.removed += 1;
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------ actions

    /// Apply an action (assumed legal). Returns true if the turn ends immediately (delivery).
    pub fn do_action(&mut self, p: usize, a: Action) -> bool {
        let aj = a.to_json();
        self.log(|_| Json::obj(vec![("type", Json::s("action")), ("player", Json::Int(p as i64)), ("action", aj)]));
        match a {
            Action::Pass => {}
            Action::BuildWarehouse => {
                let pl = &mut self.state.players[p];
                let cost = WAREHOUSE_COST[pl.warehouses as usize];
                pl.spend(cost);
                pl.warehouses += 1;
                self.state.warehouses_left -= 1;
            }
            Action::BuildFactory(c) => {
                let pl = &mut self.state.players[p];
                let cost = FACTORY_COST[pl.factories.len()];
                pl.spend(cost);
                pl.factories.push(c);
                self.state.factories_left[c] -= 1;
            }
            Action::Produce(cs) => {
                let right = self.state.right_of(p);
                let wage = self.state.players[p].spend(1);
                self.state.players[right].gain_cards(&wage);
                for &c in &cs {
                    self.state.supply[c] -= 1;
                    self.state.players[p].factory.add(c, 0, 1);
                }
                self.state.produced_this_turn = true;
                if !self.state.end_triggered && self.state.exhausted_colours() >= 2 {
                    self.state.end_triggered = true;
                    self.log(|_| Json::obj(vec![("type", Json::s("end_triggered")), ("player", Json::Int(p as i64))]));
                }
                self.reprice(p, District::Factory);
            }
            Action::FactoryPurchase { seller, items } => {
                for g in &items {
                    let cost = g.price as i32 * g.count as i32;
                    self.state.players[seller].factory.remove(g.colour, g.price, g.count);
                    let paid = self.state.players[p].spend(cost);
                    self.state.players[seller].gain_cards(&paid);
                    self.state.players[p].harbor.add(g.colour, 0, g.count);
                }
                self.reprice(p, District::Harbor);
            }
            Action::HarborPurchase { seller, items } => self.load_from_harbor(p, seller, &items),
            Action::Reprice(d) => self.reprice(p, d),
            Action::Sail(loc) => {
                self.state.players[p].ship = loc;
                match loc {
                    Loc::Harbor(s) => self.anchor_harbor(p, s),
                    Loc::Bank => self.anchor_bank(p),
                    Loc::Island => {
                        self.delivery_auction(p);
                        return true;
                    }
                    Loc::Ocean => {}
                }
            }
            Action::CallBank { lot, bid } => {
                self.call_bank(p, lot, bid);
                self.state.called_bank_this_turn = true;
            }
        }
        false
    }

    fn reprice(&mut self, p: usize, d: District) {
        let store = match d {
            District::Factory => self.state.players[p].factory,
            District::Harbor => self.state.players[p].harbor,
        };
        let items = store.items();
        if items.is_empty() {
            return;
        }
        let prices = {
            let view = PlayerView::new(&self.state, p);
            self.bots[p].set_prices(&view, d, &items)
        };
        let (lo, hi) = d.price_range();
        let mut new = Store::default();
        for (i, &(c, cur)) in items.iter().enumerate() {
            let pr = prices.get(i).copied().unwrap_or(cur).clamp(lo, hi);
            new.add(c, pr, 1);
        }
        match d {
            District::Factory => self.state.players[p].factory = new,
            District::Harbor => self.state.players[p].harbor = new,
        }
        self.log(|_| {
            Json::obj(vec![
                ("type", Json::s("prices")),
                ("player", Json::Int(p as i64)),
                ("district", Json::s(d.name())),
                ("store", new.to_json()),
            ])
        });
    }

    fn load_from_harbor(&mut self, p: usize, seller: usize, items: &[Group]) {
        for g in items {
            let cost = g.price as i32 * g.count as i32;
            self.state.players[seller].harbor.remove(g.colour, g.price, g.count);
            let paid = self.state.players[p].spend(cost);
            self.state.players[seller].gain_cards(&paid);
            self.state.players[p].cargo[g.colour] += g.count;
        }
    }

    fn anchor_harbor(&mut self, p: usize, s: usize) {
        let cap = SHIP_CAPACITY - self.state.players[p].cargo_total();
        let groups = self.state.players[s].harbor.groups();
        if groups.is_empty() || cap == 0 {
            return;
        }
        let opts = enumerate_purchases(&groups, cap, self.state.players[p].cash, true);
        let i = {
            let view = PlayerView::new(&self.state, p);
            self.bots[p].harbor_purchase(&view, s, &opts)
        };
        let items = opts.get(i).cloned().unwrap_or_default();
        if !items.is_empty() {
            self.load_from_harbor(p, s, &items);
            self.log(|_| {
                Json::obj(vec![
                    ("type", Json::s("anchor_purchase")),
                    ("player", Json::Int(p as i64)),
                    ("seller", Json::Int(s as i64)),
                    ("items", groups_json(&items)),
                ])
            });
        }
    }

    fn anchor_bank(&mut self, p: usize) {
        let pl = &self.state.players[p];
        let cap = SHIP_CAPACITY - pl.cargo_total();
        let groups: Vec<Group> = (0..NUM_COLOURS)
            .filter(|&c| pl.holding[c] > 0)
            .map(|c| Group { colour: c, price: 0, count: pl.holding[c] })
            .collect();
        if groups.is_empty() || cap == 0 {
            return;
        }
        let opts = enumerate_purchases(&groups, cap, 0, true);
        let i = {
            let view = PlayerView::new(&self.state, p);
            self.bots[p].bank_load(&view, &opts)
        };
        let items = opts.get(i).cloned().unwrap_or_default();
        if !items.is_empty() {
            let pl = &mut self.state.players[p];
            for g in &items {
                pl.holding[g.colour] -= g.count;
                pl.cargo[g.colour] += g.count;
            }
            self.log(|_| {
                Json::obj(vec![
                    ("type", Json::s("bank_load")),
                    ("player", Json::Int(p as i64)),
                    ("items", groups_json(&items)),
                ])
            });
        }
    }

    // ------------------------------------------------------------ bank auctions

    fn call_bank(&mut self, p: usize, lot: BankLot, bid: u32) {
        // Refund an outbid holder.
        let mut outbid: Option<usize> = None;
        let old = {
            let bank = self.state.bank.as_mut().expect("no bank");
            bank.auctions.iter().position(|a| a.lot == lot).map(|i| bank.auctions.remove(i))
        };
        if let Some(a) = old {
            outbid = Some(a.holder);
            let q = &mut self.state.players[a.holder];
            match a.lot {
                BankLot::Container(_) => q.gain_cards(&a.cards),
                BankLot::Cash(_) => {
                    for &(d, c, pr) in &a.reserved {
                        match d {
                            District::Factory => q.factory.add(c, pr, 1),
                            District::Harbor => q.harbor.add(c, pr, 1),
                        }
                    }
                }
            }
        }
        let mut reserved = Vec::new();
        let mut cards: Hand = [0; 5];
        match lot {
            BankLot::Container(_) => cards = self.state.players[p].spend(bid as i32),
            BankLot::Cash(_) => {
                let pl = &self.state.players[p];
                let mut available: Vec<Asset> =
                    pl.factory.items().iter().map(|&(c, pr)| Asset::Factory(c, pr)).collect();
                available.extend(pl.harbor.items().iter().map(|&(c, pr)| Asset::Harbor(c, pr)));
                let n = bid as usize;
                let chosen = {
                    let view = PlayerView::new(&self.state, p);
                    self.bots[p].choose_bid_containers(&view, n, &available)
                };
                let mut ok = chosen.len() == n && chosen.iter().all(|&i| i < available.len());
                if ok {
                    let mut s = chosen.clone();
                    s.sort();
                    s.dedup();
                    ok = s.len() == n;
                }
                let idx: Vec<usize> = if ok { chosen } else { (0..n).collect() };
                let pl = &mut self.state.players[p];
                for i in idx {
                    match available[i] {
                        Asset::Factory(c, pr) => {
                            pl.factory.remove(c, pr, 1);
                            reserved.push((District::Factory, c, pr));
                        }
                        Asset::Harbor(c, pr) => {
                            pl.harbor.remove(c, pr, 1);
                            reserved.push((District::Harbor, c, pr));
                        }
                        _ => unreachable!(),
                    }
                }
                reserved.sort_by_key(|&(d, c, pr)| (d == District::Harbor, c, pr));
            }
        }
        let res_json = reserved_json(&reserved);
        self.state.bank.as_mut().unwrap().auctions.push(BankAuction { lot, holder: p, bid, reserved, cards });
        self.log(|_| {
            Json::obj(vec![
                ("type", Json::s("bank_bid")),
                ("player", Json::Int(p as i64)),
                ("lot", lot.to_json()),
                ("bid", Json::Int(bid as i64)),
                ("reserved", res_json),
                ("outbid", outbid.map(|q| Json::Int(q as i64)).unwrap_or(Json::Null)),
            ])
        });
    }

    /// The holder of the auction on `lot` wins it.
    fn resolve_bank_auction(&mut self, lot: BankLot) {
        let a = {
            let bank = self.state.bank.as_mut().unwrap();
            let i = bank.auctions.iter().position(|a| a.lot == lot).unwrap();
            bank.auctions.remove(i)
        };
        let h = a.holder;
        let gained: Json;
        match lot {
            BankLot::Container(i) => {
                let cont = std::mem::take(&mut self.state.bank.as_mut().unwrap().container_lots[i]);
                for (c, &k) in cont.iter().enumerate() {
                    self.state.players[h].holding[c] += k;
                }
                gained = Json::arr_int(cont.iter().map(|&x| x as i64));
                self.pay_bank_cash(a.bid as i32);
            }
            BankLot::Cash(i) => {
                let amt = std::mem::take(&mut self.state.bank.as_mut().unwrap().cash_lots[i]);
                self.state.players[h].gain(amt);
                gained = Json::Int(amt as i64);
                let cols: Vec<Colour> = a.reserved.iter().map(|r| r.1).collect();
                self.pay_bank_containers(&cols);
            }
        }
        self.log(|_| {
            Json::obj(vec![
                ("type", Json::s("bank_win")),
                ("player", Json::Int(h as i64)),
                ("lot", lot.to_json()),
                ("bid", Json::Int(a.bid as i64)),
                ("gained", gained),
            ])
        });
    }

    // ------------------------------------------------------------ delivery auction

    pub fn delivery_auction(&mut self, seller: usize) {
        let n = self.state.num_players;
        let lot = Lot { seller, containers: self.state.players[seller].cargo };
        let classic = self.state.options.ruleset == Ruleset::Classic;
        let mut bids: Vec<(usize, i32)> = Vec::new();
        // Facedown bids: money cards (kept in hand until paid) plus $0 bluff cards.
        let mut bid_hands: Vec<Hand> = vec![[0; 5]; n];
        let mut bluffs: Vec<(usize, i32)> = Vec::new();
        self.state.auction_cards.clear();
        for k in 1..n {
            let b = (seller + k) % n;
            self.loans(b, false);
            let raw = {
                let view = PlayerView::new(&self.state, b);
                self.bots[b].auction_bid(&view, &lot)
            };
            let cash = self.state.players[b].cash.max(0);
            let min = if classic && cash >= 1 { 1 } else { 0 };
            let amount = raw.clamp(min, cash);
            let (makeup, bl) = {
                let view = PlayerView::new(&self.state, b);
                let m = self.bots[b].bid_makeup(&view, &lot, amount);
                let bl = self.bots[b].auction_bluffs(&view, &lot, amount);
                (m, bl)
            };
            let pl = &mut self.state.players[b];
            let cards = match makeup {
                Some(m) if money::contains(&pl.hand, &m) && money::value(&m) == amount => m,
                _ => money::make_change(&mut pl.hand, amount),
            };
            let bl = bl.min(pl.bluff);
            bid_hands[b] = cards;
            bids.push((b, amount));
            bluffs.push((b, bl as i32));
            self.state.auction_cards.push((b, money::count(&cards) + bl as u32));
        }
        let bid_cards: Vec<(usize, i32)> = self.state.auction_cards.iter().map(|&(b, c)| (b, c as i32)).collect();
        let top = bids.iter().map(|x| x.1).max().unwrap();
        let tied: Vec<usize> = bids.iter().filter(|x| x.1 == top).map(|x| x.0).collect();
        let mut extras: Vec<(usize, i32)> = Vec::new();
        let mut extra_cards: Vec<(usize, i32)> = Vec::new();
        let mut extra_hands: Vec<Hand> = vec![[0; 5]; n];
        let (winner, price) = if tied.len() == 1 {
            (tied[0], top)
        } else {
            for &t in &tied {
                let e = {
                    let view = PlayerView::new(&self.state, t);
                    self.bots[t].tiebreak_extra(&view, &lot, top)
                };
                let room = (self.state.players[t].cash - top).max(0);
                let e = e.clamp(0, room);
                // Bluff cards come back after the reveal and may be reused in the runoff.
                let bl = {
                    let view = PlayerView::new(&self.state, t);
                    self.bots[t].tiebreak_bluffs(&view, &lot, top, e)
                };
                let pl = &mut self.state.players[t];
                let bl = bl.min(pl.bluff);
                let mut rest = money::sub(&pl.hand, &bid_hands[t]);
                let cards = money::make_change(&mut rest, e);
                pl.hand = money::add(&bid_hands[t], &rest);
                extra_hands[t] = cards;
                extras.push((t, e));
                extra_cards.push((t, (money::count(&cards) + bl as u32) as i32));
            }
            self.state.auction_cards = extra_cards.iter().map(|&(t, c)| (t, c as u32)).collect();
            let top2 = extras.iter().map(|x| x.1).max().unwrap();
            let tied2: Vec<usize> = extras.iter().filter(|x| x.1 == top2).map(|x| x.0).collect();
            let w = if tied2.len() == 1 {
                tied2[0]
            } else {
                let w = {
                    let view = PlayerView::new(&self.state, seller);
                    self.bots[seller].choose_tie_winner(&view, &lot, &tied2)
                };
                if tied2.contains(&w) { w } else { tied2[0] }
            };
            (w, top + top2)
        };
        self.loans(seller, false);
        let mut accept = {
            let view = PlayerView::new(&self.state, seller);
            self.bots[seller].accept_or_buyout(&view, &lot, price, winner)
        };
        if !accept && self.state.players[seller].cash < price {
            accept = true;
        }
        let cargo = std::mem::take(&mut self.state.players[seller].cargo);
        let receiver = if accept { winner } else { seller };
        if accept {
            // The winner's bid cards go to the deliverer; the Bank adds the same amount.
            let paid = money::add(&bid_hands[winner], &extra_hands[winner]);
            self.state.players[winner].pay_cards(&paid);
            self.state.players[seller].gain_cards(&paid);
            self.state.players[seller].gain(price);
        } else {
            self.state.players[seller].spend(price);
            self.pay_bank_cash(price);
        }
        self.state.auction_cards.clear();
        for (c, &k) in cargo.iter().enumerate() {
            self.state.players[receiver].island[c] += k;
        }
        self.log(|_| {
            Json::obj(vec![
                ("type", Json::s("delivery")),
                ("seller", Json::Int(seller as i64)),
                ("lot", Json::arr_int(cargo.iter().map(|&x| x as i64))),
                ("bids", pairs_json(&bids)),
                ("extras", pairs_json(&extras)),
                ("bid_cards", pairs_json(&bid_cards)),
                ("bluffs", pairs_json(&bluffs)),
                ("extra_cards", pairs_json(&extra_cards)),
                ("winner", Json::Int(winner as i64)),
                ("price", Json::Int(price as i64)),
                ("accepted", Json::Bool(accept)),
            ])
        });
    }

    // ------------------------------------------------------------ scoring

    pub fn score_player(&mut self, p: usize) -> ScoreBreakdown {
        let card = SCORING_CARDS[self.state.cards[p]];
        let two = card.iter().position(|&v| v == TWO_VALUE).unwrap();
        let pl = self.state.players[p].clone();
        let isl = pl.island;
        let collected_all = isl.iter().all(|&x| x > 0);
        let max = *isl.iter().max().unwrap();
        let mut discarded = None;
        if max > 0 {
            let tied: Vec<Colour> = (0..NUM_COLOURS).filter(|&c| isl[c] == max).collect();
            let d = if tied.contains(&two) {
                two
            } else if tied.len() == 1 {
                tied[0]
            } else {
                let c = {
                    let view = PlayerView::new(&self.state, p);
                    self.bots[p].choose_discard_tie(&view, &tied)
                };
                if tied.contains(&c) { c } else { tied[0] }
            };
            discarded = Some(d);
        }
        let mut island_value = 0;
        let mut island_scored = 0;
        for c in 0..NUM_COLOURS {
            if Some(c) == discarded {
                continue;
            }
            let v = if card[c] == TWO_VALUE {
                if collected_all { TWO_VALUE_HIGH } else { TWO_VALUE_LOW }
            } else {
                card[c]
            };
            island_value += v * isl[c] as i32;
            island_scored += isl[c] as u32;
        }
        let harbor_value = 2 * pl.harbor.total() as i32;
        let ship_value = 3 * pl.cargo_total() as i32;
        let holding_value = 3 * pl.holding_total() as i32;
        let loan_penalty = LOAN_PENALTY * pl.loans as i32;
        ScoreBreakdown {
            cash: pl.cash,
            island_value,
            island_scored,
            discarded,
            discarded_count: discarded.map(|c| isl[c] as u32).unwrap_or(0),
            harbor_value,
            ship_value,
            holding_value,
            loan_penalty,
            total: pl.cash + island_value + harbor_value + ship_value + holding_value - loan_penalty,
            factory_containers: pl.factory.total(),
        }
    }
}

// ---------------------------------------------------------------- snapshot

pub fn snapshot(st: &GameState) -> Json {
    let players = st
        .players
        .iter()
        .map(|pl| {
            Json::obj(vec![
                ("cash", Json::Int(pl.cash as i64)),
                ("hand", Json::arr_int(pl.hand.iter().map(|&x| x as i64))),
                ("bluff", Json::Int(pl.bluff as i64)),
                ("loans", Json::Int(pl.loans as i64)),
                ("warehouses", Json::Int(pl.warehouses as i64)),
                ("factories", Json::Arr(pl.factories.iter().map(|&c| Json::s(colour_name(c))).collect())),
                ("factory", pl.factory.to_json()),
                ("harbor", pl.harbor.to_json()),
                ("ship", pl.ship.to_json()),
                ("cargo", Json::arr_int(pl.cargo.iter().map(|&x| x as i64))),
                ("island", Json::arr_int(pl.island.iter().map(|&x| x as i64))),
                ("holding", Json::arr_int(pl.holding.iter().map(|&x| x as i64))),
            ])
        })
        .collect();
    let bank = match &st.bank {
        None => Json::Null,
        Some(b) => Json::obj(vec![
            (
                "container_lots",
                Json::Arr(b.container_lots.iter().map(|l| Json::arr_int(l.iter().map(|&x| x as i64))).collect()),
            ),
            ("cash_lots", Json::arr_int(b.cash_lots.iter().map(|&x| x as i64))),
            (
                "auctions",
                Json::Arr(
                    b.auctions
                        .iter()
                        .map(|a| {
                            Json::obj(vec![
                                ("lot", a.lot.to_json()),
                                ("holder", Json::Int(a.holder as i64)),
                                ("bid", Json::Int(a.bid as i64)),
                                ("reserved", reserved_json(&a.reserved)),
                            ])
                        })
                        .collect(),
                ),
            ),
            ("tokens", Json::Int(b.tokens as i64)),
        ]),
    };
    Json::obj(vec![
        ("round", Json::Int(st.round as i64)),
        ("turn", Json::Int(st.turn as i64)),
        ("current", Json::Int(st.current as i64)),
        ("supply", Json::arr_int(st.supply.iter().map(|&x| x as i64))),
        ("factories_left", Json::arr_int(st.factories_left.iter().map(|&x| x as i64))),
        ("warehouses_left", Json::Int(st.warehouses_left as i64)),
        ("removed", Json::Int(st.removed as i64)),
        ("bank", bank),
        ("players", Json::Arr(players)),
    ])
}
