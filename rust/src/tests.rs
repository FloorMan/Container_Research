//! Rules tests.

use crate::bot::Bot;
use crate::bots::make_bot;
use crate::engine::*;
use crate::model::*;
use crate::rng::bot_seed;
use crate::runner::{run_games, RunConfig};

/// A scripted bot for tests.
#[derive(Default)]
struct Scripted {
    plan: Vec<Action>,
    bid: i32,
    extra: i32,
    accept: bool,
    take_loans: u8,
    discard: Option<Colour>,
    bluffs: u8,
    tie_bluffs: u8,
}

impl Bot for Scripted {
    fn name(&self) -> String {
        "scripted".into()
    }
    fn choose_action(&mut self, _v: &PlayerView, legal: &[Action]) -> usize {
        if self.plan.is_empty() {
            return 0;
        }
        let a = self.plan.remove(0);
        legal.iter().position(|x| *x == a).unwrap_or_else(|| panic!("{:?} not legal in {:?}", a, legal))
    }
    fn auction_bid(&mut self, _v: &PlayerView, _l: &Lot) -> i32 {
        self.bid
    }
    fn tiebreak_extra(&mut self, _v: &PlayerView, _l: &Lot, _b: i32) -> i32 {
        self.extra
    }
    fn auction_bluffs(&mut self, _v: &PlayerView, _l: &Lot, _b: i32) -> u8 {
        self.bluffs
    }
    fn tiebreak_bluffs(&mut self, _v: &PlayerView, _l: &Lot, _b: i32, _e: i32) -> u8 {
        self.tie_bluffs
    }
    fn accept_or_buyout(&mut self, _v: &PlayerView, _l: &Lot, _b: i32, _w: usize) -> bool {
        self.accept
    }
    fn manage_loans(&mut self, _v: &PlayerView) -> LoanDecision {
        let t = self.take_loans;
        self.take_loans = 0;
        LoanDecision { take: t, repay: 0 }
    }
    fn choose_discard_tie(&mut self, _v: &PlayerView, tied: &[Colour]) -> Colour {
        self.discard.unwrap_or(tied[0])
    }
}

fn scripted(n: usize) -> Vec<Box<dyn Bot>> {
    (0..n).map(|_| Box::new(Scripted { accept: true, ..Default::default() }) as Box<dyn Bot>).collect()
}

fn game_with(bots: Vec<Box<dyn Bot>>, ruleset: Ruleset) -> Game {
    let o = GameOptions { ruleset, ..Default::default() };
    let st = new_state(bots.len(), 7, o);
    Game::from_state(bots, st)
}

fn total_containers(st: &GameState) -> u32 {
    let mut t: u32 = st.supply.iter().map(|&x| x as u32).sum::<u32>() + st.removed;
    for p in &st.players {
        t += p.factory.total() + p.harbor.total() + p.cargo_total() + p.island_total() + p.holding_total();
    }
    if let Some(b) = &st.bank {
        t += b.container_lots.iter().flatten().map(|&x| x as u32).sum::<u32>();
        t += b.auctions.iter().map(|a| a.reserved.len() as u32).sum::<u32>();
    }
    t
}

#[test]
fn setup_matches_rules() {
    for n in 3..=5 {
        let st = new_state(n, 3, GameOptions::default());
        let per = GameLength::Standard.containers_per_colour(n) as u32;
        assert_eq!(total_containers(&st), 5 * per);
        let bank = st.bank.as_ref().unwrap();
        assert_eq!(bank.container_lots[0].iter().sum::<u8>(), 2);
        assert_eq!(bank.container_lots[1].iter().sum::<u8>(), 1);
        assert_eq!(bank.cash_lots, [1, 2, 3]);
        assert_eq!(bank.tokens, if n == 5 { 2 } else { 1 });
        let mut cols: Vec<Colour> = st.players.iter().map(|p| p.factories[0]).collect();
        cols.sort();
        cols.dedup();
        assert_eq!(cols.len(), n, "starting factories have distinct colours");
        for p in &st.players {
            assert_eq!(p.cash, 20);
            assert_eq!(p.factory.counts[p.factories[0]][2], 1);
        }
        let mut cards = st.cards.clone();
        cards.sort();
        cards.dedup();
        assert_eq!(cards.len(), n);
    }
    assert_eq!(GameLength::Short.containers_per_colour(4), 11);
    assert_eq!(GameLength::Extended.containers_per_colour(5), 20);
    let st = new_state(4, 3, GameOptions { ruleset: Ruleset::Classic, ..Default::default() });
    assert!(st.bank.is_none());
}

#[test]
fn scoring_cards_are_latin_square() {
    for c in 0..NUM_COLOURS {
        let mut col: Vec<i32> = SCORING_CARDS.iter().map(|card| card[c]).collect();
        col.sort();
        assert_eq!(col, vec![TWO_VALUE, 2, 4, 6, 10]);
    }
}

#[test]
fn build_costs() {
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    let st = &mut g.state;
    st.players[0].set_cash(100);
    let c = (0..5).find(|c| !st.players[0].factories.contains(c) && st.factories_left[*c] > 0).unwrap();
    assert!(legal_actions(st, 0).contains(&Action::BuildFactory(c)));
    g.do_action(0, Action::BuildFactory(c));
    assert_eq!(g.state.players[0].cash, 94);
    for expect in [4, 5, 6, 7] {
        let before = g.state.players[0].cash;
        g.do_action(0, Action::BuildWarehouse);
        assert_eq!(before - g.state.players[0].cash, expect);
    }
    assert_eq!(g.state.players[0].warehouses, 5);
    assert!(!legal_actions(&g.state, 0).contains(&Action::BuildWarehouse));
    // Factory cost needs cash: with $8 a third factory ($9) is not legal.
    g.state.players[0].set_cash(8);
    assert!(!legal_actions(&g.state, 0).iter().any(|a| matches!(a, Action::BuildFactory(_))));
    g.state.players[0].set_cash(9);
    assert!(legal_actions(&g.state, 0).iter().any(|a| matches!(a, Action::BuildFactory(_))));
}

#[test]
fn production_pays_right_neighbour_and_respects_storage() {
    let mut g = game_with(scripted(3), Ruleset::Classic);
    let c0 = g.state.players[0].factories[0];
    let legal = legal_actions(&g.state, 0);
    // 1 factory, storage 2, 1 container already there -> produce 1.
    assert!(legal.contains(&Action::Produce(vec![c0])));
    g.do_action(0, Action::Produce(vec![c0]));
    assert_eq!(g.state.players[0].cash, 19);
    assert_eq!(g.state.players[2].cash, 21, "seat 2 is to the right of seat 0");
    assert_eq!(g.state.players[0].factory.total(), 2);
    g.state.produced_this_turn = false;
    assert!(!legal_actions(&g.state, 0).iter().any(|a| matches!(a, Action::Produce(_))), "storage full");
    // Two more factories; storage 6, 2 used -> 3 free -> produce all 3 colours.
    g.state.players[0].factories = vec![0, 1, 2];
    let legal = legal_actions(&g.state, 0);
    assert_eq!(legal.iter().filter(|a| matches!(a, Action::Produce(_))).count(), 1);
    // Fill to leave 2 free with 3 factories -> must choose 2 of 3 (3 options).
    g.state.players[0].factory.add(3, 1, 2);
    let produce = legal_actions(&g.state, 0).into_iter().filter(|a| matches!(a, Action::Produce(_))).count();
    assert_eq!(produce, 3);
    // Exhausted supply colour is skipped.
    g.state.supply[0] = 0;
    let legal = legal_actions(&g.state, 0);
    assert!(legal.contains(&Action::Produce(vec![1, 2])));
    // once per turn
    g.state.produced_this_turn = true;
    assert!(!legal_actions(&g.state, 0).iter().any(|a| matches!(a, Action::Produce(_))));
}

#[test]
fn factory_purchase_capacity_and_payment() {
    let mut g = game_with(scripted(3), Ruleset::Classic);
    let st = &mut g.state;
    st.players[1].factory.clear();
    st.players[1].factory.add(0, 1, 2);
    st.players[1].factory.add(1, 3, 1);
    // One warehouse -> at most 1 container.
    let opts: Vec<Action> =
        legal_actions(st, 0).into_iter().filter(|a| matches!(a, Action::FactoryPurchase { seller: 1, .. })).collect();
    assert_eq!(opts.len(), 2);
    st.players[0].warehouses = 3;
    let opts: Vec<Action> =
        legal_actions(st, 0).into_iter().filter(|a| matches!(a, Action::FactoryPurchase { seller: 1, .. })).collect();
    // subsets of {0@1 x2, 1@3 x1} with size 1..3: k0 in 0..2, k1 in 0..1 minus empty = 5
    assert_eq!(opts.len(), 5);
    let buy = Action::FactoryPurchase {
        seller: 1,
        items: vec![Group { colour: 0, price: 1, count: 2 }, Group { colour: 1, price: 3, count: 1 }],
    };
    assert!(opts.contains(&buy));
    g.do_action(0, buy);
    assert_eq!(g.state.players[0].cash, 15);
    assert_eq!(g.state.players[1].cash, 25);
    assert_eq!(g.state.players[0].harbor.total(), 3);
    assert_eq!(g.state.players[0].harbor.counts[0][4], 2, "default harbor price $4");
}

#[test]
fn sailing_and_harbor_purchase() {
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    let legal = legal_actions(&g.state, 0);
    assert!(legal.contains(&Action::Sail(Loc::Harbor(1))));
    assert!(!legal.contains(&Action::Sail(Loc::Harbor(0))), "never your own harbor");
    assert!(!legal.contains(&Action::Sail(Loc::Island)), "GUESS: empty ship cannot deliver");
    assert!(legal.contains(&Action::Sail(Loc::Bank)));
    g.state.players[1].harbor.add(2, 5, 6);
    g.state.players[0].set_cash(100);
    g.do_action(0, Action::Sail(Loc::Harbor(1)));
    // Scripted harbor_purchase default buys nothing.
    assert_eq!(g.state.players[0].cargo_total(), 0);
    let legal = legal_actions(&g.state, 0);
    let hp: Vec<&Action> = legal.iter().filter(|a| matches!(a, Action::HarborPurchase { .. })).collect();
    assert_eq!(hp.len(), 5, "ship capacity 5");
    assert!(!legal.contains(&Action::Sail(Loc::Island)), "harbor -> island needs the ocean first");
    g.do_action(0, Action::HarborPurchase { seller: 1, items: vec![Group { colour: 2, price: 5, count: 5 }] });
    assert_eq!(g.state.players[0].cash, 75);
    assert_eq!(g.state.players[1].cash, 45);
    assert_eq!(g.state.players[0].cargo[2], 5);
}

fn setup_delivery(ruleset: Ruleset, bids: [i32; 3], accept: bool) -> Game {
    let bots: Vec<Box<dyn Bot>> = (0..3)
        .map(|i| Box::new(Scripted { bid: bids[i], accept, ..Default::default() }) as Box<dyn Bot>)
        .collect();
    let mut g = game_with(bots, ruleset);
    g.state.players[0].cargo = [2, 1, 0, 0, 0];
    g.state.players[0].ship = Loc::Island;
    g
}

#[test]
fn delivery_auction_accept() {
    let mut g = setup_delivery(Ruleset::Anniversary, [0, 7, 5], true);
    g.delivery_auction(0);
    assert_eq!(g.state.players[0].cash, 20 + 14, "seller gets bid + equal subsidy");
    assert_eq!(g.state.players[1].cash, 13);
    assert_eq!(g.state.players[2].cash, 20);
    assert_eq!(g.state.players[1].island, [2, 1, 0, 0, 0]);
    assert_eq!(g.state.players[0].cargo_total(), 0);
    assert_eq!(g.state.players[0].ship, Loc::Island);
}

#[test]
fn delivery_auction_buyout_anniversary_pays_bank() {
    let mut g = setup_delivery(Ruleset::Anniversary, [0, 7, 5], false);
    g.delivery_auction(0);
    assert_eq!(g.state.players[0].cash, 13);
    assert_eq!(g.state.players[1].cash, 20);
    assert_eq!(g.state.players[0].island, [2, 1, 0, 0, 0]);
    // $7 into cash lots I,II,III,I,... starting from 1/2/3
    assert_eq!(g.state.bank.as_ref().unwrap().cash_lots, [1 + 3, 2 + 2, 3 + 2]);
}

#[test]
fn delivery_auction_buyout_needs_cash() {
    let mut g = setup_delivery(Ruleset::Anniversary, [0, 30, 5], false);
    g.state.players[1].set_cash(30);
    g.delivery_auction(0);
    assert_eq!(g.state.players[1].island, [2, 1, 0, 0, 0], "seller with $20 cannot buy out a $30 bid");
    assert_eq!(g.state.players[0].cash, 80);
}

#[test]
fn delivery_classic_min_bid_and_ties() {
    // Classic: a $0 bid is raised to $1 when the bidder has cash. Both bid 1 -> tie -> extras 0
    // -> seller picks (Scripted default: first tied = seat 1).
    let mut g = setup_delivery(Ruleset::Classic, [0, 0, 0], true);
    g.delivery_auction(0);
    assert_eq!(g.state.players[1].island, [2, 1, 0, 0, 0]);
    assert_eq!(g.state.players[1].cash, 19);
    assert_eq!(g.state.players[0].cash, 22);
}

#[test]
fn delivery_tie_extra_money() {
    let bots: Vec<Box<dyn Bot>> = vec![
        Box::new(Scripted { accept: true, ..Default::default() }),
        Box::new(Scripted { bid: 5, extra: 1, ..Default::default() }),
        Box::new(Scripted { bid: 5, extra: 3, ..Default::default() }),
    ];
    let mut g = game_with(bots, Ruleset::Anniversary);
    g.state.players[0].cargo = [1, 0, 0, 0, 0];
    g.delivery_auction(0);
    assert_eq!(g.state.players[2].island[0], 1);
    assert_eq!(g.state.players[2].cash, 12, "pays bid + extra");
    assert_eq!(g.state.players[0].cash, 36);
}

#[test]
fn interest_forced_loan_and_default() {
    // One loan, no cash -> forced second loan, pay $1.
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    g.state.players[0].loans = 1;
    g.state.players[0].set_cash(0);
    g.pay_interest(0);
    assert_eq!(g.state.players[0].loans, 2);
    assert_eq!(g.state.players[0].cash, 9);
    assert_eq!(g.state.bank.as_ref().unwrap().cash_lots, [2, 2, 3]);

    // Two loans, no cash -> two seizures from the first non-empty location.
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    g.state.players[0].loans = 2;
    g.state.players[0].set_cash(0);
    g.state.players[0].island = [0, 1, 0, 0, 0];
    g.state.players[0].cargo = [0, 0, 3, 0, 0];
    let before = total_containers(&g.state);
    g.pay_interest(0);
    assert_eq!(g.state.players[0].island, [0; 5], "island first");
    assert_eq!(g.state.players[0].cargo, [0, 0, 2, 0, 0], "then ship");
    assert_eq!(g.state.players[0].loans, 2, "loans stay");
    let bank = g.state.bank.as_ref().unwrap();
    assert_eq!(bank.container_lots.iter().flatten().map(|&x| x as u32).sum::<u32>(), 3 + 2);
    assert_eq!(total_containers(&g.state), before);

    // Classic: seized containers leave the game.
    let mut g = game_with(scripted(3), Ruleset::Classic);
    g.state.players[0].loans = 2;
    g.state.players[0].set_cash(0);
    g.pay_interest(0);
    assert_eq!(g.state.removed, 1, "only the starting factory container exists");
    assert_eq!(g.state.players[0].factory.total(), 0);
    g.pay_interest(0);
    assert_eq!(g.state.removed, 1, "nothing left: forgiven");
}

#[test]
fn seizure_order() {
    let mut st = new_state(3, 1, GameOptions::default());
    let p = &mut st.players[0];
    p.harbor.add(1, 3, 1);
    p.holding = [0, 0, 0, 1, 0];
    assert_eq!(Game::seizure_options(&st, 0), vec![Asset::Holding(3)]);
    st.players[0].holding = [0; 5];
    assert_eq!(Game::seizure_options(&st, 0), vec![Asset::Harbor(1, 3)]);
}

#[test]
fn bank_auction_start_outbid_win() {
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    let lot_cont = g.state.bank.as_ref().unwrap().container_lots[0];
    let legal = legal_actions(&g.state, 0);
    assert!(legal.contains(&Action::CallBank { lot: BankLot::Container(0), bid: 1 }));
    assert!(legal.contains(&Action::CallBank { lot: BankLot::Container(0), bid: 20 }));
    assert!(!legal.contains(&Action::CallBank { lot: BankLot::Container(2), bid: 1 }), "empty lot");
    assert!(legal.contains(&Action::CallBank { lot: BankLot::Cash(2), bid: 1 }), "1 factory container to bid");
    g.do_action(0, Action::CallBank { lot: BankLot::Container(0), bid: 4 });
    assert_eq!(g.state.players[0].cash, 16, "bid cash is locked");
    g.state.called_bank_this_turn = false;
    // 3-4 players: one active auction only, so only outbidding is possible.
    let legal = legal_actions(&g.state, 1);
    let calls: Vec<&Action> = legal.iter().filter(|a| matches!(a, Action::CallBank { .. })).collect();
    assert!(calls.iter().all(|a| matches!(a, Action::CallBank { lot: BankLot::Container(0), .. })));
    assert!(!legal.contains(&Action::CallBank { lot: BankLot::Container(0), bid: 4 }));
    g.do_action(1, Action::CallBank { lot: BankLot::Container(0), bid: 5 });
    assert_eq!(g.state.players[0].cash, 20, "outbid cash returned");
    assert_eq!(g.state.players[1].cash, 15);
    // Seat 1 wins at the start of its next turn.
    g.take_turn(1);
    assert_eq!(g.state.players[1].holding, lot_cont);
    assert_eq!(g.state.bank.as_ref().unwrap().container_lots[0], [0; 5]);
    // $5 paid into cash lots: 1+2, 2+2, 3+1
    assert_eq!(g.state.bank.as_ref().unwrap().cash_lots, [3, 4, 4]);
    assert!(g.state.bank.as_ref().unwrap().auctions.is_empty());
    assert!(g.state.won_bank_this_turn);
}

#[test]
fn bank_cash_lot_with_containers() {
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    let c0 = g.state.players[0].factories[0];
    g.state.players[0].harbor.add(4, 6, 1);
    g.state.players[0].warehouses = 1;
    g.do_action(0, Action::CallBank { lot: BankLot::Cash(2), bid: 2 });
    assert_eq!(g.state.players[0].factory.total() + g.state.players[0].harbor.total(), 0);
    assert_eq!(g.state.factory_free(0), 1, "reserved containers still occupy storage");
    assert_eq!(g.state.harbor_free(0), 0);
    let before = total_containers(&g.state);
    let lots_before = g.state.bank.as_ref().unwrap().container_lots;
    g.take_turn(0);
    assert_eq!(g.state.players[0].cash, 23, "won cash lot III ($3)");
    let bank = g.state.bank.as_ref().unwrap();
    assert_eq!(bank.cash_lots[2], 0);
    // Two containers paid into container lots I and II (factory container first).
    assert_eq!(bank.container_lots[0][c0], lots_before[0][c0] + 1);
    assert_eq!(bank.container_lots[1][4], lots_before[1][4] + 1);
    assert_eq!(total_containers(&g.state), before);
}

#[test]
fn five_players_two_auctions() {
    let mut g = game_with(scripted(5), Ruleset::Anniversary);
    g.do_action(0, Action::CallBank { lot: BankLot::Container(0), bid: 2 });
    g.state.called_bank_this_turn = false;
    let legal = legal_actions(&g.state, 1);
    assert!(legal.contains(&Action::CallBank { lot: BankLot::Cash(0), bid: 1 }));
    assert!(!legal.contains(&Action::CallBank { lot: BankLot::Container(1), bid: 1 }), "one container auction");
}

#[test]
fn scoring_discard_rules() {
    let mut g = game_with(scripted(3), Ruleset::Anniversary);
    g.state.cards = vec![0, 1, 2];
    // Card 0: blue 6, white 2, yellow 4, red two-value, green 10.
    let p = &mut g.state.players[0];
    p.set_cash(10);
    p.island = [3, 1, 1, 3, 2];
    p.harbor.add(0, 3, 2);
    p.cargo = [1, 0, 0, 0, 0];
    p.holding = [0, 1, 0, 0, 0];
    p.loans = 1;
    let s = g.score_player(0);
    // Blue and red tie for most; red is the two-value colour -> red discarded.
    assert_eq!(s.discarded, Some(3));
    // all 5 colours collected (incl. discarded) but red discarded anyway: 3*6 + 1*2 + 1*4 + 2*10 = 44
    assert_eq!(s.island_value, 44);
    assert_eq!(s.harbor_value, 4);
    assert_eq!(s.ship_value, 3);
    assert_eq!(s.holding_value, 3);
    assert_eq!(s.loan_penalty, 11);
    assert_eq!(s.total, 10 + 44 + 4 + 3 + 3 - 11);

    // Two-value colour worth 10 when all colours collected (including the discarded one).
    g.state.players[0] = g.state.players[1].clone();
    g.state.players[0].set_cash(0);
    g.state.players[0].harbor.clear();
    g.state.players[0].factory.clear();
    g.state.players[0].island = [4, 1, 1, 2, 1];
    let s = g.score_player(0);
    assert_eq!(s.discarded, Some(0));
    assert_eq!(s.island_value, 2 + 4 + 2 * 10 + 10);
    g.state.players[0].island = [4, 0, 1, 2, 1];
    let s = g.score_player(0);
    assert_eq!(s.island_value, 4 + 2 * 5 + 10);

    // Tie not involving the two-value colour: owner chooses.
    let bots: Vec<Box<dyn Bot>> = vec![
        Box::new(Scripted { discard: Some(4), ..Default::default() }),
        Box::new(Scripted::default()),
        Box::new(Scripted::default()),
    ];
    let mut g = game_with(bots, Ruleset::Anniversary);
    g.state.cards = vec![0, 1, 2];
    g.state.players[0].island = [2, 0, 0, 0, 2];
    let s = g.score_player(0);
    assert_eq!(s.discarded, Some(4));
    assert_eq!(s.island_value, 12);
}

#[test]
fn end_trigger_finishes_turn() {
    let probe = new_state(3, 7, GameOptions { ruleset: Ruleset::Classic, ..Default::default() });
    let p = probe.first_player;
    let c = probe.players[p].factories[0];
    let bots: Vec<Box<dyn Bot>> = (0..3)
        .map(|i| {
            let plan = if i == p { vec![Action::Produce(vec![c])] } else { vec![] };
            Box::new(Scripted { accept: true, plan, ..Default::default() }) as Box<dyn Bot>
        })
        .collect();
    let mut g = game_with(bots, Ruleset::Classic);
    g.state.supply = [1, 1, 1, 1, 1];
    g.state.supply[c] = 1;
    let other = (0..5).find(|&x| x != c).unwrap();
    g.state.supply[other] = 0;
    g.state.players[p].factory.clear();
    let r = g.play();
    assert!(!r.stalled);
    assert_eq!(r.turns, 1, "first player produces the last {} and the game ends", colour_name(c));
}

#[test]
fn stall_guard() {
    let o = GameOptions { max_rounds: 5, ..Default::default() };
    let r = play_game(scripted(4), 1, &o);
    assert!(r.stalled);
    assert_eq!(r.rounds, 5);
    assert_eq!(r.turns, 20);
}

#[test]
fn deterministic_and_conserving() {
    for ruleset in [Ruleset::Anniversary, Ruleset::Classic] {
        for n in 3..=5 {
            for seed in 0..20u64 {
                let lineup = ["random", "producer", "trader", "random", "trader"];
                let make = || -> Vec<Box<dyn Bot>> {
                    (0..n).map(|s| make_bot(lineup[s], bot_seed(seed, s)).unwrap()).collect()
                };
                let o = GameOptions { ruleset, log: true, ..Default::default() };
                let mut g = Game::new(make(), seed, o.clone());
                let start = total_containers(&g.state);
                let r1 = g.play();
                assert_eq!(total_containers(&g.state), start);
                for p in &g.state.players {
                    assert!(p.cash >= 0);
                    assert!(p.harbor.total() <= p.warehouses as u32);
                    assert!(p.factory.total() <= 2 * p.factories.len() as u32);
                    assert!(p.cargo_total() <= 5);
                }
                let r2 = play_game(make(), seed, &o);
                assert_eq!(r1.scores, r2.scores);
                assert_eq!(r1.log.unwrap().to_string(), r2.log.unwrap().to_string());
            }
        }
    }
}

#[test]
fn runner_rotates_seats() {
    let cfg = RunConfig {
        lineup: vec!["random".into(), "producer".into(), "trader".into()],
        games: 30,
        seed: 5,
        rotate: true,
        options: GameOptions::default(),
        threads: 4,
    };
    let recs = run_games(&cfg);
    assert_eq!(recs.len(), 30);
    let mut seat0 = [0; 3];
    for r in &recs {
        seat0[r.seat_slot[0]] += 1;
    }
    assert_eq!(seat0, [10, 10, 10]);
}

// ---------------------------------------------------------------- money cards and bluffs

use crate::money;
use std::sync::{Arc, Mutex};

/// Deliverer that records what it can see when deciding: bid card counts and hand card counts.
struct Peek(Arc<Mutex<Option<(Vec<(usize, u32)>, Vec<u32>)>>>);

impl Bot for Peek {
    fn name(&self) -> String {
        "peek".into()
    }
    fn choose_action(&mut self, _v: &PlayerView, _l: &[Action]) -> usize {
        0
    }
    fn accept_or_buyout(&mut self, v: &PlayerView, _l: &Lot, _b: i32, _w: usize) -> bool {
        let hands = (0..v.state.num_players).map(|p| v.hand_cards(p)).collect();
        *self.0.lock().unwrap() = Some((v.bid_cards().to_vec(), hands));
        true
    }
}

fn bluff_game(b1: Scripted, b2: Scripted) -> (Game, Arc<Mutex<Option<(Vec<(usize, u32)>, Vec<u32>)>>>) {
    let seen = Arc::new(Mutex::new(None));
    let bots: Vec<Box<dyn Bot>> = vec![Box::new(Peek(seen.clone())), Box::new(b1), Box::new(b2)];
    let mut g = game_with(bots, Ruleset::Anniversary);
    g.state.players[0].cargo = [1, 1, 0, 0, 0];
    g.state.players[0].ship = Loc::Island;
    (g, seen)
}

#[test]
fn setup_money_cards_and_bluffs() {
    let g = game_with(scripted(3), Ruleset::Anniversary);
    for p in &g.state.players {
        assert_eq!((p.hand, p.bluff, p.cash, p.hand_cards()), ([5, 5, 1, 0, 0], 2, 20, 13));
    }
    let g = game_with(scripted(3), Ruleset::Classic);
    assert!(g.state.players.iter().all(|p| p.bluff == 0), "Classic has no bluff cards");
}

#[test]
fn all_bluff_zero_bid_and_counts_public() {
    let (mut g, seen) = bluff_game(
        Scripted { bid: 0, bluffs: 2, ..Default::default() },
        Scripted { bid: 4, ..Default::default() },
    );
    g.delivery_auction(0);
    let (bid_cards, hands) = seen.lock().unwrap().clone().unwrap();
    assert_eq!(bid_cards, vec![(1, 2), (2, 2)], "$0 in two bluffs looks like $4 in two cards");
    assert_eq!(hands, vec![13, 13, 13]);
    let p1 = &g.state.players[1];
    assert_eq!((p1.cash, p1.bluff, p1.hand), (20, 2, [5, 5, 1, 0, 0]));
    assert!(g.state.auction_cards.is_empty());
}

#[test]
fn bluffs_return_and_reused_in_runoff() {
    let (mut g, seen) = bluff_game(
        Scripted { bid: 5, extra: 1, bluffs: 2, tie_bluffs: 2, ..Default::default() },
        Scripted { bid: 5, extra: 3, ..Default::default() },
    );
    g.delivery_auction(0);
    // After the runoff the public counts are the runoff bids: $1 + 2 bluffs, $3 = $2+$1.
    assert_eq!(seen.lock().unwrap().clone().unwrap().0, vec![(1, 3), (2, 2)]);
    assert_eq!(g.state.players[2].island, [1, 1, 0, 0, 0]);
    assert_eq!((g.state.players[1].cash, g.state.players[1].bluff), (20, 2));
    assert_eq!((g.state.players[2].cash, g.state.players[2].bluff), (12, 2));
}

#[test]
fn winning_cards_go_to_deliverer() {
    let (mut g, _) = bluff_game(Scripted { bid: 9, bluffs: 1, ..Default::default() }, Scripted { bid: 6, ..Default::default() });
    g.delivery_auction(0);
    assert_eq!((g.state.players[1].hand, g.state.players[1].cash), ([5, 3, 0, 0, 0], 11));
    assert_eq!((g.state.players[0].hand, g.state.players[0].cash), ([5, 9, 3, 0, 0], 38));
}

#[test]
fn bluffs_do_not_change_scores_and_cash_matches_hand() {
    for seed in 0..5u64 {
        let run = |names: [&str; 3]| {
            let bots = names.iter().enumerate().map(|(s, n)| make_bot(n, bot_seed(seed, s)).unwrap()).collect();
            let mut g = Game::new(bots, seed, GameOptions::default());
            let r = g.play();
            for p in &g.state.players {
                assert!(p.cash == money::value(&p.hand) || (p.cash < 0 && money::count(&p.hand) == 0));
            }
            r.scores.iter().map(|s| s.total).collect::<Vec<_>>()
        };
        assert_eq!(run(["trader-v0", "trader-v0", "producer"]), run(["bluffer", "bluffer", "producer"]));
    }
}
