# Container Research

A rules-accurate simulator of the board game *Container* (10th Anniversary Edition) for playing thousands of bot-vs-bot games and testing strategies.

![Rust](https://img.shields.io/badge/Rust-2024_edition-orange?logo=rust)
![Python](https://img.shields.io/badge/Python-planned-lightgrey?logo=python)
![Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)

## About

Container Research simulates full games headlessly to compare strategies (producer, warehouse trader, shipper, auction-aggressive collector, balanced, and a random baseline) by win rate and score breakdown. The Rust engine handles fast, deterministic batch runs: the same seed always gives the same game. A Python version, still to come, will add visualization, quicker iteration and a guided tutorial mode.

## The game in 60 seconds

- **3 to 5 players.** Whoever has the most money at the end wins.
- **Containers flow** from a factory to *another* player's harbor, then onto a ship, then to Container Island. You can never buy or ship your own containers.
- **2 actions per turn:** Build, Produce (pay a $1 union wage to the player on your right), Factory Purchase, Harbor Purchase, Sail (to the ocean, then to the destination), Reprice and Call Bank. Produce and Call Bank are limited to once per turn.
- **Delivery:** opponents bid secretly for the load. The deliverer takes the top bid plus an equal government subsidy, or buys the load out by paying the Off-Shore Bank.
- **Off-Shore Bank:** $10 loans at $1 interest per turn (2 at most), plus auctions of cash lots and container lots.
- **End and scoring:** the game ends when 2 container colors run out of supply. Discard your most common island color, then score the rest with your secret card. Your two-value color is worth $10 each if you own all 5 colors, or $5 if you don't. Leftover containers score $3 on a ship or at the Bank, $2 in a harbor and $0 in a factory. Each loan you still hold costs $11.
- **Classic rules:** first-edition rules are available with `--ruleset classic`.

## Getting started

**Prerequisites:** a stable [Rust](https://rustup.rs/) toolchain that supports the 2024 edition (Rust 1.85 or newer). The crate has no dependencies.

```bash
git clone https://github.com/FloorMan/Container_Research.git
cd Container_Research/rust
cargo build --release
cargo test --release
```

> **Windows:** `rust/.cargo/config.toml` builds for the `x86_64-pc-windows-gnu` target because the dev machine has no Windows SDK. Delete that file if your MSVC toolchain works.

### Run it

```bash
# List the available bots (random, producer, trader, shipper, collector, balanced, plus the original producer-v0 and trader-v0)
cargo run --release -- bots

# Simulate 1,000 games with seat rotation, then print win rates with 95% CIs
cargo run --release -- run --lineup random,producer,trader --games 1000 --seed 1 --csv out.csv

# Play one game and save the full JSON event log
cargo run --release -- game --lineup random,producer,trader --seed 42 --log game.json
```

| Option | Values | Default |
| --- | --- | --- |
| `--ruleset` | `anniversary`, `classic` | `anniversary` (Bank on) |
| `--length` | `short`, `standard`, `extended` | `standard` |
| `--threads` | worker threads for `run` | all cores |
| `--no-rotate` | keep seats fixed in `run` | off |
| `--jsonl` | per-game records for `run` | none |
| `--max-rounds` | stall guard | `150` |

### Python version (planned)

The Python visualizer and tutorial mode aren't in the repo yet. Their setup steps will go here once they are.

## Project structure

```
Container_Research/
├── rust/            Rust engine, bots, batch runner and CLI (container-sim)
│   └── src/         engine, model, bots, runner, rng, json, tests
├── python/          (planned) visualizer and interactive tutorial
├── docs/tutorial/   popup tutorial script (71 steps) and its JSON export
└── results/         strategy comparison runs (CSV + summary)
```

## Roadmap

- [x] Rust engine (10th Anniversary rules, plus the Classic variant)
- [x] Starter bot strategies and comparison runs (see [`results/strategy_summary.md`](results/strategy_summary.md))
- [ ] Python visualizer
- [ ] Interactive tutorial mode (script in [`docs/tutorial/`](docs/tutorial/tutorial.md))
- [ ] Confirm board values (lot prices, building costs, scoring cards) against the physical components

## Disclaimer

This is an unofficial fan project for research. *Container* is designed by Franz-Benno Delonge and Thomas Ewert, and all rights to the game belong to its publisher. No game art is included.
