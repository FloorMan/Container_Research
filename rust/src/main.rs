//! `container-sim` command-line runner.

use container_sim::bots::{make_bot, BOT_NAMES};
use container_sim::engine::play_game;
use container_sim::model::*;
use container_sim::rng::bot_seed;
use container_sim::runner::*;
use std::collections::HashMap;

const USAGE: &str = "\
container-sim: headless simulator for the board game Container

USAGE:
  container-sim run  --lineup random,producer,trader [--games 1000] [--seed 1]
                     [--no-rotate] [--threads N] [--csv out.csv] [--jsonl out.jsonl]
                     [RULE OPTIONS]
  container-sim game --lineup random,producer,trader [--seed 1] [--log game.json] [RULE OPTIONS]
  container-sim bots

RULE OPTIONS:
  --ruleset anniversary|classic   (default anniversary = 10th Anniversary rules with the Bank)
  --length short|standard|extended (default standard)
  --max-rounds N                  stall guard (default 150)
";

fn parse_args(args: &[String]) -> Result<HashMap<String, String>, String> {
    let mut m = HashMap::new();
    let mut i = 0;
    while i < args.len() {
        let a = &args[i];
        if let Some(k) = a.strip_prefix("--") {
            if k == "no-rotate" {
                m.insert(k.to_string(), "1".to_string());
                i += 1;
                continue;
            }
            let v = args.get(i + 1).ok_or(format!("missing value for --{}", k))?;
            m.insert(k.to_string(), v.clone());
            i += 2;
        } else {
            return Err(format!("unexpected argument {}", a));
        }
    }
    Ok(m)
}

fn options_from(m: &HashMap<String, String>) -> Result<GameOptions, String> {
    let mut o = GameOptions::default();
    if let Some(r) = m.get("ruleset") {
        o.ruleset = match r.as_str() {
            "anniversary" => Ruleset::Anniversary,
            "classic" => Ruleset::Classic,
            _ => return Err(format!("unknown ruleset {}", r)),
        };
    }
    if let Some(l) = m.get("length") {
        o.length = match l.as_str() {
            "short" => GameLength::Short,
            "standard" => GameLength::Standard,
            "extended" => GameLength::Extended,
            _ => return Err(format!("unknown length {}", l)),
        };
    }
    if let Some(x) = m.get("max-rounds") {
        o.max_rounds = x.parse().map_err(|_| "bad --max-rounds")?;
    }
    Ok(o)
}

fn lineup_from(m: &HashMap<String, String>) -> Result<Vec<String>, String> {
    let l: Vec<String> = m
        .get("lineup")
        .ok_or("--lineup is required")?
        .split(',')
        .map(|s| s.trim().to_string())
        .collect();
    if !(3..=5).contains(&l.len()) {
        return Err("lineup must name 3-5 bots".into());
    }
    for b in &l {
        if make_bot(b, 0).is_none() {
            return Err(format!("unknown bot {} (known: {})", b, BOT_NAMES.join(", ")));
        }
    }
    Ok(l)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Err(e) = real_main(&args) {
        eprintln!("error: {}\n\n{}", e, USAGE);
        std::process::exit(2);
    }
}

fn real_main(args: &[String]) -> Result<(), String> {
    let cmd = args.first().ok_or("missing command")?;
    let m = parse_args(&args[1..])?;
    match cmd.as_str() {
        "bots" => {
            for b in BOT_NAMES {
                println!("{}", b);
            }
        }
        "run" => {
            let cfg = RunConfig {
                lineup: lineup_from(&m)?,
                games: m.get("games").map(|g| g.parse().map_err(|_| "bad --games")).transpose()?.unwrap_or(1000),
                seed: m.get("seed").map(|g| g.parse().map_err(|_| "bad --seed")).transpose()?.unwrap_or(1),
                rotate: !m.contains_key("no-rotate"),
                options: options_from(&m)?,
                threads: m
                    .get("threads")
                    .map(|g| g.parse().map_err(|_| "bad --threads"))
                    .transpose()?
                    .unwrap_or_else(|| std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4)),
            };
            let t0 = std::time::Instant::now();
            let records = run_games(&cfg);
            let dt = t0.elapsed();
            let s = summarize(&cfg, &records);
            print_summary(&cfg, &s);
            println!("elapsed {:.2}s ({:.0} games/s)", dt.as_secs_f64(), records.len() as f64 / dt.as_secs_f64());
            if let Some(p) = m.get("csv") {
                write_csv(p, &cfg, &records).map_err(|e| e.to_string())?;
                println!("wrote {}", p);
            }
            if let Some(p) = m.get("jsonl") {
                write_jsonl(p, &records).map_err(|e| e.to_string())?;
                println!("wrote {}", p);
            }
        }
        "game" => {
            let lineup = lineup_from(&m)?;
            let seed: u64 = m.get("seed").map(|g| g.parse().map_err(|_| "bad --seed")).transpose()?.unwrap_or(1);
            let mut o = options_from(&m)?;
            o.log = m.contains_key("log");
            let bots = lineup.iter().enumerate().map(|(s, b)| make_bot(b, bot_seed(seed, s)).unwrap()).collect();
            let r = play_game(bots, seed, &o);
            println!("{}", r.summary_json());
            if let (Some(p), Some(log)) = (m.get("log"), &r.log) {
                std::fs::write(p, log.to_string()).map_err(|e| e.to_string())?;
                println!("wrote {}", p);
            }
        }
        other => return Err(format!("unknown command {}", other)),
    }
    Ok(())
}
