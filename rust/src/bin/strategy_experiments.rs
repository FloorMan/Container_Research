//! Strategy comparison runs (experiments A, B and C).
//!
//! USAGE: strategy_experiments [OUT_DIR] [--quick]
//!   Writes OUT_DIR/strategy_runs.csv (one row per lineup x strategy slot) and
//!   OUT_DIR/strategy_summary.md. Default OUT_DIR is ../results. --quick runs 1/10 of the games.
//!
//! All runs: 10th Anniversary rules (Bank on), standard length, seats rotated, base seed 1.

use container_sim::model::GameOptions;
use container_sim::runner::{run_games, summarize, wilson, RunConfig, Summary};
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::io::Write as _;

const ALL: [&str; 6] = ["producer", "trader", "shipper", "collector", "balanced", "random"];
const NON_RANDOM: [&str; 5] = ["producer", "trader", "shipper", "collector", "balanced"];
const STALL_LIMIT: f64 = 0.05;

struct Run {
    experiment: &'static str,
    lineup: Vec<String>,
    games: u64,
    summary: Summary,
}

fn combos(items: &[&str], k: usize) -> Vec<Vec<String>> {
    fn rec(items: &[&str], start: usize, k: usize, cur: &mut Vec<String>, out: &mut Vec<Vec<String>>) {
        if cur.len() == k {
            out.push(cur.clone());
            return;
        }
        for i in start..items.len() {
            cur.push(items[i].to_string());
            rec(items, i + 1, k, cur, out);
            cur.pop();
        }
    }
    let mut out = Vec::new();
    rec(items, 0, k, &mut Vec::new(), &mut out);
    out
}

fn run(experiment: &'static str, lineup: Vec<String>, games: u64) -> Run {
    let cfg = RunConfig {
        lineup: lineup.clone(),
        games,
        seed: 1,
        rotate: true,
        options: GameOptions::default(),
        threads: std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4),
    };
    let records = run_games(&cfg);
    let summary = summarize(&cfg, &records);
    eprintln!(
        "{} {:<48} stalled {:>5.1}%  mean rounds {:.1}",
        experiment,
        lineup.join(","),
        100.0 * summary.stalled as f64 / summary.games as f64,
        summary.mean_rounds
    );
    Run { experiment, lineup, games, summary }
}

/// Pooled per-strategy totals within one experiment.
#[derive(Default, Clone)]
struct Pool {
    games: f64,
    wins: f64,
    total: f64,
    cash: f64,
    island: f64,
    harbor: f64,
    ship: f64,
    holding: f64,
    loans: f64,
    rounds: f64,
    stalled: f64,
}

/// `only_slot0`: pool only lineup slot 0 (the focal strategy in experiment B).
fn pool(runs: &[&Run], only_slot0: bool) -> BTreeMap<String, Pool> {
    let mut m: BTreeMap<String, Pool> = BTreeMap::new();
    for r in runs {
        let s = &r.summary;
        for (i, st) in s.slots.iter().enumerate() {
            if only_slot0 && i > 0 {
                continue;
            }
            let p = m.entry(r.lineup[i].clone()).or_default();
            p.games += st.games;
            p.wins += st.win_share;
            p.total += st.total;
            p.cash += st.cash;
            p.island += st.island;
            p.harbor += st.harbor;
            p.ship += st.ship;
            p.holding += st.holding;
            p.loans += st.loans;
            p.rounds += s.mean_rounds * st.games;
            p.stalled += s.stalled as f64 / s.games as f64 * st.games;
        }
    }
    m
}

fn pool_table(out: &mut String, m: &BTreeMap<String, Pool>, baseline: f64) {
    writeln!(out, "| Strategy | Games | Win % | 95% CI | Mean total | Cash | Island | Harbor | Ship | Bank hold | Loans | Mean rounds | Stall % |").unwrap();
    writeln!(out, "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |").unwrap();
    let mut rows: Vec<(&String, &Pool)> = m.iter().collect();
    rows.sort_by(|a, b| (b.1.wins / b.1.games).partial_cmp(&(a.1.wins / a.1.games)).unwrap());
    for (name, p) in rows {
        let g = p.games;
        let (lo, hi) = wilson(p.wins, g);
        writeln!(
            out,
            "| {} | {:.0} | {:.1}{} | {:.1}–{:.1} | {:.1} | {:.1} | {:.1} | {:.1} | {:.1} | {:.1} | −{:.1} | {:.1} | {:.1} |",
            name,
            g,
            100.0 * p.wins / g,
            if lo > baseline { " ▲" } else if hi < baseline { " ▼" } else { "" },
            100.0 * lo,
            100.0 * hi,
            p.total / g,
            p.cash / g,
            p.island / g,
            p.harbor / g,
            p.ship / g,
            p.holding / g,
            p.loans / g,
            p.rounds / g,
            100.0 * p.stalled / g
        )
        .unwrap();
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let quick = args.iter().any(|a| a == "--quick");
    let out_dir = args.iter().find(|a| !a.starts_with("--")).cloned().unwrap_or("../results".into());
    let scale = if quick { 10 } else { 1 };
    std::fs::create_dir_all(&out_dir).unwrap();

    let t0 = std::time::Instant::now();
    let mut runs: Vec<Run> = Vec::new();
    // A: every 4-strategy lineup out of 6, 400 games each.
    for l in combos(&ALL, 4) {
        runs.push(run("A", l, 400 / scale));
    }
    // B: each strategy (slot 0) against 3 balanced bots, 1000 games each.
    for s in ALL {
        let l = vec![s.to_string(), "balanced".into(), "balanced".into(), "balanced".into()];
        runs.push(run("B", l, 1000 / scale));
    }
    // C3: every 3-strategy lineup of the 5 non-random strategies, 1000 games in total.
    let c3 = combos(&NON_RANDOM, 3);
    let per = 1000 / c3.len() as u64;
    for l in c3 {
        runs.push(run("C3", l, per / scale));
    }
    // C5: all non-random strategies together, 1000 games.
    runs.push(run("C5", NON_RANDOM.iter().map(|s| s.to_string()).collect(), 1000 / scale));
    let elapsed = t0.elapsed().as_secs_f64();

    // Raw rows: one per lineup x slot.
    let csv_path = format!("{}/strategy_runs.csv", out_dir);
    let mut f = std::io::BufWriter::new(std::fs::File::create(&csv_path).unwrap());
    writeln!(f, "experiment,lineup,players,games,slot,strategy,win_share,win_pct,ci_lo_pct,ci_hi_pct,mean_total,mean_cash,mean_island,mean_harbor,mean_ship,mean_holding,mean_loan_penalty,min_total,max_total,mean_rounds,stall_pct").unwrap();
    for r in &runs {
        let s = &r.summary;
        for (i, st) in s.slots.iter().enumerate() {
            let g = st.games;
            let (lo, hi) = wilson(st.win_share, g);
            writeln!(
                f,
                "{},{},{},{},{},{},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{:.2},{},{},{:.2},{:.2}",
                r.experiment,
                r.lineup.join("+"),
                r.lineup.len(),
                r.games,
                i,
                r.lineup[i],
                st.win_share,
                100.0 * st.win_share / g,
                100.0 * lo,
                100.0 * hi,
                st.total / g,
                st.cash / g,
                st.island / g,
                st.harbor / g,
                st.ship / g,
                st.holding / g,
                st.loans / g,
                st.min_total,
                st.max_total,
                s.mean_rounds,
                100.0 * s.stalled as f64 / s.games as f64
            )
            .unwrap();
        }
    }
    drop(f);

    // Stall check.
    let stalled: Vec<&Run> =
        runs.iter().filter(|r| r.summary.stalled as f64 / r.summary.games as f64 > STALL_LIMIT).collect();
    let max_stall = runs.iter().map(|r| r.summary.stalled as f64 / r.summary.games as f64).fold(0.0, f64::max);

    let mut md = String::new();
    writeln!(md, "# Strategy comparison summary\n").unwrap();
    writeln!(md, "10th Anniversary rules with the Off-Shore Bank, standard length, seats rotated, base seed 1. Generated by `cargo run --release --bin strategy_experiments`; raw per-lineup rows are in `strategy_runs.csv`. Win % counts shared wins fractionally; the 95% CI is a Wilson interval over pooled games. ▲/▼ mark a CI entirely above/below the even-chance baseline. Score columns are means per game (loans are the $11 penalty).\n").unwrap();
    writeln!(md, "Total games: {}. Highest stall rate in any lineup: {:.1}% (limit 5%). Run time {:.1}s.\n", runs.iter().map(|r| r.games).sum::<u64>(), 100.0 * max_stall, elapsed).unwrap();
    if !stalled.is_empty() {
        writeln!(md, "**Stall check failed.** These lineups stalled in more than 5% of games, so no conclusions are drawn:\n").unwrap();
        for r in &stalled {
            writeln!(md, "- {} {}: {:.1}%", r.experiment, r.lineup.join(", "), 100.0 * r.summary.stalled as f64 / r.summary.games as f64).unwrap();
        }
        writeln!(md).unwrap();
    }

    let a: Vec<&Run> = runs.iter().filter(|r| r.experiment == "A").collect();
    writeln!(md, "## A: 4 players, all 15 lineups of 4 strategies, 400 games each\n").unwrap();
    writeln!(md, "Each strategy appears in 10 lineups (4,000 games). Baseline win rate 25%.\n").unwrap();
    pool_table(&mut md, &pool(&a, false), 0.25);

    let b: Vec<&Run> = runs.iter().filter(|r| r.experiment == "B").collect();
    writeln!(md, "\n## B: each strategy vs 3 balanced bots, 1,000 games each\n").unwrap();
    writeln!(md, "Only the focal strategy's seat is shown (for balanced, one of four identical bots). Baseline 25%.\n").unwrap();
    pool_table(&mut md, &pool(&b, true), 0.25);

    let c3: Vec<&Run> = runs.iter().filter(|r| r.experiment == "C3").collect();
    writeln!(md, "\n## C: 3 players, all 10 lineups of 3 non-random strategies, 100 games each\n").unwrap();
    writeln!(md, "Each strategy appears in 6 lineups (600 games). Baseline 33.3%.\n").unwrap();
    pool_table(&mut md, &pool(&c3, false), 1.0 / 3.0);

    let c5: Vec<&Run> = runs.iter().filter(|r| r.experiment == "C5").collect();
    writeln!(md, "\n## C: 5 players, all non-random strategies, 1,000 games\n").unwrap();
    writeln!(md, "Baseline 20%.\n").unwrap();
    pool_table(&mut md, &pool(&c5, false), 0.2);

    writeln!(md, "\n## Stall rate by lineup\n").unwrap();
    writeln!(md, "| Experiment | Lineup | Games | Mean rounds | Stall % |").unwrap();
    writeln!(md, "| --- | --- | ---: | ---: | ---: |").unwrap();
    for r in &runs {
        writeln!(
            md,
            "| {} | {} | {} | {:.1} | {:.1} |",
            r.experiment,
            r.lineup.join(", "),
            r.games,
            r.summary.mean_rounds,
            100.0 * r.summary.stalled as f64 / r.summary.games as f64
        )
        .unwrap();
    }
    std::fs::write(format!("{}/strategy_summary.md", out_dir), md).unwrap();
    eprintln!("wrote {} and {}/strategy_summary.md", csv_path, out_dir);
    if !stalled.is_empty() {
        eprintln!("STALL CHECK FAILED: {} lineup(s) above 5%", stalled.len());
        std::process::exit(3);
    }
}
