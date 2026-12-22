//! How should a table play so that everyone has a good time? Measures trading, container
//! movement, inclusion and closeness for whole tables, not win rate.
//!
//! USAGE: fun_experiments [OUT_DIR] [--sweep N]
//!   Default: the comparison tables -> OUT_DIR/fun_summary.md (default ../results).
//!   --sweep N: also try N random styles (all seats play the same style) and print the best.
//!
//! Measures (means per game):
//!   deals     purchases from a player plus delivery auctions a player paid for
//!   moved     containers that changed hands in those deals
//!   busy%     turns on which the active player did a deal with somebody
//!   drought   longest run of rounds in which some player was in no deal at all
//!   quietest  deals the least involved player took part in (either side)
//!   contested% delivery auctions with 2+ bids above $0
//!   last/1st  last place's score as a share of the winner's
//!   gap       winner's lead over second place, $

use container_sim::bot::Bot;
use container_sim::bots::make_bot;
use container_sim::engine::{play_game, GameResult};
use container_sim::json::Json;
use container_sim::model::*;
use container_sim::rng::{bot_seed, SplitMix64};
use container_sim::strategies::social::{Social, Style};
use std::fmt::Write as _;

#[derive(Clone)]
enum Seat {
    Named(&'static str),
    Style(Style),
    /// Plays the style, but this share of actions (in %) is a random legal one.
    Sloppy(Style, u64),
}

struct Slip {
    bot: Social,
    rng: SplitMix64,
    pct: u64,
}

impl Bot for Slip {
    fn name(&self) -> String {
        "sloppy".into()
    }
    fn choose_action(&mut self, v: &PlayerView, legal: &[Action]) -> usize {
        if self.rng.below(100) < self.pct { self.rng.below(legal.len() as u64) as usize } else { self.bot.choose_action(v, legal) }
    }
    fn set_prices(&mut self, v: &PlayerView, d: District, items: &[(Colour, u8)]) -> Vec<u8> {
        self.bot.set_prices(v, d, items)
    }
    fn harbor_purchase(&mut self, v: &PlayerView, s: usize, o: &[Vec<Group>]) -> usize {
        self.bot.harbor_purchase(v, s, o)
    }
    fn auction_bid(&mut self, v: &PlayerView, lot: &Lot) -> i32 {
        self.bot.auction_bid(v, lot)
    }
    fn tiebreak_extra(&mut self, v: &PlayerView, lot: &Lot, b: i32) -> i32 {
        self.bot.tiebreak_extra(v, lot, b)
    }
    fn accept_or_buyout(&mut self, v: &PlayerView, lot: &Lot, b: i32, w: usize) -> bool {
        self.bot.accept_or_buyout(v, lot, b, w)
    }
    fn manage_loans(&mut self, v: &PlayerView) -> LoanDecision {
        self.bot.manage_loans(v)
    }
}

impl Seat {
    fn bot(&self, seed: u64) -> Box<dyn Bot> {
        match self {
            Seat::Named(n) => make_bot(n, seed).expect("unknown bot"),
            Seat::Style(s) => Box::new(Social(*s)),
            Seat::Sloppy(s, pct) => Box::new(Slip { bot: Social(*s), rng: SplitMix64::new(seed), pct: *pct }),
        }
    }
}

const M: usize = 15;
const COLS: [&str; M] = [
    "rounds", "deals", "deals/round", "moved", "factory sales", "harbor sales", "auctioned", "busy%", "drought",
    "quietest", "contested%", "last/1st", "gap", "stall%", "slot0 win%",
];

fn get<'a>(j: &'a Json, k: &str) -> &'a Json {
    match j {
        Json::Obj(v) => v.iter().find(|(n, _)| n == k).map(|(_, x)| x).unwrap_or(&Json::Null),
        _ => &Json::Null,
    }
}
fn int(j: &Json) -> i64 {
    if let Json::Int(i) = j { *i } else { 0 }
}
fn arr(j: &Json) -> &[Json] {
    if let Json::Arr(v) = j { v } else { &[] }
}
fn text(j: &Json) -> &str {
    if let Json::Str(s) = j { s } else { "" }
}
fn items(j: &Json) -> f64 {
    arr(j).iter().map(|g| int(&arr(g)[2]) as f64).sum()
}

fn measure(r: &GameResult, slot0_seat: usize) -> [f64; M] {
    let n = r.scores.len();
    let rounds = r.rounds as usize;
    // (round, a, b) per deal.
    let mut deals: Vec<(usize, usize, usize)> = Vec::new();
    let mut moved = [0.0; 3];
    let (mut round, mut busy, mut turn_deal) = (0usize, 0.0, false);
    let (mut auctions, mut contested) = (0.0, 0.0);
    for e in arr(r.log.as_ref().unwrap()) {
        let p = int(get(e, "player")) as usize;
        let mut deal = |a: usize, b: usize, kind: usize, k: f64| {
            deals.push((round, a, b));
            moved[kind] += k;
            turn_deal = true;
        };
        match text(get(e, "type")) {
            "turn_start" => {
                round = int(get(e, "round")) as usize;
                turn_deal = false;
            }
            "turn_end" => busy += turn_deal as u32 as f64,
            "action" => {
                let a = get(e, "action");
                let s = int(get(a, "seller")) as usize;
                match text(get(a, "kind")) {
                    "factory_purchase" => deal(p, s, 0, items(get(a, "items"))),
                    "harbor_purchase" => deal(p, s, 1, items(get(a, "items"))),
                    _ => {}
                }
            }
            "anchor_purchase" => deal(p, int(get(e, "seller")) as usize, 1, items(get(e, "items"))),
            "delivery" => {
                auctions += 1.0;
                let real = arr(get(e, "bids")).iter().filter(|b| int(&arr(b)[1]) > 0).count();
                contested += (real >= 2) as u32 as f64;
                if *get(e, "accepted") == Json::Bool(true) && int(get(e, "price")) > 0 {
                    let k: i64 = arr(get(e, "lot")).iter().map(int).sum();
                    deal(int(get(e, "seller")) as usize, int(get(e, "winner")) as usize, 2, k as f64);
                }
            }
            _ => {}
        }
    }
    let mut drought = 0usize;
    let mut quietest = usize::MAX;
    for p in 0..n {
        let mine: Vec<usize> = deals.iter().filter(|d| d.1 == p || d.2 == p).map(|d| d.0).collect();
        quietest = quietest.min(mine.len());
        let mut last = 0;
        for &x in mine.iter().chain(std::iter::once(&(rounds + 1))) {
            drought = drought.max(x.saturating_sub(last + 1));
            last = x;
        }
    }
    let mut t: Vec<f64> = r.scores.iter().map(|s| s.total as f64).collect();
    t.sort_by(|a, b| b.partial_cmp(a).unwrap());
    let d = deals.len() as f64;
    let win = if r.winners.contains(&slot0_seat) { 100.0 / r.winners.len() as f64 } else { 0.0 };
    [
        rounds as f64, d, d / rounds as f64, moved.iter().sum(), moved[0], moved[1], moved[2],
        100.0 * busy / r.turns as f64, drought as f64, quietest as f64,
        if auctions > 0.0 { 100.0 * contested / auctions } else { 0.0 },
        if t[0] > 0.0 { (t[n - 1] / t[0]).max(0.0) } else { 0.0 },
        t[0] - t[1], if r.stalled { 100.0 } else { 0.0 }, win,
    ]
}

fn table(seats: &[Seat], games: u64, seed: u64, options: &GameOptions) -> [f64; M] {
    let n = seats.len();
    let mut options = options.clone();
    options.log = true;
    let threads = std::thread::available_parallelism().map(|x| x.get() as u64).unwrap_or(4);
    let total = std::thread::scope(|sc| {
        let hs: Vec<_> = (0..threads)
            .map(|t| {
                let options = &options;
                sc.spawn(move || {
                    let mut sum = [0.0; M];
                    let mut g = t;
                    while g < games {
                        let gs = seed.wrapping_add(g);
                        let r = (g % n as u64) as usize;
                        let bots = (0..n).map(|s| seats[(s + r) % n].bot(bot_seed(gs, s))).collect();
                        let m = measure(&play_game(bots, gs, options), (n - r) % n);
                        for i in 0..M {
                            sum[i] += m[i];
                        }
                        g += threads;
                    }
                    sum
                })
            })
            .collect();
        hs.into_iter().fold([0.0; M], |mut a, h| {
            let b = h.join().unwrap();
            for i in 0..M {
                a[i] += b[i];
            }
            a
        })
    });
    total.map(|x| x / games as f64)
}

fn random_style(r: &mut SplitMix64) -> Style {
    let mut pick = |lo: u64, hi: u64| lo + r.below(hi - lo + 1);
    Style {
        factory_price: pick(1, 4) as u8,
        harbor_price: pick(2, 6) as u8,
        max_factory_buy: pick(1, 4) as u8,
        max_harbor_buy: pick(3, 6) as u8,
        min_load: pick(1, 5) as u32,
        aggression: pick(3, 11) as f64 / 10.0,
        floor: pick(0, 4) as i32,
        factories: pick(1, 4) as usize,
        warehouses: pick(1, 5) as u8,
        reserve: pick(2, 8) as i32,
        ship_first: pick(0, 1) == 1,
        bank: pick(0, 1) == 1,
    }
}

fn header(out: &mut String, title: &str, first: &str) {
    writeln!(out, "\n## {title}\n\n| {first} | {} |", COLS.join(" | ")).unwrap();
    writeln!(out, "| --- |{}", " ---: |".repeat(M)).unwrap();
}
fn row(out: &mut String, name: &str, m: &[f64; M]) {
    let cells: Vec<String> =
        m.iter().enumerate().map(|(i, x)| if COLS[i] == "last/1st" { format!("{x:.2}") } else { format!("{x:.1}") }).collect();
    writeln!(out, "| {name} | {} |", cells.join(" | ")).unwrap();
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let sweep: u64 = args.iter().position(|a| a == "--sweep").map(|i| args[i + 1].parse().unwrap()).unwrap_or(0);
    let std_opts = GameOptions::default();
    if sweep > 0 {
        let mut rng = SplitMix64::new(7);
        let mut v: Vec<(Style, [f64; M])> = (0..sweep)
            .map(|_| {
                let s = random_style(&mut rng);
                (s, table(&vec![Seat::Style(s); 4], 60, 100_000, &std_opts))
            })
            .collect();
        println!("style\t{}", COLS.join("\t"));
        v.sort_by(|a, b| b.1[3].partial_cmp(&a.1[3]).unwrap());
        for (s, m) in &v {
            println!("{s:?}\t{}", m.iter().map(|x| format!("{x:.2}")).collect::<Vec<_>>().join("\t"));
        }
        return;
    }
    let out_dir = args.first().cloned().unwrap_or("../results".into());
    const GAMES: u64 = 2000;
    let me = Seat::Style(Style::SOCIABLE);
    let mut md = String::from("# Fun experiments\n\nWhole-table measures, means per game, 2,000 games per row, seats rotated, base seed 1. Column definitions are at the top of `rust/src/bin/fun_experiments.rs`; `slot0 win%` is the win share of the first-listed player.\n");

    header(&mut md, "Everyone plays the same way (4 players)", "Table");
    for n in ["producer", "trader", "shipper", "collector", "balanced"] {
        row(&mut md, n, &table(&vec![Seat::Named(n); 4], GAMES, 1, &std_opts));
    }
    row(&mut md, "sociable", &table(&vec![me.clone(); 4], GAMES, 1, &std_opts));
    let mix = ["producer", "trader", "shipper", "collector"].map(Seat::Named);
    row(&mut md, "one of each specialist", &table(&mix, GAMES, 1, &std_opts));

    header(&mut md, "Changing one habit at a time (4 sociable players)", "Change");
    let s = Style::SOCIABLE;
    let mut var: Vec<(String, Style)> = vec![("none".into(), s)];
    for x in 1..=4 {
        var.push((format!("factory price ${x}"), Style { factory_price: x, ..s }));
    }
    for x in 2..=6 {
        var.push((format!("harbor price ${x}"), Style { harbor_price: x, ..s }));
    }
    for x in 1..=5 {
        var.push((format!("deliver at {x}+ containers"), Style { min_load: x, ..s }));
    }
    for x in 0..=4 {
        var.push((format!("bid at least ${x} per container"), Style { floor: x, ..s }));
    }
    for x in 1..=4 {
        var.push((format!("up to {x} factories"), Style { factories: x, ..s }));
    }
    for x in 1..=5 {
        var.push((format!("up to {x} warehouses"), Style { warehouses: x, ..s }));
    }
    var.push(("flip ship-first".into(), Style { ship_first: !s.ship_first, ..s }));
    var.push(("flip Bank bidding".into(), Style { bank: !s.bank, ..s }));
    for (n, v) in &var {
        row(&mut md, n, &table(&vec![Seat::Style(*v); 4], GAMES, 1, &std_opts));
    }

    header(&mut md, "Player count and game length", "Setup");
    for n in 3..=5 {
        for length in [GameLength::Short, GameLength::Standard, GameLength::Extended] {
            let o = GameOptions { length, ..std_opts.clone() };
            row(&mut md, &format!("{n} sociable, {}", length.name()), &table(&vec![me.clone(); n], GAMES, 1, &o));
            row(&mut md, &format!("{n} balanced, {}", length.name()), &table(&vec![Seat::Named("balanced"); n], GAMES, 1, &o));
        }
    }
    let classic = GameOptions { ruleset: Ruleset::Classic, ..std_opts.clone() };
    row(&mut md, "4 sociable, standard, Classic (no Bank)", &table(&vec![me.clone(); 4], GAMES, 1, &classic));

    header(&mut md, "Mixed tables: first-listed player against three others", "Table");
    let rest = |a: Seat, b: Seat| vec![a, b.clone(), b.clone(), b];
    for n in ["producer", "trader", "shipper", "collector", "balanced"] {
        row(&mut md, &format!("{n} + 3 sociable"), &table(&rest(Seat::Named(n), me.clone()), GAMES, 1, &std_opts));
        row(&mut md, &format!("sociable + 3 {n}"), &table(&rest(me.clone(), Seat::Named(n)), GAMES, 1, &std_opts));
    }

    header(&mut md, "Does it survive imperfect play? (4 players, some actions replaced by random ones)", "Table");
    let home_first = Style { ship_first: false, ..s };
    for pct in [10, 25] {
        row(&mut md, &format!("sociable, {pct}% random"), &table(&vec![Seat::Sloppy(s, pct); 4], GAMES, 1, &std_opts));
        row(&mut md, &format!("sociable but home-first, {pct}% random"), &table(&vec![Seat::Sloppy(home_first, pct); 4], GAMES, 1, &std_opts));
    }
    std::fs::create_dir_all(&out_dir).unwrap();
    std::fs::write(format!("{out_dir}/fun_summary.md"), &md).unwrap();
    println!("{md}");
}
