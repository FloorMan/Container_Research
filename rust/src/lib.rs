//! Container (board game) simulator: 10th Anniversary rules with the Off-Shore Bank by
//! default, plus the Classic Game Variant. See ../RULES.md for the rules as implemented.
//!
//! Quick start:
//! ```no_run
//! use container_sim::{bots::make_bot, engine::play_game, model::GameOptions, rng::bot_seed};
//! let seed = 42;
//! let bots = ["random", "producer", "trader"]
//!     .iter().enumerate()
//!     .map(|(s, n)| make_bot(n, bot_seed(seed, s)).unwrap())
//!     .collect();
//! let result = play_game(bots, seed, &GameOptions::default());
//! println!("winners: {:?}", result.winners);
//! ```

pub mod bot;
pub mod bots;
pub mod engine;
pub mod json;
pub mod model;
pub mod money;
pub mod rng;
pub mod runner;
pub mod strategies;

#[cfg(test)]
mod tests;
