//! Many-game runner: parallel execution, seat rotation, statistics, CSV/JSONL output.

use crate::bots::make_bot;
use crate::engine::{play_game, GameResult};
use crate::json::Json;
use crate::model::*;
use crate::rng::bot_seed;
use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;

#[derive(Clone, Debug)]
pub struct RunConfig {
    /// Bot names, one per lineup slot (3-5 slots = player count).
    pub lineup: Vec<String>,
    pub games: u64,
    pub seed: u64,
    /// Rotate seats so every slot sits in every seat equally often.
    pub rotate: bool,
    pub options: GameOptions,
    pub threads: usize,
}

#[derive(Clone, Debug)]
pub struct GameRecord {
    pub game: u64,
    pub seed: u64,
    /// Lineup slot sitting in each seat.
    pub seat_slot: Vec<usize>,
    pub result: GameResult,
}

pub fn game_seed(base: u64, game: u64) -> u64 {
    base.wrapping_add(game)
}

pub fn seat_slots(n: usize, game: u64, rotate: bool) -> Vec<usize> {
    let r = if rotate { (game % n as u64) as usize } else { 0 };
    (0..n).map(|s| (s + r) % n).collect()
}

pub fn run_one(cfg: &RunConfig, game: u64) -> GameRecord {
    let n = cfg.lineup.len();
    let seed = game_seed(cfg.seed, game);
    let slots = seat_slots(n, game, cfg.rotate);
    let bots = (0..n)
        .map(|s| make_bot(&cfg.lineup[slots[s]], bot_seed(seed, s)).expect("unknown bot"))
        .collect();
    let result = play_game(bots, seed, &cfg.options);
    GameRecord { game, seed, seat_slot: slots, result }
}

pub fn run_games(cfg: &RunConfig) -> Vec<GameRecord> {
    let next = AtomicU64::new(0);
    let out = Mutex::new(Vec::with_capacity(cfg.games as usize));
    let threads = cfg.threads.max(1);
    std::thread::scope(|scope| {
        for _ in 0..threads {
            scope.spawn(|| {
                let mut local = Vec::new();
                loop {
                    let g = next.fetch_add(1, Ordering::Relaxed);
                    if g >= cfg.games {
                        break;
                    }
                    local.push(run_one(cfg, g));
                }
                out.lock().unwrap().extend(local);
            });
        }
    });
    let mut v = out.into_inner().unwrap();
    v.sort_by_key(|r| r.game);
    v
}

/// Wilson score interval (95%).
pub fn wilson(successes: f64, n: f64) -> (f64, f64) {
    if n <= 0.0 {
        return (0.0, 0.0);
    }
    let z = 1.959964;
    let p = successes / n;
    let denom = 1.0 + z * z / n;
    let centre = (p + z * z / (2.0 * n)) / denom;
    let half = z * ((p * (1.0 - p) / n + z * z / (4.0 * n * n)).sqrt()) / denom;
    ((centre - half).max(0.0), (centre + half).min(1.0))
}

#[derive(Clone, Debug, Default)]
pub struct SlotStats {
    pub games: f64,
    pub win_share: f64,
    pub outright_wins: f64,
    pub total: f64,
    pub cash: f64,
    pub island: f64,
    pub harbor: f64,
    pub ship: f64,
    pub holding: f64,
    pub loans: f64,
    pub min_total: i32,
    pub max_total: i32,
}

pub struct Summary {
    pub slots: Vec<SlotStats>,
    pub games: usize,
    pub mean_rounds: f64,
    pub min_rounds: u32,
    pub max_rounds: u32,
    pub stalled: usize,
    pub shared_wins: usize,
}

pub fn summarize(cfg: &RunConfig, records: &[GameRecord]) -> Summary {
    let n = cfg.lineup.len();
    let mut slots: Vec<SlotStats> =
        (0..n).map(|_| SlotStats { min_total: i32::MAX, max_total: i32::MIN, ..Default::default() }).collect();
    let mut rounds = 0f64;
    let (mut min_r, mut max_r) = (u32::MAX, 0);
    let mut stalled = 0;
    let mut shared = 0;
    for r in records {
        rounds += r.result.rounds as f64;
        min_r = min_r.min(r.result.rounds);
        max_r = max_r.max(r.result.rounds);
        if r.result.stalled {
            stalled += 1;
        }
        let k = r.result.winners.len() as f64;
        if r.result.winners.len() > 1 {
            shared += 1;
        }
        for seat in 0..n {
            let s = &mut slots[r.seat_slot[seat]];
            let sc = &r.result.scores[seat];
            s.games += 1.0;
            if r.result.winners.contains(&seat) {
                s.win_share += 1.0 / k;
                if k == 1.0 {
                    s.outright_wins += 1.0;
                }
            }
            s.total += sc.total as f64;
            s.cash += sc.cash as f64;
            s.island += sc.island_value as f64;
            s.harbor += sc.harbor_value as f64;
            s.ship += sc.ship_value as f64;
            s.holding += sc.holding_value as f64;
            s.loans += sc.loan_penalty as f64;
            s.min_total = s.min_total.min(sc.total);
            s.max_total = s.max_total.max(sc.total);
        }
    }
    let g = records.len().max(1) as f64;
    Summary {
        slots,
        games: records.len(),
        mean_rounds: rounds / g,
        min_rounds: if records.is_empty() { 0 } else { min_r },
        max_rounds: max_r,
        stalled,
        shared_wins: shared,
    }
}

pub fn print_summary(cfg: &RunConfig, s: &Summary) {
    println!(
        "{} games, {} players, ruleset {:?}, length {}, rotate seats: {}",
        s.games,
        cfg.lineup.len(),
        cfg.options.ruleset,
        cfg.options.length.name(),
        cfg.rotate
    );
    println!(
        "rounds: mean {:.1} (min {}, max {}); stalled {} ({:.1}%); shared wins {}",
        s.mean_rounds,
        s.min_rounds,
        s.max_rounds,
        s.stalled,
        100.0 * s.stalled as f64 / s.games.max(1) as f64,
        s.shared_wins
    );
    println!(
        "{:<14} {:>7} {:>17} {:>8} {:>7} {:>7} {:>7} {:>6} {:>6} {:>7} {:>6} {:>9}",
        "slot", "win%", "95% CI", "score", "cash", "island", "harbor", "ship", "hold", "loans", "min", "max"
    );
    for (i, st) in s.slots.iter().enumerate() {
        let g = st.games.max(1.0);
        let (lo, hi) = wilson(st.win_share, st.games);
        println!(
            "{:<14} {:>6.1}% {:>7.1}%-{:>6.1}% {:>8.1} {:>7.1} {:>7.1} {:>7.1} {:>6.1} {:>6.1} {:>7.1} {:>6} {:>9}",
            format!("{}:{}", i, cfg.lineup[i]),
            100.0 * st.win_share / g,
            100.0 * lo,
            100.0 * hi,
            st.total / g,
            st.cash / g,
            st.island / g,
            st.harbor / g,
            st.ship / g,
            st.holding / g,
            -st.loans / g,
            st.min_total,
            st.max_total
        );
    }
}

pub fn write_csv(path: &str, cfg: &RunConfig, records: &[GameRecord]) -> std::io::Result<()> {
    let mut f = std::io::BufWriter::new(std::fs::File::create(path)?);
    writeln!(
        f,
        "game,seed,seat,slot,bot,cash,island_value,island_scored,discarded,harbor_value,ship_value,holding_value,loan_penalty,total,factory_containers,win_share,rounds,turns,stalled"
    )?;
    for r in records {
        let k = r.result.winners.len() as f64;
        for (seat, sc) in r.result.scores.iter().enumerate() {
            let share = if r.result.winners.contains(&seat) { 1.0 / k } else { 0.0 };
            writeln!(
                f,
                "{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{:.4},{},{},{}",
                r.game,
                r.seed,
                seat,
                r.seat_slot[seat],
                cfg.lineup[r.seat_slot[seat]],
                sc.cash,
                sc.island_value,
                sc.island_scored,
                sc.discarded.map(colour_name).unwrap_or(""),
                sc.harbor_value,
                sc.ship_value,
                sc.holding_value,
                sc.loan_penalty,
                sc.total,
                sc.factory_containers,
                share,
                r.result.rounds,
                r.result.turns,
                r.result.stalled
            )?;
        }
    }
    Ok(())
}

pub fn write_jsonl(path: &str, records: &[GameRecord]) -> std::io::Result<()> {
    let mut f = std::io::BufWriter::new(std::fs::File::create(path)?);
    for r in records {
        let mut j = r.result.summary_json();
        if let Json::Obj(ref mut v) = j {
            v.insert(0, ("game".into(), Json::Int(r.game as i64)));
            v.insert(1, ("seed".into(), Json::Str(r.seed.to_string())));
            v.insert(2, ("seat_slot".into(), Json::arr_int(r.seat_slot.iter().map(|&x| x as i64))));
        }
        writeln!(f, "{}", j)?;
    }
    Ok(())
}
